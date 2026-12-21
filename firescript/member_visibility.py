# firescript/member_visibility.py
"""
Member visibility checks (`private` / `protected` / `public`) for the semantic analyzer.

A member of a class is private unless declared otherwise (docs/spec/06-declarations.md,
decl.vis.*). The parser records `visibility` and `declaring_class` on every class
field and method node (including the copies a derived class gets of its base
class's members). The checks here run on the merged AST, so they cover classes
imported from other modules as well as classes in the same file.

`internal` is not implemented yet.
"""
import re
from typing import Optional, Dict, Set, List, Tuple

from enums import NodeTypes
from errors import VisibilityError


def _strip_generic(type_name: Optional[str]) -> Optional[str]:
    if not type_name:
        return None
    return type_name.split("<", 1)[0]


# Node types `_check_member_visibility` can report on; every other node is skipped.
VISIBILITY_CHECKED_NODES = frozenset({
    NodeTypes.FIELD_ACCESS, NodeTypes.METHOD_CALL, NodeTypes.TYPE_METHOD_CALL,
    NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL, NodeTypes.SUPER_CALL,
})

class VisibilityMixin:
    """Mixed into SemanticAnalyzer; relies on its class_defs, _lookup_binding and report_error."""

    def _init_visibility(self) -> None:
        # Class whose body is being analyzed (None outside any class body).
        self._vis_ctx: List[Optional[str]] = []
        self._vis_reported: Set[Tuple[int, str]] = set()

    # -- class hierarchy helpers ------------------------------------------------

    def _vis_base_of(self, class_name: str) -> Optional[str]:
        cdef = self.class_defs.get(class_name)
        return _strip_generic(getattr(cdef, "base_class", None)) if cdef is not None else None

    def _vis_is_derived(self, cls: Optional[str], ancestor: Optional[str]) -> bool:
        """Whether `cls` is `ancestor` or inherits (transitively) from it."""
        seen: Set[str] = set()
        cur = cls
        while cur and cur not in seen:
            if cur == ancestor:
                return True
            seen.add(cur)
            cur = self._vis_base_of(cur)
        return False

    def _vis_find_member(
        self, class_name: str, name: str, want_field: bool, constructor: bool = False
    ) -> Optional["ASTNode"]:  # noqa: F821
        """The declaration of member `name` found from `class_name` up its base chain."""
        seen: Set[str] = set()
        cur: Optional[str] = class_name
        while cur and cur not in seen and cur in self.class_defs:
            seen.add(cur)
            for child in self.class_defs[cur].children:
                if child.name != name:
                    continue
                if getattr(child, "declaring_class", cur) != cur:
                    continue  # an inherited copy; the original is further up
                if want_field:
                    if child.node_type == NodeTypes.CLASS_FIELD:
                        return child
                elif child.node_type == NodeTypes.CLASS_METHOD_DEFINITION:
                    if bool(getattr(child, "is_constructor", False)) == constructor:
                        return child
            cur = self._vis_base_of(cur)
        return None

    # -- expression types -------------------------------------------------------

    def _vis_type_of(self, node) -> Optional[str]:
        if node is None:
            return None
        if node.node_type == NodeTypes.IDENTIFIER:
            binding = self._lookup_binding(node.name)
            if binding is not None and binding.var_type:
                return f"{binding.var_type}[]" if binding.is_array else binding.var_type
            return None
        rt = getattr(node, "return_type", None)
        if isinstance(rt, str) and rt:
            return rt
        if node.node_type == NodeTypes.FIELD_ACCESS and node.children:
            owner = self._vis_class_of(node.children[0])
            if owner is None:
                return None
            field = self._vis_find_member(owner, node.name, want_field=True)
            if field is None or not field.var_type:
                return None
            ftype = field.var_type + ("[]" if field.is_array else "")
            return self._vis_substitute(ftype, node.children[0], owner)
        if node.node_type == NodeTypes.METHOD_CALL and node.children:
            owner = self._vis_class_of(node.children[0])
            if owner is None:
                return None
            method = self._vis_find_member(owner, node.name, want_field=False)
            rtype = getattr(method, "return_type", None) if method is not None else None
            if not rtype:
                return None
            return self._vis_substitute(rtype, node.children[0], owner)
        return None

    def _vis_substitute(self, type_str: str, receiver, owner: str) -> str:
        """Replace the owner class's type parameters by the receiver's type arguments."""
        cdef = self.class_defs.get(owner)
        params = list(getattr(cdef, "type_params", []) or [])
        if not params:
            return type_str
        recv_type = self._vis_type_of(receiver) or ""
        recv_type = recv_type[:-1] if recv_type.endswith("?") else recv_type
        _, targs = self._split_type_args(recv_type)
        if len(targs) != len(params):
            return type_str
        subst = dict(zip(params, targs))
        return re.sub(r"\w+", lambda m: subst.get(m.group(0), m.group(0)), type_str)

    def _vis_class_of(self, node) -> Optional[str]:
        """Name of the class an expression evaluates to (None when unknown or not a class)."""
        t = self._vis_type_of(node)
        if not t or t.endswith("[]"):
            return None
        if t.endswith("?"):
            t = t[:-1]
        base = _strip_generic(t)
        return base if base in self.class_defs else None

    # -- the check ---------------------------------------------------------------

    def _check_member_visibility(self, node) -> None:
        nt = node.node_type
        if nt == NodeTypes.FIELD_ACCESS and node.children:
            owner = self._vis_class_of(node.children[0])
            if owner is not None:
                member = self._vis_find_member(owner, node.name, want_field=True)
                self._vis_check_access(node, member, "Field", node.name, owner)
        elif nt == NodeTypes.METHOD_CALL and node.children:
            owner = self._vis_class_of(node.children[0])
            if owner is not None:
                member = self._vis_find_member(owner, node.name, want_field=False)
                self._check_drop_hook_call(node, member, node.name)
                self._vis_check_access(node, member, "Method", node.name, owner)
        elif nt == NodeTypes.TYPE_METHOD_CALL:
            class_name = _strip_generic(getattr(node, "class_name", None))
            if class_name in self.class_defs:
                member = self._vis_find_member(class_name, node.name, want_field=False)
                self._vis_check_access(node, member, "Static method", node.name, None)
        elif nt in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
            class_name = _strip_generic(node.name)
            if class_name in self.class_defs:
                member = self._vis_find_member(class_name, class_name, want_field=False, constructor=True)
                self._vis_check_access(node, member, "Constructor", class_name, None)
        elif nt == NodeTypes.SUPER_CALL:
            super_class = _strip_generic(getattr(node, "super_class", None))
            if super_class in self.class_defs:
                member = self._vis_find_member(super_class, super_class, want_field=False, constructor=True)
                self._vis_check_access(node, member, "Constructor", super_class, None)

    def _vis_check_access(
        self, node, member, kind: str, name: str, recv_class: Optional[str]
    ) -> None:
        """Report when `member` (found through an expression of class `recv_class`, or
        through the class name when None) is not accessible from the current class body."""
        if member is None:
            return
        visibility = getattr(member, "visibility", "public")
        if visibility == "public":
            return
        decl = getattr(member, "declaring_class", None)
        if decl is None:
            return
        ctx = self._vis_ctx[-1] if self._vis_ctx else None
        if visibility == "private":
            if ctx == decl:
                return
        elif visibility == "protected":
            if ctx == decl:
                return
            if ctx is not None and self._vis_is_derived(ctx, decl):
                # In a derived class a protected instance member is reachable only
                # through an expression of the derived class (or a subclass of it).
                if recv_class is None or self._vis_is_derived(recv_class, ctx):
                    return
        else:
            return  # unknown visibility word: nothing to enforce
        key = (node.index, name)
        if key in self._vis_reported:
            return
        self._vis_reported.add(key)
        label = f"{kind} '{name}'" if kind != "Constructor" else f"Constructor of '{name}'"
        if visibility == "private":
            where = f"is private to class '{decl}'"
        else:
            where = (
                f"is protected in class '{decl}'; it is accessible only in '{decl}' and in classes "
                f"derived from it, through an instance of the derived class"
            )
        self.report_error(VisibilityError(detail=f"{label} {where}", source_file=self.source_file), node)
