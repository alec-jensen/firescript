"""Tier-2 heap-token allocation-lifecycle verifier for FLIR functions.

Implements FLIRV-A1-A5 and FLIRV-M4 from
docs/internal/development/ir_verifier_spec.md sections 5.3-5.4. FLIRV-M5
(null discipline) is not implemented here -- see that spec's section 8.2.
Only runs against a function that already passed Tier-1 checks
(FLIRV-S/T/M1-M3), which guarantee a well-formed CFG with valid dominance.

An intraprocedural forward dataflow tracks the state of *heap tokens*:
values produced by a call that returns a fresh heap allocation (per
flir/runtime_abi.py's RETURNS_FRESH effect, or a call to a
non-runtime FLIRFunction returning a `ptr<...>` -- lowering has no other
source of a fresh pointer). Token identity is tracked through slot
stores/loads (the pattern every normal local variable lowers to --
SlotStore/SlotLoad -- see flir/lowering.py's var_store/var_load): a
`slotstore` of a tracked token's value makes subsequent `slotload`s of
that slot resolve to the same token. Aliasing through struct fields,
arrays, or generator frames is not tracked (a value re-derived via
`load`/`ptradd` is treated as opaque) -- this is a deliberate,
conservative narrowing: under-detecting a leak/misuse of an untracked
alias is preferred over false positives on the many struct/array/frame
access patterns lowering already generates correctly. See
ir_verifier_spec.md section 8 for the same policy applied at the FIR
ownership-verifier layer.

States: LIVE (allocated, not yet freed or transferred away), FREED. A
token that "escapes" -- stored as a struct/array field value, passed as
an argument to a call other than a freeing call or a recognized
borrow-only runtime call, or returned -- is dropped from tracking
entirely: this function is no longer responsible for it (matches the FIR
ownership verifier's stance that a transferred value's downstream fate
isn't this function's concern), so it is not reported as a leak
(FLIRV-A4), nor are further references to it checked.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional, Union

from flir.ir import (
    BinOp,
    Br,
    Call,
    ConstStr,
    FLIRBlock,
    FLIRFunction,
    FLIRModule,
    FLIRStruct,
    FLIRType,
    FInst,
    FValue,
    GlobalAddr,
    GlobalLoad,
    Load,
    PtrAdd,
    Ret,
    SlotAddr,
    SlotLoad,
    SlotStore,
    Store,
)
from flir.runtime_abi import MemoryEffect, runtime_signature
from ir_analysis import CFG, Violation, forward_dataflow

# A token identity is either a "temp" (the (block_id, index) position of the
# defining Call instruction) -- position-keyed, not id()-keyed, for
# determinism across runs -- or a "slot" (a named local the token was
# stored into via SlotStore, tracked so later SlotLoads of that name
# resolve to the same token).
Identifier = tuple[str, object]


class HeapState(Enum):
    LIVE = "live"
    FREED = "freed"
    MAYBE_FREED = "maybe_freed"


def _meet_one(a: HeapState, b: HeapState) -> HeapState:
    if a == b:
        return a
    return HeapState.MAYBE_FREED


class _State:
    """Dataflow state: token states plus the current slot->token aliasing.

    Immutable by convention (transfer() always builds a fresh copy);
    equality/copy support the forward_dataflow fixpoint driver.
    """

    __slots__ = ("tokens", "slot_alias", "top")

    def __init__(self, tokens: Optional[dict[Identifier, HeapState]] = None, slot_alias: Optional[dict[str, Identifier]] = None, top: bool = False):
        # `top` marks the not-yet-visited sentinel: the identity of the meet
        # (see _meet_states), so an unprocessed back-edge predecessor does
        # not erase what the already-visited predecessors established.
        self.top = top
        self.tokens: dict[Identifier, HeapState] = dict(tokens) if tokens else {}
        self.slot_alias: dict[str, Identifier] = dict(slot_alias) if slot_alias else {}

    def copy(self) -> "_State":
        new = _State.__new__(_State)
        new.top = self.top
        new.tokens = self.tokens.copy()
        new.slot_alias = self.slot_alias.copy()
        return new

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _State) and self.top == other.top and self.tokens == other.tokens and self.slot_alias == other.slot_alias


def _meet_states(states: list[_State]) -> _State:
    # TOP (unvisited) states are the meet's identity: drop them. If every
    # incoming state is still TOP, the result is TOP too.
    live = [st for st in states if not st.top]
    if not live:
        return _State(top=True) if states else _State()
    if len(live) == 1:
        # Nothing to combine; a state is never mutated once built (transfer
        # always works on a copy), so it can be shared as the join result.
        return live[0]
    states = live
    tokens: dict[Identifier, HeapState] = dict(states[0].tokens)
    slot_alias: dict[str, Identifier] = dict(states[0].slot_alias)
    for other in states[1:]:
        # A token id is position-keyed to the one instruction that created
        # it (see _process's fresh-token handling), which does not
        # dominate every predecessor of a join the way a named FIR binding
        # does (L1's dominance guarantee doesn't apply here) -- e.g. a
        # branch that skips the block defining the token entirely. A key
        # missing from one predecessor's tokens/slot_alias is therefore
        # one that predecessor never reached, not one that "isn't live
        # past this join anyway": intersect instead of union, dropping
        # anything not present (and, for tokens, meet-combined) on every
        # incoming path.
        for key in list(tokens.keys()):
            if key not in other.tokens:
                del tokens[key]
            else:
                tokens[key] = _meet_one(tokens[key], other.tokens[key])
        for name in list(slot_alias.keys()):
            if slot_alias.get(name) != other.slot_alias.get(name):
                del slot_alias[name]
    return _State(tokens, slot_alias)


_FREEING_SUFFIX = "__destroy"


def _runtime_name(callee: str) -> str:
    """Strip the "impl_" prefix flir/lowering.py's rt_call() adds when a
    fs_rt_* entry point has a firescript-implemented body (the common
    case -- see request_function()): the call's actual FLIR callee is
    "impl_fs_rt_free", not "fs_rt_free". RUNTIME_ABI is keyed by the
    unprefixed name, so lookups against it must undo this first."""
    return callee[len("impl_"):] if callee.startswith("impl_") else callee


def _is_freeing_call(callee: str) -> bool:
    name = _runtime_name(callee)
    return name == "fs_rt_free" or callee.endswith(_FREEING_SUFFIX)


class _HeapChecker:
    def __init__(
        self,
        module: FLIRModule,
        function: FLIRFunction,
        func_index: dict[str, FLIRFunction],
        struct_index: dict[str, FLIRStruct],
        cfg: CFG,
        def_positions: dict[int, tuple[str, int]],
        violations: list[Violation],
    ):
        self.module = module
        self.function = function
        self.func_index = func_index
        self.struct_index = struct_index
        self.cfg = cfg
        self.def_positions = def_positions
        self.violations = violations
        # See ownership_verifier.py's identical buffering: the worklist
        # driver calls transfer() speculatively, possibly several times per
        # block, on intermediate not-yet-converged states. Violations found
        # while processing a block go into `_out`, a buffer that transfer()
        # replaces on every visit; only the buffer from each block's last
        # visit (the one run on its converged in-state) is reported.
        self._out: list[Violation] = violations
        self._mutable_global_names: Optional[set[str]] = None

        # Which (block_id, index) positions are themselves the origin of a
        # fresh heap token, and which struct each token points to (for A5).
        # `fresh_ident` is the same set keyed by id(instruction), holding
        # the token identity a use of that instruction's result resolves to.
        self.token_origin_pointee: dict[tuple[str, int], Optional[str]] = {}
        self.fresh_ident: dict[int, Identifier] = {}
        for block in function.blocks:
            block_id = block.id
            if Call not in map(type, block.instructions):
                continue
            for idx, inst in enumerate(block.instructions):
                if self._is_fresh_token(inst):
                    pos = (block_id, idx)
                    self.token_origin_pointee[pos] = inst.result_type.pointee
                    self.fresh_ident[id(inst)] = ("temp", pos)

    # -- token provenance --------------------------------------------------

    def _is_fresh_token(self, inst: FInst) -> bool:
        if not isinstance(inst, Call):
            return False
        if inst.result_type is None or inst.result_type.kind != "ptr":
            return False
        if inst.metadata.get("sret"):
            # A by-value class result: the callee returns the caller's own destination slot
            # (flir/lowering.py, "Inline class values"), not an allocation.
            return False
        sig = runtime_signature(_runtime_name(inst.callee))
        if sig is not None:
            return sig.effect == MemoryEffect.RETURNS_FRESH
        # A call to a non-runtime (user, monomorphized) function returning
        # a pointer: lowering has no other way to produce a pointer value
        # than an allocation inside that callee, so treat it the same as a
        # RETURNS_FRESH runtime call -- ownership of the result transfers
        # to this function, exactly like FIR-level own-mode returns.
        return inst.callee in self.func_index

    def _is_borrow_only_call(self, callee: str) -> bool:
        sig = runtime_signature(_runtime_name(callee))
        if sig is not None:
            return sig.effect in (MemoryEffect.BORROWS, MemoryEffect.RETURNS_FRESH)
        return False

    # -- identifier resolution ----------------------------------------------

    def _identifier_of(self, value: FValue, state: _State) -> Optional[Identifier]:
        inst = value.instruction
        if isinstance(inst, SlotLoad):
            return state.slot_alias.get(inst.name)
        return self.fresh_ident.get(id(inst))

    def emit(self, rule_id: str, message: str, block: FLIRBlock, index: int, inst: FInst) -> None:
        text = inst.format(self._safe_resolve)
        self._out.append(Violation(rule_id, "FLIR", self.function.name, message, block.id, index, text))

    def _safe_resolve(self, value: FValue) -> str:
        pos = self.def_positions.get(id(value.instruction))
        return f"%{pos[0]}[{pos[1]}]" if pos else f"<{value.instruction.opcode}?>"

    def _ident_text(self, ident: Identifier) -> str:
        kind, payload = ident
        if kind == "slot":
            return f"slot '{payload}'"
        block_id, idx = payload
        return f"<token %{block_id}[{idx}]>"

    # -- structural provenance (A3, M4) --------------------------------------

    def _resolved_origin(self, value: FValue, state: _State) -> FInst:
        """Follow one hop of must-alias slot resolution, then return the
        (possibly still slot-load) originating instruction for a
        structural provenance check (A3/M4)."""
        inst = value.instruction
        if isinstance(inst, SlotLoad):
            ident = state.slot_alias.get(inst.name)
            if ident is not None and ident[0] == "temp":
                block_id, idx = ident[1]
                block = next((b for b in self.function.blocks if b.id == block_id), None)
                if block is not None and idx < len(block.instructions):
                    return block.instructions[idx]
        return inst

    def _check_free_provenance(self, value: FValue, state: _State, block: FLIRBlock, index: int, inst: FInst) -> None:
        origin = self._resolved_origin(value, state)
        if not isinstance(origin, (ConstStr, SlotAddr, GlobalAddr, GlobalLoad, PtrAdd)):
            return
        if isinstance(origin, GlobalLoad):
            if self._mutable_global_names is None:
                self._mutable_global_names = {n for n, _ in self.module.mutable_globals}
            if origin.name in self._mutable_global_names:
                # A mutable module-level variable holds a real heap pointer
                # (e.g. an owned string global being reassigned and its old
                # value freed); only read-only global constants are non-heap.
                return
        self.emit("FLIRV-A3", f"free/destroy argument is not a heap-allocation base pointer ({origin.opcode})", block, index, inst)

    def _check_readonly_store_base(self, base: FValue, state: _State, block: FLIRBlock, index: int, inst: FInst) -> None:
        origin = self._resolved_origin(base, state)
        if isinstance(origin, ConstStr):
            self.emit("FLIRV-M4", "store base is read-only data (strconst)", block, index, inst)

    # -- destructor totality (A5) --------------------------------------------

    def _struct_needs_destructor(self, struct_name: Optional[str]) -> bool:
        if struct_name is None or struct_name not in self.struct_index:
            return False
        struct = self.struct_index[struct_name]
        for _fname, ftype, _offset in struct.fields:
            if ftype.kind == "ptr":
                return True
            if (
                ftype.kind == "struct"
                and ftype.struct_name != struct_name
                and ftype.struct_name in self.struct_index
                and self.struct_index[ftype.struct_name].kind == "class"
                and self._struct_needs_destructor(ftype.struct_name)
            ):
                return True  # an embedded class value with owned fields of its own
        for layout in struct.variant_layouts.values():
            for _fname, ftype, _offset in layout:
                if ftype.kind == "ptr":
                    return True
        return False

    # -- per-instruction processing ------------------------------------------

    def _use_ident(self, ident: Identifier, state: _State, block: FLIRBlock, index: int, inst: FInst) -> None:
        cur = state.tokens.get(ident)
        if cur is HeapState.FREED or cur is HeapState.MAYBE_FREED:
            what = "freed" if cur is HeapState.FREED else "possibly freed (on some paths)"
            self.emit("FLIRV-A2", f"use of {self._ident_text(ident)}, which is {what}", block, index, inst)

    def _use(self, value: FValue, state: _State, block: FLIRBlock, index: int, inst: FInst) -> None:
        ident = self._identifier_of(value, state)
        if ident is not None:
            self._use_ident(ident, state, block, index, inst)

    def _escape(self, value: FValue, state: _State) -> None:
        ident = self._identifier_of(value, state)
        if ident is not None:
            state.tokens.pop(ident, None)

    def _process(self, block: FLIRBlock, index: int, inst: FInst, state: _State) -> None:
        t = type(inst)
        tokens = state.tokens

        if t is SlotStore:
            ident = self._identifier_of(inst.operands[0], state)
            if ident is not None:
                self._use_ident(ident, state, block, index, inst)
                state.slot_alias[inst.name] = ident
            else:
                state.slot_alias.pop(inst.name, None)
            return

        # With no token tracked, a use can't find a freed one and an escape
        # has nothing to drop, so the plain-use handling below is skipped.
        if t is Load or t is Br:
            if tokens:
                self._use(inst.operands[0], state, block, index, inst)
            return

        if t is Store:
            base, value = inst.operands[0], inst.operands[1]
            if tokens:
                self._use(base, state, block, index, inst)
            self._check_readonly_store_base(base, state, block, index, inst)
            if tokens:
                self._escape(value, state)
            return

        if t is Call:
            callee = inst.callee
            runtime_name = _runtime_name(callee)
            if runtime_name == "fs_rt_free" or callee.endswith(_FREEING_SUFFIX):
                self._process_free(inst, runtime_name, state, block, index)
            elif tokens:
                borrow_only = self._is_borrow_only_call(callee)
                for arg in inst.operands:
                    self._use(arg, state, block, index, inst)
                    if not borrow_only:
                        self._escape(arg, state)
            fresh = self.fresh_ident.get(id(inst))
            if fresh is not None:
                tokens[fresh] = HeapState.LIVE
            return

        if t is Ret:
            if tokens:
                for value in inst.operands:
                    self._use(value, state, block, index, inst)
                    self._escape(value, state)
            return

        if tokens:
            for operand in inst.operands:
                self._use(operand, state, block, index, inst)

    def _process_free(self, inst: Call, runtime_name: str, state: _State, block: FLIRBlock, index: int) -> None:
        """A call to fs_rt_free or a generated `<S>__destroy`: A3 provenance,
        A5 destructor totality, then the token's FREED transition (A1)."""
        target = inst.operands[0]
        self._check_free_provenance(target, state, block, index, inst)
        # A5 is structural (the argument's *static* pointee type),
        # not gated on dataflow-token tracking: the dominant
        # fs_rt_free-on-a-struct-field pattern (every generated
        # destructor's recursive field free) frees a `load` result,
        # an alias this analysis doesn't track as a token (see the
        # module docstring) -- but the rule still applies to it.
        if runtime_name == "fs_rt_free":
            pointee = target.value_type.pointee if target.value_type is not None else None
            # A struct's own generated `<S>__destroy` legitimately
            # frees S's own backing allocation directly as its
            # final step, after already recursively
            # freeing/destroying each owned field individually
            # earlier in the same function (see
            # flir/lowering.py's ensure_destructor/
            # ensure_enum_destructor) -- that terminal self-free is
            # not the "should have called the destructor instead"
            # mistake this rule targets.
            is_own_destructor_self_free = pointee is not None and self.function.name == f"{pointee}__destroy"
            # A heap object whose bytes moved into inline storage is released
            # without running its destructor (the fields already transferred) --
            # tagged `shallow_free` by lowering.py.
            is_shallow_free = bool(inst.metadata.get("shallow_free"))
            if self._struct_needs_destructor(pointee) and not is_own_destructor_self_free and not is_shallow_free:
                self.emit("FLIRV-A5", f"fs_rt_free called directly on '{pointee}', which has owned fields -- call its destructor instead", block, index, inst)
        ident = self._identifier_of(target, state)
        if ident is not None:
            cur = state.tokens.get(ident)
            if cur is HeapState.FREED or cur is HeapState.MAYBE_FREED:
                what = "freed" if cur is HeapState.FREED else "possibly freed (on some paths)"
                self.emit("FLIRV-A1", f"{self._ident_text(ident)} is {what} again", block, index, inst)
            state.tokens[ident] = HeapState.FREED

    def _check_leaks_at_ret(self, block: FLIRBlock, index: int, inst: FInst, state: _State) -> None:
        # A4 is narrowed to tokens currently referenced by a named slot --
        # see the module docstring's "named vs. anonymous" note. A token
        # that is live but was never stored into any slot is a pure
        # expression-temporary (e.g. an intermediate concatenation result
        # never bound to a local); the FIR ownership verifier does not
        # track those at all (ir_verifier_spec.md section 8), for the same
        # reason: ast_to_fir.py has no expression-temporary lifetime
        # tracking anywhere in the pipeline, so treating every one as a
        # must-be-freed value surfaces a real, but enormous and
        # untargeted, pre-existing leak class -- string concatenation
        # chains are typical -- rather than a specific lowering bug.
        named: Optional[set] = None
        for ident, st in state.tokens.items():
            if st is HeapState.LIVE:
                if named is None:
                    named = set(state.slot_alias.values())
                if ident in named:
                    self.emit("FLIRV-A4", f"{self._ident_text(ident)} is still live at this Return (leaked)", block, index, inst)

    def run(self) -> None:
        function = self.function
        if not function.blocks:
            return
        if not self.fresh_ident:
            self._run_without_tokens()
            return
        entry = function.blocks[0].id
        entry_state = _State()
        # forward_dataflow seeds every out-state with `bottom`; using the TOP
        # sentinel makes unvisited predecessors (loop back-edges on the
        # first pass) neutral in the meet instead of emptying the header.
        bottom = _State(top=True)
        block_by_id = {b.id: b for b in function.blocks}
        # Violations found by each block's most recent transfer() visit.
        found: dict[str, list[Violation]] = {}

        def transfer(block_id: str, in_state: _State) -> _State:
            block = block_by_id[block_id]
            out = found[block_id] = []
            self._out = out
            if in_state.top:
                return in_state
            state = in_state.copy()
            for idx, inst in enumerate(block.instructions):
                self._process(block, idx, inst, state)
                if type(inst) is Ret:
                    self._check_leaks_at_ret(block, idx, inst, state)
            return state

        # transfer() runs speculatively, possibly several times per block, on
        # intermediate not-yet-converged in-states. A block's last visit is
        # always on its final in-state (forward_dataflow stores each in-state
        # before calling transfer), so once the fixpoint is reached `found`
        # holds exactly what a separate reporting pass would find.
        forward_dataflow(self.cfg, transfer, _meet_states, entry_state, bottom)
        reachable = self.cfg.reachable
        for block in function.blocks:
            if block.id in reachable:
                self.violations.extend(found[block.id])

    def _run_without_tokens(self) -> None:
        """A function with no fresh-token call has no tokens and so no slot
        aliases: only the structural checks (A3, A5, M4) can fire, and they
        don't depend on dataflow state."""
        state = _State()
        reachable = self.cfg.reachable
        self._out = self.violations
        for block in self.function.blocks:
            if block.id not in reachable:
                continue
            for idx, inst in enumerate(block.instructions):
                t = type(inst)
                if t is Call or t is Store:
                    self._process(block, idx, inst, state)


def verify_heap_lifecycle(
    module: FLIRModule,
    function: FLIRFunction,
    func_index: dict[str, FLIRFunction],
    struct_index: dict[str, FLIRStruct],
    cfg: CFG,
    def_positions: dict[int, tuple[str, int]],
    violations: list[Violation],
) -> None:
    _HeapChecker(module, function, func_index, struct_index, cfg, def_positions, violations).run()
