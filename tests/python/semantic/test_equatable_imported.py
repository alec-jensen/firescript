"""`==` and `!=` need `Equatable` (T-IF-05): the provider-side rules for a function or class
that comes from another module. The diagnostic is reported in the provider's own file, which a
`//~` annotation in the importing file cannot cover, so these compile a provider + entry pair
and check the diagnostic codes and the file."""
from __future__ import annotations

import json
import os

from harness import pyunit as t

_ENTRY = (
    "import provider.{Plain, Box, same};\n"
    "p: Plain = Plain(1);\n"
    "b: Box<int32> = Box<int32>(1);\n"
)

_HEADER = (
    "export class Plain {\n"
    "    public v: int32;\n"
    "    public fn Plain(&mut this, v: int32) { this.v = v; }\n"
    "}\n"
)


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _diagnostics(provider_body: str, entry_text: str = _ENTRY):
    with t.tmpdir() as root:
        _write(os.path.join(root, "provider.fire"), _HEADER + provider_body)
        entry = os.path.join(root, "entry.fire")
        _write(entry, entry_text)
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


def test_imported_function_equals_on_unbounded_type_parameter():
    proc, found = _diagnostics(
        "export fn same<T>(&a: T, &b: T) -> bool { return a == b; }\n"
        "export class Box<T: Equatable> {\n"
        "    public fn Box(&mut this, v: T) { }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_not_equals_on_unbounded_type_parameter():
    proc, found = _diagnostics(
        "export fn same<T: Equatable>(&a: T, &b: T) -> bool { return a != b; }\n"
        "export class Box<T> {\n"
        "    v: T;\n"
        "    public fn Box(&mut this, v: T) { this.v = v; }\n"
        "    public fn has(&this, &o: T) -> bool { return this.v != o; }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_function_equals_on_class_that_is_not_equatable():
    proc, found = _diagnostics(
        "export fn same<T: Equatable>(&a: T, &b: T) -> bool { return a == b; }\n"
        "export fn plainSame(&a: Plain, &b: Plain) -> bool { return a == b; }\n"
        "export class Box<T: Equatable> {\n"
        "    public fn Box(&mut this, v: T) { }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-SEM-0014" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_bounded_function_and_class_compile():
    proc, found = _diagnostics(
        "export fn same<T: Equatable>(&a: T, &b: T) -> bool { return a == b; }\n"
        "export class Box<T: Equatable> {\n"
        "    v: T;\n"
        "    public fn Box(&mut this, v: T) { this.v = v; }\n"
        "    public fn has(&this, &o: T) -> bool { return this.v == o; }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 0, proc.stdout + proc.stderr)
    t.require_eq(_codes(found), [])
