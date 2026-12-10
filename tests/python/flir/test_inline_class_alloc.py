"""Allocation-count check for inline class values (T-IF-05b-7a): a class value used as a local,
a by-value parameter or a by-value return value lives in a stack slot, so the lowered functions
that only make, copy, pass, return, borrow and drop such values call no heap allocator. The
sources are the run tests that show the same programs' behaviour end to end
(tests/sources/classes/inline_class_values.fire, tests/sources/nullable/nullable_class_inline.fire).
Field stores still box into a heap object until T-IF-05b-7b, so constructors that fill a
class-typed field are not checked here."""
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
