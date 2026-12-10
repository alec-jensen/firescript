"""FIR module structure: modules, functions, type definitions, constants."""

from __future__ import annotations

from typing import Optional

from fir.ir_node import BasicBlock, ParamValue
from fir.ir_types import FIRType
from fir.ownership import OwnershipMap


class EnumVariantDef:
    """One variant of an enum type: a name plus its named payload fields.

    `payload` is empty for tag-only variants. Payload fields are named
    (declaration order preserved) so match arms can bind by field name;
    construction remains positional, in this same declaration order.
    """

    def __init__(self, name: str, payload: Optional[list[tuple[str, FIRType]]] = None):
        self.name = name
        self.payload = payload or []


class TypeDef:
    """A class or enum definition preserved at the FIR level."""

    def __init__(
        self,
        name: str,
        category: str = "owned",
        fields: Optional[list[tuple[str, FIRType]]] = None,
        generic_params: Optional[list[str]] = None,
        base: Optional[str] = None,
        kind: str = "class",
        variants: Optional[list[EnumVariantDef]] = None,
    ):
        self.name = name
        self.category = category  # "owned" | "inline"
        self.fields = fields or []
        self.generic_params = generic_params or []
        self.base = base  # name of the parent class, if any
        self.kind = kind  # "class" | "enum"
        self.variants = variants or []  # only meaningful when kind == "enum"
        # unsized array field name -> name of the int32 field holding its
        # element count (from @owns_elements); used for bounds checks.
        self.array_length_fields: dict[str, str] = {}
        # The class's decorators (`@owns_elements(...)`), as parsed: {"name", "positional", ...}.
        self.decorators: list[dict] = []
        # The class itself declares a `copy(&this) -> Self` / `drop(&mut this)` hook (not
        # inherited; the hook methods are `<name>.copy` / `<name>.drop`).
        self.copy_hook = False
        self.drop_hook = False
        # The class is declared `unique` (move-only; its subclasses inherit it).
        self.unique = False
        # The class is used as a nullable type somewhere, so it is always heap-allocated
        # (see ownership_kind.OwnershipKinds.nullable_classes).
        self.nullable_used = False


class GlobalConstant:
    """A module-level constant with a literal initializer."""

    def __init__(self, name: str, const_type: FIRType, literal_text: str):
        self.name = name
        self.const_type = const_type
        self.literal_text = literal_text


class GlobalVariable:
    """A module-level mutable variable (static storage, zero-initialized).

    Written by ordinary StoreVar and read by LoadVar using its own name, from
    any function (see ast_to_fir.py's module-level variable promotion). The
    entry function's prologue/top-level code stores its initial value; an
    owned value held here is never implicitly dropped.
    """

    def __init__(self, name: str, var_type: FIRType):
        self.name = name
        self.var_type = var_type


class FIRFunction:
    """A function (or method, or generator) in FIR form."""

    def __init__(
        self,
        name: str,
        params: Optional[list[tuple[str, FIRType]]] = None,
        return_type: Optional[FIRType] = None,
        generic_params: Optional[list[str]] = None,
        param_modes: Optional[list[str]] = None,
        is_generator: bool = False,
    ):
        self.name = name
        self.params = params or []
        # Per-parameter passing mode: "own" | "borrow" | "borrow_mut"
        self.param_modes = param_modes or ["own"] * len(self.params)
        self.return_type = return_type
        self.generic_params = generic_params or []
        self.is_generator = is_generator
        self.blocks: list[BasicBlock] = []
        self.ownership = OwnershipMap()
        self.metadata: dict = {}
        self._block_counter = 0
        self._param_values: dict[str, ParamValue] = {
            p_name: ParamValue(p_name, p_type) for p_name, p_type in self.params
        }
        for p_name, _ in self.params:
            self.ownership.declare(p_name)

    def param_value(self, name: str) -> ParamValue:
        """The Value representing a parameter, usable as an operand."""
        return self._param_values[name]

    def new_block(self) -> BasicBlock:
        block = BasicBlock(f"L{self._block_counter}")
        self._block_counter += 1
        self.blocks.append(block)
        return block

    def validate(self) -> None:
        """Thin wrapper over the module-level Tier-1 verifier (fir/verifier.py).

        Kept so existing single-function callers/tests still work; wraps
        this function alone in a throwaway module.
        """
        wrapper = FIRModule("firescript")
        wrapper.functions = [self]
        wrapper.validate()


class FIRModule:
    """Top-level FIR container for one compiled program."""

    def __init__(self, name: str = "firescript"):
        self.name = name
        self.types: list[TypeDef] = []
        self.functions: list[FIRFunction] = []
        self.constants: list[GlobalConstant] = []
        self.global_vars: list[GlobalVariable] = []

    def add_type(self, type_def: TypeDef) -> TypeDef:
        self.types.append(type_def)
        return type_def

    def add_function(self, function: FIRFunction) -> FIRFunction:
        self.functions.append(function)
        return function

    def add_constant(self, constant: GlobalConstant) -> GlobalConstant:
        self.constants.append(constant)
        return constant

    def add_global_var(self, global_var: GlobalVariable) -> GlobalVariable:
        self.global_vars.append(global_var)
        return global_var

    def validate(self) -> None:
        """Thin wrapper over the Tier-1 verifier (fir/verifier.py)."""
        from fir.verifier import verify_fir_module

        verify_fir_module(self)
