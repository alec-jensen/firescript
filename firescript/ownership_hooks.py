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

Diagnostics only: the hooks are not invoked by generated code yet.
"""
from typing import Optional

from enums import NodeTypes
from errors import DropHookCallError, DropHookNeedsUniqueError, UniqueWithCopyHookError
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
