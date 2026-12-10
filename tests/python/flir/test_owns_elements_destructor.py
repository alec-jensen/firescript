"""The destructor of an `@owns_elements` class (std ArrayList, HashMap, Set) drops each live
element before freeing its buffer. `TypeDef.decorators` used to be left empty, so the element
loop was never emitted and an `ArrayList<string>` leaked every string; reading an element by value
copies it now (T-IF-05b-4b), so the loop is safe to run. The element and field drops live in
`<S>__drop_in_place` (T-IF-05b-7a: an inline local is dropped in place; `<S>__destroy` of a heap object
calls it and then frees the object)."""
from __future__ import annotations

import os
import re

from harness import pyunit as t

LIST_OF_STRINGS = """\
import @firescript/std.collections.ArrayList;
l: ArrayList<string> = ArrayList<string>();
l.add("a");
"""


def _flir(source: str) -> str:
    with t.tmpdir() as tmp:
        src = os.path.join(tmp, "prog.fire")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(source)
        proc = t.run_compiler(["--emit-flir", src], cwd=tmp)
        t.require_eq(proc.returncode, 0, proc.stderr)
        with open(os.path.join(tmp, "build", "prog.flir"), encoding="utf-8") as fh:
            return fh.read()


def _function(flir: str, name: str) -> str:
    match = re.search(rf"^func @{re.escape(name)}\(.*?^}}", flir, re.S | re.M)
    t.require(match is not None, f"no function {name} in the FLIR")
    return match.group(0)


def test_list_of_strings_destructor_frees_each_element():
    destroy = _function(_flir(LIST_OF_STRINGS), "ArrayList__string__drop_in_place")
    t.require("__owns_elements_i_data" in destroy, "the element loop is missing from the destructor")
    # Each element is freed inside the loop, then the buffer (the list itself is a local's slot).
    t.require(destroy.count("@impl_fs_rt_free") >= 2, destroy)


def test_list_of_ints_destructor_has_no_element_loop():
    flir = _flir(LIST_OF_STRINGS.replace("string", "int32").replace('"a"', "1"))
    t.require(
        "__owns_elements_i_data" not in _function(flir, "ArrayList__int32__drop_in_place"),
        "an int32 element needs no drop",
    )
