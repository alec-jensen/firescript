"""Allocation-count check for inline class values (T-IF-05b-7a): a class value used as a local,
a by-value parameter or a by-value return value lives in a stack slot, so the lowered functions
that only make, copy, pass, return, borrow and drop such values call no heap allocator. The
sources are the run tests that show the same programs' behaviour end to end
(tests/sources/classes/inline_class_values.fire, tests/sources/nullable/nullable_class_inline.fire).
Since T-IF-05b-7b a class-typed field is embedded in its parent, so constructing, copying, reading,
mutating, reassigning and dropping a class with class-typed fields (nested three deep, generic,
inherited, nullable) allocates nothing per field either (tests/sources/classes/embedded_class_fields*.fire,
tests/sources/nullable/nullable_class_field_embedded.fire)."""
from __future__ import annotations

import logging
import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

import main as main_mod  # noqa: E402
from ast_to_fir import ASTToFIRConverter  # noqa: E402
from compiler_pipeline import CompilerPipeline  # noqa: E402
from flir import FIRToFLIRLowering  # noqa: E402
from flir.ir import Call, SlotDecl  # noqa: E402

_ALLOCATORS = ("fs_rt_alloc_zeroed", "impl_fs_rt_alloc_zeroed")


def _lower(rel_path: str):
    path = os.path.join(REPO_ROOT, rel_path)
    with open(path, "r", encoding="utf-8") as f:
        source = f.read()
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        pipeline = CompilerPipeline(source, path, path)
        ast = pipeline.parse()
        if pipeline.has_imports():
            ast = pipeline.resolve_imports()
        ast = pipeline.preprocess()
        analyzer = pipeline.analyze_semantics()
        t.require(not analyzer.errors, [str(e) for e in analyzer.errors])
        fir = ASTToFIRConverter(ast, module_name="alloc_check").convert()
        return FIRToFLIRLowering(fir, runtime_module=main_mod._runtime_fir_module()).lower()
    finally:
        logging.disable(previous)


def _function(flir, name: str):
    found = [f for f in flir.functions if f.name == name]
    t.require(found, f"no lowered function {name}: {[f.name for f in flir.functions][:40]}")
    return found[0]


def _allocations(func) -> list[str]:
    return [
        i.callee for b in func.blocks for i in b.instructions
        if isinstance(i, Call) and i.callee in _ALLOCATORS
    ]


def _struct_slots(func) -> set[str]:
    return {
        i.slot_type.struct_name for b in func.blocks for i in b.instructions
        if isinstance(i, SlotDecl) and i.slot_type.kind == "struct"
    }


@t.params([
    ("fs_main", "main: locals, copies, moves, reassignment, loop locals"),
    ("make", "a local returned by value"),
    ("describe", "a `&` borrow"),
    ("retitle", "a `&mut` borrow"),
    ("consume", "a by-value parameter dropped in place"),
    ("pick", "by-value parameters, one returned and one dropped"),
    ("total", "a by-value parameter of a class with a list field"),
])
def test_class_values_do_not_allocate(case):
    name, _what = case
    flir = _lower("tests/sources/classes/inline_class_values.fire")
    func = _function(flir, name)
    t.require(not _allocations(func), f"{name} allocates: {_allocations(func)}")


def test_class_locals_live_in_struct_slots():
    flir = _lower("tests/sources/classes/inline_class_values.fire")
    slots = _struct_slots(_function(flir, "fs_main"))
    t.require({"Doc", "Bag"} <= slots, slots)


@t.params(["find", "show", "orDefault", "fs_main"])
def test_nullable_class_values_do_not_allocate(name):
    flir = _lower("tests/sources/nullable/nullable_class_inline.fire")
    func = _function(flir, name)
    t.require(not _allocations(func), f"{name} allocates: {_allocations(func)}")


# (category.test name, lowered function) under tests/sources
_EMBEDDED_CASES = [
    # nested three deep: Outer { Mid { Inner } }, with copy and drop hooks
    ("classes.embedded_class_fields", "fs_main"),
    ("classes.embedded_class_fields", "makeOuter"),
    ("classes.embedded_class_fields", "Mid__copy"),
    ("classes.embedded_class_fields", "__copy_into_Outer"),
    ("classes.embedded_class_fields", "__copy_into_Mid"),
    ("classes.embedded_class_fields", "Outer__drop_in_place"),
    ("classes.embedded_class_fields", "Mid__drop_in_place"),
    # a generic class holding a class in its `T` field, and an inherited class field
    ("classes.embedded_class_fields_generic_inherited", "fs_main"),
    ("classes.embedded_class_fields_generic_inherited", "Base__Base"),
    ("classes.embedded_class_fields_generic_inherited", "Labeled__Labeled"),
    ("classes.embedded_class_fields_generic_inherited", "__copy_into_Box__Item"),
    ("classes.embedded_class_fields_generic_inherited", "__copy_into_Labeled"),
    ("classes.embedded_class_fields_generic_inherited", "Box__Item__drop_in_place"),
    ("classes.embedded_class_fields_generic_inherited", "Labeled__drop_in_place"),
    # a `C?` field set, replaced, cleared and copied
    ("nullable.nullable_class_field_embedded", "fs_main"),
    # field reassignment dropping the old value
    ("classes.classes_regression_field_assign_drops_old", "fs_main"),
    ("classes.classes_regression_field_assign_drops_old", "Slot__Slot"),
    ("classes.classes_regression_field_assign_drops_old", "Slot__replace"),
]


@t.params(_EMBEDDED_CASES)
def test_embedded_class_fields_do_not_allocate(case):
    test, name = case
    category, stem = test.split(".", 1)
    flir = _lower(f"tests/sources/{category}/{stem}.fire")
    func = _function(flir, name)
    t.require(not _allocations(func), f"{name} allocates: {_allocations(func)}")


def test_class_fields_are_embedded_in_the_parent_struct():
    flir = _lower("tests/sources/classes/embedded_class_fields.fire")
    outer = flir.struct("Outer")
    mid_t = dict((n, ft) for n, ft, _o in outer.fields)
    t.require(mid_t["mid"].kind == "struct" and mid_t["mid"].struct_name == "Mid", outer.fields)
    t.require("mid__has" in mid_t, outer.fields)
    t.require(outer.size > flir.struct("Mid").size, (outer.size, flir.struct("Mid").size))
