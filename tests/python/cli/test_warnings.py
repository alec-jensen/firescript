"""A compiler warning is reported with its own level and never fails the
compile. Which programs are warned about is covered by
tests/sources/invalid/memory/temporary_copy_warnings.fire."""
from __future__ import annotations

import json
import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from main import lint_text  # noqa: E402

_ROWS = (
    "import @firescript/std.collections.ArrayList;\n"
    "export fn mark(&mut rows: ArrayList<ArrayList<bool>>) -> void {\n"
    "    rows.get(0).add(true);\n"
    "}\n"
)
_ENTRY = "import rows.mark;\nx: int32 = 1;\n"


def test_warning_in_an_imported_module_is_located_there_and_the_program_still_builds():
    with t.tmpdir() as tmp:
        for name, text in (("rows.fire", _ROWS), ("entry.fire", _ENTRY)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        out = os.path.join(tmp, "entry.exe")
        proc = t.run_compiler(["--message-format", "json", os.path.join(tmp, "entry.fire"), "-o", out], cwd=tmp)
        t.require_eq(proc.returncode, 0)
        t.require(os.path.exists(out), "no binary was written")
    events = [json.loads(line) for line in (proc.stdout + proc.stderr).splitlines() if line.startswith("{")]
    warnings = [e for e in events if e["type"] == "diagnostic"]
    t.require_eq([(w["level"], w["code"], os.path.basename(w["file"]), w["line"]) for w in warnings],
                 [("warning", "FSC-WARN-0001", "rows.fire", 3)])


def test_lint_text_marks_warnings():
    found = lint_text(_ROWS.replace("export ", ""))
    t.require_eq([(e.code, e.is_warning, e.line) for e in found], [("FSC-WARN-0001", True, 3)])
    t.require(not any(e.is_warning for e in lint_text("x: int32 = ;\n")))
