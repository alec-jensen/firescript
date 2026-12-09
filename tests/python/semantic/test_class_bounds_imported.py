"""Interface bounds on generic classes (T-IF-04b): the declaration-side rules for a class
that comes from another module. The diagnostic is reported in the provider's own file,
which a `//~` annotation in the importing file cannot cover, so these compile a provider +
entry pair and check the diagnostic codes and the file."""
from __future__ import annotations

import json
import os

from harness import pyunit as t

_ENTRY = (
    "import provider.{Named, Disc, Box};\n"
    "d: Disc = Disc();\n"
    "b: Box<Disc> = Box<Disc>(d);\n"
    "x: string = b.label();\n"
)

_HEADER = (
    "export interface Named { fn name(&this) -> string; }\n"
    "export class Disc implements Named {\n"
    "    public fn Disc(&mut this) { }\n"
    "    public override fn name(&this) -> string { return \"d\"; }\n"
    "}\n"
    "export class Rock { public fn Rock(&mut this) { } }\n"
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


_BOX_HEAD = (
    "export class Box<T: Named> {\n"
    "    item: T;\n"
    "    public fn Box(&mut this, item: T) { this.item = item; }\n"
)


def test_imported_class_unprovided_method_on_bounded_type_parameter():
    proc, found = _diagnostics(
        _BOX_HEAD
        + "    public fn label(&this) -> string { return this.item.greet(\"x\"); }\n}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_method_on_unbounded_type_parameter():
    proc, found = _diagnostics(
        "export class Box<T> {\n"
        "    item: T;\n"
        "    public fn Box(&mut this, item: T) { this.item = item; }\n"
        "    public fn label(&this) -> string { return this.item.name(); }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0017" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_bound_that_is_not_an_interface():
    proc, found = _diagnostics(
        "export class Box<T: Rock> {\n"
        "    item: T;\n"
        "    public fn Box(&mut this, item: T) { this.item = item; }\n"
        "    public fn label(&this) -> string { return \"x\"; }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_unknown_bound():
    proc, found = _diagnostics(
        "export class Box<T: Nonsense> {\n"
        "    item: T;\n"
        "    public fn Box(&mut this, item: T) { this.item = item; }\n"
        "    public fn label(&this) -> string { return \"x\"; }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in _codes(found), _codes(found))


def test_imported_class_union_bound():
    proc, found = _diagnostics(
        "export class Box<T: Union<int32, int64>> {\n"
        "    item: T;\n"
        "    public fn Box(&mut this, item: T) { this.item = item; }\n"
        "    public fn label(&this) -> string { return \"x\"; }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0013" in (proc.stdout + proc.stderr), proc.stdout + proc.stderr)


def test_imported_class_unsatisfied_bound_inside_provider():
    proc, found = _diagnostics(
        _BOX_HEAD
        + "    public fn label(&this) -> string { return this.item.name(); }\n}\n"
        + "export fn bad() -> Box<Rock>? { return null; }\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0012" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_enclosing_parameter_without_bound():
    proc, found = _diagnostics(
        _BOX_HEAD
        + "    public fn label(&this) -> string { return this.item.name(); }\n}\n"
        + "export class Wrap<U> {\n"
        "    inner: Box<U>?;\n"
        "    public fn Wrap(&mut this) { }\n"
        "}\n"
    )
    t.require_eq(proc.returncode, 1)
    t.require("FS-TYPE-0012" in _codes(found), _codes(found))
    t.require(_in_provider(found), found)


def test_imported_class_valid_bound_compiles():
    proc, found = _diagnostics(
        _BOX_HEAD
        + "    public fn label(&this) -> string { return this.item.name(); }\n}\n"
    )
    t.require_eq(proc.returncode, 0, proc.stdout + proc.stderr)
    t.require_eq(_codes(found), [])
