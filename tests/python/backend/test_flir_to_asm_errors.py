"""Unit tests for firescript/codegen/x86_64/flir_to_asm.py branches that
are impractical (or, in a couple of documented cases, impossible without
tripping an unrelated known bug -- see comments below) to reach through a
full .fire -> compile pipeline. FLIR modules/functions/instructions are
built directly from flir.ir objects, mirroring
tests/python/flir/test_verifier_structure.py's "no builder helper"
pattern, then handed straight to FLIRToAsmBackend -- no compilation
pipeline, no execution of the resulting assembly."""
from __future__ import annotations

import os
import struct
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from flir.ir import (  # noqa: E402
    BOOL,
    BinOp,
    ConstBool,
    ConstFloat,
    ConstInt,
    F32,
    F128,
    F64,
    FInst,
    FLIRFunction,
    FLIRModule,
    FLIRStruct,
    GlobalAddr,
    I32,
    I64,
    ensure_f128_struct,
    struct_type,
    Ret,
    U64,
    VOID,
)
from backend.x86_64.assembler import assemble  # noqa: E402
from codegen.x86_64.flir_to_asm import AsmError, FLIRToAsmBackend  # noqa: E402
from support import float128_oracle as oracle  # noqa: E402


def test_mutable_global_emits_bss_section():
    """FLIRModule.mutable_globals is only ever populated by
    flir/lowering.py's _ensure_state_cell() (backing the
    runtime_state_get/runtime_state_set intrinsics, which the allocator in
    std/internal/alloc.fire uses). This builds such a module directly and
    checks _emit_mutable_globals()'s ".section .bss" + ".space" emission."""
    module = FLIRModule("test")
    module.mutable_globals.append(("__fs_runtime_state", U64))
    func = FLIRFunction("fs_main", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    block.add(Ret())
    asm = FLIRToAsmBackend(module).generate()
    t.require(".section .bss" in asm, asm)
    t.require("fsg_mut___fs_runtime_state:" in asm, asm)
    t.require(".space 8" in asm, asm)


def test_global_addr_takes_the_address_of_the_bss_cell():
    module = FLIRModule("test")
    cell = FLIRStruct("Cell")
    module.add_struct(cell)
    cell.add_field("value", I64, module)
    cell.add_field("has", BOOL, module)
    cell.finalize()
    module.mutable_globals.append(("cell", struct_type("Cell")))
    func = FLIRFunction("fs_main", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    block.add(GlobalAddr("cell", "Cell"))
    block.add(Ret())
    asm = FLIRToAsmBackend(module).generate()
    t.require("lea rax, [rip + fsg_mut_cell]" in asm, asm)
    t.require("fsg_mut_cell:\n    .space 16" in asm, asm)
    obj = assemble(asm)
    t.require_eq(obj.symbols["fsg_mut_cell"], ("bss", 0))


def test_struct_globals_are_sized_and_aligned_in_bss():
    """An f128 field makes the struct 16-byte aligned: its cell is padded to a multiple of 16
    from the section start, and every cell has its full struct size."""
    module = FLIRModule("test")
    ensure_f128_struct(module)
    wide = FLIRStruct("Wide")
    module.add_struct(wide)
    wide.add_field("v", F128, module)
    wide.add_field("has", BOOL, module)
    wide.finalize()
    module.mutable_globals.append(("flag", U64))
    module.mutable_globals.append(("wide", struct_type("Wide")))
    module.mutable_globals.append(("after", U64))
    func = FLIRFunction("fs_main", return_type=VOID)
    module.add_function(func)
    func.new_block().add(Ret())
    obj = assemble(FLIRToAsmBackend(module).generate())
    t.require_eq(obj.symbols["fsg_mut_flag"], ("bss", 0))
    t.require_eq(obj.symbols["fsg_mut_wide"], ("bss", 16))
    t.require_eq(obj.symbols["fsg_mut_after"], ("bss", 16 + wide.size))
    t.require_eq(obj.bss_size, 16 + wide.size + 8)


def test_f32_and_f64_globals_use_distinct_encoding_paths():
    """_emit_globals() has a dedicated branch for f32 globals (pack as a
    4-byte float, store in the low half of the qword slot) distinct from
    the f64/int/f128 branches. Each global's encoded data is asserted
    against an independently computed bit pattern."""
    module = FLIRModule("test")
    module.globals.append(("SCALE", F32, "1.5"))
    module.globals.append(("RATIO", F64, "2.5"))
    module.globals.append(("COUNT", I32, "42"))
    module.globals.append(("WIDE", F128, "1.5"))
    func = FLIRFunction("fs_main", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    block.add(Ret())
    asm = FLIRToAsmBackend(module).generate()
    f32_bits = struct.unpack("<I", struct.pack("<f", 1.5))[0]
    f64_bits = struct.unpack("<Q", struct.pack("<d", 2.5))[0]
    f128_lo, f128_hi = oracle.to_halves(oracle.parse("1.5"))
    t.require(f"fsg_SCALE:\n    .quad {f32_bits}\n" in asm, asm)
    t.require(f"fsg_RATIO:\n    .quad {f64_bits}\n" in asm, asm)
    t.require("fsg_COUNT:\n    .quad 42\n" in asm, asm)
    t.require(f"fsg_WIDE:\n    .align 16\n    .quad {f128_lo}\n    .quad {f128_hi}\n" in asm, asm)


def test_emit_inst_rejects_unknown_instruction_opcode():
    """_emit_inst()'s final `raise AsmError(...)` is a catch-all for an
    FInst subclass with no matching `isinstance` branch -- every real
    opcode flir/lowering.py can produce is handled, so this is purely
    defensive. Exercised directly with a throwaway FInst subclass."""

    class _BogusInst(FInst):
        opcode = "bogus"

        def format(self, resolve):
            return "bogus"

    module = FLIRModule("test")
    func = FLIRFunction("f", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    block.instructions.append(_BogusInst())
    block.instructions.append(Ret())
    try:
        FLIRToAsmBackend(module).generate()
        t.require(False, "expected AsmError")
    except AsmError as e:
        t.require("bogus" in str(e), str(e))


def test_emit_binop_rejects_unsupported_float_op():
    """_emit_binop()'s float path only supports add/sub/mul/div and the
    comparison ops; BinOp's `op` string isn't validated by the FLIR
    verifier, so an unsupported op (e.g. "xor" on floats, meaningless for
    IEEE floats) reaches the `raise AsmError(f"float binop {op}")`
    fallback."""
    module = FLIRModule("test")
    func = FLIRFunction("f", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    a = block.add(ConstFloat("1.0", F32))
    b = block.add(ConstFloat("2.0", F32))
    block.instructions.append(BinOp("xor", F32, a, b, F32))
    block.add(Ret())
    try:
        FLIRToAsmBackend(module).generate()
        t.require(False, "expected AsmError")
    except AsmError as e:
        t.require("float binop" in str(e), str(e))


def test_emit_binop_rejects_unsupported_int_op():
    """Same as above for the integer path: an op outside add/sub/mul/
    div/mod/and/or/the comparison set reaches the `raise AsmError(f"int
    binop {op}")` fallback."""
    module = FLIRModule("test")
    func = FLIRFunction("f", return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    a = block.add(ConstInt("1", I32))
    b = block.add(ConstInt("2", I32))
    block.instructions.append(BinOp("xor", I32, a, b, I32))
    block.add(Ret())
    try:
        FLIRToAsmBackend(module).generate()
        t.require(False, "expected AsmError")
    except AsmError as e:
        t.require("int binop" in str(e), str(e))


def test_stack_spilled_parameters_beyond_fourth():
    """_emit_function()'s parameter-spill loop has a >4-index branch
    (reads the 5th+ incoming argument from its Win64 stack slot at
    `[rbp + 16 + arg_index*8]` instead of an argument register) for both
    the integer and float parameter cases -- a free function with 5+
    parameters is straightforward via .fire source and is covered
    end-to-end elsewhere for the integer case; this isolates the *float*
    5th-parameter spill path directly, which is harder to force
    (mixed int/float parameter lists still consume only 4 total
    registers in this backend's simplified Win64-like convention)."""
    module = FLIRModule("test")
    params = [(f"p{i}", I32) for i in range(4)] + [("p4", F64)]
    func = FLIRFunction("many_params", params=params, return_type=VOID)
    module.add_function(func)
    block = func.new_block()
    block.add(Ret())
    asm = FLIRToAsmBackend(module).generate()
    # The 5th parameter (index 4, a float) must be read from its incoming
    # stack slot rather than a register.
    t.require("qword ptr [rbp + 48]" in asm, asm)
