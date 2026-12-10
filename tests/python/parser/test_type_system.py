"""Direct unit tests for firescript/parser/type_system.py's defensive
branches that are hard to trigger through a real .fire program."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from lexer import Lexer  # noqa: E402
from parser import Parser  # noqa: E402
from parser.ast_node import ASTNode  # noqa: E402
from enums import NodeTypes  # noqa: E402
import parser.type_system as type_system_mod  # noqa: E402


def _parser_for(src: str) -> Parser:
    tokens = Lexer(src).tokenize()
    return Parser(tokens, src, "test.fire")


def test_cast_of_array_to_non_string_type_is_rejected():
    """`arr as int32` is a reachable user error (only array -> string casts
    are allowed); no compile-fail fixture pins its message."""
    src = "a: int32[3] = [1, 2, 3];\nb: int32 = a as int32;\n"
    p = _parser_for(src)
    p.parse()
    messages = [e.message for e in p.errors]
    t.require(messages == ["Cannot cast array type int32[] to int32"], messages)
