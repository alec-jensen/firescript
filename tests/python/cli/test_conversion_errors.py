"""Conversion-stage (AST->FIR) failures print a coded diagnostic, never a raw
Python traceback. These constructs pass --check (the front end accepts them)
so they can only be exercised through a full compile."""
from __future__ import annotations

import json
import os

from harness import pyunit as t

_DIRECTIVE_IN_FN = (
    "fn f() -> void {\n"
    "    directive enable_lowlevel_runtime;\n"
    "}\n"
    "f();\n"
)


def _compile(source: str):
    with t.tmpdir() as tmp:
        path = os.path.join(tmp, "a.fire")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        return t.run_compiler(["--message-format", "json", path, "-o", os.path.join(tmp, "a.out")], cwd=tmp)


def _diagnostics(proc):
    events = [json.loads(line) for line in proc.stdout.splitlines() + proc.stderr.splitlines() if line.startswith("{")]
    return [e for e in events if e.get("type") == "diagnostic"]


_CASES = {
    "directive_in_function": (_DIRECTIVE_IN_FN, 2),
    # These used to be internal compiler errors (or an IndexError).
    "intrinsic_missing_argument": (
        "directive enable_lowlevel_runtime;\n\nw: string[] = fs_rt_array_new<string>();\n", 3
    ),
    "array_replaced_by_shorter_literal": ("a: int32[] = [1, 2, 3, 4];\na = [9];\n", 2),
    "array_replaced_by_call_result": (
        "fn make() -> int32[] {\n    r: int32[] = [7, 8];\n    return r;\n}\n"
        "a: int32[] = [1, 2, 3, 4];\na = make();\n", 6
    ),
    "array_parameter_replaced": ("fn f(a: int32[]) -> void {\n    a = [9];\n}\n", 2),
    # Rejected by FIR->FLIR lowering, which has no source location.
    "array_field_of_unknown_length_copied": (
        "class C {\n    public xs: int32[];\n    public fn C(&mut this) {\n        this.xs = [1, 2];\n    }\n}\n"
        "c: C = new C();\nd: C = c;\n", 0
    ),
}


@t.params(sorted(_CASES))
def test_conversion_error_is_coded_diagnostic(name):
    source, line = _CASES[name]
    proc = _compile(source)
    t.require(proc.returncode != 0, "compilation should fail")
    t.require("Traceback" not in proc.stdout + proc.stderr, proc.stderr)
    diags = _diagnostics(proc)
    t.require_eq(len(diags), 1)
    t.require_eq(diags[0]["code"], "FS-CGEN-0002")
    t.require_eq(diags[0]["line"], line)
