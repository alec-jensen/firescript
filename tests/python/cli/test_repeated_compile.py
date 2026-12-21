"""One process compiling several files (`--dir`, the language server): type information from an
earlier compile must not affect a later one. Before, the second program using `SyscallResult` was
an internal FIR verification error."""
from __future__ import annotations

import os

from harness import pyunit as t

_PROGRAM = (
    "directive enable_syscalls;\n\n"
    'r: SyscallResult = syscall_open("missing/nothing.txt", "r");\n'
    "if (r.status >= 0) {\n"
    "    syscall_close(r.status);\n"
    "}\n"
)


def test_second_compile_in_one_process_succeeds():
    with t.tmpdir() as tmp:
        for name in ("a.fire", "b.fire"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(_PROGRAM)
        proc = t.run_compiler(["--dir", tmp], cwd=tmp)
        t.require_eq(proc.returncode, 0, proc.stdout + proc.stderr)
