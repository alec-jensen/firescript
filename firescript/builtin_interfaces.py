# firescript/builtin_interfaces.py
"""
Interfaces built into the compiler (docs/spec/11-core-library.md, lib.scope.2): they need
no import and their names are reserved. They are declared here in firescript syntax and
parsed once; the semantic analyzer adds the resulting nodes to its interface table, so
conformance, bounds, `override`, `from` and `implements` treat them like user interfaces.

`Equatable` (lib.eq.1) is also implemented, through a compiler table, by every
primitive, `string`, `bool`, `char`, float and enum type (`a.equals(b)` is `a == b`);
arrays do not implement it.

`Hashable from Equatable` (lib.eq.2) is implemented by the same table for integer types,
`bool`, `char`, `string`, and every enum whose payloads are all Hashable (floats are not).
`a.hash()` is a function of the value alone: no addresses and no per-run seeds.
"""
from typing import Dict, Optional

BUILTIN_INTERFACE_SOURCE = """
interface Equatable
{
    fn equals(&this, &other: Self) -> bool;
}

interface Hashable from Equatable
{
    fn hash(&this) -> int64;
}
"""

BUILTIN_INTERFACE_NAMES = frozenset({"Equatable", "Hashable"})
# The subset that use `Self` in a parameter or return type (so cannot be used as a type).
BUILTIN_SELF_INTERFACE_NAMES = frozenset({"Equatable", "Hashable"})

# Built-in value types that implement `Equatable` through the compiler table.
EQUATABLE_PRIMITIVES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char", "string",
    }
)

# Built-in value types that implement `Hashable` through the compiler table: all of the above
# but the floating-point types.
HASHABLE_PRIMITIVES = EQUATABLE_PRIMITIVES - {"float32", "float64", "float128"}

_CACHE: Optional[Dict[str, object]] = None


def get_builtin_interfaces() -> Dict[str, object]:
    """Interface name -> INTERFACE_DEFINITION node, parsed once."""
    global _CACHE
    if _CACHE is None:
        from lexer import Lexer
        from parser import Parser
        from enums import NodeTypes

        tokens = Lexer(BUILTIN_INTERFACE_SOURCE).tokenize()
        p = Parser(tokens, BUILTIN_INTERFACE_SOURCE, "<builtin>", defer_undefined_identifiers=False)
        p.user_interfaces.clear()
        p.self_interfaces.clear()
        p.allow_builtin_names = True
        ast = p.parse()
        out: Dict[str, object] = {}
        for c in ast.children:
            if c.node_type == NodeTypes.INTERFACE_DEFINITION:
                setattr(c, "source_file", "<builtin>")
                setattr(c, "is_exported", True)
                out[c.name] = c
        _CACHE = out
    return _CACHE
