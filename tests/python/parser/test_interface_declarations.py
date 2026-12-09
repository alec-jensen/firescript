"""AST shape of interface declarations, `implements`/`where` clauses and class
member modifiers (T-IF-02), plus an imported interface: the export is
collected, and a legality violation inside an imported module surfaces as a
parse error for the importing compile (the .fire harness cannot annotate a
diagnostic that lives in another file).
"""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from enums import NodeTypes  # noqa: E402
from lexer import Lexer  # noqa: E402
from imports import ModuleResolver  # noqa: E402

from _helpers import make_parser, error_codes  # noqa: E402


def _parse(source: str):
    p = make_parser(source)
    ast = p.parse()
    return p, ast


def test_new_keywords_are_keyword_tokens_and_self_is_an_identifier():
    toks = Lexer("interface implements override where public Self").tokenize()
    t.require(
        [x.type for x in toks] == ["INTERFACE", "IMPLEMENTS", "OVERRIDE", "WHERE", "PUBLIC", "IDENTIFIER"],
        [x.type for x in toks],
    )


def test_interface_node_records_type_params_from_list_and_prototypes():
    p, ast = _parse(
        "interface Named { fn name(&this) -> string; }\n"
        "export interface Shape<T> from Named, Other<int32>\n"
        "{\n"
        "    fn area(&this) -> float64;\n"
        "    fn merge(&this, &other: Self) -> Self;\n"
        "}\n"
    )
    t.require(p.errors == [], p.errors)
    named, shape = ast.children
    t.require(named.node_type == NodeTypes.INTERFACE_DEFINITION, named.node_type)
    t.require(not getattr(named, "is_exported", False), "Named is not exported")
    t.require(getattr(shape, "is_exported", False), "Shape is exported")
    t.require(shape.type_params == ["T"], shape.type_params)
    t.require(shape.from_interfaces == ["Named", "Other<int32>"], shape.from_interfaces)
    t.require([m.name for m in shape.prototypes] == ["area", "merge"], shape.prototypes)
    merge = shape.prototypes[1]
    t.require(merge.node_type == NodeTypes.INTERFACE_METHOD, merge.node_type)
    t.require(merge.return_type == "Self", merge.return_type)
    t.require([c.var_type for c in merge.children] == ["Self", "Self"], [c.var_type for c in merge.children])
    t.require(shape.children == [], "prototypes are kept off `children`")


def test_class_node_records_implements_where_and_modifiers():
    p, ast = _parse(
        "class Pair<T, U> implements Hashable, Shape<int32> where T: Hashable + Other, U: Hashable\n"
        "{\n"
        "    public a: T;\n"
        "    b: U;\n"
        "    public override fn hash(&this) -> int64 { return 1i64; }\n"
        "    public fn has(&this, &v: T) -> bool where T: Equatable { return true; }\n"
        "    static fn make() -> int32 { return 1; }\n"
        "}\n",
    )
    t.require(p.errors == [], p.errors)
    cls = ast.children[0]
    t.require(cls.implements == ["Hashable", "Shape<int32>"], cls.implements)
    t.require(cls.where_bounds == {"T": ["Hashable", "Other"], "U": ["Hashable"]}, cls.where_bounds)
    fields = {f.name: f for f in cls.children if f.node_type == NodeTypes.CLASS_FIELD}
    t.require(fields["a"].is_public and not fields["b"].is_public, "field visibility flags")
    methods = {m.name: m for m in cls.children if m.node_type == NodeTypes.CLASS_METHOD_DEFINITION}
    t.require(methods["hash"].is_public and methods["hash"].is_override, "hash flags")
    t.require(methods["has"].is_public and not methods["has"].is_override, "has flags")
    t.require(methods["has"].where_bounds == {"T": ["Equatable"]}, methods["has"].where_bounds)
    t.require(not methods["make"].is_public and not methods["make"].is_override, "make flags")


def test_interface_legality_errors_carry_the_spec_codes():
    p, _ = _parse(
        "interface I {\n"
        "    fn a(&this) -> int32 { return 1; }\n"
        "    x: int32;\n"
        "}\n"
    )
    t.require(error_codes(p) == ["FS-DECL-0034", "FS-DECL-0035"], error_codes(p))


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_exported_interface_is_collected_and_private_one_is_not():
    with t.tmpdir() as root:
        provider = os.path.join(root, "provider.fire")
        _write(
            provider,
            "export interface Shown { fn show(&this) -> string; }\n"
            "interface Hidden { fn hide(&this) -> string; }\n",
        )
        entry = os.path.join(root, "entry.fire")
        _write(entry, "import provider.Shown;\nfn main() -> void {}\n")
        resolver = ModuleResolver(import_root=root)
        _, ordered = resolver.resolve_for_entry(entry)
        provider_mod = next(m for m in ordered if m.dotted == "provider")
        t.require(list(provider_mod.exports) == ["Shown"], list(provider_mod.exports))
        t.require(
            provider_mod.exports["Shown"].node_type == NodeTypes.INTERFACE_DEFINITION,
            provider_mod.exports["Shown"].node_type,
        )


def test_interface_method_body_in_imported_module_is_a_parse_error():
    with t.tmpdir() as root:
        _write(
            os.path.join(root, "provider.fire"),
            "export interface Bad { fn show(&this) -> string { return \"x\"; } }\n",
        )
        entry = os.path.join(root, "entry.fire")
        _write(entry, "import provider.Bad;\nfn main() -> void {}\n")
        resolver = ModuleResolver(import_root=root)
        try:
            resolver.resolve_for_entry(entry)
            t.require(False, "expected a parse error from the imported module")
        except RuntimeError as e:
            t.require("cannot have a body" in str(e), str(e))
