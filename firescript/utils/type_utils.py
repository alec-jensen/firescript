from __future__ import annotations
import re
from typing import Optional

# Utility helpers for type queries used by semantic analysis and codegen.
# Whether a value needs ownership tracking is derived (docs/reference/memory_management.md):
# primitives are trivially copyable; strings, arrays and enums are not; a class is
# trivially copyable when all its fields are and it has no hooks and is not `unique`.

# Global registries (populated by the parser)
# Set of all user-defined class and enum names
_USER_CLASSES: set[str] = set()
# The subset of _USER_CLASSES that are enums
_ENUMS: set[str] = set()
# Derived-predicate provider for the program being compiled (see install_ownership_kinds)
_KINDS = None


def substitute_type(type_str: str, type_map: dict[str, str]) -> str:
    """Replace type parameters in a type string, including ones nested in a
    composite type (`ArrayList<Cell<T>>` -> `ArrayList<Cell<int32>>`)."""
    if not type_str or not type_map:
        return type_str
    return re.sub(r"\w+", lambda m: type_map.get(m.group(0), m.group(0)), type_str)


def split_type_args(text: str) -> list[str]:
    """Split a generic type-argument list on its top-level commas only."""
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


def register_class(class_name: str, is_enum: bool = False) -> None:
    """Register a user-defined class (or enum) name."""
    _USER_CLASSES.add(class_name)
    if is_enum:
        _ENUMS.add(class_name)
    else:
        _ENUMS.discard(class_name)


def install_ownership_kinds(kinds) -> None:
    """Install the derived-predicate provider (ownership_kind.OwnershipKinds) built from the
    merged AST of the program being compiled; None removes it."""
    global _KINDS
    _KINDS = kinds


def _registered_name(base_type: str) -> str:
    """The registry key for a class type. A generic instantiation such as
    `ArrayList<int32>` is registered by the parser only when the template was
    known while parsing; for a template that arrives with an import it is not,
    so fall back to the template's own (bare) name."""
    if base_type in _USER_CLASSES or "<" not in base_type:
        return base_type
    template = base_type.split("<", 1)[0]
    return template if template in _USER_CLASSES else base_type


def is_owned(base_type: str | None, is_array: bool) -> bool:
    """Return True if a value of this type needs ownership tracking (is not trivially copyable).

    - Arrays and strings always do.
    - Enums always do (they are heap-allocated).
    - A class does unless it is trivially copyable (derived per instantiation from its fields,
      hooks and `unique`, see ownership_kind.py); with no provider installed, every class does.
    - Primitive scalars do not.
    """
    if base_type is None:
        return False
    if is_array:
        return True
    if base_type == "string":
        return True
    base = base_type.split("<", 1)[0].rstrip("?")
    if _KINDS is not None:
        if base in _KINDS.enum_variants:
            return True
        if base in _KINDS.class_defs:
            return not _KINDS.is_trivially_copyable(base_type)
    name = _registered_name(base_type)
    return name in _USER_CLASSES


def is_user_class(base_type: str | None) -> bool:
    """Return True if this is a user-defined class."""
    return base_type in _USER_CLASSES if base_type else False


def reset_registries() -> None:
    """Clear all type registries (used for testing)."""
    _USER_CLASSES.clear()
    _ENUMS.clear()
    install_ownership_kinds(None)
