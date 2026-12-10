"""Unit tests of the derived ownership predicates (firescript/ownership_kind.py,
T-IF-05b-1): trivially copyable, needs destructor and copyable (vs move-only) per concrete
type, over parsed class and enum definitions, checked here directly. They also decide which
classes are stored inline (trivially copyable ones)."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

import frontend_pipeline as fp  # noqa: E402
from ownership_kind import OwnershipKind, OwnershipKinds  # noqa: E402
from semantic_analyzer import SemanticAnalyzer  # noqa: E402

_PRELUDE = """
class Point { public x: int32; public y: int32; }
class Named { public name: string; public p: Point; }
class Bag { public items: int32[]; }
class Nested { public inner: Named; public tag: int32; }
unique class Handle { public id: int32; fn drop(&mut this) { } }
unique class Token { public id: int32; }
class Sub from Token { public extra: int32; }
class Holder { public h: Handle; }
class Opens { public h: Handle; fn copy(&this) -> Opens { return Opens(Handle(1)); } }
class Cloner { public v: int32; fn copy(&this) -> Cloner { return Cloner(this.v); } }
class CopyDrop { public v: int32; fn copy(&this) -> CopyDrop { return CopyDrop(this.v); } fn drop(&mut this) { } }
class Cell<T> { public value: T; }
class Gen { public g: generator<int32>; }
class HandleList { public hs: Handle[]; }
enum Shape { Circle(radius: float64), Dot }
enum Tag { A, B }
enum Owning { Text(s: string), Nothing }
enum Locked { Res(h: Handle), None }
"""


def _kinds(source: str, entry_name: str = "entry.fire") -> OwnershipKinds:
    with t.tmpdir() as root:
        path = os.path.join(root, entry_name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        parser, ast, _ = fp.tokenize_and_parse(source, path)
        ast = fp.resolve_imports_and_deferred_identifiers(ast, parser, path)
        analyzer = SemanticAnalyzer(ast, source_file=path, source_code=source)
        analyzer._collect_function_signatures(ast)
        return analyzer.ownership_kinds()


def _k(kinds: OwnershipKinds, type_text: str):
    k = kinds.kind_of(type_text)
    return (k.trivially_copyable, k.needs_destructor, k.copyable)


def test_primitives_are_trivially_copyable():
    kinds = _kinds(_PRELUDE)
    for name in ("int8", "uint64", "float32", "float128", "bool", "char"):
        t.require_eq(_k(kinds, name), (True, False, True), name)


def test_string_is_copyable_but_not_trivially():
    t.require_eq(_k(_kinds(_PRELUDE), "string"), (False, True, True))


def test_nested_class_follows_its_fields():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Point"), (True, False, True))
    t.require_eq(_k(kinds, "Named"), (False, True, True))  # string field
    t.require_eq(_k(kinds, "Nested"), (False, True, True))  # nested class with a string


def test_array_field_is_copyable_with_destructor():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Bag"), (False, True, True))
    t.require_eq(_k(kinds, "int32[]"), (False, True, True))
    t.require_eq(_k(kinds, "Point[]"), (False, True, True))


def test_array_of_move_only_is_move_only():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Handle[]")[2], False)
    t.require_eq(_k(kinds, "HandleList")[2], False)


def test_move_only_field_makes_class_move_only():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Holder")[2], False)
    t.require(kinds.is_move_only("Holder"))
    t.require(kinds.needs_destructor("Holder"))  # the Handle field has a drop hook


def test_copy_hook_overrides_move_only_field():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Opens"), (False, True, True))


def test_unique_class_is_move_only():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Handle"), (False, True, False))
    t.require_eq(_k(kinds, "Token")[2], False)
    t.require_eq(kinds.needs_destructor("Token"), False)  # unique without a drop hook
    t.require(kinds.is_unique_class("Token"))


def test_unique_is_inherited_by_subclasses():
    kinds = _kinds(_PRELUDE)
    t.require(kinds.is_unique_class("Sub"))
    t.require_eq(_k(kinds, "Sub")[2], False)


def test_copy_hook_class_is_copyable_not_trivial():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Cloner"), (False, False, True))
    t.require_eq(_k(kinds, "CopyDrop"), (False, True, True))


def test_enum_is_heap_and_payloads_decide_copyability():
    # An enum is heap-allocated: never trivially copyable and always needs a destructor.
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Tag"), (False, True, True))
    t.require_eq(_k(kinds, "Shape"), (False, True, True))
    t.require_eq(_k(kinds, "Owning"), (False, True, True))
    t.require_eq(_k(kinds, "Locked")[2], False)  # a move-only payload


def test_generator_is_move_only():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "generator<int32>"), (False, True, False))
    t.require_eq(_k(kinds, "Gen")[2], False)


def test_generic_instantiation_substitutes_type_arguments():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Cell<int32>"), (True, False, True))
    t.require_eq(_k(kinds, "Cell<string>"), (False, True, True))
    t.require_eq(_k(kinds, "Cell<Handle>")[2], False)
    t.require_eq(_k(kinds, "Cell<Cell<Handle>>")[2], False)


def test_nullable_suffix_is_ignored():
    kinds = _kinds(_PRELUDE)
    t.require_eq(_k(kinds, "Point?"), _k(kinds, "Point"))


def test_unknown_type_is_conservative():
    t.require_eq(_k(_kinds(_PRELUDE), "NoSuchType"), (False, True, True))


def test_arraylist_follows_its_element_type():
    kinds = _kinds(
        "import @firescript/std.collections.ArrayList;\n" + _PRELUDE.replace(
            "class Cell<T>", "class Unused<T>"
        )
    )
    t.require_eq(_k(kinds, "ArrayList<int32>"), (False, True, True))
    t.require_eq(_k(kinds, "ArrayList<string>"), (False, True, True))
    t.require_eq(_k(kinds, "ArrayList<Handle>")[2], False)
    t.require_eq(_k(kinds, "ArrayList<ArrayList<Handle>>")[2], False)


def test_imported_classes_are_covered_too():
    with t.tmpdir() as root:
        with open(os.path.join(root, "provider.fire"), "w", encoding="utf-8") as f:
            f.write(
                "export unique class Res { public id: int32; fn drop(&mut this) { } }\n"
                "export class Wrapper { public r: Res; }\n"
                "export class Flat { public v: int32; }\n"
            )
        source = "import provider.{Res, Wrapper, Flat};\n"
        path = os.path.join(root, "entry.fire")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        parser, ast, _ = fp.tokenize_and_parse(source, path)
        ast = fp.resolve_imports_and_deferred_identifiers(ast, parser, path)
        analyzer = SemanticAnalyzer(ast, source_file=path, source_code=source)
        analyzer._collect_function_signatures(ast)
        kinds = analyzer.ownership_kinds()
        t.require_eq(_k(kinds, "Res"), (False, True, False))
        t.require_eq(_k(kinds, "Wrapper")[2], False)
        t.require_eq(_k(kinds, "Flat"), (True, False, True))


def test_recursive_class_terminates():
    kinds = _kinds("class Node { public next: Node?; public v: int32; }\n")
    k = kinds.kind_of("Node")
    t.require(isinstance(k, OwnershipKind))
    t.require(k.copyable)
    t.require(not k.trivially_copyable)
