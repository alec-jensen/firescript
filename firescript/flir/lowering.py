"""FIR -> FLIR lowering.

Responsibilities:
- monomorphize generic functions and classes (deterministic name mangling)
- lower classes to struct layouts (declaration order, natural alignment,
  padding to max field alignment; inherited fields first)
- lower ownership ops to explicit allocation / free / destructor calls
- lower generators to state-machine frame structs with init/next functions
- lower strings to ptr<i8> (NUL-terminated, heap) with fs_rt_* runtime calls
- lower arrays to ptr + statically tracked lengths (array params get an
  implicit trailing `<name>_len: i32` parameter, matching the legacy ABI)

Runtime ABI: all runtime entry points use the fs_rt_* namespace; the
backend maps them onto the runtime implementation.
"""

from __future__ import annotations

import logging
from typing import Optional


def _decimal_to_f128_bits(text: str) -> tuple[int, int]:
    """Convert a decimal float string to IEEE binary128 (lo, hi) qword pair.

    Uses exact big-integer arithmetic (fractions.Fraction) — no binary64
    intermediate, no third-party packages. Implements round-to-nearest-even.

    Returns (lo_bits, hi_bits) as unsigned 64-bit integers where:
      lo_bits = significand bits [63:0]  (bytes 0..7)
      hi_bits = (sign << 63) | (exponent << 48) | (significand bits [111:64])
                                                    (bytes 8..15)
    """
    from fractions import Fraction  # deferred: only float128 literals need it

    # Normalize the text: strip the f128 suffix if present, handle sign.
    s = text.strip()
    # Strip any trailing type suffix (f128, etc.)
    for suf in ("f128", "f64", "f32", "f16"):
        if s.lower().endswith(suf):
            s = s[:-len(suf)]
            break

    sign = 0
    if s.startswith("-"):
        sign = 1
        s = s[1:]
    elif s.startswith("+"):
        s = s[1:]

    s_lower = s.lower()

    # Handle special values.
    if s_lower in ("inf", "infinity", "nan"):
        if s_lower == "nan":
            # quiet NaN: exp=0x7FFF, sig nonzero
            hi = (sign << 63) | (0x7FFF << 48) | (1 << 47)
            return (0, hi)
        else:
            # infinity: exp=0x7FFF, sig=0
            hi = (sign << 63) | (0x7FFF << 48)
            return (0, hi)

    # Parse the value as an exact Fraction.
    try:
        if "e" in s_lower:
            # Scientific notation: split mantissa and exponent.
            m_str, e_str = s_lower.split("e")
            exp10 = int(e_str)
            frac = Fraction(m_str) * Fraction(10) ** exp10
        else:
            frac = Fraction(s)
    except (ValueError, ZeroDivisionError):
        # Fall back to zero.
        return (0, 0)

    if frac == 0:
        return (0, sign << 63)

    # The value is frac = sign * frac (positive here).
    # Find the exponent e such that 2^e <= frac < 2^(e+1).
    # Then the significand is frac / 2^e in [1, 2).
    # binary128: 113 effective significand bits (1 hidden + 112 stored).
    # exponent bias = 16383; stored exp = e + 16383.
    # Stored significand = round((frac / 2^e - 1) * 2^112), 112 bits.

    EXP_BIAS = 16383
    SIG_BITS = 112   # stored significand bits
    EXP_MAX = 0x7FFE  # max normal biased exponent (0x7FFF is inf/nan)
    EXP_MIN_NORMAL = 1  # minimum normal biased exponent (unbiased = 1 - 16383 = -16382)

    # Find unbiased exponent.
    # We need floor(log2(frac)).  Use integer bit_length on numerator/denominator.
    num = frac.numerator
    den = frac.denominator
    # frac = num/den.  floor(log2(num/den)) = bit_length(num) - bit_length(den) - correction.
    e = (num).bit_length() - (den).bit_length()
    # Adjust: 2^e <= frac/2^e could be slightly off by 1.
    pow2_e = Fraction(2) ** e
    if frac < pow2_e:
        e -= 1
        pow2_e = pow2_e / 2
    elif frac >= pow2_e * 2:
        e += 1
        pow2_e = pow2_e * 2

    biased_exp = e + EXP_BIAS

    if biased_exp > EXP_MAX:
        # Overflow to infinity.
        hi = (sign << 63) | (0x7FFF << 48)
        return (0, hi)

    if biased_exp <= 0:
        # Subnormal or underflow-to-zero.
        # Subnormal: biased_exp == 0, significand has no implicit leading 1.
        # Shift: stored = round(frac * 2^(SIG_BITS - 1 + EXP_BIAS - 1))
        # i.e., round(frac / 2^(1 - EXP_BIAS - SIG_BITS))
        # = round(frac * 2^(EXP_BIAS + SIG_BITS - 1))
        shift = EXP_BIAS + SIG_BITS - 1  # = 16383 + 112 - 1 = 16494
        # Multiply frac by 2^shift (exact).
        scaled = frac * Fraction(2) ** shift
        # Round-to-nearest-even.
        sig = _round_half_even(scaled)
        if sig == 0:
            return (0, sign << 63)
        # A significand that rounded up to 2^112 carries into the exponent
        # field: the result is the smallest normal number.
        if sig >= (1 << SIG_BITS):
            return (0, (sign << 63) | (1 << 48))
        lo = sig & 0xFFFFFFFFFFFFFFFF
        hi = (sign << 63) | ((sig >> 64) & 0xFFFF_FFFF_FFFF)
        return (lo, hi)

    # Normal value.
    # significand fraction = frac / 2^e; subtract 1 for the implicit leading bit.
    sig_frac = frac / pow2_e - 1  # in [0, 1)
    # Stored significand: round(sig_frac * 2^SIG_BITS) with 112 bits.
    scaled_sig = sig_frac * Fraction(2) ** SIG_BITS
    sig = _round_half_even(scaled_sig)

    # If rounding carried into bit 112, increment exponent.
    if sig == (1 << SIG_BITS):
        sig = 0
        biased_exp += 1
        if biased_exp > EXP_MAX:
            # Overflow to infinity after rounding.
            hi = (sign << 63) | (0x7FFF << 48)
            return (0, hi)

    # Pack: lo = sig[63:0], hi = sign|exp<<48|sig[111:64]
    lo = sig & 0xFFFFFFFFFFFFFFFF
    hi = (sign << 63) | (biased_exp << 48) | ((sig >> 64) & 0xFFFF_FFFF_FFFF)
    return (lo, hi)


def _round_half_even(x: Fraction) -> int:
    """Round x to the nearest integer, with ties going to even (round-half-even)."""
    from fractions import Fraction  # deferred: only float128 literals need it

    floor_x = int(x)
    frac_part = x - floor_x
    half = Fraction(1, 2)
    if frac_part < half:
        return floor_x
    if frac_part > half:
        return floor_x + 1
    # Exactly halfway: round to even.
    if floor_x % 2 == 0:
        return floor_x
    return floor_x + 1

from errors import RejectedProgram
from fir.ir_module import FIRFunction, FIRModule, TypeDef
from utils.type_utils import substitute_type
from fir.ir_node import (
    AllocateInst,
    ArrayAllocInst,
    ArrayCopyInst,
    ArrayLiteralInst,
    BasicBlock,
    BinaryOpInst,
    BoolLiteralInst,
    BorrowInst,
    BranchInst,
    CallInst,
    CastInst,
    CharLiteralInst,
    CopyInst,
    ConstructVariantInst,
    DeclareLocalInst,
    DropInst,
    ExtractPayloadFieldInst,
    ExtractTagInst,
    FIRValue,
    FloatLiteralInst,
    GenNewInst,
    GenNextInst,
    GenValueInst,
    IndexArrayInst,
    Instruction,
    IntLiteralInst,
    JumpInst,
    LoadFieldInst,
    LoadVarInst,
    MethodCallInst,
    MoveInst,
    NullLiteralInst,
    ParamValue,
    ReturnInst,
    StoreArrayInst,
    StoreFieldInst,
    StoreVarInst,
    StringLiteralInst,
    UnaryOpInst,
    UnreachableInst,
    Value,
    YieldInst,
)
from fir.ir_types import (
    ArrayType,
    FIRType,
    FunctionType,
    GeneratorType,
    GenericInstanceType,
    SimpleType,
)

from flir.ir import (
    BOOL,
    BinOp,
    Br,
    Call,
    GlobalAddr,
    GlobalLoad,
    ConstBool,
    ConstF128,
    ConstFloat,
    ConstInt,
    ConstNull,
    ConstStr,
    Cvt,
    F32,
    F64,
    F128,
    F128_STRUCT_NAME,
    FInst,
    FLIRBlock,
    FLIRFunction,
    FLIRModule,
    FLIRStruct,
    FLIRType,
    FValue,
    GlobalStore,
    I8,
    I16,
    I32,
    I64,
    Jmp,
    Load,
    Neg,
    Not,
    PtrAdd,
    PTR,
    Ret,
    SlotAddr,
    SlotDecl,
    SlotLoad,
    SlotStore,
    Store,
    U8,
    U16,
    U32,
    U64,
    Unreachable,
    VOID,
    align_up,
    ensure_f128_struct,
    ptr_to,
    struct_type,
)
from flir.runtime_abi import runtime_signature
from platforms.windows import WINDOWS_RUNTIME_EXTERNS

_SCALARS: dict[str, FLIRType] = {
    "int8": I8,
    "int16": I16,
    "int32": I32,
    "int64": I64,
    "uint8": U8,
    "uint16": U16,
    "uint32": U32,
    "uint64": U64,
    "float32": F32,
    "float64": F64,
    "float128": F128,  # true 16-byte IEEE binary128 (by-value struct)
    "bool": BOOL,
    "char": I8,
    "void": VOID,
}

_CHAR_ESCAPES = {
    "\\n": 10,
    "\\t": 9,
    "\\r": 13,
    "\\0": 0,
    "\\\\": 92,
    "\\'": 39,
    '\\"': 34,
}

_CMP_OPS = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
_ARITH_OPS = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod"}

# Trap kinds passed to the single runtime trap entry point fs_rt_trap
# (std/internal/trap.fire); keep in sync with that file and with
# docs/reference/error_handling.md.
TRAP_INTEGER_OVERFLOW = 1
TRAP_DIVISION_BY_ZERO = 2
TRAP_INDEX_OUT_OF_BOUNDS = 3
TRAP_INVALID_CONVERSION = 4
TRAP_INVALID_ARGUMENT = 5

_INT_KIND_NAMES = {
    "i8": "int8", "i16": "int16", "i32": "int32", "i64": "int64",
    "u8": "uint8", "u16": "uint16", "u32": "uint32", "u64": "uint64",
}
_INT_BOUNDS = {
    "i8": (-(2**7), 2**7 - 1), "i16": (-(2**15), 2**15 - 1),
    "i32": (-(2**31), 2**31 - 1), "i64": (-(2**63), 2**63 - 1),
    "u8": (0, 2**8 - 1), "u16": (0, 2**16 - 1),
    "u32": (0, 2**32 - 1), "u64": (0, 2**64 - 1),
}
_ARITH_NAMES = {
    "add": "addition", "sub": "subtraction", "mul": "multiplication",
    "div": "division", "mod": "remainder",
}


_SANITIZED: dict[str, str] = {}


def sanitize(name: str) -> str:
    result = _SANITIZED.get(name)
    if result is None:
        result = _SANITIZED[name] = (
            name.replace(".", "__")
            .replace("<", "_")
            .replace(">", "")
            .replace(",", "_")
            .replace(" ", "")
            .replace("[]", "_arr")
        )
    return result


def mangle_mono(base: str, type_args: list[str]) -> str:
    if not type_args:
        return sanitize(base)
    return sanitize(base) + "__" + "_".join(sanitize(t) for t in type_args)


class LoweringError(Exception):
    """FIR the lowering cannot translate. The earlier stages should have
    rejected it, so this is a compiler bug; a program that is itself at fault
    raises LoweringRejection."""


class LoweringRejection(LoweringError, RejectedProgram):
    """A user error, or a documented limit, that is only visible once generic
    code is instantiated or an array's length is needed."""


class _FuncCtx:
    """Per-function lowering state."""

    def __init__(self, flir_func: FLIRFunction, type_map: Optional[dict[str, str]] = None):
        self.func = flir_func
        self.type_map = type_map or {}
        self.block: Optional[FLIRBlock] = None
        self.block_map: dict[str, FLIRBlock] = {}
        self.values: dict[int, FValue] = {}  # id(fir Instruction) -> FValue
        self.slot_types: dict[str, FLIRType] = {}
        # slot -> ("const", n) | ("slot", len_slot_name) for arrays
        self.array_lens: dict[str, tuple] = {}
        # slot -> element FIR type string, for arrays
        self.array_elems: dict[str, str] = {}
        # slot -> generator fir name, for generator frames
        self.gen_slots: dict[str, str] = {}
        # generator-next lowering: vars live in the frame
        self.frame_struct: Optional[FLIRStruct] = None
        self.frame_param: Optional[str] = None
        self.out_param: Optional[str] = None
        self.yield_counter = 0
        # FIR return type of the function being lowered (array returns
        # publish their length through __fs_ret_len)
        self.fir_return_type = None
        # id(fir CallInst) -> FValue: length published by an array-returning call
        self.call_lens: dict[int, FValue] = {}
        self.resume_blocks: list[FLIRBlock] = []
        self.temp_counter = 0
        # (name, lowered type) of each `&mut` by-address parameter, stored back on return
        self.writeback_params: list[tuple[str, FLIRType]] = []
        # Class locals stored inline (see "Inline class values" below): local name -> struct
        # name. The value lives in the struct slot `<name>`; the slot `<name>__p` holds its
        # address while the local holds a value, or null (an unset or null `C?` local).
        self.class_locals: dict[str, str] = {}
        # Locals that only name storage a container owns (`borrowed_view`).
        self.borrowed_views: set[str] = set()
        # Struct of a by-value class return: the caller passes the destination (`__sret`).
        self.sret: Optional[str] = None
        # id(fir LoadField) of an embedded class field -> (parent base address, offset of the
        # field's presence flag): the value is an interior address of the parent.
        self.interior: dict[int, tuple[FValue, int]] = {}
        # Generator `next` lowering: frame variables (by-value parameters and locals) holding a
        # class value inline, with a presence flag `<name>__has` (see "Inline cells"):
        # name -> class struct.
        self.frame_class_vars: dict[str, str] = {}

    def temp(self, prefix: str) -> str:
        self.temp_counter += 1
        return f"__{prefix}{self.temp_counter}"

    def emit(self, inst: FInst) -> Optional[FValue]:
        return self.block.add(inst)


# FIR instruction class -> name of the FIRToFLIRLowering method that lowers it (dispatched on
# type(inst) in lower_inst; the remaining instructions are lowered inline there).
_INST_LOWERERS = {
    ArrayLiteralInst: "lower_array_literal",
    ArrayAllocInst: "lower_array_alloc",
    ArrayCopyInst: "lower_array_copy",
    BinaryOpInst: "lower_binary",
    UnaryOpInst: "lower_unary",
    CastInst: "lower_cast",
    AllocateInst: "lower_allocate",
    ConstructVariantInst: "lower_construct_variant",
    ExtractTagInst: "lower_extract_tag",
    ExtractPayloadFieldInst: "lower_extract_payload_field",
    LoadFieldInst: "lower_load_field",
    StoreFieldInst: "lower_store_field",
    IndexArrayInst: "lower_index_array",
    StoreArrayInst: "lower_store_array",
    DeclareLocalInst: "lower_declare_local",
    LoadVarInst: "lower_load_var",
    CopyInst: "lower_copy",
    DropInst: "lower_drop",
    CallInst: "lower_call",
    MethodCallInst: "lower_method_call",
    GenNextInst: "lower_gen_next",
    GenValueInst: "lower_gen_value",
    YieldInst: "lower_yield",
}


class _FunctionTable(dict):
    """FIR function name -> FIRFunction: the program's own functions, backed by
    a lazily materialized runtime module for every name the program does not
    define itself. Supports lookup only (`in`, `[]`, `.get`), not iteration
    over the runtime's functions."""

    def __init__(self, functions: dict, runtime_module):
        super().__init__(functions)
        self._runtime_module = runtime_module

    def __missing__(self, name):
        func = self._runtime_module.function(name)
        if func is None:
            raise KeyError(name)
        self[name] = func
        return func

    def __contains__(self, name) -> bool:
        return dict.__contains__(self, name) or self._runtime_module.has_function(name)

    def get(self, name, default=None):
        try:
            return self[name]
        except KeyError:
            return default


class FIRToFLIRLowering:
    def __init__(
        self,
        fir_module: FIRModule,
        runtime_module: Optional[FIRModule] = None,
        memcheck: bool = False,
    ):
        self.memcheck = memcheck  # runtime_module must include std/internal/memcheck/
        self.fir = fir_module
        self.flir = FLIRModule(fir_module.name)
        self._inst_handlers = {c: getattr(self, n) for c, n in _INST_LOWERERS.items()}

        self.typedefs: dict[str, TypeDef] = {t.name: t for t in fir_module.types}
        self.global_consts: dict[str, str] = {
            c.name: sanitize(c.name) for c in fir_module.constants
        }
        # Module-level mutable variables (FIR GlobalVariable): FIR name ->
        # FLIR mutable-global name. Prefixed so they can never collide with
        # a constant or the runtime's own `__fs_runtime_state` cell.
        self.global_vars: dict[str, str] = {
            g.name: "gv_" + sanitize(g.name) for g in fir_module.global_vars
        }
        # FIR name -> class struct of a module-level variable stored inline in the global data
        # area as a cell (see "Inline cells").
        self.global_cells: dict[str, str] = {}
        # FIR name -> declared static array length, for LoadVar-based array
        # operands (length()/negative indexing/for-in/array-to-string).
        self.global_array_sizes: dict[str, int] = {
            g.name: g.var_type.size
            for g in fir_module.global_vars
            if isinstance(g.var_type, ArrayType) and g.var_type.size is not None
        }
        self.fir_funcs: dict[str, FIRFunction] = {f.name: f for f in fir_module.functions}
        if runtime_module is not None:
            # The firescript-implemented runtime: functions become callable
            # targets for fs_rt_* routing but stay out of the user's FIR dump.
            if hasattr(runtime_module, "has_function"):
                # A lazily materialized runtime (runtime_module.py): its
                # functions are fetched by name on first use.
                self.fir_funcs = _FunctionTable(self.fir_funcs, runtime_module)
            else:
                for func in runtime_module.functions:
                    self.fir_funcs.setdefault(func.name, func)
            for type_def in runtime_module.types:
                self.typedefs.setdefault(type_def.name, type_def)
        # (fir name, tuple(type_args)) -> lowered name; also marks enqueued work
        self.lowered_names: dict[tuple[str, tuple], str] = {}
        self.worklist: list[tuple[FIRFunction, dict[str, str], str]] = []
        self.destructors: dict[str, str] = {}  # concrete class key -> destroy fn name
        self.enum_equals: dict[str, str] = {}  # enum equality function name -> itself (generated once)
        self.enum_hashes: dict[str, str] = {}  # enum hash function name -> itself (generated once)
        # Generated copy helpers (see "Copy" below), keyed by helper name; each is generated once.
        self.copy_helpers: dict[str, str] = {}
        # concrete class type text -> whether it is stored inline (see _is_inline_str)
        self._inline_cache: dict[str, bool] = {}
        self._inline_visiting: set[str] = set()
        # type map of the function currently being lowered (for bare generic class names)
        self._cur_type_map: dict[str, str] = {}
        self.generators_lowered: set[str] = set()
        # concrete struct name -> (TypeDef, type_map) for destructor generation
        self.struct_sources: dict[str, tuple[TypeDef, dict[str, str]]] = {}
        # (class struct, field name) -> embedded child struct: a class-typed field stored inline
        # in its parent with a presence flag (see "Embedded class fields").
        self.embedded_fields: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------------
    # Types
    # ------------------------------------------------------------------

    @staticmethod
    def _split_type_args(text: str) -> list[str]:
        """Split a generic type-argument list on its top-level commas only,
        so a nested generic argument (`Pair<int32, int32>, int32`) stays one
        argument."""
        args: list[str] = []
        depth = 0
        current = ""
        for ch in text:
            if ch == "<":
                depth += 1
            elif ch == ">":
                depth -= 1
            elif ch == "," and depth == 0:
                args.append(current.strip())
                current = ""
                continue
            current += ch
        if current.strip():
            args.append(current.strip())
        return args

    def subst(self, type_str: str, type_map: dict[str, str]) -> str:
        if not type_map or not type_str:
            return type_str  # nothing to substitute (as substitute_type)
        return substitute_type(type_str, type_map)

    def _ensure_f128(self) -> FLIRType:
        """Ensure the __f128 builtin struct exists in the FLIR module and return its type."""
        ensure_f128_struct(self.flir)
        return F128

    def lower_type(self, t: FIRType, type_map: dict[str, str]) -> FLIRType:
        if isinstance(t, SimpleType):
            name = self.subst(t.name, type_map) if type_map else t.name
            scalar = _SCALARS.get(name)
            if scalar is not None:
                if name == "float128":
                    return self._ensure_f128()
                return scalar
            if name.endswith("[]"):
                return PTR
            if name == "string":
                return ptr_to("i8")
            if name == "null":
                return PTR
            if "<" in name and name.endswith(">"):
                # A type parameter substituted by a generic instance
                # (`T` -> `Pair<int32, int32>`): lower the instance itself
                # (an inline one is a struct, a heap one a ptr).
                return self.lower_type_str(name, type_map)
            if name in self.typedefs:
                td = self.typedefs[name]
                args = [self.subst(p, type_map) for p in td.generic_params]
                struct_name = self.ensure_struct(name, args)
                concrete = f"{name}<{', '.join(args)}>" if args else name
                if self._is_inline_str(concrete):
                    return struct_type(struct_name)
                return ptr_to(struct_name)
            if name == "SyscallResult":
                return struct_type(self.ensure_struct(name, []))
            # Unsubstituted generic parameter or unknown named type: treat
            # as pointer-sized owned value.
            return PTR
        if isinstance(t, ArrayType):
            return PTR
        if isinstance(t, GeneratorType):
            return PTR  # only meaningful through gen slots
        if isinstance(t, GenericInstanceType):
            args = [self.render_concrete(a, type_map) for a in t.type_args]
            struct_name = self.ensure_struct(t.base_name, args)
            if self._is_inline_str(f"{t.base_name}<{', '.join(args)}>"):
                return struct_type(struct_name)
            return ptr_to(struct_name)
        if isinstance(t, FunctionType):
            return PTR
        raise LoweringError(f"cannot lower FIR type {t.render()}")

    def render_concrete(self, t: FIRType, type_map: dict[str, str]) -> str:
        """Render a FIR type to a concrete firescript type string."""
        if isinstance(t, SimpleType):
            return self.subst(t.name, type_map)
        if isinstance(t, ArrayType):
            return self.render_concrete(t.element_type, type_map) + "[]"
        if isinstance(t, GeneratorType):
            return f"generator<{self.render_concrete(t.element_type, type_map)}>"
        if isinstance(t, GenericInstanceType):
            args = ", ".join(self.render_concrete(a, type_map) for a in t.type_args)
            return f"{t.base_name}<{args}>"
        return t.render()

    def lower_type_str(self, type_str: str, type_map: dict[str, str]) -> FLIRType:
        type_str = self.subst(type_str, type_map)
        if type_str.endswith("[]"):
            return PTR
        if type_str in _SCALARS:
            if type_str == "float128":
                return self._ensure_f128()
            return _SCALARS[type_str]
        if type_str == "string":
            return ptr_to("i8")
        if type_str.startswith("generator<"):
            return PTR
        if "<" in type_str and type_str.endswith(">"):
            base, args_text = type_str.split("<", 1)
            args = [self.subst(a, type_map) for a in self._split_type_args(args_text[:-1])]
            struct_name = self.ensure_struct(base, args)
            if self._is_inline_str(f"{base}<{', '.join(args)}>"):
                return struct_type(struct_name)
            return ptr_to(struct_name)
        if type_str in self.typedefs:
            td = self.typedefs[type_str]
            args = [self.subst(p, type_map) for p in td.generic_params]
            struct_name = self.ensure_struct(type_str, args)
            concrete = f"{type_str}<{', '.join(args)}>" if args else type_str
            if self._is_inline_str(concrete):
                return struct_type(struct_name)
            return ptr_to(struct_name)
        if type_str == "SyscallResult":
            return struct_type(self.ensure_struct(type_str, []))
        return PTR

    def class_fields_full(self, type_def: TypeDef) -> list[tuple[str, FIRType]]:
        """Fields including base-chain fields (base first), deduplicated."""
        chain: list[TypeDef] = []
        seen: set[str] = set()
        current: Optional[TypeDef] = type_def
        while current is not None and current.name not in seen:
            seen.add(current.name)
            chain.append(current)
            current = self.typedefs.get(current.base) if current.base else None
        fields: list[tuple[str, FIRType]] = []
        names: set[str] = set()
        for td in reversed(chain):
            for fname, ftype in td.fields:
                if fname not in names:
                    fields.append((fname, ftype))
                    names.add(fname)
        return fields

    def ensure_struct(self, class_name: str, type_args: list[str]) -> str:
        """Lower a (possibly generic) class to a struct; returns struct name."""
        if class_name == "SyscallResult" and class_name not in self.typedefs:
            # Compiler-internal inline struct backing the syscall_* intrinsics.
            if not self.flir.has_struct("SyscallResult"):
                struct = FLIRStruct("SyscallResult", kind="builtin")
                self.flir.add_struct(struct)
                struct.add_field("status", I32, self.flir)
                struct.add_field("data", ptr_to("i8"), self.flir)
                struct.finalize()
            return "SyscallResult"
        type_def = self.typedefs.get(class_name)
        if type_def is None:
            raise LoweringError(f"unknown class {class_name}")
        struct_name = mangle_mono(class_name, type_args)
        if self.flir.has_struct(struct_name):
            return struct_name

        type_map = dict(zip(type_def.generic_params, type_args))
        if type_def.kind == "enum":
            self._build_enum_struct(struct_name, type_def, type_map)
            self.struct_sources[struct_name] = (type_def, type_map)
            return struct_name

        struct = FLIRStruct(struct_name, kind="class")
        self.flir.add_struct(struct)  # add before fields to allow self-reference via ptr
        for fname, ftype in self.class_fields_full(type_def):
            lowered = self.lower_type(ftype, type_map)
            child = self._class_ptr_struct(lowered)
            if child is not None:
                # A class-typed field is embedded: the child's struct by value, then a presence
                # flag (see "Embedded class fields"). Recursive classes are an error
                # (FS-DECL-0053), so the child's layout is already complete here.
                struct.add_field(fname, struct_type(child), self.flir)
                struct.add_field(self._flag_name(fname), BOOL, self.flir)
                self.embedded_fields[(struct_name, fname)] = child
                continue
            struct.add_field(fname, lowered, self.flir)
        struct.finalize()
        self.struct_sources[struct_name] = (type_def, type_map)
        return struct_name

    def _layout_fields_from(
        self, payload: list[tuple[str, FIRType]], type_map: dict[str, str], start_offset: int
    ) -> tuple[list[tuple[str, FLIRType, int]], int, int]:
        """Lay out a variant's named payload fields as if a standalone
        struct, with offsets shifted by `start_offset`. Returns
        (fields, size, align) where `size` is the payload's own size (not
        including start_offset)."""
        size = 0
        align = 1
        fields: list[tuple[str, FLIRType, int]] = []
        for fname, ftype in payload:
            lowered = self.lower_type(ftype, type_map)
            falign = lowered.align(self.flir)
            fsize = lowered.size(self.flir)
            offset = align_up(size, falign)
            fields.append((fname, lowered, start_offset + offset))
            size = offset + fsize
            align = max(align, falign)
        return fields, size, align

    def _build_enum_struct(self, struct_name: str, type_def: TypeDef, type_map: dict[str, str]) -> None:
        """Lower an enum to a tagged-union struct: a `tag` discriminant
        followed by a payload region sized/aligned to the largest variant.
        Each variant's fields are laid out independently starting at the
        payload region's offset (like a C union of structs); different
        variants' fields may therefore share the same byte offsets."""
        struct = FLIRStruct(struct_name, kind="enum")
        self.flir.add_struct(struct)
        struct.add_field("tag", I32, self.flir)

        payload_size = 0
        payload_align = 1
        for variant in type_def.variants:
            _, vsize, valign = self._layout_fields_from(variant.payload, type_map, 0)
            payload_size = max(payload_size, vsize)
            payload_align = max(payload_align, valign)

        payload_start = align_up(struct.size, payload_align)
        for variant in type_def.variants:
            fields, _, _ = self._layout_fields_from(variant.payload, type_map, payload_start)
            struct.variant_layouts[variant.name] = fields

        struct.size = payload_start + payload_size
        struct.align = max(struct.align, payload_align)
        struct.finalize()

    def is_inline_class_str(self, type_str: str) -> bool:
        return self._is_inline_str(type_str)

    def _is_inline_str(self, type_str: str) -> bool:
        """Whether a concrete class type is stored inline (as a by-value struct): exactly when
        it is trivially copyable, derived per instantiation (ownership_kind.py has the same rule
        over the AST): a class with no hook (own or inherited), not `unique`, not an
        `@owns_elements` buffer, not used as a nullable type, whose every field (base fields
        included) is a primitive or itself an inline class. Strings, arrays, generators and enums
        are never inline."""
        t = type_str.strip().rstrip("?").strip()
        cached = self._inline_cache.get(t)
        if cached is not None:
            return cached
        if t.endswith("[]") or t == "string" or t.startswith("generator<"):
            return False
        base = t.split("<")[0]
        if base == "SyscallResult":
            return True
        td = self.typedefs.get(base)
        if td is None or td.kind == "enum":
            return False
        if td.generic_params and "<" not in t:
            # The bare name of a generic class (`this` inside one of its methods): the
            # instantiation being lowered supplies the type arguments.
            args = [self._cur_type_map.get(p, p) for p in td.generic_params]
            return self._is_inline_str(f"{base}<{', '.join(args)}>")
        if t in self._inline_visiting:
            return False  # a recursive occurrence sits behind a pointer
        self._inline_visiting.add(t)
        try:
            args: list[str] = []
            if "<" in t and t.endswith(">"):
                args = self._split_type_args(t.split("<", 1)[1][:-1])
            type_map = dict(zip(td.generic_params, args))
            result = True
            for c in self._class_chain(td):
                if (
                    c.copy_hook or c.drop_hook or c.unique or c.nullable_used
                    or any(d.get("name") == "owns_elements" for d in c.decorators)
                ):
                    result = False
                    break
            if result:
                for _fname, ftype in self.class_fields_full(td):
                    concrete = self.subst(self.render_concrete(ftype, type_map), type_map).rstrip("?").strip()
                    if concrete in _SCALARS:
                        continue
                    if not self._is_inline_str(concrete):
                        result = False
                        break
        finally:
            self._inline_visiting.discard(t)
        self._inline_cache[t] = result
        return result

    def struct_for_class_str(self, type_str: str, type_map: Optional[dict[str, str]] = None) -> str:
        type_map = type_map or {}
        if "<" in type_str and type_str.endswith(">"):
            base, args_text = type_str.split("<", 1)
            args = [self.subst(a, type_map) for a in self._split_type_args(args_text[:-1])]
            return self.ensure_struct(base, args)
        td = self.typedefs.get(type_str)
        if td is not None and td.generic_params:
            # Bare generic class name inside its own methods: fill the type
            # args from the active monomorphization map.
            args = [self.subst(p, type_map) for p in td.generic_params]
            return self.ensure_struct(type_str, args)
        return self.ensure_struct(type_str, [])

    # ------------------------------------------------------------------
    # Driver
    # ------------------------------------------------------------------

    def lower(self) -> FLIRModule:
        # Builtin runtime struct: SyscallResult comes from std as a class.
        for constant in self.fir.constants:
            const_type = self.lower_type(constant.const_type, {})
            self.flir.globals.append((sanitize(constant.name), const_type, constant.literal_text))
        for global_var in self.fir.global_vars:
            lowered_type = self.lower_type(global_var.var_type, {})
            cell = self._cell_info(lowered_type)
            if cell is not None:
                # A class value held inline: the cell is the global's storage, zeroed (absent)
                # until the variable is initialised.
                self.global_cells[global_var.name] = cell[0]
                lowered_type = struct_type(cell[1])
            self.flir.mutable_globals.append((self.global_vars[global_var.name], lowered_type))

        # Roots: every non-generic function (generators lower on demand).
        for func in self.fir.functions:
            if func.generic_params:
                continue
            if func.is_generator:
                continue
            if func.name.startswith("fs_rt_"):
                # Runtime implementations lower on demand via rt_call so
                # they get the impl_ prefix and dead ones are skipped.
                continue
            method_class = func.metadata.get("class_name")
            if method_class and self.typedefs.get(method_class) and self.typedefs[method_class].generic_params:
                continue  # methods of generic classes lower per instantiation
            lowered = "fs_main" if func.name == "main" else sanitize(func.name)
            self.lowered_names[(func.name, ())] = lowered
            self.worklist.append((func, {}, lowered))

        self.flir.entry_function = "fs_main" if ("main", ()) in self.lowered_names else None

        while self.worklist:
            fir_func, type_map, lowered_name = self.worklist.pop(0)
            self.lower_function(fir_func, type_map, lowered_name)

        self.flir.validate()
        return self.flir

    def request_function(self, fir_name: str, type_args: list[str]) -> str:
        """Get (or enqueue) the lowered name for a function instantiation."""
        key = (fir_name, tuple(type_args))
        if key in self.lowered_names:
            return self.lowered_names[key]
        func = self.fir_funcs.get(fir_name)
        if func is None:
            raise LoweringError(f"call to unknown function {fir_name}")
        lowered = mangle_mono("fs_main" if fir_name == "main" else fir_name, type_args)
        if fir_name.startswith("fs_rt_"):
            # firescript-implemented runtime entry point: keep it distinct
            # from the backend-provided fs_rt_* shim namespace.
            lowered = "impl_" + lowered
        self.lowered_names[key] = lowered
        type_map = dict(zip(func.generic_params, type_args))
        if func.is_generator:
            # Generators lower as frame struct + init + next.
            self.lower_generator(func, type_map, lowered)
        else:
            self.worklist.append((func, type_map, lowered))
        return lowered

    # ------------------------------------------------------------------
    # Function lowering
    # ------------------------------------------------------------------

    def _lowered_params(
        self, fir_func: FIRFunction, type_map: dict[str, str], ctx: _FuncCtx
    ) -> list[tuple[str, FLIRType]]:
        params: list[tuple[str, FLIRType]] = []
        for (pname, ptype), _mode in zip(fir_func.params, fir_func.param_modes):
            lowered_type = self.lower_type(ptype, type_map)
            params.append((pname, lowered_type))
            ctx.slot_types[pname] = lowered_type
            generic_array_elem = self._generic_array_param_elem(ptype, type_map)
            if isinstance(ptype, ArrayType) or generic_array_elem is not None:
                concrete = (
                    self.render_concrete(ptype.element_type, type_map)
                    if isinstance(ptype, ArrayType)
                    else generic_array_elem
                )
                ctx.array_elems[pname] = concrete
                # Array params get an implicit trailing length parameter --
                # including a generic `T` parameter instantiated with an
                # array type (e.g. `println(arr)`), so the callee can still
                # read the array's length.
                len_name = f"{pname}_len"
                params.append((len_name, I32))
                ctx.slot_types[len_name] = I32
                ctx.array_lens[pname] = ("slot", len_name)
        return params

    def _generic_array_param_elem(self, ptype: FIRType, type_map: dict[str, str]) -> Optional[str]:
        """Element type of a bare generic type-parameter parameter (`T`)
        whose instantiation in `type_map` is an array type (`int32[]`)."""
        if isinstance(ptype, SimpleType) and ptype.name in type_map:
            concrete = type_map[ptype.name]
            if concrete.endswith("[]"):
                return concrete[:-2]
        return None

    @staticmethod
    def _passes_by_address(lowered: FLIRType) -> bool:
        """A `&mut` parameter whose value is not already a pointer (an inline class struct or a
        primitive) is passed by address, so the callee's changes reach the caller's value. (A
        read-only `&` borrow of such a value is passed by value: nothing can change it meanwhile.)
        A `string` is immutable and can only be changed by replacing it, so it goes by address too."""
        return lowered.kind not in ("ptr", "void")

    def _borrowed_value_params(
        self, fir_func: FIRFunction, type_map: dict[str, str]
    ) -> list[tuple[int, str, FLIRType, bool]]:
        """(index, name, lowered type, mutable) of each `&mut` by-address parameter."""
        if fir_func.is_generator or "borrow_mut" not in fir_func.param_modes:
            return []
        result = []
        for i, ((pname, ptype), mode) in enumerate(zip(fir_func.params, fir_func.param_modes)):
            if mode != "borrow_mut":
                continue
            if isinstance(ptype, ArrayType) or self._generic_array_param_elem(ptype, type_map) is not None:
                continue
            lowered = self.lower_type(ptype, type_map)
            if self._passes_by_address(lowered) or self.render_concrete(ptype, type_map) == "string":
                result.append((i, pname, lowered, mode == "borrow_mut"))
        return result

    def _interior_addr(self, load: Load, ctx: _FuncCtx) -> FValue:
        """The address a Load read from, as a raw pointer (never the typed base pointer itself:
        a field at offset 0 is not the enclosing struct)."""
        return ctx.emit(PtrAdd(load.operands[0], ctx.emit(ConstInt(str(load.offset), I64)), 1))

    def _address_of(self, value: FValue, ctx: _FuncCtx) -> tuple[FValue, Optional[tuple[str, str]]]:
        """The address of a lowered value, for a by-address (borrowed) argument: its slot, or the
        memory it was loaded from; otherwise a temporary copy. The second result names the place
        to write a temporary back to after the call ("slot"/"global", name), if any."""
        inst = value.instruction
        pointee = value.value_type.struct_name if value.value_type.kind == "struct" else None
        if isinstance(inst, SlotLoad):
            return ctx.emit(SlotAddr(inst.name, pointee)), None
        if isinstance(inst, Load):
            return self._interior_addr(inst, ctx), None
        if isinstance(inst, GlobalLoad) and pointee is not None and pointee != F128_STRUCT_NAME:
            # A module-level struct value is borrowed in place.
            return ctx.emit(GlobalAddr(inst.name, pointee)), None
        slot = ctx.temp("bref")
        self.ensure_slot(slot, value.value_type, ctx)
        ctx.emit(SlotStore(slot, value))
        back = ("global", inst.name) if isinstance(inst, GlobalLoad) else None
        return ctx.emit(SlotAddr(slot, pointee)), (back and (slot, back[1]))

    def _by_address_args(
        self, callee: FIRFunction, args: list[FValue], callee_type_map: dict[str, str], ctx: _FuncCtx
    ) -> tuple[list[FValue], list[tuple[str, str]]]:
        """Replace each argument of a borrowed by-address parameter with its address. Returns the
        new argument list (array-length arguments not yet inserted) and the (temp slot, global)
        write-backs to emit after the call for `&mut` arguments read from a module-level variable."""
        out = list(args)
        writebacks: list[tuple[str, str]] = []
        for i, _pname, _lowered, mutable in self._borrowed_value_params(callee, callee_type_map):
            if i >= len(out):
                break
            addr, back = self._address_of(out[i], ctx)
            out[i] = addr
            if mutable and back is not None:
                writebacks.append(back)
        return out, writebacks

    def _emit_writebacks(self, writebacks: list[tuple[str, str]], ctx: _FuncCtx) -> None:
        for slot, gname in writebacks:
            value = ctx.emit(SlotLoad(slot, ctx.slot_types[slot]))
            ctx.emit(GlobalStore(self.global_vars.get(gname, gname), value))

    # ------------------------------------------------------------------
    # Inline class values
    # ------------------------------------------------------------------
    #
    # A class that is not trivially copyable lowers to a pointer to its struct (`ptr<S>`), but a
    # value of it used as a local, a parameter or a return value lives in a stack slot, not in a
    # heap allocation of its own:
    #
    #   - construction (`Allocate`), a copy (`CopyInst`) and a call's by-value class result each
    #     produce a fresh temporary slot; the value is the slot's address;
    #   - a class local owns the struct slot `<name>`; storing into it moves the bytes in
    #     (`fs_rt_mem_copy`), and `<name>__p` holds the slot's address (null while the local holds
    #     no value, which is also how a `C?` local holds null: presence flag and value inline);
    #   - a by-value parameter is a pointer to a slot of the caller's that the callee now owns
    #     (the caller passed a temporary, a copy or a moved local, and does not drop it);
    #   - a by-value class result is written through a hidden first parameter `__sret` to a
    #     slot of the caller's; the callee returns that address (or null for a null `C?`);
    #   - dropping such a value runs `<S>__drop_in_place` (the hook and field drops) and frees
    #     nothing.
    #
    # A class-typed field is embedded in its parent (see "Embedded class fields" below); array and
    # buffer elements, generator frame variables, yielded values and module-level variables sit in
    # cells (see "Inline cells"). Only enum payloads still hold a heap pointer: storing an inline
    # value there moves it into a fresh heap object (`_to_heap`). Reading such a place by value is
    # always a copy (CopyInst), which produces a slot. Dropping a value read from it runs
    # `<S>__destroy` (drop in place, then free).

    def _class_ptr_struct(self, lowered: Optional[FLIRType]) -> Optional[str]:
        """The struct of a lowered type that is a (not trivially copyable) class pointer, else None."""
        if lowered is None or lowered.kind != "ptr" or not lowered.pointee:
            return None
        if not self.flir.has_struct(lowered.pointee):
            return None
        return lowered.pointee if self.flir.struct(lowered.pointee).kind == "class" else None

    def _class_struct_of(self, fir_value: Value, ctx: _FuncCtx) -> Optional[str]:
        t = fir_value.result_type
        if t is None:
            return None
        return self._class_ptr_struct(self.lower_type(t, ctx.type_map))

    def _sret_struct(self, fir_func: FIRFunction, type_map: dict[str, str]) -> Optional[str]:
        """The struct of a function's by-value class result (returned through `__sret`), else None."""
        if fir_func.is_generator or fir_func.return_type is None:
            return None
        return self._class_ptr_struct(self.lower_type(fir_func.return_type, type_map))

    def _new_obj_slot(self, struct_name: str, ctx: _FuncCtx) -> FValue:
        """The address of a fresh temporary slot for one value of the struct."""
        slot = ctx.temp("obj")
        self.ensure_slot(slot, struct_type(struct_name), ctx)
        return ctx.emit(SlotAddr(slot, struct_name))

    def _move_bytes(self, dst: FValue, src: FValue, struct_name: str, ctx: _FuncCtx) -> None:
        size = ctx.emit(ConstInt(str(self.flir.struct(struct_name).size), U64))
        self.rt_call("fs_rt_mem_copy", [dst, src, size], VOID, ctx)

    def _when_non_null(self, value: FValue, ptr_t: FLIRType, ctx: _FuncCtx, work) -> FValue:
        """`work(value)` when `value` is not null, else null; `work` returns the result value."""
        res = ctx.temp("nn")
        self.ensure_slot(res, ptr_t, ctx)
        ctx.emit(SlotStore(res, ctx.emit(ConstNull())))
        non_null = ctx.emit(BinOp("ne", PTR, value, ctx.emit(ConstNull()), BOOL))
        work_block = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(non_null, work_block.id, join.id))
        ctx.block = work_block
        ctx.emit(SlotStore(res, work(value)))
        ctx.emit(Jmp(join.id))
        ctx.block = join
        return ctx.emit(SlotLoad(res, ptr_t))

    def _fir_heap_origin(self, fir_value: Value, ctx: _FuncCtx) -> bool:
        """Whether a class value is a heap object owned by a container (an enum payload) rather
        than an inline value (a slot, or the interior address of an embedded field, an array
        element cell, a generator frame variable or a module-level variable)."""
        if isinstance(fir_value, ParamValue):
            return False  # a parameter (also a generator's, kept in its frame) is inline
        if not isinstance(fir_value, FIRValue):
            return False
        inst = fir_value.instruction
        if isinstance(inst, BorrowInst):
            return self._fir_heap_origin(inst.operands[0], ctx)
        if isinstance(inst, MoveInst):
            operand = inst.operands[0]
            # (A module-level variable moved out goes to a slot, so it is inline.)
            return self._fir_heap_origin(operand, ctx)
        if isinstance(inst, ExtractPayloadFieldInst):
            return True
        # (A class field, an array element, a generator frame variable and a module-level
        # variable are stored inline: reading one yields an interior address, not a heap object.)
        if isinstance(inst, LoadVarInst):
            return inst.name not in ctx.class_locals and inst.name in ctx.borrowed_views
        return False

    def _is_global_cell_read(self, fir_value: Value, ctx: _FuncCtx) -> bool:
        """Whether this operand reads a module-level class variable (whose value `move` takes
        out of its cell)."""
        if not isinstance(fir_value, FIRValue) or not isinstance(fir_value.instruction, LoadVarInst):
            return False
        name = fir_value.instruction.name
        if name in ctx.class_locals or name in ctx.borrowed_views:
            return False
        return name in self.global_cells and self._is_global_var(name, ctx)

    def _box(self, value: FValue, struct_name: str, ctx: _FuncCtx) -> FValue:
        """Move an inline value into a fresh heap object (null stays null)."""
        ptr_t = ptr_to(struct_name)
        size = self.flir.struct(struct_name).size

        def work(v: FValue) -> FValue:
            heap = self.rt_call("fs_rt_alloc_zeroed", [ctx.emit(ConstInt(str(size), I64))], ptr_t, ctx)
            self._move_bytes(heap, v, struct_name, ctx)
            return heap

        return self._when_non_null(value, ptr_t, ctx, work)

    def _to_heap(self, fir_value: Value, value: FValue, ctx: _FuncCtx) -> FValue:
        """The value to store in a place that holds a heap pointer (an enum payload): an inline
        class value moves into a fresh heap object (moved out of an embedded field, the field becomes absent); anything
        else (a heap object being handed over, a non-class value) is stored as it is."""
        struct_name = self._class_struct_of(fir_value, ctx)
        if struct_name is None or self._fir_heap_origin(fir_value, ctx):
            return value
        if isinstance(value.instruction, ConstNull):
            return value
        boxed = self._box(value, struct_name, ctx)
        self._clear_moved_out(fir_value, ctx)
        return boxed

    def _unbox(self, value: FValue, struct_name: str, ctx: _FuncCtx) -> FValue:
        """Move a heap object's value into a fresh slot and free the object (null stays null)."""
        def work(v: FValue) -> FValue:
            dst = self._new_obj_slot(struct_name, ctx)
            self._move_bytes(dst, v, struct_name, ctx)
            self.rt_call("fs_rt_free", [v], VOID, ctx)
            # The fields now belong to the slot: a shell free, not a missed destructor.
            ctx.block.instructions[-1].metadata["shallow_free"] = True
            return dst

        return self._when_non_null(value, ptr_to(struct_name), ctx, work)

    def _class_local_store(self, name: str, value: FValue, ctx: _FuncCtx) -> None:
        """Move a class value into the inline local `name` (null leaves it holding no value)."""
        struct_name = ctx.class_locals[name]
        presence = f"{name}__p"
        if isinstance(value.instruction, ConstNull):
            ctx.emit(SlotStore(presence, value))
            return

        def work(v: FValue) -> FValue:
            dst = ctx.emit(SlotAddr(name, struct_name))
            self._move_bytes(dst, v, struct_name, ctx)
            return ctx.emit(SlotAddr(name, struct_name))

        if isinstance(value.instruction, SlotAddr):
            ctx.emit(SlotStore(presence, work(value)))  # a slot address is never null
            return
        ctx.emit(SlotStore(presence, self._when_non_null(value, ptr_to(struct_name), ctx, work)))

    # ------------------------------------------------------------------
    # Embedded class fields
    # ------------------------------------------------------------------
    #
    # A class-typed field whose class is not trivially copyable is embedded in its parent's
    # struct: the child's struct by value at the field's offset, followed by a presence flag
    # `<field>__has` (bool). The flag plays the part the null pointer played for a heap field:
    # it is false in a freshly zeroed object (a constructor that has not set the field yet), for
    # a `C?` field holding null, and after the value was moved out. So:
    #
    #   - reading the field yields the interior address `parent + offset` (a borrow, a receiver
    #     and `&mut` use it in place; a by-value read is a CopyInst, which copies into a slot),
    #     or null while its flag is false (a FIR field type does not record `?`, so every read
    #     checks the flag, exactly as every heap field read could see a null pointer);
    #   - storing moves the value's bytes in and sets the flag (null clears it); a field
    #     assignment first drops the old value in place (constructors see a clear flag);
    #   - the parent's drop and copy run the child's `drop_in_place` / `copy_into` at the
    #     offset when the flag is set.
    #
    # The flag is not needed for trivially copyable children (they cannot be null: a class used
    # as `C?` is never trivially copyable, `TypeDef.nullable_used`), which stay plain struct
    # fields as before.

    @staticmethod
    def _flag_name(fname: str) -> str:
        return f"{fname}__has"

    def _raw_addr_at(self, base: FValue, offset: int, ctx: "_FuncCtx") -> FValue:
        """`base + offset` as a raw pointer (also for offset 0: an embedded value at the start
        of its parent is not the parent)."""
        return ctx.emit(PtrAdd(base, ctx.emit(ConstInt(str(offset), I64)), 1))

    def _embedded_layout(self, struct_name: str, fname: str) -> Optional[tuple[str, int, int]]:
        """(child struct, field offset, flag offset) of an embedded field, else None."""
        child = self.embedded_fields.get((struct_name, fname))
        if child is None:
            return None
        struct = self.flir.struct(struct_name)
        return child, struct.field(fname)[2], struct.field(self._flag_name(fname))[2]

    def _interior_source(self, fir_value: Value, ctx: "_FuncCtx") -> Optional[tuple[FValue, int]]:
        """(parent base, flag offset) when the value is the interior address of an embedded field."""
        while isinstance(fir_value, FIRValue) and isinstance(fir_value.instruction, BorrowInst):
            fir_value = fir_value.instruction.operands[0]
        if isinstance(fir_value, FIRValue):
            return ctx.interior.get(id(fir_value.instruction))
        return None

    def _clear_moved_out(self, fir_value: Value, ctx: "_FuncCtx") -> None:
        """A value moved out of an embedded field leaves the field absent."""
        source = self._interior_source(fir_value, ctx)
        if source is not None:
            base, flag_off = source
            ctx.emit(Store(BOOL, base, flag_off, ctx.emit(ConstBool(False))))

    def _drop_embedded(self, base: FValue, child: str, offset: int, flag_off: int, ctx: "_FuncCtx") -> None:
        """Drop the embedded value at `base + offset` in place when its flag is set (the flag
        itself is left to the caller)."""
        if not self._struct_needs_destructor(child):
            return
        present = ctx.emit(Load(BOOL, base, flag_off))
        drop_block = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(present, drop_block.id, join.id))
        ctx.block = drop_block
        ctx.emit(Call(self.ensure_drop_in_place(child), [self._raw_addr_at(base, offset, ctx)], VOID))
        ctx.emit(Jmp(join.id))
        ctx.block = join

    def _store_embedded(
        self, base: FValue, struct_name: str, fname: str, fir_value: Value, value: FValue,
        ctx: "_FuncCtx", drop_old: bool,
    ) -> None:
        """Move a class value into the embedded field `fname` of the object at `base` (null
        clears the field). `drop_old` drops the field's old value in place first."""
        child, offset, flag_off = self._embedded_layout(struct_name, fname)
        self._store_inline_at(base, offset, flag_off, child, fir_value, value, ctx, drop_old)

    def _store_inline_at(
        self, base: FValue, offset: int, flag_off: int, child: str, fir_value: Value,
        value: FValue, ctx: "_FuncCtx", drop_old: bool,
    ) -> None:
        """Move a class value into inline storage at `base + offset` whose presence flag sits at
        `base + flag_off` (an embedded field, an array element cell, a generator frame variable
        or a generator's out cell); null clears the flag. `drop_old` drops the old value in place
        first."""
        if drop_old:
            self._drop_embedded(base, child, offset, flag_off, ctx)
        if isinstance(value.instruction, ConstNull):
            ctx.emit(Store(BOOL, base, flag_off, ctx.emit(ConstBool(False))))
            return
        # A heap object handed over (a module-level or generator frame value, never copied
        # here): its bytes move in and its shell is released.
        from_heap = self._fir_heap_origin(fir_value, ctx)

        def move_in() -> None:
            self._move_bytes(self._raw_addr_at(base, offset, ctx), value, child, ctx)
            if from_heap:
                self.rt_call("fs_rt_free", [value], VOID, ctx)
                ctx.block.instructions[-1].metadata["shallow_free"] = True
            ctx.emit(Store(BOOL, base, flag_off, ctx.emit(ConstBool(True))))

        if isinstance(value.instruction, SlotAddr):
            move_in()  # a slot address is never null
        else:
            ctx.emit(Store(BOOL, base, flag_off, ctx.emit(ConstBool(False))))
            non_null = ctx.emit(BinOp("ne", PTR, value, ctx.emit(ConstNull()), BOOL))
            work_block = ctx.func.new_block()
            join = ctx.func.new_block()
            ctx.emit(Br(non_null, work_block.id, join.id))
            ctx.block = work_block
            move_in()
            ctx.emit(Jmp(join.id))
            ctx.block = join
        self._clear_moved_out(fir_value, ctx)

    # ------------------------------------------------------------------
    # Inline cells: array elements and generator values
    # ------------------------------------------------------------------
    #
    # Array and buffer elements (fixed arrays, array literals, `fs_rt_array_new` buffers such as
    # `ArrayList`, `HashMap` and `Set` storage), generator frame variables and parameters, and a
    # generator's yielded value hold a not trivially copyable class value inline, in a *cell*:
    # the class's struct by value followed by a `bool` presence flag (`__cell_<S>`: `value`,
    # `has`). The flag works exactly like an embedded field's (see above): clear in zeroed
    # memory (a fresh buffer or frame), for a null `C?` and after the value was dropped or moved
    # out. So an array of such values has stride `sizeof(__cell_<S>)`:
    #
    #   - reading an element yields the cell's interior address (or null while the flag is
    #     clear), recorded in `ctx.interior` like an embedded field: a borrow, a receiver and
    #     `&mut` use it in place, a by-value read copies, `__drop(a[i])` drops in place and
    #     clears the flag;
    #   - storing an element drops the old value in place (when present), moves the bytes in and
    #     sets the flag; moving a whole buffer's bytes (`fs_rt_array_copy`, the growth of a list)
    #     moves the elements without running copy or drop hooks;
    #   - dropping or copying an array of known length drops or copies each present element in
    #     place; an `@owns_elements` buffer is dropped element by element by its class.
    #
    # A module-level variable of such a class is one cell in the global data area (zeroed, so
    # absent until initialised): reading it yields the interior address (or null), storing drops
    # the old value and moves the new one in, `__drop` drops in place and clears the flag. Only
    # enum payloads still hold heap objects (`_to_heap`).

    def _global_cell(self, name: str, ctx: "_FuncCtx") -> tuple[FValue, str, int]:
        """(address, class struct, flag offset) of a module-level class variable's cell."""
        child = self.global_cells[name]
        cell = self.ensure_cell(child)
        addr = ctx.emit(GlobalAddr(self.global_vars[name], cell))
        return addr, child, self.flir.struct(cell).field("has")[2]

    def ensure_cell(self, struct_name: str) -> str:
        """The cell struct holding one inline value of the class struct plus its presence flag."""
        name = f"__cell_{struct_name}"
        if self.flir.has_struct(name):
            return name
        cell = FLIRStruct(name, kind="cell")
        self.flir.add_struct(cell)
        cell.add_field("value", struct_type(struct_name), self.flir)
        cell.add_field("has", BOOL, self.flir)
        cell.finalize()
        return name

    def _cell_info(self, lowered: Optional[FLIRType]) -> Optional[tuple[str, str, int, int]]:
        """(class struct, cell struct, cell size, flag offset) when a value of this lowered type
        is stored in a cell (a not trivially copyable class), else None."""
        child = self._class_ptr_struct(lowered)
        if child is None:
            return None
        cell = self.ensure_cell(child)
        struct = self.flir.struct(cell)
        return child, cell, struct.size, struct.field("has")[2]

    def _elem_cell(self, elem_str: str, type_map: dict[str, str]) -> Optional[tuple[str, str, int, int]]:
        """`_cell_info` of an array element type given as concrete type text (`C`, `C?`)."""
        t = self.subst(elem_str, type_map).strip()
        if t.endswith("?"):
            t = t[:-1].strip()
        if t.endswith("[]"):
            return None
        return self._cell_info(self.lower_type_str(t, type_map))

    def _elem_stride(self, elem_str: str, type_map: dict[str, str]) -> int:
        """Bytes per element of an array of `elem_str`."""
        cell = self._elem_cell(elem_str, type_map)
        if cell is not None:
            return cell[2]
        return self.lower_type_str(elem_str, type_map).size(self.flir)

    def _array_elem_str(self, array_fir: Value, ctx: "_FuncCtx") -> Optional[str]:
        t = array_fir.result_type
        if isinstance(t, ArrayType):
            return self.render_concrete(t.element_type, ctx.type_map)
        if isinstance(t, SimpleType):
            concrete = self.subst(t.name, ctx.type_map)
            if concrete.endswith("[]"):
                return concrete[:-2]
        return None

    def _cell_value(
        self, cell_addr: FValue, child: str, flag_off: int, ctx: "_FuncCtx", offset: int = 0
    ) -> FValue:
        """The interior address `cell_addr + offset` of an inline value, or null while its flag
        (at `cell_addr + flag_off`) is clear."""
        ptr_t = ptr_to(child)
        res = ctx.temp("cellv")
        self.ensure_slot(res, ptr_t, ctx)
        ctx.emit(SlotStore(res, ctx.emit(ConstNull())))
        present = ctx.emit(Load(BOOL, cell_addr, flag_off))
        some = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(present, some.id, join.id))
        ctx.block = some
        ctx.emit(SlotStore(res, self._raw_addr_at(cell_addr, offset, ctx)))
        ctx.emit(Jmp(join.id))
        ctx.block = join
        return ctx.emit(SlotLoad(res, ptr_t))

    def _take_cell(self, cell_addr: FValue, child: str, flag_off: int, ctx: "_FuncCtx") -> FValue:
        """Move the value out of a cell into a fresh slot and clear the flag; null when absent."""
        ptr_t = ptr_to(child)
        res = ctx.temp("take")
        self.ensure_slot(res, ptr_t, ctx)
        ctx.emit(SlotStore(res, ctx.emit(ConstNull())))
        present = ctx.emit(Load(BOOL, cell_addr, flag_off))
        some = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(present, some.id, join.id))
        ctx.block = some
        dst = self._new_obj_slot(child, ctx)
        self._move_bytes(dst, self._raw_addr_at(cell_addr, 0, ctx), child, ctx)
        ctx.emit(Store(BOOL, cell_addr, flag_off, ctx.emit(ConstBool(False))))
        ctx.emit(SlotStore(res, ctx.emit(SlotAddr(dst.instruction.name, child))))
        ctx.emit(Jmp(join.id))
        ctx.block = join
        return ctx.emit(SlotLoad(res, ptr_t))

    def _for_each_index(self, length: FValue, ctx: "_FuncCtx", body) -> None:
        """Emit `for (i = 0; i < length; i++) body(i64 index)`; `length` is an int32."""
        i_slot = ctx.temp("ei")
        self.ensure_slot(i_slot, I32, ctx)
        len_slot = ctx.temp("elen")
        self.ensure_slot(len_slot, I32, ctx)
        ctx.emit(SlotStore(len_slot, length))
        ctx.emit(SlotStore(i_slot, ctx.emit(ConstInt("0", I32))))
        cond = ctx.func.new_block()
        loop = ctx.func.new_block()
        done = ctx.func.new_block()
        ctx.emit(Jmp(cond.id))
        ctx.block = cond
        more = ctx.emit(BinOp("lt", I32, ctx.emit(SlotLoad(i_slot, I32)), ctx.emit(SlotLoad(len_slot, I32)), BOOL))
        ctx.emit(Br(more, loop.id, done.id))
        ctx.block = loop
        body(self._cvt_to(ctx.emit(SlotLoad(i_slot, I32)), I32, I64, ctx))
        nxt = ctx.emit(BinOp("add", I32, ctx.emit(SlotLoad(i_slot, I32)), ctx.emit(ConstInt("1", I32)), I32))
        ctx.emit(SlotStore(i_slot, nxt))
        ctx.emit(Jmp(cond.id))
        ctx.block = done

    def _drop_cells(self, buffer: FValue, length: FValue, child: str, stride: int, flag_off: int, ctx: "_FuncCtx") -> None:
        """Drop each present element of a buffer of cells in place (the buffer is left alone)."""
        if not self._struct_needs_destructor(child):
            return
        buf_slot = ctx.temp("ebuf")
        self.ensure_slot(buf_slot, PTR, ctx)
        ctx.emit(SlotStore(buf_slot, buffer))
        non_null = ctx.emit(BinOp("ne", PTR, buffer, ctx.emit(ConstNull()), BOOL))
        work = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(non_null, work.id, join.id))
        ctx.block = work

        def body(idx: FValue) -> None:
            cell = ctx.emit(PtrAdd(ctx.emit(SlotLoad(buf_slot, PTR)), idx, stride))
            self._drop_embedded(cell, child, 0, flag_off, ctx)

        self._for_each_index(length, ctx, body)
        ctx.emit(Jmp(join.id))
        ctx.block = join

    def lower_function(self, fir_func: FIRFunction, type_map: dict[str, str], lowered_name: str) -> None:
        self._cur_type_map = type_map
        ctx = _FuncCtx(None, type_map)
        params = self._lowered_params(fir_func, type_map, ctx)
        # `&mut` by-address parameters: the function receives a pointer, copies the value into
        # the parameter's own slot on entry and (for `&mut`) back through the pointer on return.
        by_address = self._borrowed_value_params(fir_func, type_map)
        for _i, pname, lowered, mutable in by_address:
            idx = next(k for k, (n, _t) in enumerate(params) if n == pname)
            params[idx] = (f"{pname}__ref", PTR)
            ctx.slot_types[f"{pname}__ref"] = PTR
            if mutable:
                ctx.writeback_params.append((pname, lowered))
        return_type = (
            self.lower_type(fir_func.return_type, type_map) if fir_func.return_type else VOID
        )
        ctx.sret = self._sret_struct(fir_func, type_map)
        if ctx.sret is not None:
            # A by-value class result is written to memory the caller provides (sret).
            params.insert(0, ("__sret", PTR))
            ctx.slot_types["__sret"] = PTR
        flir_func = FLIRFunction(lowered_name, params, return_type)
        ctx.func = flir_func
        ctx.fir_return_type = fir_func.return_type
        self.flir.add_function(flir_func)

        # Pre-create blocks
        for fir_block in fir_func.blocks:
            block = flir_func.new_block()
            ctx.block_map[fir_block.id] = block

        if by_address and fir_func.blocks:
            entry = ctx.block_map[fir_func.blocks[0].id]
            prologue = flir_func.new_block()
            # The prologue must run first: put it at the front of the block list.
            flir_func.blocks.remove(prologue)
            flir_func.blocks.insert(0, prologue)
            ctx.block = prologue
            for _i, pname, lowered, _mutable in by_address:
                ctx.slot_types[pname] = lowered
                ctx.emit(SlotDecl(pname, lowered))
                ref = ctx.emit(SlotLoad(f"{pname}__ref", PTR))
                ctx.emit(SlotStore(pname, ctx.emit(Load(lowered, ref, 0))))
            ctx.emit(Jmp(entry.id))

        for fir_block in fir_func.blocks:
            ctx.block = ctx.block_map[fir_block.id]
            for inst in fir_block.instructions:
                self.lower_inst(inst, ctx)
            if fir_block.terminator is not None:
                self.lower_terminator(fir_block.terminator, ctx)

    # ------------------------------------------------------------------
    # Value helpers
    # ------------------------------------------------------------------

    def val(self, v: Value, ctx: _FuncCtx) -> FValue:
        if isinstance(v, ParamValue):
            return self.var_load(v.name, ctx.slot_types.get(v.name, PTR), ctx)
        if isinstance(v, FIRValue):
            fv = ctx.values.get(id(v.instruction))
            if fv is None:
                raise LoweringError(f"FIR value {v.instruction.opcode} has no lowered value")
            return fv
        raise LoweringError(f"unsupported FIR operand {type(v).__name__}")

    def set_val(self, inst: Instruction, fv: FValue, ctx: _FuncCtx) -> None:
        ctx.values[id(inst)] = fv

    def fir_type_str_of(self, v: Value, ctx: _FuncCtx) -> str:
        t = v.result_type
        if t is None:
            return "void"
        return self.render_concrete(t, ctx.type_map)

    # -- variable access (slots or generator frame fields) ---------------

    def var_load(self, name: str, value_type: FLIRType, ctx: _FuncCtx) -> FValue:
        if ctx.frame_struct is not None and self._frame_has(ctx, name):
            fname, ftype, offset = ctx.frame_struct.field(name)
            frame = ctx.emit(SlotLoad(ctx.frame_param, PTR))
            if name in ctx.frame_class_vars:
                # A class value held inline in the frame: its address, or null when absent.
                flag_off = ctx.frame_struct.field(self._flag_name(name))[2]
                return self._cell_value(frame, ctx.frame_class_vars[name], flag_off, ctx, offset)
            return ctx.emit(Load(ftype, frame, offset))
        if name in ctx.class_locals:
            return ctx.emit(SlotLoad(f"{name}__p", ptr_to(ctx.class_locals[name])))
        return ctx.emit(SlotLoad(name, value_type))

    def var_store(self, name: str, value: FValue, ctx: _FuncCtx, fir_value: Optional[Value] = None) -> None:
        if ctx.frame_struct is not None and self._frame_has(ctx, name):
            fname, ftype, offset = ctx.frame_struct.field(name)
            frame = ctx.emit(SlotLoad(ctx.frame_param, PTR))
            if name in ctx.frame_class_vars:
                # Move the value into the frame (null clears the flag).
                flag_off = ctx.frame_struct.field(self._flag_name(name))[2]
                self._store_inline_at(
                    frame, offset, flag_off, ctx.frame_class_vars[name], fir_value, value, ctx, drop_old=False
                )
                return
            ctx.emit(Store(ftype, frame, offset, value))
            return
        if name in ctx.class_locals:
            self._class_local_store(name, value, ctx)
            return
        ctx.emit(SlotStore(name, value))

    @staticmethod
    def _frame_has(ctx: _FuncCtx, name: str) -> bool:
        return any(f[0] == name for f in ctx.frame_struct.fields)

    def ensure_slot(self, name: str, slot_type: FLIRType, ctx: _FuncCtx) -> None:
        if name in ctx.slot_types:
            return
        ctx.slot_types[name] = slot_type
        ctx.emit(SlotDecl(name, slot_type))

    # ------------------------------------------------------------------
    # Instruction lowering
    # ------------------------------------------------------------------

    def lower_inst(self, inst: Instruction, ctx: _FuncCtx) -> None:
        handler = self._inst_handlers.get(type(inst))
        if handler is not None:
            handler(inst, ctx)
            return
        if isinstance(inst, IntLiteralInst):
            self.set_val(inst, ctx.emit(ConstInt(inst.text, self.lower_type(inst.result_type, ctx.type_map))), ctx)
            return
        if isinstance(inst, FloatLiteralInst):
            lowered_type = self.lower_type(inst.result_type, ctx.type_map)
            if lowered_type == F128:
                lo, hi = _decimal_to_f128_bits(inst.text)
                self.set_val(inst, ctx.emit(ConstF128(lo, hi, lowered_type)), ctx)
            else:
                self.set_val(inst, ctx.emit(ConstFloat(inst.text, lowered_type)), ctx)
            return
        if isinstance(inst, BoolLiteralInst):
            self.set_val(inst, ctx.emit(ConstBool(inst.value)), ctx)
            return
        if isinstance(inst, StringLiteralInst):
            self.set_val(inst, ctx.emit(ConstStr(inst.text)), ctx)
            return
        if isinstance(inst, CharLiteralInst):
            self.set_val(inst, ctx.emit(ConstInt(str(self._char_code(inst.text)), I8)), ctx)
            return
        if isinstance(inst, NullLiteralInst):
            # A `null` literal's FIR-level type reflects its context (see
            # ast_to_fir.py's NULL_LITERAL handling) -- for a pointer-shaped
            # nullable type (string?, a class, an array) that's `ptr`, and
            # ConstNull() is correct. For a nullable *scalar* (e.g.
            # `int32?`, needed by a generic Option<T>/HashMap<K,V> get()
            # instantiated with a primitive T/V -- previously unexercised,
            # since every existing Option/nullable use only ever involved a
            # pointer-shaped T), the value is stored inline with no separate
            # "has a value" tag, so the best this can do is the type's zero
            # value -- `null` and a genuine `0` are indistinguishable for a
            # nullable primitive today. Documented, pre-existing limitation
            # (not something this fixes): see docs/reference/std/collections.md.
            lowered_type = self.lower_type(inst.result_type, ctx.type_map)
            zero = self._zero_value(lowered_type, ctx)
            self.set_val(inst, zero if zero is not None else ctx.emit(ConstNull()), ctx)
            return
        if isinstance(inst, StoreVarInst):
            value = self.val(inst.operands[0], ctx)
            value = self._dup_if_literal_string(inst.operands[0], value, ctx)
            if self._is_global_var(inst.name, ctx):
                if inst.name in self.global_cells:
                    addr, child, flag_off = self._global_cell(inst.name, ctx)
                    self._store_inline_at(
                        addr, 0, flag_off, child, inst.operands[0], value, ctx, drop_old=True
                    )
                    return
                ctx.emit(GlobalStore(self.global_vars[inst.name], value))
                return
            # An array replaced by one of a different length takes its length along.
            length = None
            if ctx.array_lens.get(inst.name) == ("slot", f"{inst.name}_len"):
                length = self._array_length_value(inst.operands[0], ctx)
            self.var_store(inst.name, value, ctx, inst.operands[0])
            if length is not None:
                self.var_store(f"{inst.name}_len", length, ctx)
            return
        if isinstance(inst, MoveInst):
            operand = inst.operands[0]
            value = self.val(operand, ctx)
            if self._is_global_cell_read(operand, ctx):
                # Moving a module-level variable out: the value goes to a slot and the variable
                # is left absent.
                addr, child, flag_off = self._global_cell(operand.instruction.name, ctx)
                value = self._take_cell(addr, child, flag_off, ctx)
            self.set_val(inst, value, ctx)
            return
        if isinstance(inst, BorrowInst):
            self.set_val(inst, self.val(inst.operands[0], ctx), ctx)
            return
        if isinstance(inst, GenNewInst):
            # Deferred: the following DeclareLocal materializes the frame
            # slot and the init call (lower_gen_new_local).
            return
        raise LoweringError(f"cannot lower FIR instruction {inst.opcode}")

    def lower_terminator(self, term: Instruction, ctx: _FuncCtx) -> None:
        if isinstance(term, ReturnInst):
            if ctx.frame_struct is not None:
                # return inside a generator body = exhaustion
                self._gen_exhaust(ctx)
                return
            for pname, lowered in ctx.writeback_params:
                # A `&mut` by-address parameter: store the (possibly changed) value back.
                ref = ctx.emit(SlotLoad(f"{pname}__ref", PTR))
                ctx.emit(Store(lowered, ref, 0, ctx.emit(SlotLoad(pname, lowered))))
            if term.operands and ctx.func.return_type.kind == "void":
                # Top-level `return 0;` in script-style programs: the value
                # was already evaluated; the wrapper main supplies exit 0.
                ctx.emit(Ret())
            elif term.operands and ctx.sret is not None:
                # A by-value class result: move it into the caller's slot and return that slot's
                # address (null for a null `C?`).
                value = self.val(term.operands[0], ctx)
                if isinstance(value.instruction, ConstNull):
                    ctx.emit(Ret(value))
                    return
                struct_name = ctx.sret

                def work(v: FValue) -> FValue:
                    dst = ctx.emit(SlotLoad("__sret", PTR))
                    self._move_bytes(dst, v, struct_name, ctx)
                    return ctx.emit(SlotLoad("__sret", PTR))

                ctx.emit(Ret(self._when_non_null(value, ptr_to(struct_name), ctx, work)))
            elif term.operands:
                if isinstance(ctx.fir_return_type, ArrayType):
                    # Publish the returned array's length for the caller.
                    length = self._array_length_value(term.operands[0], ctx)
                    if length is None:
                        length = self._field_array_length(term.operands[0], ctx)
                    if length is None:
                        length = ctx.emit(ConstInt("0", I32))
                    self._ensure_ret_len_cell()
                    ctx.emit(GlobalStore("__fs_ret_len", length))
                ctx.emit(Ret(self.val(term.operands[0], ctx)))
            elif ctx.func.return_type.kind != "void":
                # Control may fall off the end of a non-void function in
                # source; return a zero value (legacy C fell off, which is
                # UB -- this is strictly better and output-compatible).
                zero = self._zero_value(ctx.func.return_type, ctx)
                ctx.emit(Ret(zero))
            else:
                ctx.emit(Ret())
            return
        if isinstance(term, BranchInst):
            cond = self.val(term.operands[0], ctx)
            ctx.emit(Br(cond, ctx.block_map[term.true_block].id, ctx.block_map[term.false_block].id))
            return
        if isinstance(term, JumpInst):
            ctx.emit(Jmp(ctx.block_map[term.target_block].id))
            return
        if isinstance(term, UnreachableInst):
            ctx.emit(Unreachable())
            return
        raise LoweringError(f"cannot lower terminator {term.opcode}")

    # -- literals / arrays ----------------------------------------------

    @staticmethod
    def _char_code(text: str) -> int:
        if text in _CHAR_ESCAPES:
            return _CHAR_ESCAPES[text]
        if len(text) == 1:
            return ord(text)
        # Fallback: first character of a longer/unknown escape
        return ord(text[-1])

    def lower_array_literal(self, inst: ArrayLiteralInst, ctx: _FuncCtx) -> None:
        array_type = inst.result_type
        assert isinstance(array_type, ArrayType)
        elem_str = self.render_concrete(array_type.element_type, ctx.type_map)
        elem_type = self.lower_type_str(elem_str, ctx.type_map)
        cell = self._elem_cell(elem_str, ctx.type_map)
        elem_size = cell[2] if cell is not None else elem_type.size(self.flir)
        count = array_type.size if array_type.size is not None else len(inst.operands)

        total = ctx.emit(ConstInt(str(max(count, 1) * elem_size), I64))
        ptr = self.rt_call("fs_rt_alloc_zeroed", [total], PTR, ctx)
        if cell is None:
            for i, operand in enumerate(inst.operands):
                ctx.emit(Store(elem_type, ptr, i * elem_size, self.val(operand, ctx)))
            self.set_val(inst, ptr, ctx)
            return
        # Class elements move into their cells (see "Inline cells").
        child, _cell, _size, flag_off = cell
        for i, operand in enumerate(inst.operands):
            value = self.val(operand, ctx)
            cell_addr = self._raw_addr_at(ptr, i * elem_size, ctx)
            self._store_inline_at(cell_addr, 0, flag_off, child, operand, value, ctx, drop_old=False)
        self.set_val(inst, ptr, ctx)

    def lower_array_alloc(self, inst: ArrayAllocInst, ctx: _FuncCtx) -> None:
        """Like lower_array_literal, but the element count is a runtime
        Value rather than a Python-time-known literal list -- the one
        primitive std.collections.ArrayList<T> needs that fixed-size arrays
        can't express (see docs/internal/version_planning.md's 0.6.0
        dynamic-arrays work)."""
        array_type = inst.result_type
        assert isinstance(array_type, ArrayType)
        elem_str = self.render_concrete(array_type.element_type, ctx.type_map)
        elem_size = self._elem_stride(elem_str, ctx.type_map)
        count = self.val(inst.operands[0], ctx)
        count64 = self._cvt_to(count, I32, I64, ctx)
        size_const = ctx.emit(ConstInt(str(elem_size), I64))
        total = ctx.emit(BinOp("mul", I64, count64, size_const, I64))
        ptr = self.rt_call("fs_rt_alloc_zeroed", [total], PTR, ctx)
        self.set_val(inst, ptr, ctx)

    def lower_array_copy(self, inst: ArrayCopyInst, ctx: _FuncCtx) -> None:
        """Raw byte copy of `count` elements from src into dst, element size
        resolved the same way lower_array_alloc/lower_array_literal do.
        Used by ArrayList<T>'s grow path; ownership of the copied elements
        transfers with the bytes (see fir/ir_node.py::ArrayCopyInst)."""
        dst_fir, src_fir, count_fir = inst.operands
        dst = self.val(dst_fir, ctx)
        src = self.val(src_fir, ctx)
        count = self.val(count_fir, ctx)
        dst_type = dst_fir.result_type
        assert isinstance(dst_type, ArrayType)
        elem_str = self.render_concrete(dst_type.element_type, ctx.type_map)
        elem_size = self._elem_stride(elem_str, ctx.type_map)
        count64 = self._cvt_to(count, I32, I64, ctx)
        size_const = ctx.emit(ConstInt(str(elem_size), I64))
        total64 = ctx.emit(BinOp("mul", I64, count64, size_const, I64))
        total = self._cvt_to(total64, I64, U64, ctx)
        self.rt_call("fs_rt_mem_copy", [dst, src, total], VOID, ctx)

    # -- arithmetic -------------------------------------------------------

    def lower_binary(self, inst: BinaryOpInst, ctx: _FuncCtx) -> None:
        op = inst.op
        lhs_fir, rhs_fir = inst.operands
        operand_type_str = self.subst(inst.metadata.get("operand_type", ""), ctx.type_map)
        lhs_type_str = self.subst(self.fir_type_str_of(lhs_fir, ctx), ctx.type_map)
        rhs_type_str = self.subst(self.fir_type_str_of(rhs_fir, ctx), ctx.type_map)

        lhs = self.val(lhs_fir, ctx)
        rhs = self.val(rhs_fir, ctx)

        is_null_cmp = isinstance(lhs_fir, FIRValue) and isinstance(lhs_fir.instruction, NullLiteralInst)
        is_null_cmp = is_null_cmp or (
            isinstance(rhs_fir, FIRValue) and isinstance(rhs_fir.instruction, NullLiteralInst)
        )

        string_operands = (lhs_type_str == "string" or rhs_type_str == "string") and not is_null_cmp

        if string_operands:
            if op == "+":
                self.set_val(inst, self.rt_call("fs_rt_str_concat", [lhs, rhs], ptr_to("i8"), ctx), ctx)
                return
            if op == "==":
                self.set_val(inst, self.rt_call("fs_rt_str_eq", [lhs, rhs], BOOL, ctx), ctx)
                return
            if op == "!=":
                eq = self.rt_call("fs_rt_str_eq", [lhs, rhs], BOOL, ctx)
                self.set_val(inst, ctx.emit(Not(eq)), ctx)
                return
            raise LoweringRejection(f"unsupported string operator {op}")

        if op in ("==", "!=") and not is_null_cmp:
            # A class compares through its `equals` (Equatable), an enum by tag and payload.
            eq_type = operand_type_str or lhs_type_str or rhs_type_str
            if self._equality_typedef(eq_type) is not None:
                eq = self._lower_eq_value(eq_type, lhs, rhs, ctx)
                self.set_val(inst, eq if op == "==" else ctx.emit(Not(eq)), ctx)
                return

        operand_type = self.lower_type_str(
            operand_type_str or lhs_type_str or rhs_type_str or "int32", ctx.type_map
        )
        if operand_type.kind == "ptr":
            operand_type = PTR  # pointer compares (null checks)

        # float128 arithmetic and comparisons are routed to soft-float runtime.
        if operand_type == F128:
            f128_rt = {
                "==": "fs_rt_f128_eq",
                "!=": "fs_rt_f128_ne",
                "<":  "fs_rt_f128_lt",
                "<=": "fs_rt_f128_le",
                ">":  "fs_rt_f128_gt",
                ">=": "fs_rt_f128_ge",
                "+":  "fs_rt_f128_add",
                "-":  "fs_rt_f128_sub",
                "*":  "fs_rt_f128_mul",
                "/":  "fs_rt_f128_div",
                "**": "fs_rt_f128_pow",
            }.get(op)
            if f128_rt is None:
                raise LoweringRejection(f"unsupported float128 operator {op}")
            ret_type = BOOL if op in _CMP_OPS else F128
            self.set_val(inst, self.rt_call(f128_rt, [lhs, rhs], ret_type, ctx), ctx)
            return

        if op in _CMP_OPS:
            if op not in ("==", "!=") and (operand_type_str or lhs_type_str) == "char":
                # A char is stored in a signed byte but is ordered by code,
                # so compare unsigned (bytes above 127 sort after ASCII).
                lhs = self._cvt_to(lhs, operand_type, U8, ctx)
                rhs = self._cvt_to(rhs, operand_type, U8, ctx)
                operand_type = U8
            self.set_val(inst, ctx.emit(BinOp(_CMP_OPS[op], operand_type, lhs, rhs, BOOL)), ctx)
            return

        result_type = self.lower_type(inst.result_type, ctx.type_map)
        if op == "**":
            int_kinds = ("i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64")
            if operand_type.kind in int_kinds and self.lower_type_str(rhs_type_str, ctx.type_map).kind in int_kinds:
                rhs64 = self._cvt_to(rhs, self.lower_type_str(rhs_type_str, ctx.type_map), I64, ctx)
                if result_type.is_unsigned_int():
                    lhs_wide = self._cvt_to(lhs, operand_type, U64, ctx)
                    powed = self.rt_call("fs_rt_pow_u64", [lhs_wide, rhs64], U64, ctx)
                    wide = U64
                else:
                    lhs_wide = self._cvt_to(lhs, operand_type, I64, ctx)
                    powed = self.rt_call("fs_rt_pow_i64", [lhs_wide, rhs64], I64, ctx)
                    wide = I64
                if result_type.kind in _INT_KIND_NAMES and result_type != wide and not inst.metadata.get("wrapping"):
                    self._trap_unless_in_range(
                        powed, wide, result_type, TRAP_INTEGER_OVERFLOW,
                        f"exponentiation on {_INT_KIND_NAMES[result_type.kind]}", ctx,
                    )
                self.set_val(inst, self._cvt_to(powed, wide, result_type, ctx), ctx)
            else:
                lhs64 = self._cvt_to(lhs, operand_type, F64, ctx)
                rhs64 = self._cvt_to(rhs, self.lower_type_str(rhs_type_str, ctx.type_map), F64, ctx)
                powed = self.rt_call("fs_rt_pow_f64", [lhs64, rhs64], F64, ctx)
                self.set_val(inst, self._cvt_to(powed, F64, result_type, ctx), ctx)
            return

        if op in _ARITH_OPS:
            flir_op = _ARITH_OPS[op]
            if result_type.kind in _INT_KIND_NAMES and lhs_type_str != "char":
                if flir_op in ("div", "mod"):
                    self._trap_unless_divisible(flir_op, result_type, lhs, rhs, ctx)
                elif not inst.metadata.get("wrapping"):
                    self.set_val(inst, self._checked_arith(flir_op, result_type, lhs, rhs, ctx), ctx)
                    return
            self.set_val(inst, ctx.emit(BinOp(flir_op, result_type, lhs, rhs, result_type)), ctx)
            return
        if op in ("&&", "||"):
            # Should have been lowered to control flow in FIR; keep a
            # non-short-circuit fallback for hand-built FIR.
            flir_op = "and" if op == "&&" else "or"
            self.set_val(inst, ctx.emit(BinOp(flir_op, BOOL, lhs, rhs, BOOL)), ctx)
            return
        raise LoweringRejection(f"unsupported binary operator {op}")

    # -- Equatable equality (lib.eq.1) --------------------------------------

    def _equality_typedef(self, type_str: str):
        """The TypeDef of a class or enum type (also a generic instance), else None."""
        t = (type_str or "").rstrip("?")
        if not t or t.endswith("[]"):
            return None
        return self.typedefs.get(t.split("<")[0])

    def _lower_eq_value(self, type_str: str, lhs: FValue, rhs: FValue, ctx: _FuncCtx) -> FValue:
        """`lhs == rhs` as a bool for the concrete Equatable type `type_str`: a class calls its
        `equals`, an enum compares tag and payload, the built-in value types compare directly."""
        t = type_str.rstrip("?")
        td = self._equality_typedef(t)
        if td is not None and td.kind == "enum":
            struct_name = self.struct_for_class_str(t, ctx.type_map)
            return ctx.emit(Call(self.ensure_enum_equals(struct_name), [lhs, rhs], BOOL))
        if td is not None:
            return self._call_class_method(t, td, "equals", "Equatable", [lhs, rhs], BOOL, ctx)
        if t == "string":
            return self.rt_call("fs_rt_str_eq", [lhs, rhs], BOOL, ctx)
        lowered = self.lower_type_str(t, ctx.type_map)
        if lowered == F128:
            return self.rt_call("fs_rt_f128_eq", [lhs, rhs], BOOL, ctx)
        if lowered.kind == "ptr":
            lowered = PTR
        return ctx.emit(BinOp("eq", lowered, lhs, rhs, BOOL))

    def _call_class_method(
        self, t: str, td, method: str, iface: str, values: list[FValue], ret_type: FLIRType, ctx: _FuncCtx,
    ) -> FValue:
        """Direct call of the interface method `method` of the class (instance) `t`."""
        base = t.split("<")[0]
        type_args: list[str] = []
        if "<" in t and t.endswith(">"):
            type_args = self._split_type_args(t.split("<", 1)[1][:-1])
        elif td.generic_params:
            type_args = [ctx.type_map.get(p, p) for p in td.generic_params]
        fir_name = f"{base}.{method}"
        if fir_name not in self.fir_funcs:
            raise LoweringError(f"type '{t}' does not implement {iface} (no method {fir_name})")
        lowered_name = self.request_function(fir_name, type_args)
        callee = self.fir_funcs[fir_name]
        args, _ = self._by_address_args(callee, values, dict(zip(callee.generic_params, type_args)), ctx)
        return ctx.emit(Call(lowered_name, args, ret_type))

    # -- Hashable (lib.eq.2) ------------------------------------------------
    #
    # A hash depends on the value alone: no addresses, no per-run seeds. All of the
    # arithmetic is emitted as plain FLIR `mul`/`add`, which wraps.

    def _lower_hash_value(self, type_str: str, value: FValue, ctx: _FuncCtx) -> FValue:
        """The int64 hash of a value of the concrete Hashable type `type_str`: a class calls
        its `hash`, an enum combines tag and payload, built-in value types are mixed here."""
        t = type_str.rstrip("?")
        td = self._equality_typedef(t)
        if td is not None and td.kind == "enum":
            struct_name = self.struct_for_class_str(t, ctx.type_map)
            return ctx.emit(Call(self.ensure_enum_hash(struct_name), [value], I64))
        if td is not None:
            return self._call_class_method(t, td, "hash", "Hashable", [value], I64, ctx)
        if t == "string":
            return self.rt_call("fs_rt_hash_string", [value], I64, ctx)
        widened = self._cvt_to(value, value.value_type, U64, ctx)
        mixed = ctx.emit(BinOp("mul", U64, widened, ctx.emit(ConstInt("2654435761", U64)), U64))
        return self._cvt_to(mixed, U64, I64, ctx)

    def ensure_enum_hash(self, struct_name: str) -> str:
        """Generate (once) and return `<enum>__hash(a) -> int64`: the tag, then every payload
        field of the active variant, combined in order."""
        name = f"{struct_name}__hash"
        if name in self.enum_hashes:
            return name
        self.enum_hashes[name] = name
        type_def, type_map = self.struct_sources[struct_name]
        struct = self.flir.struct(struct_name)
        func = FLIRFunction(name, [("a", ptr_to(struct_name))], I64)
        self.flir.add_function(func)
        ctx = _FuncCtx(func, type_map)
        ctx.block = func.new_block()
        ctx.slot_types["a"] = ptr_to(struct_name)
        ctx.slot_types["h"] = I64
        ctx.emit(SlotDecl("h", I64))
        _, tag_ftype, tag_offset = struct.field("tag")

        def load(ftype: FLIRType, offset: int) -> FValue:
            return ctx.emit(Load(ftype, ctx.emit(SlotLoad("a", ptr_to(struct_name))), offset))

        def mix(value: FValue) -> None:
            """h = h * 1099511628211 + value"""
            prime = ctx.emit(ConstInt("1099511628211", I64))
            scaled = ctx.emit(BinOp("mul", I64, ctx.emit(SlotLoad("h", I64)), prime, I64))
            ctx.emit(SlotStore("h", ctx.emit(BinOp("add", I64, scaled, value, I64))))

        tag = self._cvt_to(load(tag_ftype, tag_offset), tag_ftype, I64, ctx)
        ctx.emit(SlotStore("h", ctx.emit(BinOp("mul", I64, tag, ctx.emit(ConstInt("2654435761", I64)), I64))))
        for tag_index, variant in enumerate(type_def.variants):
            if not variant.payload:
                continue
            tag_const = ctx.emit(ConstInt(str(tag_index), tag_ftype))
            is_variant = ctx.emit(BinOp("eq", tag_ftype, load(tag_ftype, tag_offset), tag_const, BOOL))
            variant_block = func.new_block()
            next_block = func.new_block()
            ctx.emit(Br(is_variant, variant_block.id, next_block.id))
            ctx.block = variant_block
            layout = {fname: (ft, off) for fname, ft, off in struct.variant_layouts[variant.name]}
            for fname, ftype in variant.payload:
                lowered_ftype, offset = layout[fname]
                field = load(lowered_ftype, offset)
                concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
                done = None
                if concrete.endswith("?") and lowered_ftype.kind == "ptr":
                    # An absent (null) string or class contributes nothing.
                    present = ctx.emit(BinOp("ne", PTR, field, ctx.emit(ConstNull()), BOOL))
                    hash_block = func.new_block()
                    done = func.new_block()
                    ctx.emit(Br(present, hash_block.id, done.id))
                    ctx.block = hash_block
                    field = load(lowered_ftype, offset)
                mix(self._lower_hash_value(concrete, field, ctx))
                if done is not None:
                    ctx.emit(Jmp(done.id))
                    ctx.block = done
            ctx.emit(Ret(ctx.emit(SlotLoad("h", I64))))
            ctx.block = next_block
        ctx.emit(Ret(ctx.emit(SlotLoad("h", I64))))
        return name

    def ensure_enum_equals(self, struct_name: str) -> str:
        """Generate (once) and return `<enum>__equals(a, b) -> bool`: equal tags, and for the
        active variant every payload field equal."""
        name = f"{struct_name}__equals"
        if name in self.enum_equals:
            return name
        self.enum_equals[name] = name
        type_def, type_map = self.struct_sources[struct_name]
        struct = self.flir.struct(struct_name)
        func = FLIRFunction(name, [("a", ptr_to(struct_name)), ("b", ptr_to(struct_name))], BOOL)
        self.flir.add_function(func)
        ctx = _FuncCtx(func, type_map)
        ctx.block = func.new_block()
        ctx.slot_types["a"] = ptr_to(struct_name)
        ctx.slot_types["b"] = ptr_to(struct_name)
        _, tag_ftype, tag_offset = struct.field("tag")
        false_block = func.new_block()
        true_block = func.new_block()

        def tag_of(slot: str) -> FValue:
            return ctx.emit(Load(tag_ftype, ctx.emit(SlotLoad(slot, ptr_to(struct_name))), tag_offset))

        same_tag = func.new_block()
        ctx.emit(Br(ctx.emit(BinOp("eq", tag_ftype, tag_of("a"), tag_of("b"), BOOL)), same_tag.id, false_block.id))
        ctx.block = same_tag
        for tag_index, variant in enumerate(type_def.variants):
            if not variant.payload:
                continue
            tag_const = ctx.emit(ConstInt(str(tag_index), tag_ftype))
            is_variant = ctx.emit(BinOp("eq", tag_ftype, tag_of("a"), tag_const, BOOL))
            variant_block = func.new_block()
            next_block = func.new_block()
            ctx.emit(Br(is_variant, variant_block.id, next_block.id))
            ctx.block = variant_block
            layout = {fname: (ft, off) for fname, ft, off in struct.variant_layouts[variant.name]}
            for fname, ftype in variant.payload:
                lowered_ftype, offset = layout[fname]
                fa = ctx.emit(Load(lowered_ftype, ctx.emit(SlotLoad("a", ptr_to(struct_name))), offset))
                fb = ctx.emit(Load(lowered_ftype, ctx.emit(SlotLoad("b", ptr_to(struct_name))), offset))
                concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
                eq = self._lower_eq_value(concrete, fa, fb, ctx)
                field_next = func.new_block()
                ctx.emit(Br(eq, field_next.id, false_block.id))
                ctx.block = field_next
            ctx.emit(Jmp(true_block.id))
            ctx.block = next_block
        ctx.emit(Jmp(true_block.id))
        ctx.block = true_block
        ctx.emit(Ret(ctx.emit(ConstBool(True))))
        ctx.block = false_block
        ctx.emit(Ret(ctx.emit(ConstBool(False))))
        return name

    # -- runtime traps ------------------------------------------------------
    #
    # Every check branches to a cold block that calls the one trap entry point
    # (fs_rt_trap, std/internal/trap.fire) and ends in `unreachable`; nothing
    # aborts inline, so the entry point can later throw instead of exit.

    def _trap_if(
        self, cond: FValue, kind: int, detail: str, ctx: _FuncCtx,
        a: Optional[FValue] = None, b: Optional[FValue] = None,
    ) -> None:
        """If `cond` is true, trap. Emission continues in a fresh block."""
        cold = ctx.func.new_block()
        cont = ctx.func.new_block()
        ctx.emit(Br(cond, cold.id, cont.id))
        ctx.block = cold
        kind_v = ctx.emit(ConstInt(str(kind), I32))
        detail_v = ctx.emit(ConstStr(detail))
        a_v = a if a is not None else ctx.emit(ConstInt("0", I64))
        b_v = b if b is not None else ctx.emit(ConstInt("0", I64))
        self.rt_call("fs_rt_trap", [kind_v, detail_v, a_v, b_v], VOID, ctx)
        ctx.emit(Unreachable())
        ctx.block = cont

    def _trap_unless_in_range(
        self, value: FValue, vtype: FLIRType, target: FLIRType, kind: int, detail: str, ctx: _FuncCtx
    ) -> None:
        """Trap unless integer `value` (of type vtype) is representable in the
        integer type `target`."""
        lo, hi = _INT_BOUNDS[target.kind]
        vlo, vhi = _INT_BOUNDS[vtype.kind]
        bad: Optional[FValue] = None
        if lo > vlo:
            bad = ctx.emit(BinOp("lt", vtype, value, ctx.emit(ConstInt(str(lo), vtype)), BOOL))
        if hi < vhi:
            too_big = ctx.emit(BinOp("gt", vtype, value, ctx.emit(ConstInt(str(hi), vtype)), BOOL))
            bad = too_big if bad is None else ctx.emit(BinOp("or", BOOL, bad, too_big, BOOL))
        if bad is not None:
            self._trap_if(bad, kind, detail, ctx)

    def _checked_arith(self, op: str, t: FLIRType, lhs: FValue, rhs: FValue, ctx: _FuncCtx) -> FValue:
        ovf = ctx.emit(BinOp("ovf_" + op, t, lhs, rhs, BOOL))
        self._trap_if(ovf, TRAP_INTEGER_OVERFLOW, f"{_ARITH_NAMES[op]} on {_INT_KIND_NAMES[t.kind]}", ctx)
        return ctx.emit(BinOp(op, t, lhs, rhs, t))

    def _trap_unless_divisible(self, op: str, t: FLIRType, lhs: FValue, rhs: FValue, ctx: _FuncCtx) -> None:
        """Division/remainder guards: zero divisor, and signed MIN / -1."""
        name = f"{_ARITH_NAMES[op]} on {_INT_KIND_NAMES[t.kind]}"
        zero = ctx.emit(ConstInt("0", t))
        self._trap_if(ctx.emit(BinOp("eq", t, rhs, zero, BOOL)), TRAP_DIVISION_BY_ZERO, name, ctx)
        if t.is_signed_int():
            lowest, _hi = _INT_BOUNDS[t.kind]
            is_min = ctx.emit(BinOp("eq", t, lhs, ctx.emit(ConstInt(str(lowest), t)), BOOL))
            is_neg1 = ctx.emit(BinOp("eq", t, rhs, ctx.emit(ConstInt("-1", t)), BOOL))
            self._trap_if(ctx.emit(BinOp("and", BOOL, is_min, is_neg1, BOOL)), TRAP_INTEGER_OVERFLOW, name, ctx)

    def _checked_float_to_int(self, value: FValue, from_type: FLIRType, to_type: FLIRType, ctx: _FuncCtx) -> FValue:
        """float32/float64 -> integer: truncates toward zero, and traps
        (InvalidConversion) on NaN, +-infinity or a value whose truncation is
        outside `to_type`'s range."""
        x = self._cvt_to(value, from_type, F64, ctx)
        lo, hi = _INT_BOUNDS[to_type.kind]
        # Valid iff lo_bound < x < hi_bound, where the bounds are the first
        # values just outside the range: hi + 1 (a power of two, exact in
        # float64) and lo - 1 (exact for <= 32 bits). For int64 lo - 1 is not
        # representable, but -2^63 is the smallest double >= it, so use >=.
        hi_bound = ctx.emit(ConstFloat(repr(float(hi + 1)), F64))
        below_hi = ctx.emit(BinOp("lt", F64, x, hi_bound, BOOL))
        if to_type.kind == "i64":
            lo_bound = ctx.emit(ConstFloat(repr(float(lo)), F64))
            above_lo = ctx.emit(BinOp("ge", F64, x, lo_bound, BOOL))
        else:
            lo_bound = ctx.emit(ConstFloat(repr(float(lo - 1)), F64))
            above_lo = ctx.emit(BinOp("gt", F64, x, lo_bound, BOOL))
        ok = ctx.emit(BinOp("and", BOOL, above_lo, below_hi, BOOL))
        bad = ctx.emit(Not(ok))  # NaN fails both comparisons, so it traps too
        src = "float32" if from_type == F32 else "float64"
        self._trap_if(
            bad, TRAP_INVALID_CONVERSION,
            f"{src} to {_INT_KIND_NAMES[to_type.kind]}: NaN, infinity or out of range", ctx,
        )
        return ctx.emit(Cvt(x, F64, to_type))

    def _cvt_to(self, value: FValue, from_type: FLIRType, to_type: FLIRType, ctx: _FuncCtx) -> FValue:
        if from_type == to_type:
            return value
        return ctx.emit(Cvt(value, from_type, to_type))

    def _negated_int_literal(self, operand: Value, result_type: FLIRType, ctx: _FuncCtx) -> Optional[FValue]:
        """`-<integer literal>` is a negative literal, not a negation: this is
        what lets `-128` be an int8 even though `128` alone is not."""
        if result_type.kind not in _INT_KIND_NAMES or not isinstance(operand, FIRValue):
            return None
        literal = operand.instruction
        if not isinstance(literal, IntLiteralInst):
            return None
        try:
            value = -int(literal.text, 0)
        except ValueError:
            return None
        lo, hi = _INT_BOUNDS[result_type.kind]
        if not lo <= value <= hi:
            return None
        return ctx.emit(ConstInt(str(value), result_type))

    def lower_unary(self, inst: UnaryOpInst, ctx: _FuncCtx) -> None:
        operand = self.val(inst.operands[0], ctx)
        if inst.op == "!":
            self.set_val(inst, ctx.emit(Not(operand)), ctx)
            return
        if inst.op == "-":
            result_type = self.lower_type(inst.result_type, ctx.type_map)
            if result_type == F128:
                self.set_val(inst, self.rt_call("fs_rt_f128_neg", [operand], F128, ctx), ctx)
                return
            folded = self._negated_int_literal(inst.operands[0], result_type, ctx)
            if folded is not None:
                self.set_val(inst, folded, ctx)
                return
            if result_type.kind in _INT_KIND_NAMES and not inst.metadata.get("wrapping"):
                lowest, _hi = _INT_BOUNDS[result_type.kind]
                if result_type.is_signed_int():
                    bad = ctx.emit(BinOp("eq", result_type, operand, ctx.emit(ConstInt(str(lowest), result_type)), BOOL))
                else:
                    bad = ctx.emit(BinOp("ne", result_type, operand, ctx.emit(ConstInt("0", result_type)), BOOL))
                self._trap_if(bad, TRAP_INTEGER_OVERFLOW, f"negation on {_INT_KIND_NAMES[result_type.kind]}", ctx)
            self.set_val(inst, ctx.emit(Neg(operand, result_type)), ctx)
            return
        if inst.op == "+":
            self.set_val(inst, operand, ctx)
            return
        raise LoweringRejection(f"unsupported unary operator {inst.op}")

    # -- casts -------------------------------------------------------------

    def lower_cast(self, inst: CastInst, ctx: _FuncCtx) -> None:
        source_str = self.subst(inst.metadata.get("source_type", "int32"), ctx.type_map)
        target_str = self.subst(self.render_concrete(inst.result_type, ctx.type_map), ctx.type_map)
        value = self.val(inst.operands[0], ctx)

        if target_str == "string":
            self.set_val(inst, self._to_string(value, source_str, inst.operands[0], ctx), ctx)
            return

        int_targets = {"int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}
        float_targets = {"float32", "float64", "float128"}
        target_type = self.lower_type_str(target_str, ctx.type_map)

        if source_str == "string":
            if target_str in ("int64", "uint64"):
                parsed = self.rt_call("fs_rt_str_to_i64", [value], I64, ctx)
                self.set_val(inst, self._cvt_to(parsed, I64, target_type, ctx), ctx)
                return
            if target_str in int_targets:
                parsed = self.rt_call("fs_rt_str_to_i32", [value], I32, ctx)
                self.set_val(inst, self._cvt_to(parsed, I32, target_type, ctx), ctx)
                return
            if target_str == "float128":
                result = self.rt_call("fs_rt_str_to_f128", [value], F128, ctx)
                self.set_val(inst, result, ctx)
                return
            if target_str in float_targets:
                parsed = self.rt_call("fs_rt_str_to_f64", [value], F64, ctx)
                self.set_val(inst, self._cvt_to(parsed, F64, target_type, ctx), ctx)
                return
            if target_str == "bool":
                self.set_val(inst, self.rt_call("fs_rt_str_to_bool", [value], BOOL, ctx), ctx)
                return
            if target_str == "char":
                # fs_rt_str_char_code is declared `uint8` in strings.fire;
                # firescript's `char` always lowers to I8 (_SCALARS), so
                # bridge the representational gap explicitly rather than
                # returning a uint8-typed value where char (I8) is
                # expected (FLIRV-T1/T2).
                code = self.rt_call("fs_rt_str_char_code", [value], U8, ctx)
                self.set_val(inst, self._cvt_to(code, U8, I8, ctx), ctx)
                return

        source_type = self.lower_type_str(source_str, ctx.type_map)

        # float128 casts: route through runtime.
        if source_str == "float128" and target_str in int_targets:
            if target_str in ("int64", "uint64"):
                rt = "fs_rt_f128_to_i64" if target_str == "int64" else "fs_rt_f128_to_u64"
                result = self.rt_call(rt, [value], I64 if target_str == "int64" else U64, ctx)
                self.set_val(inst, result, ctx)
            else:
                # Narrow int: go via i64, then range-check.
                i64v = self.rt_call("fs_rt_f128_to_i64", [value], I64, ctx)
                self._trap_unless_in_range(
                    i64v, I64, target_type, TRAP_INVALID_CONVERSION,
                    f"float128 to {target_str}: out of range", ctx,
                )
                self.set_val(inst, self._cvt_to(i64v, I64, target_type, ctx), ctx)
            return
        if source_str == "float128" and target_str == "float64":
            self.set_val(inst, self.rt_call("fs_rt_f128_to_f64", [value], F64, ctx), ctx)
            return
        if source_str == "float128" and target_str == "float32":
            f64v = self.rt_call("fs_rt_f128_to_f64", [value], F64, ctx)
            self.set_val(inst, self._cvt_to(f64v, F64, F32, ctx), ctx)
            return

        if target_str == "float128" and source_str in int_targets:
            if source_str in ("int64", "uint64"):
                rt = "fs_rt_i64_to_f128" if source_str == "int64" else "fs_rt_u64_to_f128"
                result = self.rt_call(rt, [value], F128, ctx)
                self.set_val(inst, result, ctx)
            else:
                # Widen to i64 first.
                i64v = self._cvt_to(value, source_type, I64, ctx)
                self.set_val(inst, self.rt_call("fs_rt_i64_to_f128", [i64v], F128, ctx), ctx)
            return
        if target_str == "float128" and source_str == "float64":
            self.set_val(inst, self.rt_call("fs_rt_f64_to_f128", [value], F128, ctx), ctx)
            return
        if target_str == "float128" and source_str == "float32":
            f64v = self._cvt_to(value, source_type, F64, ctx)
            self.set_val(inst, self.rt_call("fs_rt_f64_to_f128", [f64v], F128, ctx), ctx)
            return

        if source_type.is_float() and target_str in int_targets:
            self.set_val(inst, self._checked_float_to_int(value, source_type, target_type, ctx), ctx)
            return

        self.set_val(inst, self._cvt_to(value, source_type, target_type, ctx), ctx)

    def _to_string(self, value: FValue, source_str: str, source_fir: Value, ctx: _FuncCtx) -> FValue:
        if source_str.endswith("[]"):
            return self._array_to_string(value, source_str[:-2], source_fir, ctx)
        match source_str:
            case "string":
                return self.rt_call("fs_rt_str_dup", [value], ptr_to("i8"), ctx)
            case "bool":
                return self.rt_call("fs_rt_bool_to_str", [value], ptr_to("i8"), ctx)
            case "char":
                # fs_rt_char_to_str is declared `uint8` in number_conversions.fire;
                # `value` is char, which always lowers to I8 (_SCALARS).
                u8_value = self._cvt_to(value, I8, U8, ctx)
                return self.rt_call("fs_rt_char_to_str", [u8_value], ptr_to("i8"), ctx)
            case "int8" | "int16" | "int32":
                v32 = self._cvt_to(value, self.lower_type_str(source_str, ctx.type_map), I32, ctx)
                return self.rt_call("fs_rt_i32_to_str", [v32], ptr_to("i8"), ctx)
            case "int64":
                return self.rt_call("fs_rt_i64_to_str", [value], ptr_to("i8"), ctx)
            case "uint8" | "uint16" | "uint32":
                v32 = self._cvt_to(value, self.lower_type_str(source_str, ctx.type_map), U32, ctx)
                return self.rt_call("fs_rt_u32_to_str", [v32], ptr_to("i8"), ctx)
            case "uint64":
                return self.rt_call("fs_rt_u64_to_str", [value], ptr_to("i8"), ctx)
            case "float32":
                return self.rt_call("fs_rt_f32_to_str", [value], ptr_to("i8"), ctx)
            case "float64":
                return self.rt_call("fs_rt_f64_to_str", [value], ptr_to("i8"), ctx)
            case "float128":
                return self.rt_call("fs_rt_f128_to_str", [value], ptr_to("i8"), ctx)
        raise LoweringRejection(f"cannot convert {source_str} to string")

    def _array_to_string(self, array: FValue, elem_str: str, source_fir: Value, ctx: _FuncCtx) -> FValue:
        """Build "[a, b, c]" text for an array, matching the legacy format."""
        length = self._array_length_value(source_fir, ctx)
        if length is None:
            return self.rt_call("fs_rt_str_dup", [ctx.emit(ConstStr("[...]"))], ptr_to("i8"), ctx)

        elem_type = self.lower_type_str(elem_str, ctx.type_map)
        elem_size = elem_type.size(self.flir)
        result_slot = ctx.temp("arrstr")
        idx_slot = ctx.temp("arridx")
        self.ensure_slot(result_slot, ptr_to("i8"), ctx)
        self.ensure_slot(idx_slot, I32, ctx)
        opener = self.rt_call("fs_rt_str_dup", [ctx.emit(ConstStr("["))], ptr_to("i8"), ctx)
        ctx.emit(SlotStore(result_slot, opener))
        ctx.emit(SlotStore(idx_slot, ctx.emit(ConstInt("0", I32))))

        header = ctx.func.new_block()
        body = ctx.func.new_block()
        sep_block = ctx.func.new_block()
        append_block = ctx.func.new_block()
        done = ctx.func.new_block()

        ctx.emit(Jmp(header.id))

        ctx.block = header
        idx = ctx.emit(SlotLoad(idx_slot, I32))
        cond = ctx.emit(BinOp("lt", I32, idx, length, BOOL))
        ctx.emit(Br(cond, body.id, done.id))

        ctx.block = body
        idx_b = ctx.emit(SlotLoad(idx_slot, I32))
        zero = ctx.emit(ConstInt("0", I32))
        first = ctx.emit(BinOp("gt", I32, idx_b, zero, BOOL))
        ctx.emit(Br(first, sep_block.id, append_block.id))

        ctx.block = sep_block
        cur = ctx.emit(SlotLoad(result_slot, ptr_to("i8")))
        sep = ctx.emit(ConstStr(", "))
        joined = self.rt_call("fs_rt_str_concat", [cur, sep], ptr_to("i8"), ctx)
        # fs_rt_str_concat borrows both arguments and returns a fresh
        # string; `cur` (the accumulator's previous value) is about to be
        # overwritten below, so it must be freed here or it leaks on every
        # iteration but the last.
        self.rt_call("fs_rt_free", [cur], VOID, ctx)
        ctx.emit(SlotStore(result_slot, joined))
        ctx.emit(Jmp(append_block.id))

        ctx.block = append_block
        idx_a = ctx.emit(SlotLoad(idx_slot, I32))
        addr = ctx.emit(PtrAdd(array, idx_a, elem_size))
        elem = ctx.emit(Load(elem_type, addr, 0))
        elem_text = self._to_string(elem, elem_str, None, ctx) if elem_str != "string" else elem
        cur2 = ctx.emit(SlotLoad(result_slot, ptr_to("i8")))
        joined2 = self.rt_call("fs_rt_str_concat", [cur2, elem_text], ptr_to("i8"), ctx)
        # Same as above for the accumulator, plus `elem_text` itself: a
        # fresh per-element string (str_dup/i32_to_str/... result) that is
        # only ever read here, never stored, so nothing else frees it.
        self.rt_call("fs_rt_free", [cur2], VOID, ctx)
        if elem_str != "string":
            self.rt_call("fs_rt_free", [elem_text], VOID, ctx)
        ctx.emit(SlotStore(result_slot, joined2))
        one = ctx.emit(ConstInt("1", I32))
        nxt = ctx.emit(BinOp("add", I32, idx_a, one, I32))
        ctx.emit(SlotStore(idx_slot, nxt))
        ctx.emit(Jmp(header.id))

        ctx.block = done
        cur3 = ctx.emit(SlotLoad(result_slot, ptr_to("i8")))
        closer = ctx.emit(ConstStr("]"))
        result = self.rt_call("fs_rt_str_concat", [cur3, closer], ptr_to("i8"), ctx)
        self.rt_call("fs_rt_free", [cur3], VOID, ctx)
        return result

    # -- objects -----------------------------------------------------------

    def lower_allocate(self, inst: AllocateInst, ctx: _FuncCtx) -> None:
        class_str = self.render_concrete(inst.result_type, ctx.type_map)
        struct_name = self.struct_for_class_str(class_str, ctx.type_map)
        struct = self.flir.struct(struct_name)
        is_inline = self.is_inline_class_str(class_str)

        type_def, _ = self.struct_sources[struct_name]
        field_names = [fname for fname, _t in self.class_fields_full(type_def)]
        args = [self.val(op, ctx) for op in inst.operands]

        if is_inline:
            slot = ctx.temp("agg")
            self.ensure_slot(slot, struct_type(struct_name), ctx)
            base = ctx.emit(SlotAddr(slot, struct_name))
            zero_total = ctx.emit(ConstInt(str(struct.size), I64))
            self.rt_call("fs_rt_zero_memory", [base, zero_total], VOID, ctx)
            for fname, value in zip(field_names, args):
                _, ftype, offset = struct.field(fname)
                ctx.emit(Store(ftype, base, offset, value))
            self.set_val(inst, ctx.emit(SlotLoad(slot, struct_type(struct_name))), ctx)
            return

        # Not trivially copyable: constructed in a fresh temporary slot (see "Inline class values");
        # a class-typed field argument moves into the embedded field (see "Embedded class fields").
        ptr = self._new_obj_slot(struct_name, ctx)
        self.rt_call("fs_rt_zero_memory", [ptr, ctx.emit(ConstInt(str(struct.size), I64))], VOID, ctx)
        ptr = ctx.emit(SlotAddr(ptr.instruction.name, struct_name))
        for fname, op, value in zip(field_names, inst.operands, args):
            if (struct_name, fname) in self.embedded_fields:
                self._store_embedded(ptr, struct_name, fname, op, value, ctx, drop_old=False)
                continue
            _, ftype, offset = struct.field(fname)
            ctx.emit(Store(ftype, ptr, offset, self._to_heap(op, value, ctx)))
        self.set_val(inst, ptr, ctx)

    def lower_construct_variant(self, inst: ConstructVariantInst, ctx: _FuncCtx) -> None:
        enum_str = self.render_concrete(inst.result_type, ctx.type_map)
        struct_name = self.struct_for_class_str(enum_str, ctx.type_map)
        struct = self.flir.struct(struct_name)
        type_def, _ = self.struct_sources[struct_name]
        tag_index = next(i for i, v in enumerate(type_def.variants) if v.name == inst.variant_name)

        args = [self._to_heap(op, self.val(op, ctx), ctx) for op in inst.operands]

        size = ctx.emit(ConstInt(str(struct.size), I64))
        ptr = self.rt_call("fs_rt_alloc_zeroed", [size], ptr_to(struct_name), ctx)
        _, tag_ftype, tag_offset = struct.field("tag")
        tag_value = ctx.emit(ConstInt(str(tag_index), tag_ftype))
        ctx.emit(Store(tag_ftype, ptr, tag_offset, tag_value))
        for (fname, ftype, offset), value in zip(struct.variant_layouts.get(inst.variant_name, []), args):
            ctx.emit(Store(ftype, ptr, offset, value))
        self.set_val(inst, ptr, ctx)

    def lower_extract_tag(self, inst: ExtractTagInst, ctx: _FuncCtx) -> None:
        enum_value = self.val(inst.operands[0], ctx)
        type_str = self.subst(self.fir_type_str_of(inst.operands[0], ctx), ctx.type_map)
        struct_name = self.struct_for_class_str(type_str, ctx.type_map)
        struct = self.flir.struct(struct_name)
        _, ftype, offset = struct.field("tag")
        self.set_val(inst, ctx.emit(Load(ftype, enum_value, offset)), ctx)

    def lower_extract_payload_field(self, inst: ExtractPayloadFieldInst, ctx: _FuncCtx) -> None:
        enum_value = self.val(inst.operands[0], ctx)
        type_str = self.subst(self.fir_type_str_of(inst.operands[0], ctx), ctx.type_map)
        struct_name = self.struct_for_class_str(type_str, ctx.type_map)
        struct = self.flir.struct(struct_name)
        _, ftype, offset = struct.variant_layouts[inst.variant_name][inst.field_index]
        self.set_val(inst, ctx.emit(Load(ftype, enum_value, offset)), ctx)

    def _object_base(self, obj_fir: Value, obj_value: FValue, ctx: _FuncCtx) -> tuple[FValue, str]:
        """Pointer base + struct name for a field access."""
        type_str = self.subst(self.fir_type_str_of(obj_fir, ctx), ctx.type_map)
        struct_name = self.struct_for_class_str(type_str, ctx.type_map)
        if self.is_inline_class_str(type_str):
            # By-value struct: take the address of its slot when possible,
            # otherwise spill to a temp slot.
            inst = obj_fir.instruction if isinstance(obj_fir, FIRValue) else None
            lowered = obj_value.instruction
            if isinstance(lowered, SlotLoad):
                return ctx.emit(SlotAddr(lowered.name, struct_name)), struct_name
            if isinstance(lowered, GlobalLoad):
                # A module-level variable: address it in place, so a store reaches it.
                return ctx.emit(GlobalAddr(lowered.name, struct_name)), struct_name
            if isinstance(lowered, Load):
                # A struct read from memory (a field of an enclosing value, an element):
                # address it in place, so a store reaches the original.
                return self._interior_addr(lowered, ctx), struct_name
            slot = ctx.temp("spill")
            self.ensure_slot(slot, struct_type(struct_name), ctx)
            ctx.emit(SlotStore(slot, obj_value))
            return ctx.emit(SlotAddr(slot, struct_name)), struct_name
        return obj_value, struct_name

    def lower_load_field(self, inst: LoadFieldInst, ctx: _FuncCtx) -> None:
        obj_value = self.val(inst.operands[0], ctx)
        base, struct_name = self._object_base(inst.operands[0], obj_value, ctx)
        embedded = self._embedded_layout(struct_name, inst.field)
        if embedded is not None:
            # An embedded class field: its interior address (see "Embedded class fields").
            child, offset, flag_off = embedded
            ctx.interior[id(inst)] = (base, flag_off)
            ptr_t = ptr_to(child)
            res = ctx.temp("fld")
            self.ensure_slot(res, ptr_t, ctx)
            ctx.emit(SlotStore(res, ctx.emit(ConstNull())))
            present = ctx.emit(Load(BOOL, base, flag_off))
            some = ctx.func.new_block()
            join = ctx.func.new_block()
            ctx.emit(Br(present, some.id, join.id))
            ctx.block = some
            ctx.emit(SlotStore(res, self._raw_addr_at(base, offset, ctx)))
            ctx.emit(Jmp(join.id))
            ctx.block = join
            self.set_val(inst, ctx.emit(SlotLoad(res, ptr_t)), ctx)
            return
        _, ftype, offset = self.flir.struct(struct_name).field(inst.field)
        self.set_val(inst, ctx.emit(Load(ftype, base, offset)), ctx)

    def lower_store_field(self, inst: StoreFieldInst, ctx: _FuncCtx) -> None:
        obj_value = self.val(inst.operands[0], ctx)
        value = self.val(inst.operands[1], ctx)
        base, struct_name = self._object_base(inst.operands[0], obj_value, ctx)
        if (struct_name, inst.field) in self.embedded_fields:
            # Assigning an embedded class field drops its old value in place first.
            self._store_embedded(base, struct_name, inst.field, inst.operands[1], value, ctx, drop_old=True)
            return
        value = self._to_heap(inst.operands[1], value, ctx)
        _, ftype, offset = self.flir.struct(struct_name).field(inst.field)
        ctx.emit(Store(ftype, base, offset, value))

    # -- arrays --------------------------------------------------------------

    def _array_info(self, array_fir: Value, ctx: _FuncCtx) -> tuple[Optional[str], Optional[int]]:
        """(slot name, static size) for an array operand when known."""
        if isinstance(array_fir, FIRValue):
            inst = array_fir.instruction
            if isinstance(inst, LoadVarInst):
                slot = inst.name
                meta = ctx.array_lens.get(slot)
                if meta and meta[0] == "const":
                    return slot, meta[1]
                if self._is_global_var(slot, ctx) and slot in self.global_array_sizes:
                    return slot, self.global_array_sizes[slot]
                return slot, None
            t = array_fir.result_type
            if isinstance(t, ArrayType) and t.size is not None:
                return None, t.size
        if isinstance(array_fir, ParamValue):
            return array_fir.name, None
        return None, None

    def _array_length_value(self, array_fir: Value, ctx: _FuncCtx) -> Optional[FValue]:
        slot, size = self._array_info(array_fir, ctx)
        if size is not None:
            return ctx.emit(ConstInt(str(size), I32))
        if isinstance(array_fir, FIRValue) and id(array_fir.instruction) in ctx.call_lens:
            return ctx.call_lens[id(array_fir.instruction)]
        if slot is not None:
            meta = ctx.array_lens.get(slot)
            if meta:
                if meta[0] == "const":
                    return ctx.emit(ConstInt(str(meta[1]), I32))
                return self.var_load(meta[1], I32, ctx)
        return None

    def lower_index_array(self, inst: IndexArrayInst, ctx: _FuncCtx) -> None:
        array = self.val(inst.operands[0], ctx)
        index = self.val(inst.operands[1], ctx)
        elem_str = self._array_elem_str(inst.operands[0], ctx) or self.render_concrete(inst.result_type, ctx.type_map)
        cell = self._elem_cell(elem_str, ctx.type_map)
        if cell is not None:
            # A class element: the interior address of its cell (see "Inline cells").
            child, _cell, stride, flag_off = cell
            index = self._normalize_index(inst.operands[0], inst.operands[1], index, ctx)
            cell_addr = ctx.emit(PtrAdd(array, index, stride))
            ctx.interior[id(inst)] = (cell_addr, flag_off)
            self.set_val(inst, self._cell_value(cell_addr, child, flag_off, ctx), ctx)
            return
        elem_str = self.render_concrete(inst.result_type, ctx.type_map)
        elem_type = self.lower_type_str(elem_str, ctx.type_map)
        elem_size = elem_type.size(self.flir)
        index = self._normalize_index(inst.operands[0], inst.operands[1], index, ctx)
        addr = ctx.emit(PtrAdd(array, index, elem_size))
        self.set_val(inst, ctx.emit(Load(elem_type, addr, 0)), ctx)

    def lower_store_array(self, inst: StoreArrayInst, ctx: _FuncCtx) -> None:
        array = self.val(inst.operands[0], ctx)
        index = self.val(inst.operands[1], ctx)
        elem_str = self._array_elem_str(inst.operands[0], ctx) or self.fir_type_str_of(inst.operands[2], ctx)
        cell = self._elem_cell(elem_str, ctx.type_map)
        if cell is not None:
            # A class element: drop the old value in place, move the new one into the cell.
            child, _cell, stride, flag_off = cell
            value = self.val(inst.operands[2], ctx)
            index = self._normalize_index(inst.operands[0], inst.operands[1], index, ctx)
            cell_addr = ctx.emit(PtrAdd(array, index, stride))
            self._store_inline_at(cell_addr, 0, flag_off, child, inst.operands[2], value, ctx, drop_old=True)
            return
        value = self._to_heap(inst.operands[2], self.val(inst.operands[2], ctx), ctx)
        elem_str = self.fir_type_str_of(inst.operands[2], ctx)
        elem_type = self.lower_type_str(elem_str, ctx.type_map)
        elem_size = elem_type.size(self.flir)
        index = self._normalize_index(inst.operands[0], inst.operands[1], index, ctx)
        addr = ctx.emit(PtrAdd(array, index, elem_size))
        ctx.emit(Store(elem_type, addr, 0, value))

    @staticmethod
    def _literal_int_value(value: Value) -> Optional[int]:
        """The compile-time value of an integer literal operand (including a
        negated one), else None."""
        if not isinstance(value, FIRValue):
            return None
        node = value.instruction
        if isinstance(node, IntLiteralInst):
            try:
                return int(node.text, 0)
            except ValueError:
                return None
        if isinstance(node, UnaryOpInst) and node.op == "-" and node.operands:
            inner = FIRToFLIRLowering._literal_int_value(node.operands[0])
            return -inner if inner is not None else None
        return None

    def _field_array_length(self, array_fir: Value, ctx: _FuncCtx) -> Optional[FValue]:
        """Length of an array reached through a class field that the class
        declared with `@owns_elements("<field>", "<length field>", ...)`: the
        named int32 field of the same object. None for any other array."""
        if not isinstance(array_fir, FIRValue) or not isinstance(array_fir.instruction, LoadFieldInst):
            return None
        load = array_fir.instruction
        obj_fir = load.operands[0]
        type_str = self.subst(self.fir_type_str_of(obj_fir, ctx), ctx.type_map)
        type_def = self.typedefs.get(type_str.split("<")[0])
        if type_def is None:
            return None
        length_field = type_def.array_length_fields.get(load.field)
        if length_field is None:
            return None
        obj_value = self.val(obj_fir, ctx)
        base, struct_name = self._object_base(obj_fir, obj_value, ctx)
        _, ftype, offset = self.flir.struct(struct_name).field(length_field)
        if ftype != I32:
            return None
        return ctx.emit(Load(ftype, base, offset))

    def _normalize_index(
        self, array_fir: Value, index_fir: Value, index: FValue, ctx: _FuncCtx
    ) -> FValue:
        """Bounds-check an array index and resolve negative indices.

        When the array's length is known (a const-size array, a local that
        inherited one, or an array parameter's hidden length) the index must
        lie in [-length, length); a negative index counts from the end. Any
        other index traps (IndexOutOfBounds, `index N, length L`). The check
        is elided when both the index and the length are compile-time
        constants and in range. When the length is unknown (e.g. an array
        reached through a class field) the index is used unchecked."""
        _, size = self._array_info(array_fir, ctx)
        length = self._array_length_value(array_fir, ctx)
        if length is None:
            length = self._field_array_length(array_fir, ctx)
        if length is None:
            return index
        literal = self._literal_int_value(index_fir)
        if size is not None and literal is not None and -size <= literal < size:
            return ctx.emit(ConstInt(str(literal % size), I64))
        idx64 = self._cvt_to(index, index.value_type, I64, ctx)
        len64 = self._cvt_to(length, I32, I64, ctx)
        zero = ctx.emit(ConstInt("0", I64))
        is_neg = ctx.emit(BinOp("lt", I64, idx64, zero, BOOL))
        neg64 = ctx.emit(Cvt(is_neg, BOOL, I64))
        adj = ctx.emit(BinOp("mul", I64, neg64, len64, I64))
        effective = ctx.emit(BinOp("add", I64, idx64, adj, I64))
        too_low = ctx.emit(BinOp("lt", I64, effective, zero, BOOL))
        too_high = ctx.emit(BinOp("ge", I64, effective, len64, BOOL))
        bad = ctx.emit(BinOp("or", BOOL, too_low, too_high, BOOL))
        self._trap_if(bad, TRAP_INDEX_OUT_OF_BOUNDS, "", ctx, a=idx64, b=len64)
        return effective

    # -- locals ----------------------------------------------------------------

    def lower_declare_local(self, inst: DeclareLocalInst, ctx: _FuncCtx) -> None:
        # Generator frame slot?
        if inst.operands and isinstance(inst.operands[0], FIRValue) and isinstance(
            inst.operands[0].instruction, GenNewInst
        ):
            self.lower_gen_new_local(inst, inst.operands[0].instruction, ctx)
            return

        var_type = inst.var_type
        lowered_type = self.lower_type(var_type, ctx.type_map)
        class_struct = self._class_ptr_struct(lowered_type)
        if inst.metadata.get("borrowed_view"):
            ctx.borrowed_views.add(inst.name)
        elif class_struct is not None and ctx.frame_struct is None:
            # An inline class local: the value lives in this function's slot (see "Inline
            # class values").
            ctx.class_locals[inst.name] = class_struct
            self.ensure_slot(inst.name, struct_type(class_struct), ctx)
            self.ensure_slot(f"{inst.name}__p", ptr_to(class_struct), ctx)
            if inst.operands:
                self.var_store(inst.name, self.val(inst.operands[0], ctx), ctx)
            else:
                ctx.emit(SlotStore(f"{inst.name}__p", ctx.emit(ConstNull())))
            return
        if ctx.frame_struct is None:
            self.ensure_slot(inst.name, lowered_type, ctx)
        if isinstance(var_type, ArrayType):
            ctx.array_elems[inst.name] = self.render_concrete(var_type.element_type, ctx.type_map)
            if var_type.size is not None:
                ctx.array_lens[inst.name] = ("const", var_type.size)
            elif inst.operands:
                # Propagate length from the initializer when it is another array.
                init = inst.operands[0]
                slot, size = self._array_info(init, ctx)
                if size is not None:
                    ctx.array_lens[inst.name] = ("const", size)
                elif slot and slot in ctx.array_lens:
                    ctx.array_lens[inst.name] = ctx.array_lens[slot]
                elif (
                    isinstance(init, FIRValue)
                    and id(init.instruction) in ctx.call_lens
                    and ctx.frame_struct is None
                ):
                    len_name = f"{inst.name}_len"
                    self.ensure_slot(len_name, I32, ctx)
                    self.var_store(len_name, ctx.call_lens[id(init.instruction)], ctx)
                    ctx.array_lens[inst.name] = ("slot", len_name)
                meta = ctx.array_lens.get(inst.name)
                len_name = f"{inst.name}_len"
                if meta and meta[0] == "slot" and meta[1] != len_name and ctx.frame_struct is None:
                    # Its own length slot: a later assignment must not change the source's.
                    self.ensure_slot(len_name, I32, ctx)
                    self.var_store(len_name, self.var_load(meta[1], I32, ctx), ctx)
                    ctx.array_lens[inst.name] = ("slot", len_name)

        if inst.operands:
            value = self.val(inst.operands[0], ctx)
            value = self._dup_if_literal_string(inst.operands[0], value, ctx)
            self.var_store(inst.name, value, ctx, inst.operands[0])
        else:
            zero = self._zero_value(lowered_type, ctx)
            if zero is not None:
                self.var_store(inst.name, zero, ctx)

    def _dup_if_literal_string(self, fir_value: Value, value: FValue, ctx: _FuncCtx) -> FValue:
        if (
            isinstance(fir_value, FIRValue)
            and isinstance(fir_value.instruction, StringLiteralInst)
        ):
            return self.rt_call("fs_rt_str_dup", [value], ptr_to("i8"), ctx)
        return value

    def _zero_value(self, lowered_type: FLIRType, ctx: _FuncCtx) -> Optional[FValue]:
        if lowered_type.kind == "ptr":
            return ctx.emit(ConstNull())
        if lowered_type.kind == "bool":
            return ctx.emit(ConstBool(False))
        if lowered_type.is_float():
            return ctx.emit(ConstFloat("0", lowered_type))
        if lowered_type.kind == "struct":
            if lowered_type.struct_name == F128_STRUCT_NAME:
                # float128 zero: both halves are zero.
                return ctx.emit(ConstF128(0, 0, lowered_type))
            return None  # left unset; Allocate handles zeroing
        if lowered_type.kind == "void":
            return None
        return ctx.emit(ConstInt("0", lowered_type))

    def _is_global_var(self, name: str, ctx: _FuncCtx) -> bool:
        """True if `name` refers to a module-level variable rather than a
        local/param slot or generator-frame field of the current function."""
        if name not in self.global_vars or name in ctx.slot_types or name in ctx.gen_slots:
            return False
        return ctx.frame_struct is None or not self._frame_has(ctx, name)

    def lower_load_var(self, inst: LoadVarInst, ctx: _FuncCtx) -> None:
        if self._is_global_var(inst.name, ctx):
            if inst.name in self.global_cells:
                # A class value held in the global data area: its interior address, or null
                # when absent (see "Inline cells").
                addr, child, flag_off = self._global_cell(inst.name, ctx)
                ctx.interior[id(inst)] = (addr, flag_off)
                self.set_val(inst, self._cell_value(addr, child, flag_off, ctx), ctx)
                return
            result_type = self.lower_type(inst.result_type, ctx.type_map)
            self.set_val(inst, ctx.emit(GlobalLoad(self.global_vars[inst.name], result_type)), ctx)
            return
        # Generator frames are accessed by address.
        if inst.name in ctx.gen_slots:
            if ctx.frame_struct is not None:
                self.set_val(inst, self._gen_field_addr(inst.name, ctx), ctx)
            else:
                self.set_val(inst, ctx.emit(SlotAddr(inst.name)), ctx)
            return
        result_type = self.lower_type(inst.result_type, ctx.type_map)
        if ctx.frame_struct is None and inst.name not in ctx.slot_types:
            if inst.name in self.global_consts:
                self.set_val(
                    inst, ctx.emit(GlobalLoad(self.global_consts[inst.name], result_type)), ctx
                )
                return
            # Reading an undeclared slot can only be a forward reference bug.
            raise LoweringError(f"load of undeclared local '{inst.name}' in {ctx.func.name}")
        self.set_val(inst, self.var_load(inst.name, result_type, ctx), ctx)

    # -- ownership ----------------------------------------------------------

    def class_needs_destructor(self, struct_name: str) -> bool:
        source = self.struct_sources.get(struct_name)
        if source is None:
            return False
        type_def, type_map = source
        if any(td.drop_hook for td in self._class_chain(type_def)):
            return True  # a drop hook (own or a base class's) must run when the value is dropped
        for fname, ftype in self.class_fields_full(type_def):
            embedded = self.embedded_fields.get((struct_name, fname))
            if embedded is not None:
                # An embedded value needs dropping only if its own class does.
                if self._struct_needs_destructor(embedded):
                    return True
                continue
            concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
            if self._type_str_is_owned(concrete):
                return True
        return False

    def _class_chain(self, type_def: TypeDef) -> list[TypeDef]:
        """The class and its base classes, most derived first."""
        chain: list[TypeDef] = []
        seen: set[str] = set()
        current: Optional[TypeDef] = type_def
        while current is not None and current.name not in seen:
            seen.add(current.name)
            chain.append(current)
            current = self.typedefs.get(current.base) if current.base else None
        return chain

    def _destructor_steps(self, type_def: TypeDef) -> list[tuple]:
        """What dropping a class value does, in order: for the class and then each base class,
        its drop hook (if it declares one) and then the fields it declares.
        ("hook", TypeDef) | ("field", name, FIRType)."""
        chain = self._class_chain(type_def)
        if not any(td.drop_hook for td in chain):
            # No hook anywhere: the order only decides which free comes first.
            return [("field", fname, ftype) for fname, ftype in self.class_fields_full(type_def)]
        steps: list[tuple] = []
        done: set[str] = set()
        for i, td in enumerate(chain):
            if td.drop_hook:
                steps.append(("hook", td))
            inherited = {n for n, _ in chain[i + 1].fields} if i + 1 < len(chain) else set()
            for fname, ftype in td.fields:
                if fname in inherited or fname in done:
                    continue
                done.add(fname)
                steps.append(("field", fname, ftype))
        for fname, ftype in self.class_fields_full(type_def):
            if fname not in done:  # fields the chain walk did not attribute to a class
                steps.append(("field", fname, ftype))
        return steps

    def _type_str_is_owned(self, type_str: str) -> bool:
        if type_str.endswith("[]") or type_str == "string" or type_str.startswith("generator<"):
            return True
        base = type_str.split("<")[0]
        td = self.typedefs.get(base)
        return td is not None and not self._is_inline_str(type_str)

    def enum_needs_destructor(self, struct_name: str) -> bool:
        """True if any variant has at least one owned payload field."""
        source = self.struct_sources.get(struct_name)
        if source is None:
            return False
        type_def, type_map = source
        for variant in type_def.variants:
            for fname, ftype in variant.payload:
                concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
                if self._type_str_is_owned(concrete):
                    return True
        return False

    def _struct_needs_destructor(self, struct_name: str) -> bool:
        """Class- or enum-kind-aware dispatch for `*_needs_destructor`."""
        source = self.struct_sources.get(struct_name)
        if source is None:
            return False
        type_def, _ = source
        if type_def.kind == "enum":
            return self.enum_needs_destructor(struct_name)
        return self.class_needs_destructor(struct_name)

    def _ensure_destructor_for(self, struct_name: str) -> str:
        """Class- or enum-kind-aware dispatch for `ensure_*_destructor`."""
        source = self.struct_sources.get(struct_name)
        type_def = source[0] if source is not None else None
        if type_def is not None and type_def.kind == "enum":
            return self.ensure_enum_destructor(struct_name)
        return self.ensure_destructor(struct_name)

    def _owns_elements_fields(self, type_def) -> dict[str, tuple[str, Optional[str]]]:
        """Return {array_field_name: (length_field_name, state_field_name_or_None)}
        for every `@owns_elements(...)` decorator this class carries
        (parser-validated -- see
        parser/declarations.py::_validate_owns_elements_decorator). A class
        may have more than one (HashMap<K,V> needs `keys` and `values`).
        The optional 3rd positional argument names a parallel `uint8[]`
        occupancy field; when present, the destructor only frees
        `array_field[i]` where `state_field[i] == 1` (open-addressing-style
        scattered live slots) instead of unconditionally sweeping
        `0..length_field`."""
        result: dict[str, tuple[str, Optional[str]]] = {}
        for dec in getattr(type_def, "decorators", None) or []:
            if dec["name"] == "owns_elements":
                positional = dec["positional"]
                array_field, length_field = positional[0], positional[1]
                state_field = positional[2] if len(positional) == 3 else None
                result[array_field] = (length_field, state_field)
        return result

    def _emit_free_value(self, func: FLIRFunction, ctx: "_FuncCtx", value_val, concrete_type_str: str) -> None:
        """Null-guard and free/recursively-destruct a single owned value.
        Shared by ensure_destructor's per-field loop and its per-element loop
        for `@owns_elements`-decorated array fields. Leaves ctx.block
        positioned at the join block afterward."""
        null = ctx.emit(ConstNull())
        non_null = ctx.emit(BinOp("ne", PTR, value_val, null, BOOL))
        free_block = func.new_block()
        next_block = func.new_block()
        ctx.emit(Br(non_null, free_block.id, next_block.id))

        ctx.block = free_block
        base = concrete_type_str.split("<")[0]
        # An array of generic objects ("ArrayList<bool>[]", the backing buffer
        # of a list of lists) is a buffer, not an instance of that class.
        td = None if concrete_type_str.endswith("[]") else self.typedefs.get(base)
        if td is not None and not self._is_inline_str(concrete_type_str):
            inner_struct = self.struct_for_class_str(concrete_type_str)
            if self._struct_needs_destructor(inner_struct):
                inner_destroy = self._ensure_destructor_for(inner_struct)
                ctx.emit(Call(inner_destroy, [value_val], VOID))
            else:
                self.rt_call("fs_rt_free", [value_val], VOID, ctx)
        else:
            self.rt_call("fs_rt_free", [value_val], VOID, ctx)
        ctx.emit(Jmp(next_block.id))
        ctx.block = next_block

    def ensure_destructor(self, struct_name: str) -> str:
        """Generate (once) and return the destructor for a concrete class held in a heap object
        (an element, payload, module-level or generator frame variable): drop the value in
        place, then free the object. Null (a `C?` holding null) is a no-op."""
        if struct_name in self.destructors:
            return self.destructors[struct_name]
        destroy_name = f"{struct_name}__destroy"
        self.destructors[struct_name] = destroy_name
        in_place = self.ensure_drop_in_place(struct_name)

        func = FLIRFunction(destroy_name, [("self", ptr_to(struct_name))], VOID)
        self.flir.add_function(func)
        ctx = _FuncCtx(func, {})
        ctx.block = func.new_block()
        ctx.slot_types["self"] = ptr_to(struct_name)
        self_ptr = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
        non_null = ctx.emit(BinOp("ne", PTR, self_ptr, ctx.emit(ConstNull()), BOOL))
        work_block = func.new_block()
        null_block = func.new_block()
        ctx.emit(Br(non_null, work_block.id, null_block.id))
        ctx.block = null_block
        ctx.emit(Ret())
        ctx.block = work_block
        ctx.emit(Call(in_place, [ctx.emit(SlotLoad("self", ptr_to(struct_name)))], VOID))
        self.rt_call("fs_rt_free", [ctx.emit(SlotLoad("self", ptr_to(struct_name)))], VOID, ctx)
        ctx.emit(Ret())
        return destroy_name

    def ensure_drop_in_place(self, struct_name: str) -> str:
        """Generate (once) and return `<S>__drop_in_place(self)` for a concrete class: run the
        drop hooks and drop the fields of the value at `self`, freeing nothing of the value's own
        memory (an inline value's slot, or a heap object its destructor frees afterwards). A null
        `self` (a `C?` local or parameter holding null, or a local holding no value) is a no-op."""
        drop_name = f"{struct_name}__drop_in_place"
        if drop_name in self.destructors:
            return drop_name
        self.destructors[drop_name] = drop_name

        type_def, type_map = self.struct_sources[struct_name]
        struct = self.flir.struct(struct_name)
        func = FLIRFunction(drop_name, [("self", ptr_to(struct_name))], VOID)
        self.flir.add_function(func)
        block = func.new_block()
        ctx = _FuncCtx(func, type_map)
        ctx.block = block
        ctx.slot_types["self"] = ptr_to(struct_name)

        # A value that is absent (null) is dropped like any other: nothing to do.
        self_ptr = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
        non_null = ctx.emit(BinOp("ne", PTR, self_ptr, ctx.emit(ConstNull()), BOOL))
        work_block = func.new_block()
        null_block = func.new_block()
        ctx.emit(Br(non_null, work_block.id, null_block.id))
        ctx.block = null_block
        ctx.emit(Ret())
        ctx.block = work_block

        owns_elements_map = self._owns_elements_fields(type_def)

        for step in self._destructor_steps(type_def):
            if step[0] == "hook":
                hook_td = step[1]
                hook_args = [type_map.get(p, p) for p in hook_td.generic_params]
                hook_fn = self.request_function(f"{hook_td.name}.drop", hook_args)
                self_for_hook = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                ctx.emit(Call(hook_fn, [self_for_hook], VOID))
                continue
            _, fname, ftype = step
            embedded = self._embedded_layout(struct_name, fname)
            if embedded is not None:
                # An embedded class value: drop it in place at its offset when present.
                child, offset, flag_off = embedded
                self_val = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                self._drop_embedded(self_val, child, offset, flag_off, ctx)
                continue
            concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
            if not self._type_str_is_owned(concrete):
                continue
            _, lowered_ftype, offset = struct.field(fname)

            if fname in owns_elements_map:
                length_field, state_field = owns_elements_map[fname]
                elem_concrete = concrete[:-2]  # strip the "[]" suffix
                if self._type_str_is_owned(elem_concrete):
                    elem_type = self.lower_type_str(elem_concrete, ctx.type_map)
                    elem_cell = self._elem_cell(elem_concrete, ctx.type_map)
                    elem_size = elem_cell[2] if elem_cell is not None else elem_type.size(self.flir)
                    _, len_ftype, len_offset = struct.field(length_field)
                    self_val = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                    length = ctx.emit(Load(len_ftype, self_val, len_offset))
                    self_val2 = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                    buffer = ctx.emit(Load(lowered_ftype, self_val2, offset))
                    states_buffer = None
                    if state_field is not None:
                        _, states_ftype, states_offset = struct.field(state_field)
                        self_val3 = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                        states_buffer = ctx.emit(Load(states_ftype, self_val3, states_offset))
                    i_slot = f"__owns_elements_i_{fname}"
                    self.ensure_slot(i_slot, I32, ctx)
                    ctx.emit(SlotStore(i_slot, ctx.emit(ConstInt("0", I32))))
                    loop_cond = func.new_block()
                    loop_body = func.new_block()
                    loop_end = func.new_block()
                    ctx.emit(Jmp(loop_cond.id))

                    ctx.block = loop_cond
                    i_val = ctx.emit(SlotLoad(i_slot, I32))
                    cont = ctx.emit(BinOp("lt", I32, i_val, length, BOOL))
                    ctx.emit(Br(cont, loop_body.id, loop_end.id))

                    ctx.block = loop_body
                    i_val2 = ctx.emit(SlotLoad(i_slot, I32))
                    increment_block = loop_body
                    if states_buffer is not None:
                        state_addr = ctx.emit(PtrAdd(states_buffer, i_val2, 1))
                        state_val = ctx.emit(Load(U8, state_addr, 0))
                        occupied_const = ctx.emit(ConstInt("1", U8))
                        is_occupied = ctx.emit(BinOp("eq", U8, state_val, occupied_const, BOOL))
                        do_free = func.new_block()
                        skip_free = func.new_block()
                        ctx.emit(Br(is_occupied, do_free.id, skip_free.id))
                        ctx.block = do_free
                        increment_block = skip_free

                    i_val_for_addr = ctx.emit(SlotLoad(i_slot, I32)) if states_buffer is not None else i_val2
                    addr = ctx.emit(PtrAdd(buffer, i_val_for_addr, elem_size))
                    if elem_cell is not None:
                        # An inline class element: drop it in place when present.
                        self._drop_embedded(addr, elem_cell[0], 0, elem_cell[3], ctx)
                    else:
                        elem_val = ctx.emit(Load(elem_type, addr, 0))
                        self._emit_free_value(func, ctx, elem_val, elem_concrete)
                    if states_buffer is not None:
                        ctx.emit(Jmp(increment_block.id))
                        ctx.block = increment_block

                    i_val3 = ctx.emit(SlotLoad(i_slot, I32))
                    one = ctx.emit(ConstInt("1", I32))
                    i_next = ctx.emit(BinOp("add", I32, i_val3, one, I32))
                    ctx.emit(SlotStore(i_slot, i_next))
                    ctx.emit(Jmp(loop_cond.id))

                    ctx.block = loop_end

            self_val = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
            field_val = ctx.emit(Load(lowered_ftype, self_val, offset))
            self._emit_free_value(func, ctx, field_val, concrete)

        ctx.emit(Ret())
        return drop_name

    def ensure_enum_destructor(self, struct_name: str) -> str:
        """Generate (once) and return the tag-dispatched destructor for an
        owned enum: only the active variant's owned payload fields are
        freed, then the enum's own allocation is freed."""
        if struct_name in self.destructors:
            return self.destructors[struct_name]
        destroy_name = f"{struct_name}__destroy"
        self.destructors[struct_name] = destroy_name

        type_def, type_map = self.struct_sources[struct_name]
        struct = self.flir.struct(struct_name)
        func = FLIRFunction(destroy_name, [("self", ptr_to(struct_name))], VOID)
        self.flir.add_function(func)
        block = func.new_block()
        ctx = _FuncCtx(func, type_map)
        ctx.block = block
        ctx.slot_types["self"] = ptr_to(struct_name)

        tail_block = func.new_block()

        _, tag_ftype, tag_offset = struct.field("tag")

        for tag_index, variant in enumerate(type_def.variants):
            owned_fields = [
                fname
                for fname, ftype in variant.payload
                if self._type_str_is_owned(self.subst(self.render_concrete(ftype, type_map), type_map))
            ]
            if not owned_fields:
                continue

            # Reload "self" and the tag fresh in this block rather than
            # reusing a Value produced in an earlier block (matching the
            # per-field reload pattern in `ensure_destructor`).
            self_val = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
            tag_val = ctx.emit(Load(tag_ftype, self_val, tag_offset))
            tag_const = ctx.emit(ConstInt(str(tag_index), tag_ftype))
            is_variant = ctx.emit(BinOp("eq", tag_ftype, tag_val, tag_const, BOOL))
            drop_block = func.new_block()
            skip_block = func.new_block()
            ctx.emit(Br(is_variant, drop_block.id, skip_block.id))

            ctx.block = drop_block
            variant_fields = dict(variant.payload)
            field_layout = {fname: (t, o) for fname, t, o in struct.variant_layouts[variant.name]}
            for fname in owned_fields:
                lowered_ftype, offset = field_layout[fname]
                self_val2 = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
                field_val = ctx.emit(Load(lowered_ftype, self_val2, offset))
                null = ctx.emit(ConstNull())
                non_null = ctx.emit(BinOp("ne", PTR, field_val, null, BOOL))
                free_block = func.new_block()
                next_field_block = func.new_block()
                ctx.emit(Br(non_null, free_block.id, next_field_block.id))

                ctx.block = free_block
                concrete = self.subst(self.render_concrete(variant_fields[fname], type_map), type_map)
                base = concrete.split("<")[0]
                td = None if concrete.endswith("[]") else self.typedefs.get(base)
                if td is not None and not self._is_inline_str(concrete):
                    inner_struct = self.struct_for_class_str(concrete)
                    if self._struct_needs_destructor(inner_struct):
                        inner_destroy = self._ensure_destructor_for(inner_struct)
                        ctx.emit(Call(inner_destroy, [field_val], VOID))
                    else:
                        self.rt_call("fs_rt_free", [field_val], VOID, ctx)
                else:
                    self.rt_call("fs_rt_free", [field_val], VOID, ctx)
                ctx.emit(Jmp(next_field_block.id))
                ctx.block = next_field_block

            ctx.emit(Jmp(tail_block.id))
            ctx.block = skip_block

        ctx.emit(Jmp(tail_block.id))

        ctx.block = tail_block
        self_final = ctx.emit(SlotLoad("self", ptr_to(struct_name)))
        self.rt_call("fs_rt_free", [self_final], VOID, ctx)
        ctx.emit(Ret())
        return destroy_name

    # -- copy ---------------------------------------------------------------
    #
    # An explicit `x.copy()` (CopyInst) and `fs_rt_dup<T>` copy a value deeply: the copy and the
    # source share no storage. Each concrete type gets generated helpers, written over addresses
    # (`copy_into(dst, src)` copies one value's memory to other memory) so they do not depend on
    # where the value lives:
    #
    #   __copy_into_<S>(dst, src)   a class or enum struct: every field through its own copy
    #                               (or, for a class with a `copy` hook, the hook's result)
    #   __copy_<T>(src) -> T        an owned class or enum (a heap pointer): allocate, copy_into
    #   __copy_arr_<E>(src, len, cap) -> E[]   an array: element-wise (bitwise when E is)
    #
    # A string is `fs_rt_str_dup`; a trivially copyable value is a bitwise copy.

    def _copy_kind(self, concrete: str) -> str:
        """'scalar' | 'string' | 'array' | 'inline' | 'owned' | 'enum' | 'generator'."""
        t = concrete.rstrip("?")
        if t.endswith("[]"):
            return "array"
        if t == "string":
            return "string"
        if t.startswith("generator<"):
            return "generator"
        td = self.typedefs.get(t.split("<")[0])
        if td is None:
            return "scalar"
        if td.kind == "enum":
            return "enum"
        return "inline" if self._is_inline_str(t) else "owned"

    def _bitwise_copy(self, concrete: str) -> bool:
        """True when a copy of this type is a plain byte copy with nothing to duplicate."""
        t = concrete.rstrip("?")
        kind = self._copy_kind(t)
        if kind == "scalar":
            return True
        if kind != "inline":
            return False
        if self.typedefs[t.split("<")[0]].copy_hook:
            return False
        struct_name = self.struct_for_class_str(t)
        type_def, type_map = self.struct_sources[struct_name]
        for _fname, ftype in self.class_fields_full(type_def):
            if not self._bitwise_copy(self.subst(self.render_concrete(ftype, type_map), type_map)):
                return False
        return True

    def _concrete_of_struct(self, struct_name: str) -> str:
        type_def, type_map = self.struct_sources[struct_name]
        if not type_def.generic_params:
            return type_def.name
        return f"{type_def.name}<{', '.join(type_map.get(p, p) for p in type_def.generic_params)}>"

    def _hook_call_name(self, concrete: str, hook: str) -> str:
        """Lowered name of the `copy`/`drop` hook method of a concrete class type."""
        base = concrete.split("<")[0]
        type_args: list[str] = []
        if "<" in concrete and concrete.endswith(">"):
            type_args = self._split_type_args(concrete.split("<", 1)[1][:-1])
        return self.request_function(f"{base}.{hook}", type_args)

    def _new_helper(self, name: str, params: list[tuple[str, FLIRType]], ret: FLIRType) -> "_FuncCtx":
        func = FLIRFunction(name, params, ret)
        self.flir.add_function(func)
        ctx = _FuncCtx(func, {})
        ctx.block = func.new_block()
        for pname, ptype in params:
            ctx.slot_types[pname] = ptype
        return ctx

    def _addr_at(self, base: FValue, offset: int, ctx: "_FuncCtx") -> FValue:
        if offset == 0:
            return base
        return ctx.emit(PtrAdd(base, ctx.emit(ConstInt(str(offset), I64)), 1))

    def _str_dup_guarded(self, value: FValue, ctx: "_FuncCtx") -> FValue:
        """`fs_rt_str_dup(value)`, or null for a null string."""
        str_t = ptr_to("i8")
        slot = ctx.temp("cpstr")
        self.ensure_slot(slot, str_t, ctx)
        ctx.emit(SlotStore(slot, value))
        non_null = ctx.emit(BinOp("ne", PTR, value, ctx.emit(ConstNull()), BOOL))
        dup_block = ctx.func.new_block()
        join = ctx.func.new_block()
        ctx.emit(Br(non_null, dup_block.id, join.id))
        ctx.block = dup_block
        dup = self.rt_call("fs_rt_str_dup", [value], str_t, ctx)
        ctx.emit(SlotStore(slot, dup))
        ctx.emit(Jmp(join.id))
        ctx.block = join
        return ctx.emit(SlotLoad(slot, str_t))

    def _emit_copy_at(
        self, concrete: str, dst: FValue, src: FValue, offset: int, ctx: "_FuncCtx",
        length: Optional[FValue] = None, capacity: Optional[FValue] = None,
    ) -> None:
        """Copy one value of type `concrete` from `src+offset` to `dst+offset`. An array needs
        its element count (`length`) and the element count to allocate (`capacity`)."""
        t = concrete.rstrip("?")
        kind = self._copy_kind(t)
        if kind == "generator":
            raise LoweringRejection(f"cannot copy a value of type {t}: it is move-only")
        lowered = self.lower_type_str(t, {})
        if self._bitwise_copy(t):
            if lowered.kind == "struct":
                size = ctx.emit(ConstInt(str(lowered.size(self.flir)), U64))
                self.rt_call(
                    "fs_rt_mem_copy",
                    [self._addr_at(dst, offset, ctx), self._addr_at(src, offset, ctx), size],
                    VOID, ctx,
                )
            else:
                ctx.emit(Store(lowered, dst, offset, ctx.emit(Load(lowered, src, offset))))
            return
        if kind == "string":
            value = ctx.emit(Load(lowered, src, offset))
            ctx.emit(Store(lowered, dst, offset, self._str_dup_guarded(value, ctx)))
        elif kind in ("owned", "enum"):
            value = ctx.emit(Load(lowered, src, offset))
            copied = ctx.emit(Call(self.ensure_copy_value(t), [value], lowered))
            ctx.emit(Store(lowered, dst, offset, copied))
        elif kind == "inline":
            into = self.ensure_copy_into(self.struct_for_class_str(t))
            ctx.emit(Call(into, [self._addr_at(dst, offset, ctx), self._addr_at(src, offset, ctx)], VOID))
        else:  # array
            if length is None:
                raise LoweringRejection(f"cannot copy an array of type {t}: its length is not recorded")
            value = ctx.emit(Load(lowered, src, offset))
            cap = capacity if capacity is not None else length
            copied = ctx.emit(Call(self.ensure_copy_array(t[:-2]), [value, length, cap], PTR))
            ctx.emit(Store(lowered, dst, offset, copied))

    def ensure_copy_array(self, elem: str) -> str:
        """`__copy_arr_<E>(src, len, cap) -> ptr`: a new array of `cap` elements whose first
        `len` elements are copies of `src`'s."""
        name = f"__copy_arr_{sanitize(elem)}"
        if name in self.copy_helpers:
            return name
        self.copy_helpers[name] = name
        elem_lowered = self.lower_type_str(elem, {})
        cell = self._elem_cell(elem, {})
        elem_size = cell[2] if cell is not None else elem_lowered.size(self.flir)
        ctx = self._new_helper(name, [("src", PTR), ("len", I32), ("cap", I32)], PTR)
        func = ctx.func
        len64 = self._cvt_to(ctx.emit(SlotLoad("len", I32)), I32, I64, ctx)
        cap64 = self._cvt_to(ctx.emit(SlotLoad("cap", I32)), I32, I64, ctx)
        # The new buffer holds at least `len` elements.
        buf_count = "__count"
        self.ensure_slot(buf_count, I64, ctx)
        ctx.emit(SlotStore(buf_count, cap64))
        short = ctx.emit(BinOp("lt", I64, cap64, len64, BOOL))
        fix = func.new_block()
        sized = func.new_block()
        ctx.emit(Br(short, fix.id, sized.id))
        ctx.block = fix
        ctx.emit(SlotStore(buf_count, len64))
        ctx.emit(Jmp(sized.id))
        ctx.block = sized
        total = ctx.emit(BinOp("mul", I64, ctx.emit(SlotLoad(buf_count, I64)), ctx.emit(ConstInt(str(elem_size), I64)), I64))
        dst_slot = "__dst"
        self.ensure_slot(dst_slot, PTR, ctx)
        ctx.emit(SlotStore(dst_slot, self.rt_call("fs_rt_alloc_zeroed", [total], PTR, ctx)))
        if self._bitwise_copy(elem):
            nbytes = self._cvt_to(
                ctx.emit(BinOp("mul", I64, len64, ctx.emit(ConstInt(str(elem_size), I64)), I64)), I64, U64, ctx
            )
            self.rt_call(
                "fs_rt_mem_copy",
                [ctx.emit(SlotLoad(dst_slot, PTR)), ctx.emit(SlotLoad("src", PTR)), nbytes],
                VOID, ctx,
            )
        else:
            i_slot = "__i"
            self.ensure_slot(i_slot, I32, ctx)
            ctx.emit(SlotStore(i_slot, ctx.emit(ConstInt("0", I32))))
            cond = func.new_block()
            body = func.new_block()
            done = func.new_block()
            ctx.emit(Jmp(cond.id))
            ctx.block = cond
            more = ctx.emit(BinOp("lt", I32, ctx.emit(SlotLoad(i_slot, I32)), ctx.emit(SlotLoad("len", I32)), BOOL))
            ctx.emit(Br(more, body.id, done.id))
            ctx.block = body
            idx = self._cvt_to(ctx.emit(SlotLoad(i_slot, I32)), I32, I64, ctx)
            dst_i = ctx.emit(PtrAdd(ctx.emit(SlotLoad(dst_slot, PTR)), idx, elem_size))
            src_i = ctx.emit(PtrAdd(ctx.emit(SlotLoad("src", PTR)), idx, elem_size))
            if cell is not None:
                # A class element cell: copy the flag, and the value in place when present.
                child, _cell, _size, flag_off = cell
                present = ctx.emit(Load(BOOL, src_i, flag_off))
                ctx.emit(Store(BOOL, dst_i, flag_off, present))
                copy_block = func.new_block()
                join = func.new_block()
                ctx.emit(Br(present, copy_block.id, join.id))
                ctx.block = copy_block
                ctx.emit(Call(
                    self.ensure_copy_into(child),
                    [self._raw_addr_at(dst_i, 0, ctx), self._raw_addr_at(src_i, 0, ctx)],
                    VOID,
                ))
                ctx.emit(Jmp(join.id))
                ctx.block = join
            else:
                self._emit_copy_at(elem, dst_i, src_i, 0, ctx)
            nxt = ctx.emit(BinOp("add", I32, ctx.emit(SlotLoad(i_slot, I32)), ctx.emit(ConstInt("1", I32)), I32))
            ctx.emit(SlotStore(i_slot, nxt))
            ctx.emit(Jmp(cond.id))
            ctx.block = done
        ctx.emit(Ret(ctx.emit(SlotLoad(dst_slot, PTR))))
        return name

    def ensure_copy_value(self, concrete: str) -> str:
        """`__copy_<T>(src) -> T` for an owned class or an enum (a heap pointer): null stays
        null; a class with a `copy` hook returns the hook's result; otherwise allocate a new
        object and copy the source's memory into it."""
        t = concrete.rstrip("?")
        name = f"__copy_{sanitize(t)}"
        if name in self.copy_helpers:
            return name
        self.copy_helpers[name] = name
        struct_name = self.struct_for_class_str(t)
        struct = self.flir.struct(struct_name)
        type_def, _ = self.struct_sources[struct_name]
        ptr_t = ptr_to(struct_name)
        ctx = self._new_helper(name, [("src", ptr_t)], ptr_t)
        func = ctx.func
        non_null = ctx.emit(BinOp("ne", PTR, ctx.emit(SlotLoad("src", ptr_t)), ctx.emit(ConstNull()), BOOL))
        work = func.new_block()
        nul = func.new_block()
        ctx.emit(Br(non_null, work.id, nul.id))
        ctx.block = nul
        ctx.emit(Ret(ctx.emit(ConstNull())))
        ctx.block = work
        # (A class with a `copy` hook: copy_into writes the hook's result into the new object.)
        into = self.ensure_copy_into(struct_name)
        new = self.rt_call("fs_rt_alloc_zeroed", [ctx.emit(ConstInt(str(struct.size), I64))], ptr_t, ctx)
        ctx.emit(Call(into, [new, ctx.emit(SlotLoad("src", ptr_t))], VOID))
        ctx.emit(Ret(new))
        return name

    def ensure_copy_into(self, struct_name: str) -> str:
        """`__copy_into_<S>(dst, src)`: copy the memory of one class or enum value to other
        memory, each field through its own copy; a class with a `copy` hook gets the hook's
        result instead of the derived field-wise copy."""
        name = f"__copy_into_{struct_name}"
        if name in self.copy_helpers:
            return name
        self.copy_helpers[name] = name
        type_def, type_map = self.struct_sources[struct_name]
        struct = self.flir.struct(struct_name)
        ctx = self._new_helper(name, [("dst", PTR), ("src", PTR)], VOID)
        func = ctx.func

        def dst() -> FValue:
            return ctx.emit(SlotLoad("dst", PTR))

        def src() -> FValue:
            return ctx.emit(SlotLoad("src", PTR))

        if type_def.kind == "enum":
            _, tag_ftype, tag_offset = struct.field("tag")
            ctx.emit(Store(tag_ftype, dst(), tag_offset, ctx.emit(Load(tag_ftype, src(), tag_offset))))
            for tag_index, variant in enumerate(type_def.variants):
                if not variant.payload:
                    continue
                tag_val = ctx.emit(Load(tag_ftype, src(), tag_offset))
                is_variant = ctx.emit(BinOp("eq", tag_ftype, tag_val, ctx.emit(ConstInt(str(tag_index), tag_ftype)), BOOL))
                variant_block = func.new_block()
                next_block = func.new_block()
                ctx.emit(Br(is_variant, variant_block.id, next_block.id))
                ctx.block = variant_block
                layout = {fname: (ft, off) for fname, ft, off in struct.variant_layouts[variant.name]}
                for fname, ftype in variant.payload:
                    _ft, offset = layout[fname]
                    concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
                    if concrete.rstrip("?").endswith("[]"):
                        raise LoweringRejection(f"cannot copy array payload '{fname}' of enum {type_def.name}: its length is not recorded")
                    self._emit_copy_at(concrete, dst(), src(), offset, ctx)
                ctx.emit(Jmp(next_block.id))
                ctx.block = next_block
            ctx.emit(Ret())
            return name

        concrete_self = self._concrete_of_struct(struct_name)
        if type_def.copy_hook:
            # A class with a hook is never trivially copyable: its by-value result goes straight
            # to `dst` (the hook's `__sret`).
            hook = self._hook_call_name(concrete_self, "copy")
            call = Call(hook, [dst(), src()], ptr_to(struct_name))
            call.metadata["sret"] = True
            ctx.emit(call)
            ctx.emit(Ret())
            return name

        owns = type_def.array_length_fields  # `@owns_elements` array field -> its length field
        for fname, ftype in self.class_fields_full(type_def):
            embedded = self._embedded_layout(struct_name, fname)
            if embedded is not None:
                # An embedded class value: copy the flag, and the value through its own
                # copy_into (its `copy` hook, if it has one) when present.
                child, offset, flag_off = embedded
                present = ctx.emit(Load(BOOL, src(), flag_off))
                ctx.emit(Store(BOOL, dst(), flag_off, present))
                copy_block = func.new_block()
                join = func.new_block()
                ctx.emit(Br(present, copy_block.id, join.id))
                ctx.block = copy_block
                ctx.emit(Call(
                    self.ensure_copy_into(child),
                    [self._raw_addr_at(dst(), offset, ctx), self._raw_addr_at(src(), offset, ctx)],
                    VOID,
                ))
                ctx.emit(Jmp(join.id))
                ctx.block = join
                continue
            concrete = self.subst(self.render_concrete(ftype, type_map), type_map)
            _, lowered_ftype, offset = struct.field(fname)
            length = capacity = None
            if concrete.rstrip("?").endswith("[]"):
                if fname not in owns:
                    raise LoweringRejection(f"cannot copy array field '{fname}' of class {type_def.name}: its length is not recorded")
                _, len_ftype, len_offset = struct.field(owns[fname])
                length = ctx.emit(Load(len_ftype, src(), len_offset))
                capacity = length
                # An `@owns_elements` list keeps spare room after its live elements, tracked
                # by a sibling int32 `_cap` field (std.collections.ArrayList): keep it.
                cap_field = next((f for f in struct.fields if f[0] == "_cap" and f[1] == I32), None)
                if cap_field is not None:
                    capacity = ctx.emit(Load(I32, src(), cap_field[2]))
            self._emit_copy_at(concrete, dst(), src(), offset, ctx, length, capacity)
        ctx.emit(Ret())
        return name

    def _copy_value(self, concrete: str, value: FValue, ctx: "_FuncCtx") -> FValue:
        """A deep copy of `value` (of the non-array type `concrete`)."""
        t = concrete.rstrip("?")
        kind = self._copy_kind(t)
        if kind == "generator":
            raise LoweringRejection(f"cannot copy a value of type {t}: it is move-only")
        if kind == "array":
            raise LoweringRejection(f"cannot copy an array of type {t} here: its length is not recorded")
        if self._bitwise_copy(t):
            return value
        lowered = self.lower_type_str(t, {})
        if kind == "string":
            return self._str_dup_guarded(value, ctx)
        if kind == "owned":
            # The copy is a fresh inline value (see "Inline class values"); null stays null.
            struct_name = self.struct_for_class_str(t)
            into = self.ensure_copy_into(struct_name)

            def work(v: FValue) -> FValue:
                dst = self._new_obj_slot(struct_name, ctx)
                ctx.emit(Call(into, [dst, v], VOID))
                return ctx.emit(SlotAddr(dst.instruction.name, struct_name))

            return self._when_non_null(value, lowered, ctx, work)
        if kind == "enum":
            return ctx.emit(Call(self.ensure_copy_value(t), [value], lowered))
        # An inline class (never has a hook): copy through slots.
        struct_name = self.struct_for_class_str(t)
        src_slot = ctx.temp("cpsrc")
        dst_slot = ctx.temp("cpdst")
        self.ensure_slot(src_slot, lowered, ctx)
        self.ensure_slot(dst_slot, lowered, ctx)
        ctx.emit(SlotStore(src_slot, value))
        dst_addr = ctx.emit(SlotAddr(dst_slot, struct_name))
        self.rt_call("fs_rt_zero_memory", [dst_addr, ctx.emit(ConstInt(str(lowered.size(self.flir)), I64))], VOID, ctx)
        ctx.emit(Call(self.ensure_copy_into(struct_name), [dst_addr, ctx.emit(SlotAddr(src_slot, struct_name))], VOID))
        return ctx.emit(SlotLoad(dst_slot, lowered))

    def lower_copy(self, inst: CopyInst, ctx: _FuncCtx) -> None:
        operand = inst.operands[0]
        value = self.val(operand, ctx)
        t = self.subst(self.fir_type_str_of(operand, ctx), ctx.type_map).rstrip("?")
        if self._copy_kind(t) == "array":
            length = self.val(inst.operands[1], ctx)
            copied = ctx.emit(Call(self.ensure_copy_array(t[:-2]), [value, length, length], PTR))
            ctx.call_lens[id(inst)] = length
            self.set_val(inst, copied, ctx)
            return
        self.set_val(inst, self._copy_value(t, value, ctx), ctx)

    def lower_drop(self, inst: DropInst, ctx: _FuncCtx) -> None:
        operand = inst.operands[0]
        type_str = self.subst(self.fir_type_str_of(operand, ctx), ctx.type_map)
        if type_str.startswith("generator<"):
            return  # generator frames live in stack slots
        if self.is_inline_class_str(type_str):
            return  # inline classes are stack values; nothing to free
        if not self._type_str_is_owned(type_str):
            # A primitive scalar (int8/../uint64/bool/char/float32/../128)
            # -- a stack value with nothing to free, same reasoning as the
            # is_inline_class_str check above but for built-in types
            # rather than an inline user class. Previously fell through
            # to the unconditional fs_rt_free() call below, which tried to
            # HeapFree() the raw bit pattern of a non-pointer value --
            # harmless by luck for a primitive T substituted into
            # generic code that always calls drop() on a value regardless
            # of its concrete category (e.g. HashMap<K,V>.set()'s `drop(key)`
            # on an overwrite, needed only when K is Owned), but a real
            # heap-corruption bug for any nonzero primitive value. No
            # existing caller hit this before HashMap<K,V> -- every prior
            # drop() call site (explicit user code, or preprocessor-inserted
            # scope-exit drops) only ever targeted a value already known
            # Owned.
            return
        value = self.val(operand, ctx)
        class_struct = self._class_struct_of(operand, ctx)
        interior = self._interior_source(operand, ctx)
        if class_struct is not None and interior is not None:
            # An embedded field's value: drop it in place and mark the field absent.
            if self._struct_needs_destructor(class_struct):
                ctx.emit(Call(self.ensure_drop_in_place(class_struct), [value], VOID))
            self._clear_moved_out(operand, ctx)
            return
        if class_struct is not None and not self._fir_heap_origin(operand, ctx):
            # An inline value (a local, a by-value parameter, a temporary): drop it in place.
            if self._struct_needs_destructor(class_struct):
                ctx.emit(Call(self.ensure_drop_in_place(class_struct), [value], VOID))
            return
        base = type_str.split("<")[0]
        # As in _emit_free_value: "ArrayList<bool>[]" is a buffer.
        td = None if type_str.endswith("[]") else self.typedefs.get(base)
        if td is not None and not self._is_inline_str(type_str):
            struct_name = self.struct_for_class_str(type_str, ctx.type_map)
            if self._struct_needs_destructor(struct_name):
                ctx.emit(Call(self._ensure_destructor_for(struct_name), [value], VOID))
                return
        if type_str.endswith("[]"):
            cell = self._elem_cell(type_str[:-2], ctx.type_map)
            length = self._array_length_value(operand, ctx) if cell is not None else None
            if cell is not None and length is not None:
                # An array of known length owns its class elements: drop each present one in
                # place before the buffer (see "Inline cells"). A buffer reached through a field
                # (an `@owns_elements` list's old storage after growth) is released shallow.
                child, _cell, stride, flag_off = cell
                buf_slot = ctx.temp("dropbuf")
                self.ensure_slot(buf_slot, PTR, ctx)
                ctx.emit(SlotStore(buf_slot, value))
                self._drop_cells(ctx.emit(SlotLoad(buf_slot, PTR)), length, child, stride, flag_off, ctx)
                value = ctx.emit(SlotLoad(buf_slot, PTR))
        self.rt_call("fs_rt_free", [value], VOID, ctx)

    # -- calls ----------------------------------------------------------------

    _INTRINSIC_MAP = {
        "stdout": ("fs_rt_stdout", VOID),
        "process_argc": ("fs_rt_argc", I32),
        "process_argv_at": ("fs_rt_argv_at", None),
        "str_length": ("fs_rt_str_length", I32),
        "str_char_at": ("fs_rt_str_char_at", None),
        "str_char_code_at": ("fs_rt_str_char_code_at", I8),
        "str_at": ("fs_rt_str_at", I8),
        "str_index_of": ("fs_rt_str_index_of", I32),
        "str_slice": ("fs_rt_str_slice", None),
        "syscall_open": ("fs_rt_syscall_open", "SyscallResult"),
        "syscall_read": ("fs_rt_syscall_read", "SyscallResult"),
        "syscall_write": ("fs_rt_syscall_write", "SyscallResult"),
        "syscall_close": ("fs_rt_syscall_close", "SyscallResult"),
        "syscall_remove": ("fs_rt_syscall_remove", "SyscallResult"),
        "syscall_rename": ("fs_rt_syscall_rename", "SyscallResult"),
        "syscall_move": ("fs_rt_syscall_move", "SyscallResult"),
        "syscall_exit": ("fs_rt_syscall_exit", VOID),
    }

    # fir intrinsic -> (symbol, return type, param types) for the current
    # target platform. Only Windows is implemented today (see
    # firescript/targets.py); a second platform would need this table
    # selected per-target instead of hardcoded to platforms.windows.
    _WIN_EXTERNS = WINDOWS_RUNTIME_EXTERNS

    # --memcheck: heap intrinsics and the std/internal/memcheck/ functions they become.
    _MEMCHECK_HEAP_CALLS = {
        "win_heap_alloc": "rt_mc_heap_alloc",
        "win_heap_free": "rt_mc_heap_free",
    }

    _MEM_OPS = {
        "mem_load_u8": (U8, "load"),
        "mem_store_u8": (U8, "store"),
        "mem_load_u64": (U64, "load"),
        "mem_store_u64": (U64, "store"),
    }

    def _lower_lowlevel_intrinsic(self, inst: CallInst, name: str, args: list[FValue], ctx: _FuncCtx) -> bool:
        """Lower mem_*/win_*/state primitives. Returns True when handled."""
        if name in self._MEM_OPS:
            value_type, kind = self._MEM_OPS[name]
            addr = ctx.emit(Cvt(args[0], U64, PTR))
            if kind == "load":
                self.set_val(inst, ctx.emit(Load(value_type, addr, 0)), ctx)
            else:
                ctx.emit(Store(value_type, addr, 0, args[1]))
            return True
        if name == "mem_copy":
            dst = ctx.emit(Cvt(args[0], U64, PTR))
            src = ctx.emit(Cvt(args[1], U64, PTR))
            self.rt_call("fs_rt_mem_copy", [dst, src, args[2]], VOID, ctx)
            return True
        if name == "f64_bits":
            # Bit-pattern reinterpretation; primitive (C: union punning,
            # asm: movq xmm -> gpr).
            self.set_val(inst, self.rt_call("fs_rt_f64_bits", [args[0]], U64, ctx), ctx)
            return True
        if name == "f128_lo":
            # f128_lo(x: float128) -> uint64: load LO qword (bytes 0..7).
            # x is passed by pointer (struct); load offset 0 as u64.
            ensure_f128_struct(self.flir)
            x = args[0]  # struct value (f128)
            # Spill to a temp slot, take its address, load offset 0.
            spill = ctx.temp("f128lo")
            self.ensure_slot(spill, F128, ctx)
            ctx.emit(SlotStore(spill, x))
            base = ctx.emit(SlotAddr(spill, F128_STRUCT_NAME))
            self.set_val(inst, ctx.emit(Load(U64, base, 0)), ctx)
            return True
        if name == "f128_hi":
            # f128_hi(x: float128) -> uint64: load HI qword (bytes 8..15).
            ensure_f128_struct(self.flir)
            x = args[0]
            spill = ctx.temp("f128hi")
            self.ensure_slot(spill, F128, ctx)
            ctx.emit(SlotStore(spill, x))
            base = ctx.emit(SlotAddr(spill, F128_STRUCT_NAME))
            self.set_val(inst, ctx.emit(Load(U64, base, 8)), ctx)
            return True
        if name == "f128_from_halves":
            # f128_from_halves(lo: uint64, hi: uint64) -> float128.
            ensure_f128_struct(self.flir)
            lo_val = args[0]
            hi_val = args[1]
            spill = ctx.temp("f128fh")
            self.ensure_slot(spill, F128, ctx)
            base = ctx.emit(SlotAddr(spill, F128_STRUCT_NAME))
            ctx.emit(Store(U64, base, 0, lo_val))
            ctx.emit(Store(U64, base, 8, hi_val))
            self.set_val(inst, ctx.emit(SlotLoad(spill, F128)), ctx)
            return True
        if name == "str_to_addr":
            self.set_val(inst, ctx.emit(Cvt(args[0], ptr_to("i8"), U64)), ctx)
            return True
        if name == "addr_to_str":
            self.set_val(inst, ctx.emit(Cvt(args[0], U64, ptr_to("i8"))), ctx)
            return True
        if name == "runtime_state_get":
            self._ensure_state_cell()
            self.set_val(inst, ctx.emit(GlobalLoad("__fs_runtime_state", U64)), ctx)
            return True
        if name == "runtime_state_set":
            self._ensure_state_cell()
            ctx.emit(GlobalStore("__fs_runtime_state", args[0]))
            return True
        if name in self._WIN_EXTERNS:
            symbol, ret_type, param_types = self._WIN_EXTERNS[name]
            converted = []
            for arg, ptype in zip(args, param_types):
                from_type = arg.value_type if arg.value_type is not None else ptype
                converted.append(self._cvt_to(arg, from_type, ptype, ctx))
            replacement = self._MEMCHECK_HEAP_CALLS.get(name) if self.memcheck else None
            if replacement and ctx.func.name not in self._MEMCHECK_HEAP_CALLS.values():
                symbol = self.request_function(replacement, [])
            else:
                self.flir.externs.setdefault(symbol, ("kernel32.dll", ret_type, param_types))
            result = ctx.emit(Call(symbol, converted, ret_type))
            if result is not None:
                self.set_val(inst, result, ctx)
            return True
        return False

    def _ensure_ret_len_cell(self) -> None:
        if not any(n == "__fs_ret_len" for n, _ in self.flir.mutable_globals):
            self.flir.mutable_globals.append(("__fs_ret_len", I32))

    def _ensure_state_cell(self) -> None:
        if not any(n == "__fs_runtime_state" for n, _ in self.flir.mutable_globals):
            self.flir.mutable_globals.append(("__fs_runtime_state", U64))

    def rt_call(self, name: str, args: list[FValue], ret_type: FLIRType, ctx: _FuncCtx) -> Optional[FValue]:
        """Call a runtime entry point, preferring the firescript-implemented
        version (one of the std/internal/*.fire files) when present in the
        module.

        The registry (flir/runtime_abi.py) is the source of truth for
        non-pointer return types -- callers must not disagree with it, so
        we trust the registry over an ad hoc `ret_type` argument. Pointer
        returns are the one exception: fs_rt_alloc_zeroed is a generic raw
        allocator whose result is legitimately reinterpreted as ptr<S> for
        whatever S the caller is allocating, so `ret_type` wins there.
        """
        sig = runtime_signature(name)
        effective_ret = ret_type
        if sig is not None and sig.ret.kind != "ptr":
            effective_ret = sig.ret
        if name in self.fir_funcs:
            lowered = self.request_function(name, [])
            return ctx.emit(Call(lowered, args, effective_ret))
        return ctx.emit(Call(name, args, effective_ret))

    def lower_call(self, inst: CallInst, ctx: _FuncCtx) -> None:
        name = inst.function_ref
        args = [self.val(op, ctx) for op in inst.operands]

        if self._lower_lowlevel_intrinsic(inst, name, args, ctx):
            return

        if name == "free_shallow":
            # ast_to_fir.py's _convert_super_call releases the base-class temporary of a
            # `super(...)` call after moving its fields onto `this`. A constructor result is
            # always an inline value (a by-value struct, or the address of a slot), so there
            # is nothing to free.
            return
        if name in self._INTRINSIC_MAP:
            rt_name, ret = self._INTRINSIC_MAP[name]
            if ret is None:
                ret_type = ptr_to("i8")
            elif ret == "SyscallResult":
                struct_name = self.ensure_struct("SyscallResult", [])
                ret_type = struct_type(struct_name)
            else:
                ret_type = ret
            result = self.rt_call(rt_name, args, ret_type, ctx)
            if (
                result is not None
                and isinstance(ret, FLIRType)
                and result.value_type != ret_type
                and result.value_type.kind in _INT_KIND_NAMES
                and ret_type.kind in _INT_KIND_NAMES
            ):
                # The runtime registry's return type wins inside rt_call (so
                # fs_rt_str_char_code_at yields u8), but the intrinsic's own
                # type is what its consumer declared (a `char` is an i8).
                result = self._cvt_to(result, result.value_type, ret_type, ctx)
            if result is not None:
                self.set_val(inst, result, ctx)
            return

        if name == "array_length":
            length = self._array_length_value(inst.operands[0], ctx)
            if length is None:
                raise LoweringRejection("array_length on array of unknown size")
            self.set_val(inst, length, ctx)
            return

        if name == "fs_rt_hash":
            type_args = [self.subst(t, ctx.type_map) for t in inst.metadata.get("type_args", [])]
            self.set_val(inst, self._lower_hash_value(type_args[0], args[0], ctx), ctx)
            return

        # User function (possibly generic).
        type_args = [self.subst(t, ctx.type_map) for t in inst.metadata.get("type_args", [])]
        lowered_name = self.request_function(name, type_args)
        callee = self.fir_funcs[name]
        callee_map = dict(zip(callee.generic_params, type_args))
        args, writebacks = self._by_address_args(callee, args, callee_map, ctx)
        final_args = self._call_args_with_lengths(
            callee, inst, args, bool(type_args), ctx, callee_map
        )
        ret_type = VOID
        if inst.result_type is not None:
            ret_map = dict(zip(callee.generic_params, type_args))
            ret_type = self.lower_type(callee.return_type, ret_map) if callee.return_type else VOID
        result = self._emit_user_call(callee, callee_map, lowered_name, final_args, ret_type, ctx)
        self._emit_writebacks(writebacks, ctx)
        if result is not None:
            self.set_val(inst, result, ctx)
            if isinstance(callee.return_type, ArrayType) and not callee.is_generator:
                # The callee published the array's length just before returning.
                self._ensure_ret_len_cell()
                ctx.call_lens[id(inst)] = ctx.emit(GlobalLoad("__fs_ret_len", I32))

    def _call_args_with_lengths(
        self,
        callee: FIRFunction,
        inst: Instruction,
        args: list[FValue],
        is_generic_call: bool,
        ctx: _FuncCtx,
        callee_type_map: Optional[dict[str, str]] = None,
    ) -> list[FValue]:
        """Insert implicit array-length arguments (legacy ABI). Generator
        frames use a separate calling convention and never take these."""
        if callee.is_generator:
            return args
        final: list[FValue] = []
        for (pname, ptype), arg_fir, arg in zip(callee.params, inst.operands, args):
            final.append(arg)
            if isinstance(ptype, ArrayType) or self._generic_array_param_elem(ptype, callee_type_map or {}) is not None:
                length = self._array_length_value(arg_fir, ctx)
                if length is None:
                    length = ctx.emit(ConstInt("0", I32))
                final.append(length)
        # Trailing args beyond declared params (shouldn't happen) pass through.
        if len(args) > len(callee.params):
            final.extend(args[len(callee.params):])
        return final

    def lower_method_call(self, inst: MethodCallInst, ctx: _FuncCtx) -> None:
        receiver_fir = inst.operands[0]
        receiver_type = self.subst(self.fir_type_str_of(receiver_fir, ctx), ctx.type_map)
        base = receiver_type.split("<")[0]
        type_args: list[str] = []
        if "<" in receiver_type and receiver_type.endswith(">"):
            type_args = self._split_type_args(receiver_type.split("<", 1)[1][:-1])
        elif base in self.typedefs and self.typedefs[base].generic_params:
            # Bare class name, no explicit type args in the receiver's own
            # static type string -- this is `this` inside another method of
            # the SAME generic class (e.g. HashMap<K,V>.set() calling its
            # own _probe()): a receiver parameter's declared type is just
            # the bare class name (see declarations.py's synthetic-receiver
            # injection), never "ClassName<Args>", so the receiver's
            # implicit type args have to come from the CURRENTLY-lowering
            # instantiation's own type_map instead of the receiver's type
            # string. Every existing generic class's methods only ever
            # called *other* objects' methods (never their own), so this
            # case was previously unreached.
            type_args = [ctx.type_map.get(p, p) for p in self.typedefs[base].generic_params]

        fir_name = f"{base}.{inst.method}"
        if inst.method == "equals" and len(inst.operands) == 2 and fir_name not in self.fir_funcs:
            # `Equatable.equals` of a built-in value type or an enum is `==` (lib.eq.1).
            eq = self._lower_eq_value(
                receiver_type, self.val(inst.operands[0], ctx), self.val(inst.operands[1], ctx), ctx
            )
            self.set_val(inst, eq, ctx)
            return
        if inst.method == "hash" and len(inst.operands) == 1 and fir_name not in self.fir_funcs:
            # `Hashable.hash` of a built-in value type or an enum (lib.eq.2).
            self.set_val(inst, self._lower_hash_value(receiver_type, self.val(inst.operands[0], ctx), ctx), ctx)
            return
        if fir_name not in self.fir_funcs:
            raise LoweringError(f"unknown method {fir_name}")
        lowered_name = self.request_function(fir_name, type_args)

        callee = self.fir_funcs[fir_name]
        args = [self.val(op, ctx) for op in inst.operands]
        args, writebacks = self._by_address_args(callee, args, dict(zip(callee.generic_params, type_args)), ctx)
        ret_type = VOID
        if inst.result_type is not None:
            ret_map = dict(zip(callee.generic_params, type_args))
            ret_type = self.lower_type(callee.return_type, ret_map) if callee.return_type else VOID
        callee_map = dict(zip(callee.generic_params, type_args))
        result = self._emit_user_call(callee, callee_map, lowered_name, args, ret_type, ctx)
        self._emit_writebacks(writebacks, ctx)
        if result is not None:
            self.set_val(inst, result, ctx)

    def _emit_user_call(
        self, callee: FIRFunction, callee_map: dict[str, str], lowered_name: str,
        args: list[FValue], ret_type: FLIRType, ctx: _FuncCtx,
    ) -> Optional[FValue]:
        """Call a lowered firescript function; a by-value class result gets a fresh temporary
        slot of the caller's as its destination (`__sret`)."""
        sret = self._sret_struct(callee, callee_map)
        if sret is None:
            return ctx.emit(Call(lowered_name, args, ret_type))
        dst = self._new_obj_slot(sret, ctx)
        call = Call(lowered_name, [dst] + list(args), ptr_to(sret))
        call.metadata["sret"] = True
        return ctx.emit(call)

    # ------------------------------------------------------------------
    # Generators
    # ------------------------------------------------------------------

    def gen_frame_name(self, lowered_name: str) -> str:
        return f"__gen_{lowered_name}"

    def lower_generator(self, fir_func: FIRFunction, type_map: dict[str, str], lowered_name: str) -> None:
        """Build the frame struct, init function, and next function."""
        if lowered_name in self.generators_lowered:
            return
        self.generators_lowered.add(lowered_name)
        self._cur_type_map = type_map

        frame_name = self.gen_frame_name(lowered_name)
        frame = FLIRStruct(frame_name, kind="generator_frame")
        self.flir.add_struct(frame)
        frame.add_field("_state", I32, self.flir)
        param_types: list[tuple[str, FLIRType]] = []
        # A by-value class parameter or class local lives inline in the frame with a presence
        # flag (see "Inline cells"); a borrowed parameter and a `borrowed_view` local keep the
        # address they were given.
        frame_class_vars: dict[str, str] = {}
        modes = list(fir_func.param_modes or [])

        def add_class_var(vname: str, child: str) -> None:
            frame.add_field(vname, struct_type(child), self.flir)
            frame.add_field(self._flag_name(vname), BOOL, self.flir)
            frame_class_vars[vname] = child

        for i, (pname, ptype) in enumerate(fir_func.params):
            lowered = self.lower_type(ptype, type_map)
            child = self._class_ptr_struct(lowered)
            if child is not None and (i >= len(modes) or modes[i] == "own"):
                add_class_var(pname, child)
            else:
                frame.add_field(pname, lowered, self.flir)
            param_types.append((pname, lowered))
        # Collect locals from DeclareLocal instructions.
        local_decls: list[tuple[str, FLIRType]] = []
        for block in fir_func.blocks:
            for inst in block.instructions:
                if isinstance(inst, DeclareLocalInst):
                    nested = self._declared_generator(inst)
                    if nested is not None:
                        # A generator consumed inside this one (`for x in
                        # inner()`): its frame and out-value slot live
                        # embedded in this frame, so they persist across
                        # resumes. Initialized by its own __init call when
                        # the DeclareLocal runs, not zero-filled here.
                        _nested_name, nested_frame, nested_out = self._nested_generator_layout(nested)
                        frame.add_field(inst.name, struct_type(nested_frame), self.flir)
                        frame.add_field(f"{inst.name}__out", nested_out, self.flir)
                        continue
                    lowered = self.lower_type(inst.var_type, type_map)
                    child = self._class_ptr_struct(lowered)
                    if child is not None and not inst.metadata.get("borrowed_view"):
                        if not any(f[0] == inst.name for f in frame.fields):
                            add_class_var(inst.name, child)
                            local_decls.append((inst.name, lowered))
                        continue
                    frame.add_field(inst.name, lowered, self.flir)
                    local_decls.append((inst.name, lowered))
        frame.finalize()

        yield_type = fir_func.metadata.get("yield_type", "int32")
        out_type = self._gen_out_type(yield_type, type_map)

        # -- init function: fills the frame ------------------------------
        init = FLIRFunction(
            f"{lowered_name}__init",
            [("frame", ptr_to(frame_name))] + param_types,
            VOID,
        )
        self.flir.add_function(init)
        ictx = _FuncCtx(init, type_map)
        ictx.block = init.new_block()
        ictx.slot_types["frame"] = ptr_to(frame_name)
        for pname, ptype in param_types:
            ictx.slot_types[pname] = ptype
        frame_ptr = ictx.emit(SlotLoad("frame", ptr_to(frame_name)))
        _, _, state_off = frame.field("_state")
        ictx.emit(Store(I32, frame_ptr, state_off, ictx.emit(ConstInt("0", I32))))
        for pname, ptype in param_types:
            _, ftype, offset = frame.field(pname)
            value = ictx.emit(SlotLoad(pname, ptype))
            fp = ictx.emit(SlotLoad("frame", ptr_to(frame_name)))
            if pname in frame_class_vars:
                # The caller's value (a slot it handed over) moves into the frame.
                flag_off = frame.field(self._flag_name(pname))[2]
                self._store_inline_at(fp, offset, flag_off, frame_class_vars[pname], None, value, ictx, drop_old=False)
                continue
            ictx.emit(Store(ftype, fp, offset, value))
        for lname, ltype in local_decls:
            if lname in frame_class_vars:
                fp = ictx.emit(SlotLoad("frame", ptr_to(frame_name)))
                flag_off = frame.field(self._flag_name(lname))[2]
                ictx.emit(Store(BOOL, fp, flag_off, ictx.emit(ConstBool(False))))
                continue
            zero = self._zero_value(ltype, ictx)
            if zero is not None:
                _, ftype, offset = frame.field(lname)
                fp = ictx.emit(SlotLoad("frame", ptr_to(frame_name)))
                ictx.emit(Store(ftype, fp, offset, zero))
        ictx.emit(Ret())

        # -- next function: the state machine ------------------------------
        next_fn = FLIRFunction(
            f"{lowered_name}__next",
            [("frame", ptr_to(frame_name)), ("out", PTR)],
            BOOL,
        )
        self.flir.add_function(next_fn)
        nctx = _FuncCtx(next_fn, type_map)
        nctx.frame_struct = frame
        nctx.frame_class_vars = frame_class_vars
        nctx.frame_param = "frame"
        nctx.out_param = "out"
        nctx.slot_types["frame"] = ptr_to(frame_name)
        nctx.slot_types["out"] = PTR
        nctx.func.metadata["out_type"] = out_type

        dispatch = next_fn.new_block()
        # Pre-create body blocks.
        for fir_block in fir_func.blocks:
            block = next_fn.new_block()
            nctx.block_map[fir_block.id] = block

        # Lower the body; yields create resume blocks recorded in nctx.
        for fir_block in fir_func.blocks:
            nctx.block = nctx.block_map[fir_block.id]
            for inst in fir_block.instructions:
                self.lower_inst(inst, nctx)
            if fir_block.terminator is not None:
                self.lower_terminator(fir_block.terminator, nctx)

        # Dispatch block: state == -1 -> false; state == k -> resume_k; else body.
        nctx.block = dispatch
        frame_ptr = nctx.emit(SlotLoad("frame", ptr_to(frame_name)))
        _, _, state_off = frame.field("_state")
        state = nctx.emit(Load(I32, frame_ptr, state_off))
        done_block = next_fn.new_block()

        current = dispatch
        nctx.block = current
        minus_one = nctx.emit(ConstInt("-1", I32))
        is_done = nctx.emit(BinOp("eq", I32, state, minus_one, BOOL))
        first_body = nctx.block_map[fir_func.blocks[0].id]
        if nctx.resume_blocks:
            chain_block = next_fn.new_block()
            nctx.emit(Br(is_done, done_block.id, chain_block.id))
            nctx.block = chain_block
            for state_id, resume in enumerate(nctx.resume_blocks, start=1):
                frame_ptr2 = nctx.emit(SlotLoad("frame", ptr_to(frame_name)))
                state2 = nctx.emit(Load(I32, frame_ptr2, state_off))
                k = nctx.emit(ConstInt(str(state_id), I32))
                is_k = nctx.emit(BinOp("eq", I32, state2, k, BOOL))
                if state_id < len(nctx.resume_blocks):
                    next_chain = next_fn.new_block()
                    nctx.emit(Br(is_k, resume.id, next_chain.id))
                    nctx.block = next_chain
                else:
                    nctx.emit(Br(is_k, resume.id, first_body.id))
        else:
            nctx.emit(Br(is_done, done_block.id, first_body.id))

        nctx.block = done_block
        nctx.emit(Ret(nctx.emit(ConstBool(False))))

        # The dispatch block must be first; FLIRFunction blocks are in creation
        # order with dispatch created first, so this holds.

    @staticmethod
    def _declared_generator(decl: DeclareLocalInst) -> Optional[GenNewInst]:
        """The GenNew initializing this DeclareLocal, if it binds a
        generator instance."""
        if decl.operands and isinstance(decl.operands[0], FIRValue) and isinstance(
            decl.operands[0].instruction, GenNewInst
        ):
            return decl.operands[0].instruction
        return None

    def _nested_generator_layout(self, gen_new: GenNewInst) -> tuple[str, str, FLIRType]:
        """(lowered generator name, its frame struct name, its out-value
        type) for the generator a GenNew instantiates; lowers that generator
        first so its frame struct exists and is finalized."""
        gen_func = self.fir_funcs[gen_new.generator_ref]
        type_args = list(gen_new.metadata.get("type_args", []))
        lowered_name = self.request_function(gen_new.generator_ref, type_args)
        gen_type_map = dict(zip(gen_func.generic_params, type_args))
        yield_type = gen_func.metadata.get("yield_type", "int32")
        out_type = self._gen_out_type(yield_type, gen_type_map)
        return lowered_name, self.gen_frame_name(lowered_name), out_type

    def _gen_out_type(self, yield_type: str, type_map: dict[str, str]) -> FLIRType:
        """The type of a generator's out-value storage: a cell for a class value (see "Inline
        cells"), else the yielded type itself."""
        lowered = self.lower_type_str(self.subst(yield_type, type_map), type_map)
        cell = self._cell_info(lowered)
        if cell is not None:
            return struct_type(cell[1])
        return lowered

    def _out_cell(self, out_type: FLIRType) -> Optional[tuple[str, int]]:
        """(class struct, flag offset) when a generator's out storage is a cell."""
        if out_type.kind != "struct" or not self.flir.has_struct(out_type.struct_name):
            return None
        cell = self.flir.struct(out_type.struct_name)
        if cell.kind != "cell":
            return None
        return cell.field("value")[1].struct_name, cell.field("has")[2]

    def _gen_field_addr(self, name: str, ctx: _FuncCtx) -> FValue:
        """Address of a nested generator's frame / out-value field inside the
        enclosing generator's frame (see lower_generator)."""
        frame_ptr = ctx.emit(SlotLoad(ctx.frame_param, PTR))
        _, _, offset = ctx.frame_struct.field(name)
        return ctx.emit(PtrAdd(frame_ptr, ctx.emit(ConstInt(str(offset), I64)), 1))

    def _gen_init_args(self, gen_new: GenNewInst, ctx: _FuncCtx) -> list[FValue]:
        """The generator's arguments: a by-value class argument is a slot its `__init` moves into
        the frame (a borrowed one stays the caller's). A heap object is taken out of its owner
        first, and a module-level variable is copied, so it keeps its value."""
        modes = list(getattr(self.fir_funcs.get(gen_new.generator_ref), "param_modes", None) or [])
        args: list[FValue] = []
        for i, op in enumerate(gen_new.operands):
            value = self.val(op, ctx)
            struct_name = self._class_struct_of(op, ctx)
            if (i >= len(modes) or modes[i] == "own") and struct_name is not None:
                if self._fir_heap_origin(op, ctx):
                    # The frame takes an inline value (its init moves the bytes in).
                    value = self._unbox(value, struct_name, ctx)
                elif self._is_global_cell_read(op, ctx):
                    value = self._copy_value(self._concrete_of_struct(struct_name), value, ctx)
            args.append(value)
        return args

    def lower_gen_new_local(self, decl: DeclareLocalInst, gen_new: GenNewInst, ctx: _FuncCtx) -> None:
        if ctx.frame_struct is not None:
            lowered_name, _frame_name, _out_type = self._nested_generator_layout(gen_new)
            ctx.gen_slots[decl.name] = lowered_name
            args = self._gen_init_args(gen_new, ctx)
            frame_addr = self._gen_field_addr(decl.name, ctx)
            ctx.emit(Call(f"{lowered_name}__init", [frame_addr] + args, VOID))
            self.set_val(gen_new, frame_addr, ctx)
            return
        fir_name = gen_new.generator_ref
        gen_func = self.fir_funcs[fir_name]
        # A generic generator function (e.g. `enumerate<T>`) carries its
        # inferred type arguments as metadata on the GenNewInst itself (see
        # ast_to_fir.py's generator-call construction) -- substitute the
        # yield type with *those*, not the calling function's own
        # ctx.type_map (generally unrelated: the caller usually isn't
        # generic at all). Using the wrong (or no) substitution here doesn't
        # error -- it silently mis-sizes/mis-offsets the out-value slot for
        # any yield type containing an unresolved type parameter, which
        # reads back as zero/garbage rather than crashing.
        type_args = list(gen_new.metadata.get("type_args", []))
        lowered_name = self.request_function(fir_name, type_args)
        frame_name = self.gen_frame_name(lowered_name)
        gen_type_map = dict(zip(gen_func.generic_params, type_args))

        slot = decl.name
        ctx.slot_types[slot] = struct_type(frame_name)
        ctx.emit(SlotDecl(slot, struct_type(frame_name)))
        ctx.gen_slots[slot] = lowered_name

        out_slot = f"{slot}__out"
        yield_type = gen_func.metadata.get("yield_type", "int32")
        out_type = self._gen_out_type(yield_type, gen_type_map)
        ctx.slot_types[out_slot] = out_type
        ctx.emit(SlotDecl(out_slot, out_type))

        args = self._gen_init_args(gen_new, ctx)
        frame_addr = ctx.emit(SlotAddr(slot, frame_name))
        ctx.emit(Call(f"{lowered_name}__init", [frame_addr] + args, VOID))
        self.set_val(gen_new, frame_addr, ctx)

    def _gen_slot_of(self, value: Value, ctx: _FuncCtx) -> str:
        if isinstance(value, FIRValue):
            inst = value.instruction
            if isinstance(inst, LoadVarInst) and inst.name in ctx.gen_slots:
                return inst.name
            if isinstance(inst, GenNewInst):
                # find the slot that maps to this generator
                for slot in ctx.gen_slots:
                    return slot
        raise LoweringError("generator operand is not a generator local")

    def lower_gen_next(self, inst: GenNextInst, ctx: _FuncCtx) -> None:
        slot = self._gen_slot_of(inst.operands[0], ctx)
        lowered_name = ctx.gen_slots[slot]
        frame_name = self.gen_frame_name(lowered_name)
        if ctx.frame_struct is not None:
            frame_addr = self._gen_field_addr(slot, ctx)
            out_addr = self._gen_field_addr(f"{slot}__out", ctx)
        else:
            frame_addr = ctx.emit(SlotAddr(slot, frame_name))
            out_addr = ctx.emit(SlotAddr(f"{slot}__out"))
        self.set_val(inst, ctx.emit(Call(f"{lowered_name}__next", [frame_addr, out_addr], BOOL)), ctx)

    def lower_gen_value(self, inst: GenValueInst, ctx: _FuncCtx) -> None:
        slot = self._gen_slot_of(inst.operands[0], ctx)
        out_slot = f"{slot}__out"
        if ctx.frame_struct is not None:
            _, out_type, offset = ctx.frame_struct.field(out_slot)
        else:
            out_type = ctx.slot_types[out_slot]
        out_cell = self._out_cell(out_type)
        if out_cell is not None:
            # A yielded class value sits in the out cell (lower_yield); the consumer takes it.
            if ctx.frame_struct is not None:
                cell_addr = self._gen_field_addr(out_slot, ctx)
            else:
                cell_addr = ctx.emit(SlotAddr(out_slot))
            self.set_val(inst, self._take_cell(cell_addr, out_cell[0], out_cell[1], ctx), ctx)
            return
        if ctx.frame_struct is not None:
            frame_ptr = ctx.emit(SlotLoad(ctx.frame_param, PTR))
            value = ctx.emit(Load(out_type, frame_ptr, offset))
        else:
            value = ctx.emit(SlotLoad(out_slot, out_type))
        self.set_val(inst, value, ctx)

    def lower_yield(self, inst: YieldInst, ctx: _FuncCtx) -> None:
        if ctx.frame_struct is None:
            raise LoweringError("yield outside generator")
        value = self.val(inst.operands[0], ctx)
        out_type = ctx.func.metadata["out_type"]
        out_ptr = ctx.emit(SlotLoad("out", PTR))
        out_cell = self._out_cell(out_type)
        if out_cell is not None:
            # A class value moves into the consumer's out cell (see "Inline cells").
            child, flag_off = out_cell
            self._store_inline_at(out_ptr, 0, flag_off, child, inst.operands[0], value, ctx, drop_old=False)
        else:
            ctx.emit(Store(out_type, out_ptr, 0, value))
        ctx.yield_counter += 1
        frame_ptr = ctx.emit(SlotLoad("frame", PTR))
        _, _, state_off = ctx.frame_struct.field("_state")
        ctx.emit(Store(I32, frame_ptr, state_off, ctx.emit(ConstInt(str(ctx.yield_counter), I32))))
        ctx.emit(Ret(ctx.emit(ConstBool(True))))
        resume = ctx.func.new_block()
        ctx.resume_blocks.append(resume)
        ctx.block = resume

    def _gen_exhaust(self, ctx: _FuncCtx) -> None:
        frame_ptr = ctx.emit(SlotLoad("frame", PTR))
        _, _, state_off = ctx.frame_struct.field("_state")
        ctx.emit(Store(I32, frame_ptr, state_off, ctx.emit(ConstInt("-1", I32))))
        ctx.emit(Ret(ctx.emit(ConstBool(False))))
