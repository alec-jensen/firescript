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
    GenericCopyOfMoveOnlyError,
    DropHookCallError,
    DropHookNeedsUniqueError,
    RecursiveClassError,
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
        self._check_recursive_classes(kinds)

    def _check_recursive_classes(self, kinds: OwnershipKinds) -> None:
        """A class is stored inline, so it cannot contain itself (FS-DECL-0053): reported at
        the class's own field that starts the cycle (or the class, for a cycle through its
        base class)."""
        for cname, cdef in self.class_defs.items():
            path = kinds.recursive_path(cname)
            if not path:
                continue
            first_field = path[0][1]
            via = " -> ".join(f"{c}.{f}" if f != "<base>" else f"{c} (base class)" for c, f in path)
            at = cdef
            for m in cdef.children:
                if (
                    m.node_type == NodeTypes.CLASS_FIELD
                    and m.name == first_field
                    and getattr(m, "declaring_class", cname) == cname
                ):
                    at = m
                    break
            sf = getattr(cdef, "source_file", None)
            self._conf_report(
                RecursiveClassError(
                    detail=(
                        f"Class '{cname}' contains itself ({via} -> {cname}); a class value is stored "
                        f"inline, so it cannot contain itself (hold it in an array or a collection instead)"
                    ),
                    source_file=sf,
                ),
                getattr(at, "index", None), sf,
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

    def _is_move_source(self, expr) -> bool:
        """True if `expr` is a bare identifier naming a local or a by-value parameter that
        a `return` moves out implicitly (value.move.7)."""
        if expr is None or expr.node_type != NodeTypes.IDENTIFIER:
            return False
        binding = self._lookup_binding(expr.name)
        if binding is None or binding.is_borrowed:
            return False
        return not (self.callable_stack and self._binding_is_module_level(expr.name))

    def _check_implicit_copy(self, expr, returning: bool = False) -> None:
        """An expression used where a copy would be made (an initializer, an assigned value,
        a by-value argument, a returned or yielded place): a move-only value cannot be
        copied (FS-VAL-0001). `move x` is never a copy; a returned local or by-value
        parameter is moved, not copied."""
        if expr is None or getattr(expr, "is_explicit_move", False):
            return
        if expr.node_type == NodeTypes.IDENTIFIER:
            if returning and self._is_move_source(expr):
                return
            binding = self._lookup_binding(expr.name)
            if binding is None or not binding.var_type:
                return
            if binding.state.name in ("MOVED", "MAYBE_MOVED"):
                return  # already reported as a use after move
            full = binding.var_type + ("[]" if binding.is_array and not binding.var_type.endswith("[]") else "")
        elif expr.node_type in (NodeTypes.FIELD_ACCESS, NodeTypes.ARRAY_ACCESS):
            full = self._place_type(expr)
        else:
            return
        if not full:
            return
        if self.ownership_kinds().is_move_only(full):
            self.report_error(
                CopyOfMoveOnlyError(
                    detail=f"'{full}' cannot be copied; use move",
                    source_file=self.source_file,
                ),
                expr,
            )

    def _place_type(self, expr) -> Optional[str]:
        """The type of a variable, field or element read, also when it passes through a
        class that came from an import; None if unknown."""
        full = self._type_of(expr)
        if full or not expr.children:
            return full
        if expr.node_type == NodeTypes.FIELD_ACCESS:
            return self._imported_field_type(expr)
        if expr.node_type == NodeTypes.ARRAY_ACCESS:
            array_type = self._place_type(expr.children[0])
            if array_type and array_type.endswith("[]"):
                return array_type[:-2]
        return None

    def _imported_field_type(self, expr) -> Optional[str]:
        """The declared type of `obj.field` when the parser left it unresolved because the
        class came from an import: looked up in the merged class definition (None when the
        receiver type is unknown or the field type mentions a type parameter)."""
        receiver = expr.children[0]
        receiver_type = self._resolve_deferred_expr_type(receiver) or self._place_type(receiver)
        if not receiver_type:
            return None
        cdef = self.class_defs.get(receiver_type.split("<", 1)[0])
        if cdef is None or getattr(cdef, "type_params", None):
            return None
        for member in cdef.children:
            if member.node_type == NodeTypes.CLASS_FIELD and member.name == expr.name and member.var_type:
                return member.var_type + ("[]" if getattr(member, "is_array", False) else "")
        return None

    # -- generic code that copies a type parameter (value.copy.4, FS-VAL-0002) -------------

    def _gcm_copied_params(self, owner, defs) -> set:
        """The type parameters of `owner` (a generic class or function) whose values the code
        in `defs` copies directly: a bare identifier, field or element of that type used as an
        initializer, an assigned value, a returned or yielded place, or a by-value argument of a
        known function or constructor."""
        tparams = set(getattr(owner, "type_params", None) or [])
        if not tparams:
            return set()
        copied: set = set()
        for d in defs:
            types: dict = {}
            stack = [d]
            while stack:
                n = stack.pop()
                if n is None:
                    continue
                if n.node_type in (NodeTypes.PARAMETER, NodeTypes.VARIABLE_DECLARATION) and n.name:
                    if not getattr(n, "is_array", False) and not getattr(n, "is_borrowed", False):
                        types[n.name] = n.var_type
                stack.extend(n.children or [])

            def source_type(e):
                if e is None or getattr(e, "is_explicit_move", False):
                    return None
                if e.node_type == NodeTypes.IDENTIFIER:
                    t = types.get(e.name)
                    if t in tparams:
                        return t
                elif e.node_type in (NodeTypes.FIELD_ACCESS, NodeTypes.ARRAY_ACCESS):
                    # A field or element read by value is a copy as well.
                    t = getattr(e, "return_type", None)
                    if t in tparams:
                        return t
                return None

            stack = [d]
            while stack:
                n = stack.pop()
                if n is None:
                    continue
                nt = n.node_type
                srcs = []
                if nt in (NodeTypes.VARIABLE_DECLARATION, NodeTypes.VARIABLE_ASSIGNMENT) and n.children:
                    srcs.append(n.children[0])
                elif nt == NodeTypes.ASSIGNMENT and len(n.children) > 1:
                    srcs.append(n.children[1])
                elif nt in (NodeTypes.RETURN_STATEMENT, NodeTypes.YIELD_STATEMENT) and n.children:
                    # A returned local or parameter is moved; a returned field or element is copied.
                    if n.children[0].node_type != NodeTypes.IDENTIFIER:
                        srcs.append(n.children[0])
                elif nt == NodeTypes.ARRAY_LITERAL:
                    srcs.extend(n.children or [])
                elif nt == NodeTypes.ENUM_VARIANT_CONSTRUCT:
                    srcs.extend(n.children or [])
                else:
                    args, sig = n.children, None
                    if nt in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
                        sig = self.function_signatures.get(n.name) or self._constructor_signature(n.name, args)
                    elif nt == NodeTypes.SUPER_CALL:
                        sig = self._constructor_signature(getattr(n, "super_class", None) or "", args)
                    elif nt == NodeTypes.TYPE_METHOD_CALL:
                        base = (getattr(n, "class_name", None) or "").split("<", 1)[0]
                        sig = self.method_signatures.get((base, n.name))
                    elif nt == NodeTypes.METHOD_CALL and n.children:
                        receiver, args = n.children[0], n.children[1:]
                        if receiver.node_type == NodeTypes.IDENTIFIER and receiver.name == "this":
                            receiver_type = getattr(owner, "name", None)
                        elif receiver.node_type == NodeTypes.IDENTIFIER:
                            receiver_type = types.get(receiver.name)
                        else:
                            receiver_type = getattr(receiver, "return_type", None)
                        if receiver_type and not receiver_type.endswith("[]"):
                            sig = self.method_signatures.get((receiver_type.split("<", 1)[0], n.name))
                    for arg, p in zip(args, sig or []):
                        if not p[3]:
                            srcs.append(arg)
                for e in srcs:
                    t = source_type(e)
                    if t:
                        copied.add(t)
                stack.extend(n.children or [])
        return copied

    def _gcm_info(self, name: str):
        """(type parameters in order, the copied ones) of the generic class or function `name`."""
        cache = self.__dict__.setdefault("_gcm_cache", {})
        if name in cache:
            return cache[name]
        info = None
        cdef = self.class_defs.get(name)
        if cdef is not None and getattr(cdef, "type_params", None):
            methods = [m for m in cdef.children if m.node_type == NodeTypes.CLASS_METHOD_DEFINITION]
            always = [m for m in methods if not getattr(m, "conditions", None)]
            info = (list(cdef.type_params), self._gcm_copied_params(cdef, always))
        else:
            fdef = self.function_defs.get(name)
            if fdef is not None and getattr(fdef, "type_params", None):
                info = (list(fdef.type_params), self._gcm_copied_params(fdef, [fdef]))
        cache[name] = info
        return info

    def _gcm_copied_in_instance(self, name: str, info, args, ctx) -> set:
        """The type parameters copied by the instance `name<args>`: a conditional method counts
        only where its condition holds (elsewhere it does not exist)."""
        copied = set(info[1])
        cdef = self.class_defs.get(name)
        if cdef is None:
            return copied
        subst = dict(zip(info[0], args))
        for m in cdef.children:
            conditions = getattr(m, "conditions", None)
            if conditions and self._clause_holds(conditions, subst, ctx):
                copied |= set(self._gcm_copied_params(cdef, [m]))
        return copied

    def _gcm_check(self, name: str, args, node, ctx) -> None:
        info = self._gcm_info(name)
        if info is None or len(args) != len(info[0]):
            return
        ctx_params = set(getattr(ctx, "type_params", None) or []) if ctx is not None else set()
        kinds = self.ownership_kinds()
        copied = self._gcm_copied_in_instance(name, info, args, ctx)
        for tparam, concrete in zip(info[0], args):
            if tparam not in copied or concrete in ctx_params:
                continue
            if concrete.endswith("?"):
                concrete = concrete[:-1]
            if kinds.is_move_only(concrete):
                sf = getattr(node, "source_file", None) or getattr(ctx, "source_file", None)
                text = self.__dict__.get("_gcm_text", {}).get(sf)
                index = getattr(node, "index", None)
                src = (getattr(self.ast, "source_map", None) or {}).get(sf) if sf else None
                src = src if src is not None else self.source_code
                line = src.count(chr(10), 0, index) if (src is not None and index is not None) else index
                key = (sf, line, name, concrete)
                seen = self.__dict__.setdefault("_gcm_seen", set())
                if key in seen:
                    continue
                seen.add(key)
                self._conf_report(
                    GenericCopyOfMoveOnlyError(
                        detail=(
                            f"'{name}' copies values of its type parameter '{tparam}', which cannot be "
                            f"instantiated with the move-only type '{concrete}'"
                        ),
                        source_file=sf,
                    ),
                    getattr(node, "index", None), sf,
                )

    def _gcm_check_type_text(self, text, ctx, node) -> None:
        if not text or "<" not in text:
            return
        t = text.strip()
        while t.endswith("?") or t.endswith("[]"):
            t = t[:-1] if t.endswith("?") else t[:-2]
        base, args = self._split_type_args(t)
        self._gcm_check(base, args, node, ctx)
        for a in args:
            self._gcm_check_type_text(a, ctx, node)

    def _check_generic_copy_uses(self) -> None:
        """Every instantiation of a generic class or function that copies one of its type
        parameters must use a copyable type argument."""
        if not any(
            self._gcm_info(n) and self._gcm_info(n)[1]
            for n in [*self.class_defs, *self.function_defs]
        ) and not any(
            getattr(m, "conditions", None) for c in self.class_defs.values() for m in c.children
        ):
            return
        self._gcm_walk(self.ast, None)

    def _gcm_walk(self, node, ctx) -> None:
        if node is None:
            return
        nt = node.node_type
        if nt in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_DEFINITION):
            ctx = node
        if nt in (NodeTypes.VARIABLE_DECLARATION, NodeTypes.PARAMETER, NodeTypes.CLASS_FIELD):
            self._gcm_check_type_text(getattr(node, "var_type", None), ctx, node)
        if nt in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
            self._gcm_check_type_text(node.name, ctx, node)
            targs = list(getattr(node, "type_args", None) or [])
            for a in targs:
                self._gcm_check_type_text(a, ctx, node)
            if "<" not in node.name:
                self._gcm_check_inferred(node, node.name, targs, ctx)
        elif nt == NodeTypes.TYPE_METHOD_CALL:
            self._gcm_check_type_text(getattr(node, "class_name", None), ctx, node)
        for child in node.children or []:
            self._gcm_walk(child, ctx)

    def _gcm_check_inferred(self, node, name: str, given, ctx) -> None:
        info = self._gcm_info(name)
        if info is None or not info[1]:
            return
        tparams = info[0]
        if given and len(given) == len(tparams):
            self._gcm_check(name, given, node, ctx)
            return
        if name in self.class_defs:
            owner = self.method_defs.get((name, name))
        else:
            owner = self.function_defs.get(name)
        if owner is None:
            return
        params = [
            c for c in owner.children
            if c.node_type == NodeTypes.PARAMETER and not (getattr(c, "is_receiver", False) or c.name == "this")
        ]
        mapping: dict = {}
        for param, arg in zip(params, node.children):
            if param.var_type not in tparams:
                continue
            actual = self._type_of(arg)
            if actual is None and arg.node_type == NodeTypes.IDENTIFIER and getattr(arg, "var_type", None):
                # The parser records an identifier's declared type even where an import left
                # its expression type unresolved.
                actual = arg.var_type + ("[]" if getattr(arg, "is_array", False) else "")
            if actual is None and arg.node_type in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
                if arg.name in self.class_defs and not getattr(self.class_defs[arg.name], "type_params", None):
                    actual = arg.name
            if actual is None:
                return
            if param.is_array and actual.endswith("[]"):
                actual = actual[:-2]
            if actual.endswith("?"):
                actual = actual[:-1]
            if mapping.setdefault(param.var_type, actual) != actual:
                return
        if any(tp not in mapping for tp in tparams):
            return
        self._gcm_check(name, [mapping[tp] for tp in tparams], node, ctx)
