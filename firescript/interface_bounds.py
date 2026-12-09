# firescript/interface_bounds.py
"""
Interface bounds on the type parameters of free generic functions
(docs/spec/03-types.md, type.gen.1, .6, .7, .11).

`fn f<T: A + B>(...)` bounds `T` by interfaces. The parser records them on the function
node (`interface_bounds`: type parameter -> [(interface text, token)]); what the names
mean is only known on the merged AST, so these checks run in the semantic analyzer and
cover imported functions and interfaces as well as ones in the same file:

- a bound must be an interface with the right number of type arguments (FS-TYPE-0013);
- a type argument, explicit or inferred, must implement every bound of its parameter,
  through an interface's `from` chain and a base class (FS-TYPE-0012);
- inside the function a method call on a value of type `T` resolves through the bounds'
  prototypes, with the interface's type parameters and `Self` substituted, and is an
  error when no bound provides it (FS-TYPE-0017). This applies to an unbounded `T` too.

A resolved call records the prototype on the node (`bound_proto`) and its return type,
so FIR conversion knows the argument modes; monomorphization then substitutes `T` and
the call becomes a direct call to the concrete class's method.

Operators on a `T` are not covered (T-IF-05).
"""
import re
from typing import Dict, List, Optional, Set, Tuple

from enums import NodeTypes
from errors import (
    InvalidBoundError,
    InvalidTypeError,
    TypeParameterMemberError,
    UnsatisfiedBoundError,
)
from utils.type_utils import substitute_type

_BUILTIN_TYPE_NAMES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char", "string", "void",
    }
)


def _norm(text: Optional[str]) -> str:
    return re.sub(r"\s+", "", text or "")


class BoundsMixin:
    """Mixed into SemanticAnalyzer (after ConformanceMixin, whose helpers it uses)."""

    # -- context -------------------------------------------------------------------

    def _bounds_current_fn(self):
        stack = getattr(self, "_bounds_fn_stack", None)
        return stack[-1] if stack else None

    def _bounds_report(self, err, node) -> None:
        fn = self._bounds_current_fn()
        self._conf_report(err, getattr(node, "index", None), getattr(fn, "source_file", None))

    # -- declarations (type.gen.7) ---------------------------------------------------

    def _check_generic_bound_declarations(self) -> None:
        for fdef in self.function_defs.values():
            bounds = getattr(fdef, "interface_bounds", None) or {}
            sf = getattr(fdef, "source_file", None)
            for tparam, items in bounds.items():
                for text, tok in items:
                    base, args = self._split_type_args(text)
                    idx = getattr(tok, "index", fdef.index)
                    if base in self.interface_defs:
                        expected = len(getattr(self.interface_defs[base], "type_params", []) or [])
                        if len(args) != expected:
                            self._conf_report(
                                InvalidTypeError(
                                    detail=f"Interface '{base}' expects {expected} type argument(s), got {len(args)}",
                                    source_file=sf,
                                ),
                                idx, sf,
                            )
                        continue
                    if base in self.class_defs or base in self.enum_variants or base in _BUILTIN_TYPE_NAMES:
                        detail = f"Bound '{base}' of type parameter '{tparam}' is not an interface"
                    else:
                        detail = (
                            f"Bound '{base}' of type parameter '{tparam}' is not an interface "
                            f"(unknown name, or an interface that is not exported)"
                        )
                    self._conf_report(InvalidBoundError(detail=detail, source_file=sf), idx, sf)

    # -- helpers ---------------------------------------------------------------------

    def _bound_protos(self, fdef, tparam: str) -> List[Tuple[object, Dict[str, str]]]:
        """(interface definition, substitution) for every bound of `tparam` and, through
        `from`, their parent interfaces."""
        out: List[Tuple[object, Dict[str, str]]] = []
        seen: Set[str] = set()
        for text, _tok in (getattr(fdef, "interface_bounds", None) or {}).get(tparam, []):
            self._conf_collect(text, out, seen)
        return out

    def _interface_key(self, idef, subst: Dict[str, str]) -> Tuple[str, Tuple[str, ...]]:
        return idef.name, tuple(_norm(subst.get(p, p)) for p in (getattr(idef, "type_params", []) or []))

    def _type_implements(self, concrete: str, iname: str, iargs: Tuple[str, ...]) -> bool:
        """Whether the class type `concrete` (or one of its base classes) implements the
        interface `iname<iargs>`, directly or through an interface's `from` chain."""
        base, targs = self._split_type_args(concrete[:-1] if concrete.endswith("?") else concrete)
        seen_classes: Set[str] = set()
        current: Optional[str] = base
        while current and current not in seen_classes:
            seen_classes.add(current)
            cdef = self.class_defs.get(current)
            if cdef is None:
                return False
            cparams = list(getattr(cdef, "type_params", []) or [])
            subst = dict(zip(cparams, targs)) if len(cparams) == len(targs) else {}
            for ref in getattr(cdef, "implements", None) or []:
                out: List[Tuple[object, Dict[str, str]]] = []
                self._conf_collect(substitute_type(ref, subst), out, set())
                for idef, isub in out:
                    if self._interface_key(idef, isub) == (iname, iargs):
                        return True
            parent = getattr(cdef, "base_class", None)
            if not parent:
                return False
            current, targs = self._split_type_args(substitute_type(parent, subst))
        return False

    def _type_param_satisfies(self, tparam: str, iname: str, iargs: Tuple[str, ...]) -> bool:
        """Whether the bounds of the enclosing function's type parameter `tparam` include
        the interface `iname<iargs>` (possibly through `from`)."""
        fn = self._bounds_current_fn()
        if fn is None:
            return False
        for idef, subst in self._bound_protos(fn, tparam):
            if self._interface_key(idef, subst) == (iname, iargs):
                return True
        return False

    # -- calls (type.gen.6) ------------------------------------------------------------

    def _call_type_arguments(self, node, fdef) -> Optional[List[str]]:
        """Explicit type arguments of a call to the generic function `fdef`, else those
        inferred from its arguments; None when they cannot be determined here."""
        tparams = list(fdef.type_params or [])
        targs = list(getattr(node, "type_args", None) or [])
        if len(targs) == len(tparams):
            return targs
        mapping: Dict[str, str] = {}
        params = [c for c in fdef.children if c.node_type == NodeTypes.PARAMETER]
        for param, arg in zip(params, node.children):
            if param.var_type not in tparams:
                continue
            actual = self._type_of(arg)
            if actual is None:
                return None
            if param.is_array and actual.endswith("[]"):
                actual = actual[:-2]
            if actual.endswith("?"):
                actual = actual[:-1]
            if mapping.setdefault(param.var_type, actual) != actual:
                return None
        if any(tp not in mapping for tp in tparams):
            return None
        return [mapping[tp] for tp in tparams]

    def _check_bounded_call(self, node, fdef) -> None:
        """Every type argument of a call to a bounded generic function implements each
        bound of its type parameter (type.gen.6)."""
        bounds = getattr(fdef, "interface_bounds", None) or {}
        if not bounds:
            return
        targs = self._call_type_arguments(node, fdef)
        if targs is None:
            return
        tparams = list(fdef.type_params or [])
        full = dict(zip(tparams, targs))
        enclosing = self._bounds_current_fn()
        enclosing_params = set(getattr(enclosing, "type_params", None) or []) if enclosing is not None else set()
        for tparam, concrete in zip(tparams, targs):
            for text, _tok in bounds.get(tparam, []):
                base, args = self._split_type_args(text)
                idef = self.interface_defs.get(base)
                if idef is None or len(args) != len(getattr(idef, "type_params", []) or []):
                    continue  # reported where the bound is declared
                iargs = tuple(_norm(substitute_type(a, full)) for a in args)
                if concrete in enclosing_params:
                    ok = self._type_param_satisfies(concrete, base, iargs)
                else:
                    ok = self._type_implements(concrete, base, iargs)
                if not ok:
                    shown = base + (f"<{', '.join(iargs)}>" if iargs else "")
                    self._bounds_report(
                        UnsatisfiedBoundError(
                            detail=(
                                f"Type '{concrete}' does not implement interface '{shown}', "
                                f"required by type parameter '{tparam}' of '{fdef.name}'"
                            ),
                            source_file=getattr(enclosing, "source_file", None),
                        ),
                        node,
                    )

    # -- method calls on a type parameter (type.gen.11) ----------------------------------

    def _bounded_receiver_param(self, receiver_type: Optional[str]) -> Optional[str]:
        """The enclosing free generic function's type parameter that `receiver_type`
        names, or None."""
        fn = self._bounds_current_fn()
        if fn is None or not receiver_type:
            return None
        name = receiver_type[:-1] if receiver_type.endswith("?") else receiver_type
        return name if name in (getattr(fn, "type_params", None) or []) else None

    def _bounds_resolved(self, fn, tparam: str) -> bool:
        """Whether every bound of `tparam` names a known interface (an unresolved one is
        already reported, so uses of the parameter must not cascade)."""
        for text, _tok in (getattr(fn, "interface_bounds", None) or {}).get(tparam, []):
            base, args = self._split_type_args(text)
            idef = self.interface_defs.get(base)
            if idef is None or len(args) != len(getattr(idef, "type_params", []) or []):
                return False
        return True

    def _find_bound_prototype(self, fn, tparam: str, method: str):
        for idef, subst in self._bound_protos(fn, tparam):
            for proto in getattr(idef, "prototypes", None) or []:
                if proto.name == method:
                    return proto, dict(subst)
        return None

    def _bound_method_signature(self, proto, subst: Dict[str, str], tparam: str):
        """(receiver mutable?, [(name, type, is_array, is_borrowed)], return type) of a
        prototype seen through a bound, with `Self` meaning the type parameter."""
        full = dict(subst)
        full["Self"] = tparam
        params = [c for c in proto.children if c.node_type == NodeTypes.PARAMETER]
        receiver_mut = False
        if params and (getattr(params[0], "is_receiver", False) or params[0].name == "this"):
            receiver_mut = bool(getattr(params[0], "is_mutable_borrow", False))
            params = params[1:]
        sig = [
            (p.name, substitute_type(p.var_type or "", full), bool(p.is_array), bool(getattr(p, "is_borrowed", False)))
            for p in params
        ]
        return receiver_mut, sig, substitute_type(proto.return_type or "void", full), params

    def _check_bound_method_call(self, node, receiver, tparam: str):
        """Resolve `value.method(...)` on a value of the type parameter `tparam` through
        its bounds. Returns the signature for move analysis, or None."""
        fn = self._bounds_current_fn()
        found = self._find_bound_prototype(fn, tparam, node.name)
        if found is None and not self._bounds_resolved(fn, tparam):
            return None
        if found is None:
            bounded = (getattr(fn, "interface_bounds", None) or {}).get(tparam)
            why = (
                f"no bound of type parameter '{tparam}' provides it"
                if bounded else f"type parameter '{tparam}' has no interface bounds"
            )
            self._bounds_report(
                TypeParameterMemberError(
                    detail=f"Method '{node.name}' cannot be called on a value of type '{tparam}': {why}",
                    source_file=getattr(fn, "source_file", None),
                ),
                node,
            )
            return None
        proto, subst = found
        receiver_mut, sig, ret, params = self._bound_method_signature(proto, subst, tparam)
        node.bound_proto = proto
        node.return_type = ret
        node._signature_checked = True

        args = node.children[1:]
        if len(args) != len(sig):
            self._invalid_type(
                f"Method '{node.name}' for '{tparam}' expected {len(sig)} args, got {len(args)}", node
            )
        else:
            for i, (param, arg) in enumerate(zip(sig, args)):
                expected = param[1] + ("[]" if param[2] else "")
                actual = self._type_of(arg)
                kind, detail = self._argument_problem(expected, bool(params[i].is_nullable), arg, actual, False)
                if kind == "mismatch":
                    self._invalid_type(
                        f"Argument {i + 1} for method '{node.name}' expected type {expected}, got {actual}", arg
                    )
                elif kind == "range":
                    self._invalid_type(detail, arg)
        if (
            receiver_mut
            and receiver.node_type == NodeTypes.IDENTIFIER
            and self._is_read_only_borrowed_param(receiver.name)
        ):
            from errors import SemanticError

            self.report_error(
                SemanticError(
                    message=(
                        f"Cannot call '&mut this' method '{node.name}' on read-only borrowed "
                        f"receiver '{receiver.name}'"
                    )
                ),
                node,
            )
        return sig

    def _check_bound_result(self, declared: str, expr, what: str, at) -> None:
        """A value produced by a bound-method call must match the declared type (the
        parser could not compare them: the call's type was unknown while parsing)."""
        if expr is None or getattr(expr, "bound_proto", None) is None:
            return
        actual = getattr(expr, "return_type", None)
        if not actual or not declared:
            return
        kind, detail = self._argument_problem(declared, False, expr, actual, False)
        if kind == "mismatch":
            self._invalid_type(f"{what}: expected {declared}, got {actual}", at)
        elif kind == "range":
            self._invalid_type(detail, at)
