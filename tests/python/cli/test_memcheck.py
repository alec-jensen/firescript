"""--memcheck: opt-in only, and a clean program behaves the same with it."""
from __future__ import annotations

import os
import subprocess

from harness import pyunit as t
from harness.compilecmd import run_prefix

CLEAN = """import @firescript/std.io.println;
import @firescript/std.collections.ArrayList;

fn run() -> void {
    items: ArrayList<string> = ArrayList<string>();
    i: int32 = 0;
    while (i < 500) {
        items.add("item " + (i as string));
        i++;
    }
    println(items.get(499));
    println("literal");
}

run();
"""


def _build(tmp: str, name: str, flags: list[str]) -> str:
    src = os.path.join(tmp, "clean.fire")
    with open(src, "w", encoding="utf-8", newline="\n") as f:
        f.write(CLEAN)
    out = os.path.join(tmp, name)
    proc = t.run_compiler(flags + ["-o", out, src])
    t.require_eq(proc.returncode, 0, proc.stderr)
    return out


def _run(binary: str) -> str:
    proc = subprocess.run(run_prefix() + [binary], capture_output=True, text=True, timeout=30)
    t.require_eq(proc.returncode, 0, proc.stderr)
    return proc.stdout.replace("\r\n", "\n")


def test_memcheck_clean_program_unaffected():
    with t.tmpdir() as tmp:
        normal = _build(tmp, "normal.exe", [])
        checked = _build(tmp, "checked.exe", ["--memcheck"])
        t.require_eq(_run(normal), "item 499\nliteral\n")
        t.require_eq(_run(checked), "item 499\nliteral\n")


def test_memcheck_is_opt_in_and_deterministic():
    with t.tmpdir() as tmp:
        read = lambda p: open(p, "rb").read()
        normal = read(_build(tmp, "normal.exe", []))
        first = read(_build(tmp, "first.exe", ["--memcheck"]))
        second = read(_build(tmp, "second.exe", ["--memcheck"]))
        t.require(first == second, "--memcheck builds differ between compiles")
        t.require(first != normal)
        t.require(b"firescript memcheck error" in first)
        t.require(b"firescript memcheck error" not in normal)
