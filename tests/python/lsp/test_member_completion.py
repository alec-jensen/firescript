"""Member (`expr.`) completion for the language server: which expression is
before the dot, what type it has, and which fields/methods are offered.
Exercises firescript/lsp/lsp_members.py directly (no LSP libraries needed)."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from firescript.lsp.lsp_members import call_follows, call_snippet, member_completions, member_context  # noqa: E402
from firescript.lsp.lsp_utils import try_parse  # noqa: E402

_FILE = os.path.join(REPO_ROOT, "tests", "python", "lsp", "_probe.fire")


def _complete(source_with_marker: str):
    """The text must contain one '|' marking the cursor; it is removed."""
    offset = source_with_marker.index("|")
    source = source_with_marker.replace("|", "", 1)
    return member_completions(try_parse(source, _FILE), source, offset, _FILE)


def _names(entries) -> set:
    return {entry[0] for entry in entries}


def _detail(entries, name: str) -> str:
    return next(entry[2] for entry in entries if entry[0] == name)


def _params(entries, name: str):
    return next(entry[3] for entry in entries if entry[0] == name)


_FS = (
    "import @firescript/std.fs.File;\n"
    'file: File = File("x.txt");\n'
    "read_result: FileResult = file.read();\n"
)


def test_member_context_splits_receiver_and_prefix():
    t.require_eq(member_context("read_result.", 12), ("read_result", ""))
    t.require_eq(member_context("a.b.st", 6), ("a.b", "st"))
    t.require_eq(member_context("f(x).", 5), ("f(x)", ""))


def test_member_context_none_when_not_after_a_dot():
    t.require(member_context("read_result", 11) is None)
    t.require(member_context("x = ", 4) is None)
    t.require(member_context(".foo", 4) is None)


def test_variable_of_imported_class_lists_fields_and_methods():
    entries = _complete(_FS + "read_result.|\n")
    t.require({"status", "data", "ok", "result_status", "result_data"} <= _names(entries))
    t.require_eq(_detail(entries, "status"), "int32")
    t.require_eq(_detail(entries, "result_status"), "() -> int32")


def test_methods_of_a_class_imported_by_symbol():
    entries = _complete(_FS + "file.|\n")
    t.require({"read", "readBytes", "exists", "path"} <= _names(entries))
    t.require_eq(_detail(entries, "readBytes"), "(bytes: int32) -> FileResult")


def test_method_call_result_chains_to_its_return_type():
    entries = _complete(_FS + "file.read().|\n")
    t.require("result_status" in _names(entries))


def test_field_access_chains_to_the_field_type():
    entries = _complete(_FS + "read_result.data.|\n")
    t.require({"length", "upper", "trim"} <= _names(entries))
    t.require("status" not in _names(entries))


def test_constructors_and_private_members_are_not_offered():
    entries = _complete(_FS + "file.|\n")
    t.require("File" not in _names(entries))
    t.require(not any(n.startswith("_") for n in _names(entries)))


def test_string_variable_lists_string_builtins():
    entries = _complete('s: string = "x";\ns.|\n')
    t.require({"upper", "lower", "length", "substring"} <= _names(entries))


def test_array_variable_lists_array_builtins():
    entries = _complete("a: int32[3] = [1, 2, 3];\na.|\n")
    t.require({"length", "index", "count"} <= _names(entries))


def test_builtin_return_type_chains():
    entries = _complete('s: string = "x";\ns.trim().|\n')
    t.require("upper" in _names(entries))
    t.require_eq(_names(_complete('s: string = "x";\ns.length().|\n')), set())


def test_primitive_receiver_has_no_members():
    t.require_eq(_complete("n: int32 = 1;\nn.|\n"), [])


def test_numeric_literal_is_not_a_receiver():
    t.require_eq(_complete("x: float64 = 1.|\n"), [])


def test_unresolvable_receiver_gives_empty_list_not_none():
    t.require_eq(_complete("nothing_here.|\n"), [])


def test_non_member_position_returns_none_for_ordinary_completion():
    t.require(_complete("x: int32 = |\n") is None)


_COUNTER = (
    "class Counter {\n"
    "    count: int32;\n"
    "    fn Counter(&mut this, start: int32) { this.count = start; }\n"
    "    fn value(&this) -> int32 { return this.count; }\n"
    "    fn bump(&mut this, by: int32) -> void { this.count += by; }\n"
    "    static fn zero() -> Counter { return Counter(0); }\n"
    "}\n"
)


def test_type_name_offers_only_static_methods():
    entries = _complete(_COUNTER + "Counter.|\n")
    t.require_eq(_names(entries), {"zero"})


def test_instance_offers_instance_members_but_not_static_ones():
    entries = _complete(_COUNTER + "c: Counter = Counter(1);\nc.|\n")
    t.require_eq(_names(entries), {"count", "value", "bump"})
    t.require_eq(_detail(entries, "bump"), "(by: int32) -> void")


def test_this_inside_a_method_offers_the_class_members():
    src = _COUNTER.replace("return this.count;", "return this.|count;")
    entries = _complete(src)
    t.require({"count", "value", "bump"} <= _names(entries))


def test_static_call_result_chains_to_instance_members():
    entries = _complete(_COUNTER + "Counter.zero().|\n")
    t.require("value" in _names(entries))


def test_enum_name_offers_its_variants():
    entries = _complete("enum Color { Red, Green }\nColor.|\n")
    t.require_eq(_names(entries), {"Red", "Green"})


def test_generic_class_substitutes_type_arguments():
    src = (
        "import @firescript/std.collections.ArrayList;\n"
        "xs: ArrayList<int32> = ArrayList<int32>();\n"
        "xs.|\n"
    )
    entries = _complete(src)
    t.require({"add", "get", "size"} <= _names(entries))
    t.require_eq(_detail(entries, "get"), "(i: int32) -> int32")


def test_local_variable_shadows_by_declaration_order():
    src = "a: string = \"x\";\nb: int32 = 1;\na.|\n"
    t.require("upper" in _names(_complete(src)))


def test_methods_carry_parameter_names_for_call_snippets():
    entries = _complete(_FS + "file.|\n")
    t.require_eq(_params(entries, "read"), [])
    t.require_eq(_params(entries, "readBytes"), ["bytes"])
    t.require_eq(_params(entries, "moveTo"), ["dst_path"])


def test_fields_and_enum_variants_are_not_callable():
    entries = _complete(_FS + "read_result.|\n")
    t.require(_params(entries, "status") is None)
    t.require(_params(_complete("enum Color { Red }\nColor.|\n"), "Red") is None)


def test_builtin_methods_get_positional_parameter_names():
    entries = _complete('s: string = "x";\ns.|\n')
    t.require_eq(_params(entries, "trim"), [])
    t.require_eq(_params(entries, "substring"), ["arg1", "arg2"])


def test_call_snippet_puts_a_tab_stop_on_each_parameter():
    t.require_eq(call_snippet("readBytes", ["bytes"], False), "readBytes(${1:bytes})")
    t.require_eq(call_snippet("pair", ["a", "b"], False), "pair(${1:a}, ${2:b})")


def test_call_snippet_for_no_parameters_is_empty_parentheses():
    t.require_eq(call_snippet("read", [], False), "read()")


def test_call_snippet_is_none_for_non_callables_and_existing_calls():
    t.require(call_snippet("status", None, False) is None)
    t.require(call_snippet("read", [], True) is None)


def test_call_follows_looks_past_the_word_at_the_cursor():
    t.require(call_follows("helper(1, 2)", 3))
    t.require(not call_follows("helper", 3))
    t.require(not call_follows("helper + (1)", 3))
