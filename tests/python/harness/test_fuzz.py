"""Self-tests for the `fuzz` kind (harness/fuzzing/): generation is
reproducible from the seed, failure classification, the minimizer and
discovery gating. None of them compiles a mutant."""
from __future__ import annotations

import os
import subprocess
import sys

from harness import pyunit as t
from harness import seeds
from harness.config import TESTS_DIR, RunConfig
from harness.fuzzing import classify as c
from harness.fuzzing import mutate
from harness.fuzzing.campaign import record
from harness.fuzzing.minimize import ddmin, minimize
from harness.fuzzing.pool import hang_frames
from harness.kinds.fuzz import FuzzKind

_CORPUS = [
    ("a/one.fire", "int32 x = 1;\nint32 y = x + 2;\n"),
    ("b/two.fire", 'string s = "hi";\nif (true) { s = s + "!"; }\n'),
]
_DIGEST_SCRIPT = """
import hashlib, sys
sys.path.insert(0, sys.argv[1])
from harness.fuzzing import mutate
corpus = [("a/one.fire", "int32 x = 1;\\nint32 y = x + 2;\\n"), ("b/two.fire", "bool b = true;\\n")]
h = hashlib.sha256()
for i in range(200):
    case = mutate.generate("00000000000000ab", i, corpus)
    h.update(f"{case.origin}|{case.kind}|{case.text}".encode("utf-8"))
print(h.hexdigest())
"""


def test_generation_depends_only_on_seed_and_index():
    forward = [mutate.generate("00000000000000ab", i, _CORPUS) for i in range(100)]
    backward = [mutate.generate("00000000000000ab", i, _CORPUS) for i in reversed(range(100))]
    t.require_eq(forward, list(reversed(backward)))
    other = [mutate.generate("00000000000000ac", i, _CORPUS) for i in range(100)]
    t.require([x.text for x in other] != [x.text for x in forward])


def test_generation_ignores_hash_randomization():
    digests = {
        subprocess.run(
            [sys.executable, "-c", _DIGEST_SCRIPT, TESTS_DIR], check=True, capture_output=True,
            text=True, env=dict(os.environ, PYTHONHASHSEED=hash_seed), timeout=120,
        ).stdout
        for hash_seed in ("1", "2")
    }
    t.require_eq(len(digests), 1)


def test_corpus_is_sorted_and_stripped_of_expect_blocks():
    with t.tmpdir() as root:
        os.makedirs(os.path.join(root, "z"))
        for rel in ("z/b.fire", "z/a.fire", "c.fire"):
            with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
                f.write("int32 x = 1;\n/* EXPECT\n1\n*/\n")
        corpus = mutate.load_corpus(root)
    t.require_eq([rel for rel, _ in corpus], ["c.fire", "z/a.fire", "z/b.fire"])
    t.require(all("EXPECT" not in text for _, text in corpus))


def test_odd_length_seed_is_usable():
    t.require_eq(seeds.parse_master_seed("0x1"), "01")
    seeds.derive(seeds.parse_master_seed("abc"), "fuzz", "0")


def _lines(_file):
    return ["int32 x = 1;", ""]


def _run(*records, ok=False, **extra):
    return dict({"ok": ok, "records": list(records), "output": "", "escaped": None, "binary": None}, **extra)


def _diagnostic(line=1, column=1, code="FS-SEM-0001", **extra):
    return dict({"level": 40, "code": code, "file": "m.fire", "line": line, "column": column,
                 "message": "no 'x' here"}, **extra)


def _exc(kind="KeyError", frames=None, rules=()):
    return {"type": kind, "message": "boom", "rules": list(rules),
            "frames": frames or [["main.py", "compile_file", 1], ["ast_to_fir.py", "_call", 7]]}


def _signatures(*results):
    return [f.signature for f in c.classify(list(results), _lines)]


def test_diagnostic_and_binary_are_not_failures():
    rejected = _run(_diagnostic())
    t.require_eq(_signatures(rejected, rejected), [])
    built = _run(ok=True, binary="abc")
    t.require_eq(_signatures(built, built), [])


def test_wrapped_internal_exception_is_an_ice():
    wrapped = _run(_diagnostic(code="FS-CGEN-0002", exc=_exc()))
    t.require_eq(_signatures(wrapped), [("ICE", "KeyError", "ast_to_fir.py:_call:7")])
    verifier = _run(_diagnostic(code="FS-CGEN-0002", exc=_exc(
        "IRVerificationError", rules=[["FIRV-T1", "operand 'a' of 2"]])))
    t.require_eq(_signatures(verifier), [("ICE", "FIRV-T1", "operand '_' of N")])


def test_deliberate_rejections_are_not_ices():
    conversion = _run(_diagnostic(code="FS-CGEN-0002", exc=_exc("FIRConversionError")))
    t.require_eq(_signatures(conversion), [])
    handled = _run(_diagnostic(exc=_exc("ValueError")))
    t.require_eq(_signatures(handled), [])
    cycle = _run({"level": 40, "code": None, "message": "Import resolution failed: x",
                  "exc": _exc("RuntimeError", frames=[["imports.py", "resolve", 3]])})
    t.require_eq(_signatures(cycle), [])


def test_escaped_exception_silent_failure_hang_and_crash():
    escaped = _run(escaped=_exc("RecursionError", frames=[
        ["main.py", "compile_file", 1], ["parser/expressions.py", "a", 1],
        ["parser/expressions.py", "b", 2], ["lexer.py", "c", 3]]))
    t.require_eq(_signatures(escaped), [("TRACEBACK", "RecursionError", "parser/expressions.py")])
    t.require_eq(_signatures(_run()), [("NODIAG",)])
    t.require_eq(_signatures({"hang": [["lexer.py", "tokenize", 9]]}), [("HANG", "lexer.py:tokenize")])
    t.require_eq(_signatures({"died": 3221225725}), [("CRASH", "3221225725")])


def test_impossible_locations():
    for line, column, why in ((3, 1, "line past end of file"), (1, 99, "column past end of line"),
                              (-1, 0, "negative line or column")):
        with t.subtest(why):
            t.require_eq(_signatures(_run(_diagnostic(line, column)))[0][:2], ("BADLOC", why))
    for line, column in ((0, 0), (1, 13), (2, 1)):
        t.require_eq(_signatures(_run(_diagnostic(line, column))), [])


def test_second_run_must_match():
    first, second = _run(_diagnostic(column=1)), _run(_diagnostic(column=2))
    t.require_eq(_signatures(first, second), [("NONDET", "diagnostics", "FS-SEM-0001")])
    t.require_eq(_signatures(_run(ok=True, binary="a"), _run(ok=True, binary="b")), [("NONDET", "binary")])


def test_representative_is_the_lowest_case_whatever_the_order():
    failure = c.Failure(("NODIAG",), "")
    by_signature: dict = {}
    for index in (7, 2, 5):
        record(by_signature, [failure], mutate.FuzzCase(index, "a.fire", "tokens", ""))
    found = by_signature[("NODIAG",)]
    t.require_eq((found.index, found.count), (2, 3))


def test_hang_frames_keep_only_compiler_frames():
    dump = ('Timeout (0:00:30)!\nThread 0x1 (most recent call first):\n'
            '  File "C:\\repo\\firescript\\lexer.py", line 9 in tokenize\n'
            '  File "C:\\repo\\firescript\\tests\\harness\\fuzzing\\worker.py", line 3 in main\n')
    t.require_eq(hang_frames(dump), [["lexer.py", "tokenize", 9]])


def test_minimizer_reduces_to_the_failing_parts():
    t.require_eq(ddmin(list(range(50)), lambda items: 13 in items and 37 in items), [13, 37])
    source = "int32 a = 1;\nint32 b = a + BOOM + 2;\nint32 c = 3;\n"
    t.require_eq(minimize(source, lambda text: "BOOM" in text), "BOOM")
    t.require_eq(minimize(source, lambda text: "BOOM" in text, max_checks=0), source)


def test_fuzz_is_only_discovered_when_asked_for():
    t.require_eq(FuzzKind().discover(RunConfig()), [])
    t.require_eq(FuzzKind().discover(RunConfig(profile="ci")), [])
    t.require_eq(len(FuzzKind().discover(RunConfig(profile="full"))), 1)
    t.require_eq(len(FuzzKind().discover(RunConfig(selectors=["kind:fuzz"]))), 1)
