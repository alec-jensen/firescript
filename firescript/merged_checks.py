"""Checks on the merged AST that keep invalid programs out of AST->FIR.

The parser's type checker skips what it cannot resolve before imports are merged, and a few rules
(borrow aliasing, iteration borrows, values that have no text form) need whole-program knowledge.
Each of these used to surface as an internal compiler error.
"""

import re
from typing import List, Optional

from enums import NodeTypes
from errors import InvalidTypeError, MethodNotFoundError, SemanticError
from match_borrows import _PRIMITIVES, _place_path, _shown, _walk
from utils.type_utils import is_owned

_CAST_TARGETS = (_PRIMITIVES - {"char", "bool"}) | {"string"}

_VALUE_PARENTS = frozenset(
    {
        NodeTypes.VARIABLE_DECLARATION, NodeTypes.VARIABLE_ASSIGNMENT, NodeTypes.ASSIGNMENT,
        NodeTypes.COMPOUND_ASSIGNMENT, NodeTypes.BINARY_EXPRESSION, NodeTypes.EQUALITY_EXPRESSION,
        NodeTypes.RELATIONAL_EXPRESSION, NodeTypes.UNARY_EXPRESSION, NodeTypes.CAST_EXPRESSION,
        NodeTypes.FUNCTION_CALL, NodeTypes.METHOD_CALL, NodeTypes.TYPE_METHOD_CALL,
        NodeTypes.CONSTRUCTOR_CALL, NodeTypes.SUPER_CALL, NodeTypes.ENUM_VARIANT_CONSTRUCT,
        NodeTypes.ARRAY_LITERAL, NodeTypes.ARRAY_ACCESS, NodeTypes.FIELD_ACCESS,
        NodeTypes.RETURN_STATEMENT, NodeTypes.YIELD_STATEMENT,
    }
)
# Statements whose only value operand is one particular child.
_VALUE_CHILD = {
    NodeTypes.IF_STATEMENT: 0,
    NodeTypes.WHILE_STATEMENT: 0,
    NodeTypes.FOR_IN_STATEMENT: 1,
    NodeTypes.MATCH_EXPRESSION: 0,
}
# Node types `_check_void_operands` / `_check_text_conversion` can report on; every other node is skipped.
VOID_OPERAND_NODES = _VALUE_PARENTS | _VALUE_CHILD.keys()
TEXT_CONVERSION_NODES = (NodeTypes.CAST_EXPRESSION, NodeTypes.FUNCTION_CALL)


class MergedChecksMixin:
    """Mixed into SemanticAnalyzer."""

    def _fail(self, message: str, node) -> None:
        self.report_error(SemanticError(message=message, source_file=self.source_file), node)

    # -- values ---------------------------------------------------------------

    def _returns_nothing(self, node) -> bool:
        if node.node_type == NodeTypes.FUNCTION_CALL:
            fdef = self.function_defs.get(node.name)
            return (
                fdef is not None
                and fdef.node_type == NodeTypes.FUNCTION_DEFINITION
                and fdef.return_type in (None, "void")
            )
        if node.node_type == NodeTypes.METHOD_CALL:
            return (getattr(node, "return_type", None) or self._deferred_call_type(node)) == "void"
        return False

    def _check_void_operands(self, node) -> None:
        if node.node_type in _VALUE_PARENTS:
            if node.node_type == NodeTypes.FUNCTION_CALL and node.name == "__drop":
                return
            operands = node.children
        else:
            index = _VALUE_CHILD.get(node.node_type)
            operands = node.children[index:index + 1] if index is not None else []
        for child in operands:
            if child is not None and self._returns_nothing(child):
                self._invalid_type(f"'{child.name}' returns no value, so its result cannot be used", child)

    def _check_name_used_as_value(self, node) -> None:
        name = node.name
        if not self.check_references or self._lookup_binding(name) is not None:
            return
        if any(
            c.node_type == NodeTypes.VARIABLE_DECLARATION and c.name == name for c in self.ast.children
        ):
            return  # a module-level variable declared further down
        kind = (
            "a function" if name in self.function_defs
            else "a type" if name in self.class_defs or name in self.enum_variants
            else None
        )
        if kind:
            self._invalid_type(f"'{name}' is {kind}; it cannot be used as a value", node)

    # -- types that only resolve after the merge ------------------------------

    def _check_type_arity(self, type_str: Optional[str], node) -> None:
        """`Result<int32>` for a `class Result<T, E>`."""
        if not type_str:
            return
        base, args = self._split_type_args(type_str.rstrip("?").removesuffix("[]"))
        cdef = self.class_defs.get(base)
        if cdef is None and base in self.function_defs:
            self._invalid_type(f"'{base}' is a function, not a type", node)
        if cdef is not None and args:
            expected = len(getattr(cdef, "type_params", None) or [])
            if len(args) != expected:
                self._invalid_type(
                    f"'{base}' expects {expected} type argument(s), got {len(args)}", node
                )
        for arg in args:
            self._check_type_arity(arg, node)

    def _check_constructor_on_value(self, node) -> None:
        """`value.Box()`: a constructor makes a new object; it is not a method of one."""
        owner = self._type_of(node.children[0]) if node.children else None
        if not owner or owner.endswith("[]"):
            return
        base = owner.rstrip("?").split("<", 1)[0]
        if base == node.name and base in self.class_defs:
            self._invalid_type(f"The constructor of '{base}' cannot be called on a value", node)

    def _check_field_exists(self, node) -> None:
        if not self.check_references or not node.children:
            return
        owner = self._type_of(node.children[0])
        if not owner or owner.endswith("[]"):
            return
        base = owner.rstrip("?").split("<", 1)[0]
        seen = set()
        current = base if base in self.class_defs else None
        while current and current not in seen:
            seen.add(current)
            cdef = self.class_defs.get(current)
            if cdef is None:
                return
            if any(c.node_type == NodeTypes.CLASS_FIELD and c.name == node.name for c in cdef.children):
                return
            parent = getattr(cdef, "base_class", None)
            current = parent.split("<", 1)[0] if parent else None
        if base in self.class_defs:
            self._invalid_type(f"Type '{owner}' has no field '{node.name}'", node)

    def _check_callee_class(self, node) -> None:
        """A constructor or static call, resolved against the merged classes."""
        nt = node.node_type
        if nt == NodeTypes.TYPE_METHOD_CALL:
            type_str = getattr(node, "class_name", None) or ""
        else:
            type_str = node.name
        base = type_str.split("<", 1)[0]
        if not self.check_references or not base or base in self._enclosing_type_params():
            return
        if nt == NodeTypes.FUNCTION_CALL:
            if base in self.function_defs or (base not in self.class_defs and "<" not in type_str):
                return
        cdef = self.class_defs.get(base)
        if cdef is None:
            if nt == NodeTypes.TYPE_METHOD_CALL and base in self.enum_variants:
                return
            self._invalid_type(f"Unknown class or generic function '{base}'", node)
            return
        self._check_type_arity(type_str, node)
        if nt == NodeTypes.TYPE_METHOD_CALL:
            if not self._class_has_method(base, node.name):
                self.report_error(
                    MethodNotFoundError(type_name=type_str, method_name=node.name, source_file=self.source_file),
                    node,
                )
                return
            mdef = self.method_defs.get((base, node.name))
            type_args = self._split_type_args(type_str)[1] or list(getattr(node, "type_args", None) or [])
            class_params = list(getattr(cdef, "type_params", None) or [])
            if mdef is not None and (not class_params or len(type_args) == len(class_params)):
                params = [c for c in mdef.children if c.node_type == NodeTypes.PARAMETER and c.name != "this"]
                self._check_call_arguments(
                    node, node.children, params, dict(zip(class_params, type_args)),
                    f"'{base}.{node.name}'", False,
                )
            return
        mdef = self.method_defs.get((base, base))
        if mdef is None:
            return
        params = [
            c for c in mdef.children
            if c.node_type == NodeTypes.PARAMETER
            and not (bool(getattr(c, "is_receiver", False)) or c.name == "this")
        ]
        type_args = self._split_type_args(type_str)[1]
        class_params = list(getattr(cdef, "type_params", None) or [])
        subst = dict(zip(class_params, type_args))
        self._check_call_arguments(
            node, node.children, params, subst, f"constructor '{base}'", False,
            not class_params or bool(subst),
        )

    def _check_variant_payload(self, node) -> None:
        enum_name = getattr(node, "class_name", None)
        fields = self.enum_variants.get(enum_name or "", {}).get(node.name)
        if fields is None or len(fields) != len(node.children):
            return
        for (field, expected), arg in zip(fields, node.children):
            actual = self._type_of(arg)
            kind, detail = self._argument_problem(expected.rstrip("?"), expected.endswith("?"), arg, actual, True)
            if kind == "mismatch":
                self._invalid_type(
                    f"Payload '{field}' of '{enum_name}.{node.name}' expected type {expected}, got {actual}", arg
                )
            elif kind == "null":
                self._invalid_type(f"Payload '{field}' of '{enum_name}.{node.name}' cannot be null", arg)
            elif kind == "range":
                self._invalid_type(detail, arg)

    def _check_return_type(self, returned) -> None:
        """A returned value the parser could not type (it involves a call into another module)."""
        if not self.callable_stack:
            return
        declared = self.callable_stack[-1][0]
        actual = self._type_of(returned)
        if not declared or declared == "void" or declared.startswith("generator<") or not actual:
            return
        params = self._enclosing_type_params()
        if params & set(re.findall(r"\w+", f"{declared} {actual}")):
            return
        kind, _ = self._argument_problem(declared.rstrip("?"), declared.endswith("?"), returned, actual, False)
        if kind == "mismatch":
            self._invalid_type(f"Cannot return {actual} from a function that returns {declared}", returned)

    # -- values with no text form ---------------------------------------------

    def _stringified_params(self) -> dict:
        """function name -> indexes of the type-parameter parameters its body converts to
        `string`, directly or by passing them on (`println` and whatever calls it)."""
        cached = getattr(self, "_stringified", None)
        if cached is not None:
            return cached
        result: dict = {}
        generic = {
            name: fdef for name, fdef in self.function_defs.items() if getattr(fdef, "type_params", None)
        }
        changed = True
        while changed:
            changed = False
            for name, fdef in generic.items():
                params = [c for c in fdef.children if c.node_type == NodeTypes.PARAMETER]
                names = {p.name: i for i, p in enumerate(params) if p.var_type in fdef.type_params}
                found = result.get(name, set())
                new = set(found)
                for inner in _walk(fdef):
                    operands = []
                    if inner.node_type == NodeTypes.CAST_EXPRESSION and inner.name == "string":
                        operands = inner.children[:1]
                    elif inner.node_type == NodeTypes.FUNCTION_CALL and inner.name != name:
                        operands = [
                            arg for i, arg in enumerate(inner.children) if i in result.get(inner.name, ())
                        ]
                    new.update(names[o.name] for o in operands
                               if o.node_type == NodeTypes.IDENTIFIER and o.name in names)
                if new != found:
                    result[name] = new
                    changed = True
        self._stringified = result
        return result

    def _require_text_form(self, expr) -> None:
        type_str = self._type_of(expr)
        if not type_str:
            # A bare generic constructor (`Set()`) has no type yet, but it is still an object.
            if expr.node_type != NodeTypes.FUNCTION_CALL or expr.name not in self.class_defs:
                return
            type_str = expr.name
        element = type_str.rstrip("?")
        while element.endswith("[]"):
            element = element[:-2].rstrip("?")
        base = element.split("<", 1)[0]
        context = self._bounds_fn_stack[-1] if self._bounds_fn_stack else None
        if base in (getattr(context, "type_params", None) or []):
            return  # checked at each instantiation (_stringified_params)
        if base in self.class_defs or base in self.enum_variants:
            self._invalid_type(f"Cannot convert a value of type {type_str} to string", expr)

    def _check_text_conversion(self, node) -> None:
        if node.node_type == NodeTypes.CAST_EXPRESSION:
            if node.name not in _CAST_TARGETS:
                self._invalid_type(f"Cannot cast to '{node.name}'", node)
            elif node.name == "string" and node.children:
                self._require_text_form(node.children[0])
        elif node.node_type == NodeTypes.FUNCTION_CALL:
            for i in sorted(self._stringified_params().get(node.name, ())):
                if i < len(node.children):
                    self._require_text_form(node.children[i])

    # -- aliasing within one call ----------------------------------------------

    def _check_call_aliasing(self, node) -> None:
        args = list(node.children or [])
        receiver = None
        if node.node_type == NodeTypes.METHOD_CALL:
            if not args:
                return
            receiver, args = args[0], args[1:]
            receiver_type = self._type_of(receiver)
            base = receiver_type.split("<", 1)[0] if receiver_type else None
            callee = self._find_method(base, node.name)
        elif node.node_type == NodeTypes.FUNCTION_CALL:
            callee = self.function_defs.get(node.name)
        else:
            return
        if callee is None:
            return
        params = [
            p for p in callee.children
            if p.node_type == NodeTypes.PARAMETER
            and not (getattr(p, "is_receiver", False) or p.name == "this")
        ]
        uses: dict = {}  # variable -> [(mode, argument, parameter)]
        if receiver is not None and receiver.node_type == NodeTypes.IDENTIFIER:
            uses[receiver.name] = [("borrow", receiver, None)]
        for param, arg in zip(params, args):
            if arg.node_type != NodeTypes.IDENTIFIER:
                continue
            if getattr(param, "is_mutable_borrow", False):
                mode = "&mut"
            elif getattr(param, "is_borrowed", False):
                mode = "borrow"
            else:
                mode = "move" if getattr(arg, "is_explicit_move", False) else "copy"
            uses.setdefault(arg.name, []).append((mode, arg, param))
        for name, found in uses.items():
            modes = [mode for mode, _arg, _param in found]
            strings = any(
                param is not None and mode == "&mut" and param.var_type == "string"
                for mode, _arg, param in found
            )
            if "move" in modes and len(modes) > 1:
                self._fail(f"Cannot move '{name}' and also use it in the same call", found[-1][1])
            elif modes.count("&mut") > 1:
                self._fail(f"Cannot pass '{name}' to two '&mut' parameters of one call", found[-1][1])
            elif strings and "borrow" in modes:
                self._fail(f"Cannot borrow '{name}' and also pass it as '&mut' in the same call", found[-1][1])
        for param, arg in zip(params, args):
            # Reassigning a `&mut` string frees the old one, which the callee must not be
            # able to reach through the module-level variable's own name as well.
            if (
                getattr(param, "is_mutable_borrow", False)
                and param.var_type == "string"
                and arg.node_type == NodeTypes.IDENTIFIER
                and self._binding_is_module_level(arg.name)
                and callee.name in self._callables_reaching(arg.name)
            ):
                self._fail(
                    f"Cannot pass the module-level variable '{arg.name}' as '&mut' to "
                    f"'{callee.name}', which also accesses it by name",
                    arg,
                )

    # -- assignment through `&mut` ----------------------------------------------

    def _check_mut_borrow_reassignment(self, node) -> None:
        """A `&mut` primitive, plain-data class or string can be assigned; other types would
        need the new value written back through a reference, which is not supported."""
        if not self._mutable_borrow_stack or node.name not in self._mutable_borrow_stack[-1]:
            return
        binding = self._lookup_binding(node.name)
        if binding is None or not binding.var_type or binding.var_type in self._enclosing_type_params():
            return
        if binding.is_array or (binding.var_type != "string" and is_owned(binding.var_type, False)):
            type_str = binding.var_type + ("[]" if binding.is_array else "")
            self._fail(
                f"Cannot assign a new value to the '&mut' parameter '{node.name}' of type {type_str}; "
                f"change its {'elements' if binding.is_array else 'fields'} instead",
                node,
            )

    # -- iteration borrows -------------------------------------------------------

    def _generator_borrows(self, call) -> list:
        """The places a generator created by `call` keeps borrowing."""
        if call is None:
            return []
        args = list(call.children or [])
        places = []
        if call.node_type == NodeTypes.FUNCTION_CALL:
            callee = self.function_defs.get(call.name)
        else:
            return []
        if callee is None or callee.node_type != NodeTypes.GENERATOR_DEFINITION:
            return []
        params = [p for p in callee.children if p.node_type == NodeTypes.PARAMETER]
        for param, arg in zip(params, args):
            if not getattr(param, "is_borrowed", False):
                continue
            if not param.is_array and param.var_type in _PRIMITIVES:
                continue
            path = _place_path(arg)
            if path is not None:
                places.append(path)
        return places

    def _check_borrowed_while(self, places, nodes, holder: str) -> None:
        for path in places:
            is_global = self._binding_is_module_level(path[0])
            for root in nodes:
                for node in _walk(root):
                    problem = self._match_borrow_problem(node, path, is_global)
                    if problem:
                        self._fail(f"Cannot {problem} while {holder} borrows '{_shown(path)}'", node)

    def _check_stored_generators(self, statements: List) -> None:
        for i, statement in enumerate(statements):
            if statement.node_type != NodeTypes.VARIABLE_DECLARATION or not statement.children:
                continue
            if not (statement.var_type or "").startswith("generator<"):
                continue
            places = self._generator_borrows(statement.children[0])
            if places:
                self._check_borrowed_while(places, statements[i + 1:], f"the generator '{statement.name}'")

    def _check_for_in(self, loop_var, collection, body) -> None:
        coll_type = self._type_of(collection)
        if coll_type and self._enclosing_type_params() & set(re.findall(r"\w+", coll_type)):
            # A generic generator's declared type: substitute what the arguments tell us.
            coll_type = self._deferred_call_type(collection) or coll_type
        if coll_type:
            coll_type = coll_type.rstrip("?")
            if coll_type.endswith("[]"):
                element = coll_type[:-2]
            elif coll_type == "string":
                element = "char"
            elif coll_type.startswith("generator<"):
                element = coll_type[len("generator<"):-1]
            else:
                element = None
                self._invalid_type(
                    f"Cannot iterate over a value of type {coll_type}: 'for ... in' requires an "
                    f"array, a string, or a generator",
                    collection,
                )
            declared = loop_var.var_type if loop_var is not None else None
            params = self._enclosing_type_params()
            if element and declared and not params & set(re.findall(r"\w+", f"{element} {declared}")):
                norm = lambda t: t.replace(" ", "").rstrip("?")
                if element == "char" and coll_type == "string" and declared == "string":
                    pass  # each character may also be taken as a one-character string
                elif norm(declared) != norm(element) and not self._is_subclass(norm(element), norm(declared)):
                    self._invalid_type(
                        f"Loop variable '{loop_var.name}' is declared {declared}, but the loop "
                        f"produces {element}",
                        loop_var,
                    )
        if body is None or getattr(collection, "is_explicit_move", False):
            return
        place = _place_path(collection)
        places = [place] if place is not None else self._generator_borrows(collection)
        self._check_borrowed_while(places, [body], "a 'for ... in' loop")
