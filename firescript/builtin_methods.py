"""Registry of `@builtin_method`-decorated firescript functions.

Stdlib authors add a built-in dot-method on a primitive receiver type
(`string`, `array`) by writing a plain firescript function under
`std/internal/` and tagging it with `@builtin_method(family, name, **flags)`.
This module scans that directory once per process, builds a lookup table
from (family, method name) to the backing function's signature, and is
consulted by `parser/type_system.py` (type-checking) and `ast_to_fir.py`
(FIR call emission) instead of hand-written per-method dispatch tables.

See docs/internal/development/builtin_methods.md for the authoring contract.
"""

from __future__ import annotations

import os
from typing import Optional

from enums import NodeTypes


class BuiltinMethodSpec:
    """One `@builtin_method` declaration. Immutable; compared and hashed by value.

    (A hand-written record rather than a dataclass: importing `dataclasses`
    costs more at compiler start-up than it saves here.)
    """

    _fields = (
        "receiver_family",     # "string" | "array" (open-ended)
        "method_name",
        "fir_name",            # backing function name, e.g. "fs_rt_str_upper"
        "type_params",         # () for string methods, ("T",) for array methods
        "public_param_types",  # non-receiver, non-length param types (may be "T")
        "public_param_modes",  # "own" | "borrow" | "borrow_mut", parallel to the above
        "receiver_mode",       # "own" | "borrow" | "borrow_mut"
        "return_type",         # may be "T" for a type-parameterized return
        "needs_length",        # auto-inject the array length as the 2nd argument
        "const_fold",          # eligible for a compile-time constant instead of a call
        "source_file",
    )
    __slots__ = _fields

    def __init__(
        self,
        receiver_family: str,
        method_name: str,
        fir_name: str,
        type_params: tuple[str, ...],
        public_param_types: tuple[str, ...],
        public_param_modes: tuple[str, ...],
        receiver_mode: str,
        return_type: str,
        needs_length: bool = False,
        const_fold: bool = False,
        source_file: str = "",
    ):
        values = (
            receiver_family, method_name, fir_name, type_params, public_param_types,
            public_param_modes, receiver_mode, return_type, needs_length, const_fold, source_file,
        )
        for name, value in zip(self._fields, values):
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError(f"cannot assign to field {name!r}")

    def __delattr__(self, name):
        raise AttributeError(f"cannot delete field {name!r}")

    def _astuple(self) -> tuple:
        return tuple(getattr(self, name) for name in self._fields)

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return self._astuple() == other._astuple()
        return NotImplemented

    def __hash__(self):
        return hash(self._astuple())

    def __repr__(self) -> str:
        body = ", ".join(f"{name}={getattr(self, name)!r}" for name in self._fields)
        return f"BuiltinMethodSpec({body})"

    # Pickled into the on-disk build cache (see build_cache.py).
    def __reduce__(self):
        return (BuiltinMethodSpec, self._astuple())


class BuiltinMethodRegistry:
    def __init__(self, by_family: Optional[dict[str, dict[str, BuiltinMethodSpec]]] = None):
        self.by_family: dict[str, dict[str, BuiltinMethodSpec]] = {} if by_family is None else by_family

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return self.by_family == other.by_family
        return NotImplemented

    __hash__ = None

    def __repr__(self) -> str:
        return f"BuiltinMethodRegistry(by_family={self.by_family!r})"

    def lookup(self, family: str, method_name: str) -> Optional[BuiltinMethodSpec]:
        return self.by_family.get(family, {}).get(method_name)

    def methods_for(self, family: str) -> dict[str, BuiltinMethodSpec]:
        return self.by_family.get(family, {})


class BuiltinMethodRegistryError(RuntimeError):
    """Raised when std/internal/*.fire contains an invalid @builtin_method declaration."""


_PARSED_FILE_CACHE: dict[str, tuple] = {}


def parse_internal_file_cached(path: str):
    """Lex+parse a std/internal/*.fire file once per process, cached by
    path, for signature-harvesting purposes only (this module's own
    @builtin_method decorator scan, and main.py's cross-file signature
    pre-scan) -- never for a real compile.

    Parsed with `defer_undefined_identifiers=True` unconditionally: a
    std/internal/ file routinely calls a function defined in a sibling
    file (e.g. a string primitive calling into alloc.fire's allocator)
    with no import connecting them, and a bare (non-expression-context)
    call to a not-yet-registered function name would otherwise be rejected
    at parse time by parse_function_call's "is not defined" check
    (parser/statements.py). That's fine here since only each declaration's
    own shape (name/params/decorators/return type) is read back out --
    whether a file's body actually type-checks against its sibling calls
    is decided later, by the real (seeded) compile in main.py.
    """
    if path not in _PARSED_FILE_CACHE:
        from lexer import Lexer
        from parser import Parser
        from utils.file_utils import safe_relpath

        with open(path, "r", encoding="utf-8") as f:
            source = f.read()
        rel = safe_relpath(path)
        tokens = Lexer(source).tokenize()
        parser_instance = Parser(tokens, source, rel, defer_undefined_identifiers=True)
        ast = parser_instance.parse()
        _PARSED_FILE_CACHE[path] = (ast, parser_instance)
    return _PARSED_FILE_CACHE[path]


def _param_type_str(param) -> str:
    t = param.var_type or ""
    if getattr(param, "is_array", False):
        t += "[]"
    return t


def _param_mode(param) -> str:
    if getattr(param, "is_mutable_borrow", False):
        return "borrow_mut"
    if getattr(param, "is_borrowed", False):
        return "borrow"
    return "own"


def _spec_from_function_def(func_node, decorator: dict, source_file: str) -> BuiltinMethodSpec:
    positional = decorator["positional"]
    kwargs = decorator["kwargs"]
    if len(positional) != 2:
        raise BuiltinMethodRegistryError(
            f"{source_file}: @builtin_method on '{func_node.name}' requires exactly 2 "
            f"positional arguments (family, method_name), got {positional!r}"
        )
    family, method_name = positional
    needs_length = bool(kwargs.get("needs_length", False))
    const_fold = bool(kwargs.get("const_fold", False))

    params = [c for c in func_node.children if c.node_type == NodeTypes.PARAMETER]
    if not params:
        raise BuiltinMethodRegistryError(
            f"{source_file}: @builtin_method function '{func_node.name}' must declare "
            f"a receiver parameter"
        )
    receiver_param = params[0]
    rest = params[1:]
    if needs_length:
        if not rest:
            raise BuiltinMethodRegistryError(
                f"{source_file}: @builtin_method(needs_length=true) function "
                f"'{func_node.name}' must declare a length parameter after the receiver"
            )
        rest = rest[1:]

    return BuiltinMethodSpec(
        receiver_family=family,
        method_name=method_name,
        fir_name=func_node.name,
        type_params=tuple(getattr(func_node, "type_params", None) or []),
        public_param_types=tuple(_param_type_str(p) for p in rest),
        public_param_modes=tuple(_param_mode(p) for p in rest),
        receiver_mode=_param_mode(receiver_param),
        return_type=func_node.return_type or "void",
        needs_length=needs_length,
        const_fold=const_fold,
        source_file=source_file,
    )


def _scan_internal_dir() -> BuiltinMethodRegistry:
    internal_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "std", "internal")
    # sorted() for deterministic scan order (see CLAUDE.md determinism rule).
    import glob
    files = sorted(glob.glob(os.path.join(internal_dir, "*.fire")))
    registry = BuiltinMethodRegistry()
    for path in files:
        ast, parser_instance = parse_internal_file_cached(path)
        if parser_instance.errors:
            raise BuiltinMethodRegistryError(
                f"{path} failed to parse while scanning for @builtin_method: "
                f"{len(parser_instance.errors)} error(s)"
            )
        for child in ast.children:
            if child.node_type != NodeTypes.FUNCTION_DEFINITION:
                continue
            decorators = getattr(child, "decorators", None) or []
            for dec in decorators:
                if dec["name"] != "builtin_method":
                    continue
                if "enable_builtin_methods" not in parser_instance.directives:
                    raise BuiltinMethodRegistryError(
                        f"{path}: function '{child.name}' uses @builtin_method without "
                        f"'directive enable_builtin_methods;' in this file"
                    )
                spec = _spec_from_function_def(child, dec, path)
                registry.by_family.setdefault(spec.receiver_family, {})[spec.method_name] = spec
    return registry


_REGISTRY_CACHE: Optional[BuiltinMethodRegistry] = None
_BUILDING = False


def get_builtin_method_registry() -> BuiltinMethodRegistry:
    """Return the process-wide, deterministically-built builtin-method
    registry, scanning firescript/std/internal/*.fire on first use."""
    global _REGISTRY_CACHE, _BUILDING
    if _REGISTRY_CACHE is not None:
        return _REGISTRY_CACHE
    if _BUILDING:
        raise BuiltinMethodRegistryError(
            "builtin-method registry construction re-entered -- a std/internal/*.fire "
            "file appears to call a @builtin_method-dispatched method on itself, which "
            "that directory's own house rule forbids"
        )
    import build_cache

    cached = build_cache.load("builtin_method_registry")
    if cached is not None:
        _REGISTRY_CACHE = cached
        return _REGISTRY_CACHE
    _BUILDING = True
    try:
        _REGISTRY_CACHE = _scan_internal_dir()
    finally:
        _BUILDING = False
    build_cache.store("builtin_method_registry", _REGISTRY_CACHE)
    return _REGISTRY_CACHE
