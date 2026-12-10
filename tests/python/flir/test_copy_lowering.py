"""Unit tests for the generated copy helpers in firescript/flir/lowering.py (`__copy_into_<S>`,
`__copy_<T>`, `__copy_arr_<E>`), driven with hand-built type definitions. The run tests in
tests/sources/classes/copy_*.fire show the behaviour end to end; these pin what a run test
cannot observe: a class with a string field is not copied bitwise (both copies sharing one
string), and a trivially copyable class is."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from fir import FIRModule, TypeDef, make_simple  # noqa: E402
from flir.ir import Call  # noqa: E402
from flir.lowering import FIRToFLIRLowering  # noqa: E402

INT32 = make_simple("int32")
STRING = make_simple("string")


def _lowering_with(*types: TypeDef) -> FIRToFLIRLowering:
    module = FIRModule("firescript")
    for td in types:
        module.add_type(td)
    return FIRToFLIRLowering(module)


def _callees(lowering: FIRToFLIRLowering, func_name: str) -> list[str]:
    func = next(f for f in lowering.flir.functions if f.name == func_name)
    return [i.callee for b in func.blocks for i in b.instructions if isinstance(i, Call)]


def test_class_with_string_field_is_not_a_bitwise_copy():
    tag = TypeDef("Tag", fields=[("text", STRING), ("k", INT32)])
    lowering = _lowering_with(tag)
    t.require(not lowering._bitwise_copy("Tag"), "a string field must be duplicated")
    struct = lowering.ensure_struct("Tag", [])
    name = lowering.ensure_copy_into(struct)
    t.require("fs_rt_str_dup" in _callees(lowering, name), _callees(lowering, name))


def test_trivially_copyable_class_is_a_bitwise_copy():
    point = TypeDef("Point", category="inline", fields=[("x", INT32), ("y", INT32)])
    lowering = _lowering_with(point)
    t.require(lowering._bitwise_copy("Point"), "all-scalar class copies bitwise")
    t.require(lowering._bitwise_copy("int32"), "a primitive copies bitwise")
    t.require(not lowering._bitwise_copy("string"), "a string does not")
    t.require(not lowering._bitwise_copy("int32[]"), "an array does not")


def test_class_nested_in_another_copies_through_its_own_helper():
    # Tag has a string field, so it is not trivially copyable: it is embedded in the holder
    # (T-IF-05b-7b) and the holder's copy calls Tag's own copy_into at the field's offset
    # (not the heap `__copy_Tag`).
    tag = TypeDef("Tag", fields=[("text", STRING)])
    holder = TypeDef("Holder", fields=[("tag", make_simple("Tag")), ("n", INT32)])
    lowering = _lowering_with(tag, holder)
    t.require(not lowering._is_inline_str("Tag"), "a class with a string field is not inline")
    struct = lowering.ensure_struct("Holder", [])
    name = lowering.ensure_copy_into(struct)
    callees = _callees(lowering, name)
    t.require("__copy_into_Tag" in callees, callees)
    t.require(not any(c.startswith("__copy_Tag") for c in callees), callees)


def test_class_of_primitives_is_inline_per_instantiation():
    point = TypeDef("Point", fields=[("x", INT32), ("y", INT32)])
    box = TypeDef("Box", fields=[("v", make_simple("T"))], generic_params=["T"])
    lowering = _lowering_with(point, box)
    t.require(lowering._is_inline_str("Point"), "a class of primitives is inline")
    t.require(lowering._is_inline_str("Box<int32>"), "Box<int32> is inline")
    t.require(lowering._is_inline_str("Box<Point>"), "Box<Point> is inline")
    t.require(not lowering._is_inline_str("Box<string>"), "Box<string> is on the heap")


def test_array_copy_helper_duplicates_owned_elements():
    lowering = _lowering_with()
    name = lowering.ensure_copy_array("string")
    t.require("fs_rt_str_dup" in _callees(lowering, name), _callees(lowering, name))
    plain = lowering.ensure_copy_array("int32")
    t.require("fs_rt_mem_copy" in _callees(lowering, plain), _callees(lowering, plain))
    t.require("fs_rt_str_dup" not in _callees(lowering, plain), "int32 elements copy as bytes")
