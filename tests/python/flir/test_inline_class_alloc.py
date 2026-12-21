"""Allocation-count check for inline class values (T-IF-05b-7a): a class value used as a local,
a by-value parameter or a by-value return value lives in a stack slot, so the lowered functions
that only make, copy, pass, return, borrow and drop such values call no heap allocator. The
sources are the run tests that show the same programs' behaviour end to end
(tests/sources/classes/inline_class_values.fire, tests/sources/nullable/nullable_class_inline.fire).
Since T-IF-05b-7b a class-typed field is embedded in its parent, so constructing, copying, reading,
mutating, reassigning and dropping a class with class-typed fields (nested three deep, generic,
inherited, nullable) allocates nothing per field either (tests/sources/classes/embedded_class_fields*.fire,
tests/sources/nullable/nullable_class_field_embedded.fire). Since T-IF-05b-7c array and buffer elements,
generator frame variables and yielded values are inline too: an array of class values is one
allocation (its buffer), an `ArrayList<C>` allocates only its buffer (on construction and growth),
and generators allocate nothing per value (tests/sources/arrays/arrays_inline_class_elements.fire,
tests/sources/std/collections/arraylist_inline_class_elements.fire,
tests/sources/generators/generators_inline_class_values.fire). Since T-IF-05b-7d a module-level
class variable is a cell in the global data area: initialising, reading, mutating, reassigning,
copying, moving into and dropping it allocates nothing
(tests/sources/memory/module_class_variable_inline.fire)."""
from __future__ import annotations

import functools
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


# Cached: the lowered module is only inspected, and every parametrised case of a source
# would otherwise recompile it from scratch.
@functools.lru_cache(maxsize=None)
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


# (category.test name, lowered function, allocations allowed: the buffers themselves)
_CELL_CASES = [
    # a fixed array of class values: the literal's buffer, nothing per element
    ("arrays.arrays_inline_class_elements", "elements", 1),
    ("arrays.arrays_inline_class_elements", "copies", 1),
    ("arrays.arrays_inline_class_elements", "pair", 1),
    ("arrays.arrays_inline_class_elements", "sum", 0),
    ("arrays.arrays_inline_class_elements", "names", 0),
    ("arrays.arrays_inline_class_elements", "__copy_arr_Counter", 1),
    # ArrayList<C>: one buffer on construction and on each growth, nothing per element
    ("std/collections.arraylist_inline_class_elements", "run", 0),
    ("std/collections.arraylist_inline_class_elements", "show", 0),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__ArrayList__Counter", 1),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__add__Counter", 1),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__get__Counter", 0),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__set__Counter", 0),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__removeLast__Counter", 0),
    ("std/collections.arraylist_inline_class_elements", "ArrayList__Counter__drop_in_place", 0),
    ("std/collections.arraylist_inline_class_elements", "__copy_into_ArrayList__Counter", 0),
    # generators taking, holding and yielding class values, and their consumers
    ("generators.generators_inline_class_values", "run", 0),
    ("generators.generators_inline_class_values", "counters__init", 0),
    ("generators.generators_inline_class_values", "counters__next", 0),
    ("generators.generators_inline_class_values", "relay__init", 0),
    ("generators.generators_inline_class_values", "relay__next", 0),
    ("generators.generators_inline_class_values", "peek__next", 0),
    ("generators.generators_inline_class_values", "enumerate__Counter__next", 0),
]


@t.params(_CELL_CASES)
def test_inline_elements_and_generator_values_do_not_allocate_per_value(case):
    test, name, allowed = case
    category, stem = test.split(".", 1)
    flir = _lower(f"tests/sources/{category}/{stem}.fire")
    func = _function(flir, name)
    allocations = _allocations(func)
    t.require(len(allocations) == allowed, f"{name} allocates {allocations}, expected {allowed}")


def test_array_elements_are_cells_of_the_class_struct():
    flir = _lower("tests/sources/arrays/arrays_inline_class_elements.fire")
    cell = flir.struct("__cell_Counter")
    fields = {n: (ft, o) for n, ft, o in cell.fields}
    t.require(fields["value"][0].kind == "struct" and fields["value"][0].struct_name == "Counter", cell.fields)
    t.require(fields["has"][1] >= flir.struct("Counter").size, cell.fields)


def test_generator_frame_holds_class_values_inline():
    flir = _lower("tests/sources/generators/generators_inline_class_values.fire")
    frame = flir.struct("__gen_counters")
    fields = {n: ft for n, ft, _o in frame.fields}
    t.require(fields["base"].kind == "struct" and fields["base"].struct_name == "Counter", frame.fields)
    t.require("base__has" in fields, frame.fields)


@t.params(["fs_main", "run", "read", "fresh", "G__drop_in_place"])
def test_module_level_class_variables_do_not_allocate(name):
    flir = _lower("tests/sources/memory/module_class_variable_inline.fire")
    func = _function(flir, name)
    t.require(not _allocations(func), f"{name} allocates: {_allocations(func)}")


def test_module_level_class_variables_are_cells_in_the_global_data_area():
    flir = _lower("tests/sources/memory/module_class_variable_inline.fire")
    globals_ = dict(flir.mutable_globals)
    for name, struct_name in (("gv_first", "__cell_G"), ("gv_maybe", "__cell_G"), ("gv_holder", "__cell_Holder")):
        gtype = globals_[name]
        t.require(gtype.kind == "struct" and gtype.struct_name == struct_name, (name, gtype.render()))
