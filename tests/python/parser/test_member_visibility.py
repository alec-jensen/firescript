"""AST shape of member visibility (T-IF-02b): `private`/`protected`/`public`
on fields, methods, static methods and constructors, the private default, the
copies a derived class gets of its base class's members, and the
one-visibility-per-member rule (FS-DECL-0002)."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from enums import NodeTypes  # noqa: E402
from lexer import Lexer  # noqa: E402

from _helpers import make_parser, error_codes  # noqa: E402


def _parse(source: str):
    p = make_parser(source)
    ast = p.parse()
    return p, ast


def _members(cls):
    return {c.name: c for c in cls.children}


def test_private_and_protected_are_keyword_tokens():
    toks = Lexer("private protected public privateX").tokenize()
    t.require(
        [x.type for x in toks] == ["PRIVATE", "PROTECTED", "PUBLIC", "IDENTIFIER"],
        [x.type for x in toks],
    )


def test_members_record_visibility_and_default_to_private():
    p, ast = _parse(
        "class C {\n"
        "    a: int32;\n"
        "    private b: int32;\n"
        "    protected c: int32;\n"
        "    public d: int32;\n"
        "    public fn C(&mut this) { this.a = 0; }\n"
        "    fn m(&this) -> int32 { return 1; }\n"
        "    protected static fn s() -> int32 { return 2; }\n"
        "    public private_ok: int32;\n"
        "}\n"
    )
    t.require(error_codes(p) == [], error_codes(p))
    members = _members(ast.children[0])
    t.require(
        [members[n].visibility for n in ("a", "b", "c", "d", "private_ok")]
        == ["private", "private", "protected", "public", "public"],
        "field visibilities",
    )
    t.require(members["C"].visibility == "public" and members["C"].is_public, "constructor")
    t.require(members["m"].visibility == "private" and not members["m"].is_public, "method default")
    t.require(members["s"].visibility == "protected" and members["s"].is_static, "static method")
    t.require(all(m.declaring_class == "C" for m in members.values()), "declaring_class")


def test_derived_class_copies_keep_visibility_and_declaring_class():
    p, ast = _parse(
        "class A {\n"
        "    protected x: int32;\n"
        "    private y: int32;\n"
        "    public fn A(&mut this) { this.x = 1; this.y = 2; }\n"
        "    protected fn get(&this) -> int32 { return this.x; }\n"
        "}\n"
        "class B from A {\n"
        "    public z: int32;\n"
        "    public fn B(&mut this) { this.super(); this.z = 3; }\n"
        "}\n"
    )
    t.require(error_codes(p) == [], error_codes(p))
    b = _members(ast.children[1])
    for name, vis in (("x", "protected"), ("y", "private")):
        t.require(b[name].visibility == vis and b[name].declaring_class == "A", name)
    t.require(b["get"].visibility == "protected" and b["get"].declaring_class == "A", "get")
    t.require(b["z"].declaring_class == "B", "own field")


def test_two_visibility_modifiers_on_one_member_are_rejected():
    p, _ = _parse(
        "class D {\n"
        "    public private a: int32;\n"
        "    protected public fn f(&this) -> int32 { return 1; }\n"
        "}\n"
    )
    t.require(error_codes(p) == ["FS-DECL-0002", "FS-DECL-0002"], error_codes(p))


def test_repeating_the_same_visibility_is_a_duplicate_not_a_conflict():
    p, _ = _parse("class D {\n    private private a: int32;\n}\n")
    t.require("FS-DECL-0002" not in error_codes(p), error_codes(p))
    t.require(len(p.errors) == 1, error_codes(p))
