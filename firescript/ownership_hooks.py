# firescript/ownership_hooks.py
"""
Checks on `unique` classes and the `copy` / `drop` hooks (docs/spec/07-values.md,
value.unique.*, value.copy.*, value.drop.*), run on the merged AST so they cover classes
imported from other modules as well as ones in the same file.

The parser recognizes the hooks and checks their signatures and visibility (FS-VAL-0015,
FS-VAL-0016, FS-DECL-0005) and marks each valid hook method with `hook_kind`. Here:

- a class that defines a drop hook must be `unique` (declared, or inherited) or define a
  copy hook (FS-VAL-0011);
- a `unique` class (declared, or inherited) must not define a copy hook (FS-VAL-0012);
- user code must not call a drop hook (FS-VAL-0014; see `check_drop_hook_call`).

The hooks are called by generated code (flir/lowering.py): a drop hook before the class's
field drops, a copy hook in place of the derived field-wise copy. This module also checks the
built-in `x.copy()` call (FS-VAL-0001).
"""
from typing import Optional

from enums import NodeTypes
from errors import (
    CopyOfMoveOnlyError,
    DropHookCallError,
    DropHookNeedsUniqueError,
    SemanticError,
    UniqueWithCopyHookError,
)
from ownership_kind import OwnershipKinds


class OwnershipHooksMixin:
    """Mixed into SemanticAnalyzer; relies on its class_defs, enum_variants, _conf_report
    and report_error."""

    def ownership_kinds(self) -> OwnershipKinds:
        """Derived ownership predicates over the merged AST's classes and enums."""
        kinds = getattr(self, "_ownership_kinds", None)
        if kinds is None:
            kinds = OwnershipKinds(self.class_defs, self.enum_variants)
            self._ownership_kinds = kinds
        return kinds

    def _check_ownership_hooks(self) -> None:
        kinds = self.ownership_kinds()
        for cname, cdef in self.class_defs.items():
            copy_hook = None
            drop_hook = None
            for m in cdef.children:
                if (
                    m.node_type != NodeTypes.CLASS_METHOD_DEFINITION
                    or getattr(m, "declaring_class", cname) != cname
                ):
                    continue
                if getattr(m, "hook_kind", None) == "copy":
                    copy_hook = m
                elif getattr(m, "hook_kind", None) == "drop":
                    drop_hook = m
            sf = getattr(cdef, "source_file", None)
            unique = kinds.is_unique_class(cname)
            if drop_hook is not None and not unique and copy_hook is None:
                self._conf_report(
                    DropHookNeedsUniqueError(
                        detail=(
                            f"Class '{cname}' defines a drop hook, so it must be declared 'unique' "
                            f"or define a copy hook"
                        ),
                        source_file=sf,
                    ),
                    drop_hook.index, sf,
                )
            if unique and copy_hook is not None:
                why = "declared" if getattr(cdef, "is_unique", False) else "inherited as"
                self._conf_report(
                    UniqueWithCopyHookError(
                        detail=f"Class '{cname}' is {why} 'unique' and must not define a copy hook",
                        source_file=sf,
                    ),
                    copy_hook.index, sf,
                )

    def _check_drop_hook_call(self, node, member: Optional[object], name: str) -> None:
        """Report an explicit call of a class's drop hook (`x.drop()`); the language alone
        calls it."""
        if member is None or getattr(member, "hook_kind", None) != "drop":
            return
        self.report_error(
            DropHookCallError(
                detail=f"The drop hook '{name}' is called only by the language; user code cannot call it",
                source_file=self.source_file,
            ),
            node,
        )

    def _check_builtin_copy(self, node, receiver, receiver_type: Optional[str], receiver_is_array: bool) -> None:
        """`x.copy()`: mark the node and report a receiver that cannot be copied.

        A move-only type is FS-VAL-0001 ("cannot be copied; use move"). A copyable type
        whose copy would need an array length the compiler does not know is reported as an
        ordinary semantic error rather than failing during code generation."""
        node.is_builtin_copy = True
        full = None
        if receiver_type is not None:
            full = receiver_type + "[]" if receiver_is_array else receiver_type
        else:
            full = self._resolve_deferred_expr_type(receiver)
        if not full:
            return
        if not getattr(node, "return_type", None):
            node.return_type = full
        kinds = self.ownership_kinds()
        if kinds.is_move_only(full):
            self.report_error(
                CopyOfMoveOnlyError(
                    detail=f"'{full}' cannot be copied; use move",
                    source_file=self.source_file,
                ),
                node,
            )
            return
        why = kinds.copy_blocker(full)
        if why:
            self.report_error(
                SemanticError(message=f"cannot copy '{full}': {why}", source_file=self.source_file),
                node,
            )
