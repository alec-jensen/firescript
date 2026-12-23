"""Warning for a change made to a temporary copy.

A method cannot return a reference, so `rows.get(0)` is a copy of the element. In
`rows.get(0).add(x);` the change goes into that copy, which is then thrown away: `rows` stays as it
was. The program is valid, so this is a warning, not an error.

Only the value of an instance method call counts. A constructor or free function call returns a
value that need not be a copy of anything, and a move-only value is never a copy. A call whose
result is used is not reported either: the change may be beside the point.
"""

from typing import Optional

from enums import NodeTypes
from errors import TemporaryCopyWarning


class TemporaryCopyMixin:
    """Mixed into SemanticAnalyzer, called while it walks the merged AST."""

    def _init_temporary_copies(self) -> None:
        self._statement_ids: set[int] = set()
        self._warned_at: set[tuple] = set()

    def _note_statements(self, nodes) -> None:
        self._statement_ids.update(id(n) for n in nodes if n is not None)

    def _temporary_copy_source(self, place) -> Optional[object]:
        """The method call whose returned copy `place` is, or is a field or element of."""
        while place.node_type in (NodeTypes.FIELD_ACCESS, NodeTypes.ARRAY_ACCESS) and place.children:
            place = place.children[0]
        if place.node_type != NodeTypes.METHOD_CALL:
            return None
        type_text = self._value_type_of(place)
        if type_text and self.ownership_kinds().is_move_only(type_text.rstrip("?")):
            return None
        return place

    def _check_call_on_temporary_copy(self, node) -> None:
        """`node` is an instance method call that has been analyzed."""
        receiver = node.children[0]
        receiver_type = self._value_type_of(receiver)
        if not receiver_type or receiver_type.endswith("[]"):
            return
        tparam = self._bounded_receiver_param(receiver_type)
        if tparam is not None:
            found = self._find_bound_prototype(self._bounds_current_fn(), tparam, node.name)
            mdef = found[0] if found else None
        else:
            mdef = self.method_defs.get((self._split_type_args(receiver_type.rstrip("?"))[0], node.name))
        if mdef is None or getattr(mdef, "is_static", False):
            return
        # A `void` call is also a statement as the body of a `match` arm.
        if id(node) not in self._statement_ids and mdef.return_type != "void":
            return
        this = next((p for p in mdef.children if p.node_type == NodeTypes.PARAMETER), None)
        if this is None or this.name != "this" or not getattr(this, "is_mutable_borrow", False):
            return
        source = self._temporary_copy_source(receiver)
        if source is not None:
            self._warn_temporary_copy(f"'{node.name}' changes", source, node)

    def _check_assignment_to_temporary_copy(self, node) -> None:
        target = node.children[0] if node.children else None
        if target is None or target.node_type not in (NodeTypes.FIELD_ACCESS, NodeTypes.ARRAY_ACCESS):
            return
        source = self._temporary_copy_source(target)
        if source is not None:
            self._warn_temporary_copy("This assignment changes", source, target)

    def _warn_temporary_copy(self, change: str, source, node) -> None:
        # A method inherited from another class is analyzed once per class.
        source_file = getattr(node, "source_file", None)
        where = (source_file, node.index)
        if where in self._warned_at:
            return
        self._warned_at.add(where)
        self.report_warning(TemporaryCopyWarning(change=change, method=source.name), node.index, source_file)
