"""Direct unit tests for firescript/utils/type_utils.py's registries and the derived
`is_owned` predicate (a class needs ownership tracking unless it is trivially copyable,
see firescript/ownership_kind.py)."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

import utils.type_utils as tu  # noqa: E402
from lexer import Lexer  # noqa: E402
from parser import Parser  # noqa: E402
from ownership_kind import kinds_from_ast  # noqa: E402


def _install(src: str):
    tu.reset_registries()
    ast = Parser(Lexer(src).tokenize(), src, "test.fire").parse()
    tu.install_ownership_kinds(kinds_from_ast(ast))


def test_is_owned_none_base_type_is_false():
    tu.reset_registries()
    t.require(not tu.is_owned(None, False))


def test_is_user_class_none_base_type_is_false():
    tu.reset_registries()
    t.require(not tu.is_user_class(None))


def test_class_of_primitives_is_not_owned():
    _install("class Point {\n    x: int32;\n    y: int32;\n}\n")
    t.require(not tu.is_owned("Point", False))
    tu.reset_registries()


def test_class_with_string_field_is_owned():
    _install("class Named {\n    name: string;\n}\n")
    t.require(tu.is_owned("Named", False))
    tu.reset_registries()


def test_unique_class_is_owned():
    _install("unique class Token {\n    id: int32;\n}\n")
    t.require(tu.is_owned("Token", False))
    tu.reset_registries()


def test_generic_class_is_derived_per_instantiation():
    _install("class Box<T> {\n    value: T;\n}\n")
    t.require(not tu.is_owned("Box<int32>", False))
    t.require(tu.is_owned("Box<string>", False))
    tu.reset_registries()


def test_class_used_nullable_is_owned():
    _install("class Point {\n    x: int32;\n}\nfn f() -> Point? {\n    return null;\n}\n")
    t.require(tu.is_owned("Point", False))
    tu.reset_registries()


def test_enum_is_owned():
    _install("enum Color {\n    Red,\n    Green\n}\n")
    t.require(tu.is_owned("Color", False))
    tu.reset_registries()


def test_registered_class_without_provider_is_owned():
    tu.reset_registries()
    tu.register_class("Point")
    t.require(tu.is_owned("Point", False))
    tu.reset_registries()


def test_reset_registries_clears_state():
    tu.register_class("Temp")
    t.require(tu.is_user_class("Temp"))
    tu.reset_registries()
    t.require(not tu.is_user_class("Temp"))
