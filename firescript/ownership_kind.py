# firescript/ownership_kind.py
"""
Derived ownership predicates for concrete types (docs/internal/language_model_redesign.md
section 1.4, docs/spec/07-values.md).

For a type written as text (`int32`, `string`, `Pair<int32, string>`, `Node[]`,
`generator<int32>`, a user class or enum) three internal predicates are derived:

- `trivially_copyable`: a copy is a bitwise copy and there is nothing to clean up;
- `needs_destructor`: dropping a value runs code (a `drop` hook, or a field, element or
  base part that itself needs one, or a buffer/string that must be released);
- `copyable`: the type can be copied (as opposed to move-only).

Rules (value.copy.*, value.unique.*):

- primitives are trivially copyable;
- `string` and arrays (`T[]`) are copyable (when the element is) but not trivially, and need
  a destructor; an array of a move-only element is move-only;
- `generator<T>` is move-only and needs a destructor;
- an enum is heap-allocated: never trivially copyable, needs a destructor, and move-only if
  any payload is;
- a class is move-only if it is `unique` (the flag is inherited by subclasses), or if a field
  or its base class is move-only, unless it defines a copy hook; a class with a copy hook is
  copyable but not trivially; a class needs a destructor if it defines a drop hook, or a
  field or base class does, or it is an `@owns_elements` buffer class;
- an unknown name (an unresolved type parameter, a type not in the tables) is reported as
  copyable, not trivial, with a destructor: the conservative answer for callers.

These predicates back the hook declaration checks (`ownership_hooks.py`), the implicit and
explicit copy checks (FS-VAL-0001) and, through `utils.type_utils.is_owned`, every "does this
value need ownership tracking" question of the preprocessor and semantic analyzer (there is no
separate Owned/Copyable category). Code generation (flir/lowering.py) derives the same facts
from FIR type definitions; a class is stored inline exactly when it is trivially copyable. The module only reads parsed AST nodes (`class_defs` of the merged AST and the
semantic analyzer's `enum_variants` table), so it works for imported classes too.
"""
from __future__ import annotations

import re
from typing import Dict, List, Mapping, Optional, Set, Tuple

from enums import NodeTypes
from utils.type_utils import split_type_args, substitute_type

_PRIMITIVES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char", "void",
    }
)


# Compiler-internal classes that are always stored inline and copied bitwise (the by-value result
# struct of the syscall intrinsics, see std/internal/syscalls.fire).
INTERNAL_INLINE_CLASSES = frozenset({"SyscallResult"})


class OwnershipKind:
    """Immutable; compared and hashed by value."""

    __slots__ = ("trivially_copyable", "needs_destructor", "copyable")

    def __init__(self, trivially_copyable: bool, needs_destructor: bool, copyable: bool):
        object.__setattr__(self, "trivially_copyable", trivially_copyable)
        object.__setattr__(self, "needs_destructor", needs_destructor)
        object.__setattr__(self, "copyable", copyable)

    def __setattr__(self, name, value):
        raise AttributeError(f"cannot assign to field {name!r}")

    def __delattr__(self, name):
        raise AttributeError(f"cannot delete field {name!r}")

    def _astuple(self) -> tuple:
        return (self.trivially_copyable, self.needs_destructor, self.copyable)

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return self._astuple() == other._astuple()
        return NotImplemented

    def __hash__(self):
        return hash(self._astuple())

    def __repr__(self) -> str:
        return (
            f"OwnershipKind(trivially_copyable={self.trivially_copyable!r}, "
            f"needs_destructor={self.needs_destructor!r}, copyable={self.copyable!r})"
        )

    def __reduce__(self):
        return (OwnershipKind, self._astuple())

    @property
    def move_only(self) -> bool:
        return not self.copyable


TRIVIAL = OwnershipKind(trivially_copyable=True, needs_destructor=False, copyable=True)
COPYABLE_WITH_DESTRUCTOR = OwnershipKind(trivially_copyable=False, needs_destructor=True, copyable=True)
MOVE_ONLY = OwnershipKind(trivially_copyable=False, needs_destructor=True, copyable=False)


def _base_name(type_text: str) -> str:
    return type_text.split("<", 1)[0].strip()


def _class_hook(cdef, kind: str):
    """The `copy` or `drop` hook method node declared by this class itself (not inherited)."""
    for m in cdef.children:
        if (
            m.node_type == NodeTypes.CLASS_METHOD_DEFINITION
            and getattr(m, "hook_kind", None) == kind
            and getattr(m, "declaring_class", cdef.name) == cdef.name
        ):
            return m
    return None


class OwnershipKinds:
    """Computes `OwnershipKind` for type texts against a set of class and enum definitions.

    `class_defs` maps a class name to its CLASS_DEFINITION node (as the semantic analyzer's
    `class_defs`); `enum_variants` maps an enum name to {variant: [(field, type), ...]}.
    """

    def __init__(
        self,
        class_defs: Mapping[str, object],
        enum_variants: Optional[Mapping[str, Mapping[str, List[Tuple[str, str]]]]] = None,
        nullable_classes: Optional[Set[str]] = None,
    ):
        self.class_defs = class_defs
        self.enum_variants = enum_variants or {}
        # Classes that are used as a nullable type somewhere (`C?`, or as the argument of a
        # generic whose parameter is used nullable, like `Option<C>`). Such a class is never
        # trivially copyable, so lowering gives it the pointer representation: as a local,
        # parameter or return value that is an inline slot plus a presence flag (null = absent),
        # but a `C?` field still holds a heap pointer or null until fields are embedded with a
        # flag (T-IF-05b-7b).
        self.nullable_classes: Set[str] = set(nullable_classes or ())
        self._cache: Dict[str, OwnershipKind] = {}
        self._visiting: Set[str] = set()

    # -- public API ---------------------------------------------------------------

    def kind_of(self, type_text: str) -> OwnershipKind:
        """The three predicates for a concrete type written as text."""
        text = (type_text or "").strip()
        while text.endswith("?"):
            text = text[:-1].strip()
        if text in self._cache:
            return self._cache[text]
        if text in self._visiting:
            # A recursive occurrence (a class reachable from its own fields): the value is
            # behind an indirection, so it needs a destructor and is not trivially copyable;
            # copyability is decided by the other fields.
            return COPYABLE_WITH_DESTRUCTOR
        self._visiting.add(text)
        try:
            kind = self._compute(text)
        finally:
            self._visiting.discard(text)
        self._cache[text] = kind
        return kind

    def is_trivially_copyable(self, type_text: str) -> bool:
        return self.kind_of(type_text).trivially_copyable

    def needs_destructor(self, type_text: str) -> bool:
        return self.kind_of(type_text).needs_destructor

    def is_copyable(self, type_text: str) -> bool:
        return self.kind_of(type_text).copyable

    def is_move_only(self, type_text: str) -> bool:
        return not self.kind_of(type_text).copyable

    def recursive_path(self, class_name: str) -> Optional[List[Tuple[str, str]]]:
        """How a class contains itself, if it does: the (class, field) steps from `class_name`
        back to it, else None. A class is stored inline (its fields embedded in it), so a class
        cannot contain itself through its fields, a nullable field (`C?`, `Option<C>`), the
        fields of a generic instantiation, or its base class. An array (`C[]`), an `ArrayList`
        buffer or an enum payload sits behind its own allocation and does not count."""
        start = self.class_defs.get(class_name)
        if start is None:
            return None
        found: List[Optional[List[Tuple[str, str]]]] = [None]

        def visit(name: str, args: List[str], path: List[Tuple[str, str]], on_path: Set[str]) -> None:
            if found[0] is not None:
                return
            cdef = self.class_defs.get(name)
            if cdef is None:
                return
            subst = dict(zip(list(getattr(cdef, "type_params", []) or []), args))
            edges: List[Tuple[str, str]] = []
            for f in cdef.children:
                if f.node_type == NodeTypes.CLASS_FIELD and not getattr(f, "is_array", False):
                    edges.append((f.name, substitute_type(f.var_type or "", subst)))
            base = _base_name(getattr(cdef, "base_class", None) or "")
            if base and base != name:
                edges.append(("<base>", base))
            for label, text in edges:
                text = text.strip()
                while text.endswith("?"):
                    text = text[:-1].strip()
                if not text or text.endswith("[]"):
                    continue
                target = _base_name(text)
                if target not in self.class_defs:
                    continue
                step = path + [(name, label)]
                if target == class_name:
                    found[0] = step
                    return
                if target in on_path:
                    continue  # another class's own cycle: reported for that class
                targs = split_type_args(text[len(target) + 1:-1]) if "<" in text and text.endswith(">") else []
                visit(target, targs, step, on_path | {target})
                if found[0] is not None:
                    return

        visit(class_name, list(getattr(start, "type_params", []) or []), [], {class_name})
        return found[0]

    def is_unique_class(self, class_name: str) -> bool:
        """Whether the class is declared `unique` or inherits from a `unique` class."""
        seen: Set[str] = set()
        cur: Optional[str] = _base_name(class_name)
        while cur and cur not in seen:
            seen.add(cur)
            cdef = self.class_defs.get(cur)
            if cdef is None:
                return False
            if getattr(cdef, "is_unique", False):
                return True
            cur = _base_name(getattr(cdef, "base_class", None) or "") or None
        return False

    def copy_blocker(self, type_text: str) -> Optional[str]:
        """Why a copy of this (copyable) type cannot be generated yet, else None.

        Arrays do not record their length at run time, so a copy needs a length that is
        known by construction: the receiver array's own length, or the length field that an
        `@owns_elements` buffer is paired with. An array reached any other way (a plain
        array field, an array payload of an enum, an element that is itself an array) has
        none. A class with a copy hook is never blocked: the hook does the copying."""
        return self._copy_blocker((type_text or "").strip(), set(), top=True)

    def _copy_blocker(self, text: str, seen: Set[str], top: bool = False) -> Optional[str]:
        while text.endswith("?"):
            text = text[:-1].strip()
        if text in seen:
            return None
        seen.add(text)
        if text.endswith("[]"):
            elem = text[:-2]
            if elem.endswith("[]"):
                return "an array of arrays has no recorded element counts"
            return self._copy_blocker(elem, seen)
        base = _base_name(text)
        if base in self.enum_variants:
            for variant, payload in self.enum_variants[base].items():
                for fname, ftype in payload:
                    if ftype.endswith("[]"):
                        return f"array payload '{fname}' of enum '{base}' has no recorded length"
                    why = self._copy_blocker(ftype, seen)
                    if why:
                        return why
            return None
        if base in self.class_defs:
            cdef = self.class_defs[base]
            if _class_hook(cdef, "copy") is not None:
                return None
            args = split_type_args(text[len(base) + 1:-1]) if "<" in text and text.endswith(">") else []
            subst = dict(zip(list(getattr(cdef, "type_params", []) or []), args))
            owned = {
                d["positional"][0]
                for d in (getattr(cdef, "decorators", None) or [])
                if d.get("name") == "owns_elements" and d.get("positional")
            }
            for f in cdef.children:
                if f.node_type != NodeTypes.CLASS_FIELD:
                    continue
                ftype = substitute_type(self._field_type_text(f), subst)
                if ftype.endswith("[]") and f.name not in owned:
                    return f"array field '{f.name}' of class '{base}' has no recorded length"
                why = self._copy_blocker(ftype, seen)
                if why:
                    return why
        return None

    # -- derivation ---------------------------------------------------------------

    def _compute(self, text: str) -> OwnershipKind:
        if not text:
            return COPYABLE_WITH_DESTRUCTOR
        if text.endswith("[]"):
            elem = self.kind_of(text[:-2])
            return OwnershipKind(False, True, elem.copyable)
        if text in _PRIMITIVES:
            return TRIVIAL
        if text == "string":
            return COPYABLE_WITH_DESTRUCTOR
        base = _base_name(text)
        if base in INTERNAL_INLINE_CLASSES:
            return TRIVIAL
        if base == "generator":
            return MOVE_ONLY
        if base in self.enum_variants:
            return self._enum_kind(self.enum_variants[base])
        if base in self.class_defs:
            args = split_type_args(text[len(base) + 1:-1]) if "<" in text and text.endswith(">") else []
            return self._class_kind(base, args)
        return COPYABLE_WITH_DESTRUCTOR

    def _enum_kind(self, variants: Mapping[str, List[Tuple[str, str]]]) -> OwnershipKind:
        trivial = True
        destructor = False
        copyable = True
        for payload in variants.values():
            for _fname, ftype in payload:
                k = self.kind_of(ftype)
                trivial = trivial and k.trivially_copyable
                destructor = destructor or k.needs_destructor
                copyable = copyable and k.copyable
        if not copyable:
            return MOVE_ONLY if destructor else OwnershipKind(False, False, False)
        # An enum value is heap-allocated (its tagged storage is freed on drop), so it is never
        # trivially copyable, whatever its payloads.
        return OwnershipKind(False, True, True)

    @staticmethod
    def _field_type_text(field) -> str:
        text = field.var_type or ""
        if getattr(field, "is_array", False) and not text.endswith("[]"):
            text += "[]"
        return text

    def _class_kind(self, name: str, type_args: List[str]) -> OwnershipKind:
        cdef = self.class_defs[name]
        params = list(getattr(cdef, "type_params", []) or [])
        subst = dict(zip(params, type_args))

        copy_hook = _class_hook(cdef, "copy")
        drop_hook = _class_hook(cdef, "drop")
        unique = self.is_unique_class(name)
        owns_elements = any(
            d.get("name") == "owns_elements" for d in (getattr(cdef, "decorators", None) or [])
        )

        trivial = copy_hook is None and drop_hook is None and not unique and not owns_elements
        destructor = drop_hook is not None or owns_elements
        fields_copyable = True

        parts: List[OwnershipKind] = []
        for f in cdef.children:
            if f.node_type != NodeTypes.CLASS_FIELD:
                continue
            if getattr(f, "declaring_class", name) != name:
                continue  # an inherited copy; counted through the base class below
            parts.append(self.kind_of(substitute_type(self._field_type_text(f), subst)))
        base = _base_name(getattr(cdef, "base_class", None) or "")
        if base and base in self.class_defs and base != name:
            parts.append(self.kind_of(base))
        for k in parts:
            trivial = trivial and k.trivially_copyable
            destructor = destructor or k.needs_destructor
            fields_copyable = fields_copyable and k.copyable

        if unique:
            return OwnershipKind(False, destructor, False)
        if copy_hook is not None:
            return OwnershipKind(False, destructor, True)
        if not fields_copyable:
            return OwnershipKind(False, destructor, False)
        if name in self.nullable_classes:
            trivial = False
        return OwnershipKind(trivial and not destructor, destructor, True)


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(getattr(n, "children", None) or []))


def _type_base_names(text: str) -> List[str]:
    """Every class-like name mentioned in a type text (`Pair<Point, int32>[]` -> Pair, Point, int32)."""
    return re.findall(r"[A-Za-z_]\w*", text or "")


def _nullable_classes(ast, class_defs) -> Set[str]:
    """Classes used as a nullable type, directly (`C?`) or as an argument of a generic class
    whose type parameter is itself used nullable (`Option<C>`)."""
    result: Set[str] = set()
    nullable_params: Dict[str, Set[str]] = {}
    for name, cdef in class_defs.items():
        params = set(getattr(cdef, "type_params", []) or [])
        if not params:
            continue
        for n in _walk(cdef):
            vt = getattr(n, "var_type", None)
            rt = getattr(n, "return_type", None)
            if vt in params and getattr(n, "is_nullable", False):
                nullable_params.setdefault(name, set()).add(vt)
            if isinstance(rt, str) and rt.endswith("?") and rt[:-1].strip() in params:
                nullable_params.setdefault(name, set()).add(rt[:-1].strip())
    templates = [
        (tmpl, params, re.compile(r"\b" + re.escape(tmpl) + r"<"))
        for tmpl, params in nullable_params.items()
    ]
    stack = [ast]
    while stack:
        n = stack.pop()
        if n is None:
            continue
        stack.extend(n.children)
        vt = n.var_type
        rt = n.return_type
        if vt is None and rt is None:
            continue
        if vt and n.is_nullable and not n.is_array:
            base = vt.split("<", 1)[0].strip()
            if base in class_defs:
                result.add(base)
        if isinstance(rt, str) and rt.endswith("?") and not rt.endswith("[]?"):
            base = rt[:-1].split("<", 1)[0].strip()
            if base in class_defs:
                result.add(base)
        if not templates:
            continue
        for text in (vt, rt):
            if not isinstance(text, str) or "<" not in text:
                continue
            for tmpl, params, pattern in templates:
                m = pattern.search(text)
                if m is None:
                    continue
                args = split_type_args(_inner(text, m.end()))
                order = list(getattr(class_defs[tmpl], "type_params", []) or [])
                for i, a in enumerate(args):
                    if i < len(order) and order[i] in params:
                        for nm in _type_base_names(a):
                            if nm in class_defs:
                                result.add(nm)
    return result


def _inner(text: str, start: int) -> str:
    """The text of a generic argument list that starts at `start` (just after its `<`)."""
    depth = 1
    for i in range(start, len(text)):
        if text[i] == "<":
            depth += 1
        elif text[i] == ">":
            depth -= 1
            if depth == 0:
                return text[start:i]
    return text[start:]


def kinds_from_ast(ast) -> OwnershipKinds:
    """Build the predicates for a (merged) AST: its class and enum definitions."""
    class_defs: Dict[str, object] = {}
    enum_variants: Dict[str, Dict[str, List[Tuple[str, str]]]] = {}
    for child in getattr(ast, "children", []) or []:
        if child.node_type == NodeTypes.CLASS_DEFINITION:
            class_defs[child.name] = child
        elif child.node_type == NodeTypes.ENUM_DEFINITION:
            enum_variants[child.name] = {
                member.name: list(getattr(member, "payload_fields", []) or [])
                for member in child.children
                if member.node_type == NodeTypes.ENUM_VARIANT
            }
    return OwnershipKinds(class_defs, enum_variants, _nullable_classes(ast, class_defs))


def install_for_ast(ast) -> OwnershipKinds:
    """Derive the predicates for `ast` and make `utils.type_utils.is_owned` use them."""
    from utils.type_utils import install_ownership_kinds

    kinds = kinds_from_ast(ast)
    install_ownership_kinds(kinds)
    return kinds
