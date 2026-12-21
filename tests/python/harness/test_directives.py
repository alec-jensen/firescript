"""Self-tests for harness.directives (spec sec.11 phase 1)."""
from __future__ import annotations

from harness import pyunit as t
from harness.directives import (
    DirectiveError,
    build_argv,
    build_runs,
    parse_fire_directives,
    parse_python_directives,
)


def test_header_directive_parses_key_value():
    text = "//@ exit-code: 2\nx: int32 = 1;\n"
    d = parse_fire_directives(text)
    t.require_eq(d.value("exit-code"), "2")


def test_bare_directive_has_no_value():
    text = "//@ helper\nfunction f() {}\n"
    d = parse_fire_directives(text)
    t.require(d.has("helper"))
    t.require_eq(d.value("helper"), None)


def test_unknown_key_is_error():
    text = "//@ bogus: 1\nx: int32 = 1;\n"
    try:
        parse_fire_directives(text)
        t.require(False, "expected DirectiveError")
    except DirectiveError as e:
        t.require("unknown directive key 'bogus'" in str(e), str(e))


def test_directive_after_code_is_error():
    text = "x: int32 = 1;\n//@ exit-code: 2\n"
    try:
        parse_fire_directives(text)
        t.require(False, "expected DirectiveError for misplaced //@")
    except DirectiveError as e:
        t.require("outside the leading header comment block" in str(e), str(e))


def test_repeating_non_repeatable_key_is_error():
    text = "//@ exit-code: 1\n//@ exit-code: 2\nx: int32 = 1;\n"
    try:
        parse_fire_directives(text)
        t.require(False, "expected DirectiveError for repeated key")
    except DirectiveError as e:
        t.require("directive 'exit-code' repeated (not repeatable)" in str(e), str(e))


def test_repeatable_keys_accumulate_in_order():
    text = "//@ arg: a\n//@ args: b c\n//@ arg: d\nprintln(1);\n"
    d = parse_fire_directives(text)
    t.require_eq(build_argv(d), ["a", "b", "c", "d"])


def test_python_directives_use_hash_at():
    text = "#@ timeout: 5\nimport os\n"
    d = parse_python_directives(text)
    t.require_eq(d.value("timeout"), "5")


def test_two_spaces_after_marker_is_error():
    text = "//@  exit-code: 1\nx: int32 = 1;\n"
    try:
        parse_fire_directives(text)
        t.require(False, "expected DirectiveError for double space")
    except DirectiveError as e:
        t.require("must be followed by exactly one space" in str(e), str(e))


def test_stderr_contains_is_repeatable():
    text = "//@ stderr-contains: first\n//@ stderr-contains: second one\nx: int32 = 1;\n"
    d = parse_fire_directives(text)
    t.require_eq(d.values("stderr-contains"), ["first", "second one"])


def test_plain_test_is_a_single_run():
    d = parse_fire_directives("//@ args: a b\n//@ exit-code: 3\n//@ stderr-contains: boom\nx: int32 = 1;\n")
    (run,) = build_runs(d)
    t.require_eq((run.argv, run.exit_code, run.stderr_contains), (["a", "b"], 3, ["boom"]))


def test_multi_run_attaches_run_lines_to_the_preceding_run():
    d = parse_fire_directives(
        "//@ run: one\n//@ run-exit-code: 101\n//@ run-stderr-contains: first\n"
        "//@ run: two words\n//@ run-stderr-contains: second\n//@ run-stderr-contains: third\n"
        "//@ run: three\n//@ run-exit-code: 5\nx: int32 = 1;\n"
    )
    runs = build_runs(d)
    t.require_eq(
        [(r.argv, r.exit_code, r.stderr_contains) for r in runs],
        [(["one"], 101, ["first"]), (["two", "words"], 0, ["second", "third"]), (["three"], 5, [])],
    )


def test_multi_run_rejects_plain_run_directives():
    for stray in ("//@ exit-code: 101", "//@ args: x", "//@ stderr-contains: y"):
        d = parse_fire_directives(f"//@ run: a\n{stray}\nx: int32 = 1;\n")
        try:
            build_runs(d)
        except DirectiveError as e:
            t.require("cannot be combined with 'run:'" in str(e), str(e))
        else:
            raise AssertionError(f"{stray!r} next to run: was accepted")


def test_run_attribute_before_any_run_is_an_error():
    d = parse_fire_directives("//@ run-exit-code: 101\n//@ run: a\nx: int32 = 1;\n")
    try:
        build_runs(d)
    except DirectiveError as e:
        t.require("without a preceding 'run:'" in str(e), str(e))
    else:
        raise AssertionError("run-exit-code before the first run: was accepted")
    d = parse_fire_directives("//@ run-stderr-contains: x\nx: int32 = 1;\n")
    try:
        build_runs(d)
    except DirectiveError as e:
        t.require("without a preceding 'run:'" in str(e), str(e))
    else:
        raise AssertionError("run-stderr-contains without any run: was accepted")


def test_repeated_run_exit_code_in_one_run_is_an_error():
    d = parse_fire_directives("//@ run: a\n//@ run-exit-code: 1\n//@ run-exit-code: 2\nx: int32 = 1;\n")
    try:
        build_runs(d)
    except DirectiveError as e:
        t.require("repeated within one run" in str(e), str(e))
    else:
        raise AssertionError("two run-exit-code lines in one run were accepted")
