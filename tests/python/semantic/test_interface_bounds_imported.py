"""Interface bounds on free generic functions (T-IF-04): the declaration-side rules
for a function that comes from another module. The diagnostic is reported in the
provider's own file, which a `//~` annotation in the importing file cannot cover, so
these compile a provider + entry pair and check the diagnostic codes and the file."""
from __future__ import annotations

import json
import os

from harness import pyunit as t

_ENTRY = (
    "import provider.{Named, Disc, run};\n"
    "d: Disc = Disc();\n"
    "x: string = run(d);\n"
)

_HEADER = (
    "export interface Named { fn name(&this) -> string; }\n"
    "export class Disc implements Named {\n"
    "    public fn Disc(&mut this) { }\n"
    "    public override fn name(&this) -> string { return \"d\"; }\n"
    "}\n"
)


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _diagnostics(provider_body: str):
    with t.tmpdir() as root:
        _write(os.path.join(root, "provider.fire"), _HEADER + provider_body)
        entry = os.path.join(root, "entry.fire")
        _write(entry, _ENTRY)
        proc = t.run_compiler(["--message-format", "json", "--check", entry])
        found = []
        for line in (proc.stdout + proc.stderr).splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("type") == "diagnostic":
                found.append(obj)
        return proc, found


def _codes(found) -> list[str]:
    return [str(d.get("code")) for d in found]


def _in_provider(found) -> bool:
    return all("provider.fire" in json.dumps(d) for d in found)


def test_imported_function_unprovided_method_on_bounded_type_parameter():
    proc, found = _diagnostics(
        "export fn run<T: Named>(&a: T) -> string { return a.greet(\"x\"); }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_function_method_on_unbounded_type_parameter():
    proc, found = _diagnostics(
        "export fn run<T>(&a: T) -> string { return a.name(); }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_function_bound_that_is_not_an_interface():
    proc, found = _diagnostics(
        "export fn run<T: Plain>(&a: T) -> string { return \"x\"; }\n"
        "export class Plain { public fn Plain(&mut this) { } }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_function_unknown_bound():
    proc, found = _diagnostics(
        "export fn run<T: Nonsense>(&a: T) -> string { return \"x\"; }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in _codes(found), _codes(found))


def test_imported_function_union_mixed_with_interface():
    proc, found = _diagnostics(
        "export fn run<T: Named + Union<int32, int64>>(&a: T) -> string { return \"x\"; }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in _codes(found) or "FS-TYPE-0013" in (proc.stdout + proc.stderr), found)


def test_imported_function_valid_bound_compiles():
    proc, found = _diagnostics(
        "export fn run<T: Named>(&a: T) -> string { return a.name(); }\n"
    )
    t.require_eq(proc.returncode, 0, proc.stdout + proc.stderr)
    t.require_eq(_codes(found), [])
