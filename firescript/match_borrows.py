"""Read-only borrows held by `match` payload bindings (docs/reference/match.md).

While an arm that binds a non-primitive payload field runs, the storage it was matched from must
not change: assigning to it (or to anything that contains it), moving it, or passing it to code
that could do so would free the payload under the binding.

The check is lexical (the whole arm). A module-level variable can also be changed by any function
that names it, so calling one of those is rejected too (language_model_redesign.md section 2.5).
"""

from typing import Optional

from enums import NodeTypes
from errors import SemanticError
from preprocessor import function_free_names

_PRIMITIVES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char",
    }
)
_CALLABLES = (
    NodeTypes.FUNCTION_DEFINITION,
    NodeTypes.GENERATOR_DEFINITION,
    NodeTypes.CLASS_METHOD_DEFINITION,
)
_CALLS = (
    NodeTypes.FUNCTION_CALL,
    NodeTypes.METHOD_CALL,
    NodeTypes.TYPE_METHOD_CALL,
    NodeTypes.CONSTRUCTOR_CALL,
    NodeTypes.SUPER_CALL,
)


def _place_path(node) -> Optional[tuple]:
    """`h.items[0].note` -> ("h", "items", "[]", "note"); None if not rooted at a variable."""
    if node is None:
        return None
    if node.node_type == NodeTypes.IDENTIFIER:
        return (node.name,)
    if node.node_type in (NodeTypes.FIELD_ACCESS, NodeTypes.ARRAY_ACCESS) and node.children:
        base = _place_path(node.children[0])
        if base is None:
            return None
        return base + ((node.name,) if node.node_type == NodeTypes.FIELD_ACCESS else ("[]",))
    return None


def _shown(path) -> str:
    return ".".join(path).replace(".[]", "[...]")


def _walk(node):
    yield node
    for child in node.children or []:
        if child is not None:
            yield from _walk(child)


def _call_key(node) -> Optional[str]:
    """The name a call is indexed under: functions and constructors by name, methods by method
    name alone (any class may be the target)."""
    name = (node.name or "").split("<", 1)[0]
    if node.node_type in (NodeTypes.METHOD_CALL, NodeTypes.TYPE_METHOD_CALL):
        return "." + name
    if node.node_type == NodeTypes.SUPER_CALL:
        return "super"
    return name


class MatchBorrowMixin:
    """Mixed into SemanticAnalyzer."""

    def _check_match_arm_borrow(self, scrutinee, arm, body) -> None:
        path = _place_path(scrutinee)
        if body is None or path is None or getattr(scrutinee, "is_explicit_move", False):
            return  # a temporary (or moved-in value): nothing else can reach it
        borrows = False
        for _field, local_name in getattr(arm, "bindings", []) or []:
            binding = self._lookup_binding(local_name)
            if binding is None or not binding.var_type:
                continue
            # A primitive binding is a copy of the field; everything else points into the enum.
            if binding.var_type.rstrip("?") not in _PRIMITIVES:
                borrows = True
        if not borrows:
            return
        is_global = self._binding_is_module_level(path[0])
        shown = _shown(path)
        for node in _walk(body):
            problem = self._match_borrow_problem(node, path, is_global)
            if problem:
                self.report_error(
                    SemanticError(
                        message=(
                            f"Cannot {problem} while a 'match' arm borrows '{shown}'; "
                            f"its payload bindings are read-only borrows"
                        )
                    ),
                    node,
                )

    def _match_borrow_problem(self, node, path, is_global) -> Optional[str]:
        """What `node` does that could change the borrowed place `path`, or None."""

        def covers(target) -> bool:  # `target` is the place itself or contains it
            return target is not None and path[: len(target)] == target

        nt = node.node_type
        if nt == NodeTypes.VARIABLE_ASSIGNMENT:
            return f"assign to '{node.name}'" if node.name == path[0] else None
        if nt == NodeTypes.ASSIGNMENT and node.children:
            target = _place_path(node.children[0])
            return f"assign to '{_shown(target)}'" if covers(target) else None
        if nt == NodeTypes.IDENTIFIER:
            if getattr(node, "is_explicit_move", False) and node.name == path[0]:
                return f"move '{node.name}'"
            return None
        if nt == NodeTypes.YIELD_STATEMENT:
            return "yield (the caller may change a module-level variable)" if is_global else None
        if nt not in _CALLS or node.name == "__drop":
            return None

        args = list(node.children or [])
        name = (node.name or "").split("<", 1)[0]
        callees = []  # the definitions this call may run
        if nt == NodeTypes.METHOD_CALL and args:
            receiver, args = args[0], args[1:]
            receiver_type = self._place_type(receiver)
            base = self._split_type_args(receiver_type)[0] if receiver_type else None
            mdef = self._find_method(base, node.name)
            if mdef is not None:
                callees = [mdef]
            else:  # unknown receiver type: any method of that name
                callees = [m for (_cls, mname), m in self.method_defs.items() if mname == node.name]
            if covers(_place_path(receiver)) and self._takes_mut_receiver(mdef):
                return f"call '&mut this' method '{node.name}' on '{_shown(_place_path(receiver))}'"
        elif nt == NodeTypes.TYPE_METHOD_CALL:
            callees = [self._find_method(getattr(node, "class_name", None), node.name)]
        else:
            callees = [self.function_defs.get(name) or self.method_defs.get((name, name))]

        for callee in callees:
            if callee is None:
                continue
            params = [
                p for p in callee.children
                if p.node_type == NodeTypes.PARAMETER
                and not (getattr(p, "is_receiver", False) or p.name == "this")
            ]
            for param, arg in zip(params, args):
                if getattr(param, "is_mutable_borrow", False) and covers(_place_path(arg)):
                    return f"pass '{_shown(_place_path(arg))}' to the '&mut' parameter '{param.name}'"

        if is_global and _call_key(node) in self._callables_reaching(path[0]):
            return f"call '{name}', which may access the module-level variable '{path[0]}',"
        return None

    def _find_method(self, class_name: Optional[str], method_name: str):
        seen = set()
        while class_name and class_name not in seen:
            seen.add(class_name)
            mdef = self.method_defs.get((class_name, method_name))
            if mdef is not None:
                return mdef
            cdef = self.class_defs.get(class_name)
            class_name = getattr(cdef, "base_class", None) if cdef is not None else None
        return None

    @staticmethod
    def _takes_mut_receiver(mdef) -> bool:
        return mdef is not None and any(
            p.node_type == NodeTypes.PARAMETER
            and (getattr(p, "is_receiver", False) or p.name == "this")
            and getattr(p, "is_mutable_borrow", False)
            for p in mdef.children
        )

    def _callables_reaching(self, global_name: str) -> set:
        """Call keys of everything that may access the module-level variable `global_name`,
        directly or through a call."""
        cache = self.__dict__.setdefault("_global_access_cache", {})
        if global_name in cache:
            return cache[global_name]
        bodies = []  # (key, free names, call keys)
        for top in self.ast.children:
            if top.node_type in _CALLABLES:
                bodies.append((top.name, top))
            elif top.node_type == NodeTypes.CLASS_DEFINITION:
                for member in top.children:
                    if member.node_type != NodeTypes.CLASS_METHOD_DEFINITION:
                        continue
                    if getattr(member, "is_constructor", False) or member.name == top.name:
                        bodies.append((top.name, member))
                        bodies.append(("super", member))
                    else:
                        bodies.append(("." + member.name, member))
        facts = [
            (key, global_name in function_free_names(body),
             {_call_key(n) for n in _walk(body) if n.node_type in _CALLS and n.name != "__drop"})
            for key, body in bodies
        ]
        reaching = {key for key, direct, _calls in facts if direct}
        changed = True
        while changed:
            changed = False
            for key, _direct, calls in facts:
                if key not in reaching and calls & reaching:
                    reaching.add(key)
                    changed = True
        cache[global_name] = reaching
        return reaching
