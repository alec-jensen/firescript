# firescript/interface_bounds.py
"""
Interface bounds on the type parameters of free generic functions and generic classes
(docs/spec/03-types.md, type.gen.1, .6, .7, .11).

`fn f<T: A + B>(...)` and `class C<T: A + B>` bound `T` by interfaces. The parser records
them on the function or class node (`interface_bounds`: type parameter -> [(interface text, token)]); what the names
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

Generic classes: every spelled-out use `C<X>` (variable, field, parameter and return types,
constructor and static calls, nested type arguments, a base class) and every inferred one
(`C(x)`) must meet the bounds of `C`. Bounds are never inferred: a type parameter of an
enclosing generic function or class meets a bound only if it is declared with it. Inside the
class, a method call on `T` resolves through its bounds like a function's.

Conditional conformance (T-IF-07): a `where` clause on an `implements` group makes an
instantiation implement the group's interfaces only when the clause holds. A method may also
carry its own `where` clause (T-IF-08). A method that exists only under a clause
(`conditions`, set by the conformance check) has the clause's bounds inside its body, and
calling it (instance or static) where they do not hold is FS-TYPE-0012.

`==` and `!=` (T-IF-05): both operands have one type, which must be Equatable: a primitive,
`string`, an enum whose payloads are, a class implementing `Equatable` (FS-SEM-0014 otherwise),
or a type parameter of the enclosing function or class bounded by `Equatable` (FS-TYPE-0017
otherwise, `type.gen.11`). Other operators on a `T` are not covered.
"""
import os
import re
from types import SimpleNamespace
from typing import Dict, List, Optional, Set, Tuple

from builtin_interfaces import EQUATABLE_PRIMITIVES, HASHABLE_PRIMITIVES
from enums import NodeTypes
from errors import (
    MethodNotFoundError,
    InvalidBoundError,
    InvalidOperatorError,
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
        for fdef in [*self.function_defs.values(), *self.class_defs.values()]:
            sf = getattr(fdef, "source_file", None)
            declared = [getattr(fdef, "interface_bounds", None) or {}]
            for clause in getattr(fdef, "implements_where", None) or []:
                if clause not in declared:
                    declared.append(clause)
            for method in fdef.children:
                if (
                    method.node_type == NodeTypes.CLASS_METHOD_DEFINITION
                    and getattr(method, "declaring_class", None) == fdef.name
                ):
                    declared.append(self._conf_method_where(fdef, method))
            for tparam, items in [i for bounds in declared for i in bounds.items()]:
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

    # -- conditional conformance (T-IF-07) -------------------------------------------------

    def _method_bounds_ctx(self, cdef, method):
        """The bounds context of a method of the generic class `cdef`: the class itself, or for
        a conditional method a view of it with the `where` clause's bounds added."""
        conditions = getattr(method, "conditions", None)
        if not conditions:
            return cdef
        bounds = {k: list(v) for k, v in (getattr(cdef, "interface_bounds", None) or {}).items()}
        for tparam, items in conditions.items():
            bounds.setdefault(tparam, []).extend(items)
        return SimpleNamespace(
            name=cdef.name, type_params=cdef.type_params, interface_bounds=bounds,
            source_file=getattr(cdef, "source_file", None),
        )

    def _clause_holds(self, clause: Dict[str, list], subst: Dict[str, str], ctx) -> bool:
        """Whether a `where` clause holds with the class's type parameters replaced by `subst`."""
        for tparam, items in clause.items():
            concrete = subst.get(tparam, tparam)
            for text, _tok in items:
                base, args = self._split_type_args(text)
                if base not in self.interface_defs:
                    continue  # reported where the clause is declared
                iargs = tuple(_norm(substitute_type(a, subst)) for a in args)
                if not self._type_implements(concrete, base, iargs, ctx):
                    return False
        return True

    def _instance_arguments(self, cdef, targs, ctx) -> List[str]:
        """The type arguments of an instance of `cdef`; the bare class name inside the class
        itself (`this`, `Self`) stands for its own parameters."""
        cparams = list(getattr(cdef, "type_params", []) or [])
        if not targs and ctx is not None and getattr(ctx, "name", None) == cdef.name:
            return cparams
        return list(targs)

    def _check_conditional_call(self, node, receiver_type: str) -> None:
        """A call of a conditional method needs an instantiation that meets its condition."""
        t = receiver_type[:-1] if receiver_type.endswith("?") else receiver_type
        base, targs = self._split_type_args(t)
        cdef = self.class_defs.get(base)
        mdef = self.method_defs.get((base, node.name))
        conditions = getattr(mdef, "conditions", None)
        if cdef is None or not conditions:
            return
        ctx = self._bounds_current_fn()
        cparams = list(getattr(cdef, "type_params", []) or [])
        targs = self._instance_arguments(cdef, targs, ctx)
        if len(targs) != len(cparams) or self._clause_holds(conditions, dict(zip(cparams, targs)), ctx):
            return
        need = ", ".join(f"{tp}: {' + '.join(x for x, _ in items)}" for tp, items in conditions.items())
        shown = f"{base}<{', '.join(targs)}>"
        self._bounds_report(
            UnsatisfiedBoundError(
                detail=f"Method '{node.name}' of class '{shown}' exists only when '{need}'",
                source_file=getattr(ctx, "source_file", None),
            ),
            node,
        )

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

    def _type_implements(self, concrete: str, iname: str, iargs: Tuple[str, ...], ctx=None) -> bool:
        """Whether the class type `concrete` (or one of its base classes) implements the
        interface `iname<iargs>`, directly or through an interface's `from` chain, and with
        the `where` clause of that `implements` group holding. A type parameter of `ctx` (the
        enclosing generic function or class) implements what its bounds say."""
        ctx = ctx if ctx is not None else self._bounds_current_fn()
        base, targs = self._split_type_args(concrete[:-1] if concrete.endswith("?") else concrete)
        if ctx is not None and base in (getattr(ctx, "type_params", None) or []):
            return self._type_param_satisfies(base, iname, iargs, ctx)
        if iname == "Equatable" and not iargs:
            if base in EQUATABLE_PRIMITIVES:
                return True  # compiler table (lib.eq.1)
            if base in self.enum_variants:
                return self._enum_is_equatable(base, set())
        if iname == "Hashable" and not iargs:
            if base in HASHABLE_PRIMITIVES:
                return True  # compiler table (lib.eq.2)
            if base in self.enum_variants:
                return self._enum_is_hashable(base)
        seen_classes: Set[str] = set()
        current: Optional[str] = base
        while current and current not in seen_classes:
            seen_classes.add(current)
            cdef = self.class_defs.get(current)
            if cdef is None:
                return False
            cparams = list(getattr(cdef, "type_params", []) or [])
            targs = self._instance_arguments(cdef, targs, ctx)
            subst = dict(zip(cparams, targs)) if len(cparams) == len(targs) else {}
            clauses = getattr(cdef, "implements_where", None) or []
            for ref, clause in zip(getattr(cdef, "implements", None) or [], clauses):
                if clause and not self._clause_holds(clause, subst, ctx):
                    continue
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

    def _enum_is_equatable(self, ename: str, visiting: Set[str]) -> bool:
        """An enum is Equatable when every payload field type of every variant is (compiler
        table, lib.eq.1: the tag and then the active variant's fields are compared)."""
        return self._enum_payloads_implement(ename, "Equatable", visiting)

    def _enum_is_hashable(self, ename: str) -> bool:
        """An enum is Hashable when every payload field type of every variant is (compiler
        table, lib.eq.2: the tag and the active variant's fields are combined)."""
        return self._enum_payloads_implement(ename, "Hashable", set())

    def _enum_payloads_implement(self, ename: str, iname: str, visiting: Set[str]) -> bool:
        primitives = HASHABLE_PRIMITIVES if iname == "Hashable" else EQUATABLE_PRIMITIVES
        if ename in visiting:
            return True
        visiting = visiting | {ename}
        for fields in self.enum_variants.get(ename, {}).values():
            for _fname, ftype in fields:
                ftype = ftype[:-1] if ftype.endswith("?") else ftype
                fbase = self._split_type_args(ftype)[0]
                if ftype.endswith("[]"):
                    return False
                if fbase in primitives:
                    continue
                if fbase in self.enum_variants:
                    if not self._enum_payloads_implement(fbase, iname, visiting):
                        return False
                elif not self._type_implements(ftype, iname, ()):
                    return False
        return True

    def _type_param_satisfies(self, tparam: str, iname: str, iargs: Tuple[str, ...], fn=None) -> bool:
        """Whether the bounds of the enclosing function's (or class's) type parameter `tparam`
        include the interface `iname<iargs>` (possibly through `from`)."""
        if fn is None:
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

    # -- uses of a bounded generic class (type.gen.6, T-IF-04b) -------------------------

    def _bound_violations(self, owner, full: Dict[str, str], tparam: str, concrete: str, ctx) -> List[str]:
        """The bounds of `owner`'s type parameter `tparam` (a class) that the type argument
        `concrete` does not meet, as 'Iface<args>' text. A type parameter of the enclosing
        generic `ctx` meets a bound only if it is declared with it (bounds are not inferred)."""
        out: List[str] = []
        concrete = concrete[:-1] if concrete.endswith("?") else concrete
        ctx_params = set(getattr(ctx, "type_params", None) or []) if ctx is not None else set()
        is_ctx_param = concrete in ctx_params
        if not is_ctx_param:
            cbase = self._split_type_args(concrete)[0]
            if (
                cbase not in self.class_defs and cbase not in self.enum_variants
                and cbase not in _BUILTIN_TYPE_NAMES and not concrete.endswith("[]")
            ):
                return out  # an unknown name is reported where it is declared
        for text, _tok in (getattr(owner, "interface_bounds", None) or {}).get(tparam, []):
            base, args = self._split_type_args(text)
            idef = self.interface_defs.get(base)
            if idef is None or len(args) != len(getattr(idef, "type_params", []) or []):
                continue  # reported where the bound is declared
            iargs = tuple(_norm(substitute_type(a, full)) for a in args)
            if is_ctx_param:
                ok = self._type_param_satisfies(concrete, base, iargs, ctx)
            else:
                ok = self._type_implements(concrete, base, iargs, ctx)
            if not ok:
                out.append(base + (f"<{', '.join(iargs)}>" if iargs else ""))
        return out

    def _bcu_report(self, err_detail: str, node, ctx) -> None:
        sf = getattr(node, "source_file", None) or getattr(ctx, "source_file", None)
        index = getattr(node, "index", None)
        foreign = bool(
            sf and self.source_file and os.path.abspath(sf) != os.path.abspath(self.source_file)
        )
        text = (getattr(self.ast, "source_map", None) or {}).get(sf) if foreign else self.source_code
        # One report per distinct problem per line (a declaration and the constructor call
        # on the same line, or an inferred type argument, name the same mistake).
        line = text.count(chr(10), 0, index) if (text is not None and index is not None) else index
        key = (sf, line, err_detail)
        seen = self.__dict__.setdefault("_bcu_seen", set())
        if key in seen:
            return
        seen.add(key)
        self._conf_report(
            UnsatisfiedBoundError(detail=err_detail, source_file=sf), getattr(node, "index", None), sf
        )

    def _bcu_check_instance(self, cname: str, args: List[str], ctx, node) -> None:
        """One use `cname<args>` of a bounded generic class: every argument meets the bounds."""
        cdef = self.class_defs.get(cname)
        if cdef is None or not getattr(cdef, "interface_bounds", None):
            return
        tparams = list(getattr(cdef, "type_params", None) or [])
        if len(args) != len(tparams):
            return  # reported by the parser
        full = dict(zip(tparams, args))
        for tparam, concrete in zip(tparams, args):
            for shown in self._bound_violations(cdef, full, tparam, concrete, ctx):
                self._bcu_report(
                    f"Type '{concrete}' does not implement interface '{shown}', "
                    f"required by type parameter '{tparam}' of class '{cname}'",
                    node, ctx,
                )

    def _bcu_check_type_text(self, text: Optional[str], ctx, node) -> None:
        """Check every `Name<...>` use of a bounded class inside the type text, nested ones too."""
        if not text or "<" not in text:
            return
        t = text.strip()
        while t.endswith("?") or t.endswith("[]"):
            t = t[:-1] if t.endswith("?") else t[:-2]
        base, args = self._split_type_args(t)
        if base in self.class_defs:
            self._bcu_check_instance(base, args, ctx, node)
        for a in args:
            self._bcu_check_type_text(a, ctx, node)

    _BCU_DEFS = (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_DEFINITION)

    def _check_bounded_class_uses(self) -> None:
        """Every spelled-out `C<X>` (declared types, constructor and static-call names, type
        arguments, base class) in the merged AST meets the bounds of `C` (FS-TYPE-0012)."""
        if not any(getattr(c, "interface_bounds", None) for c in self.class_defs.values()):
            return
        self._bcu_walk(self.ast, None)

    def _bcu_walk(self, node, ctx) -> None:
        if node is None:
            return
        nt = node.node_type
        if nt in self._BCU_DEFS:
            ctx = node
        elif nt == NodeTypes.CLASS_METHOD_DEFINITION and getattr(node, "conditions", None):
            ctx = self._method_bounds_ctx(ctx, node)
        if nt in (
            NodeTypes.VARIABLE_DECLARATION, NodeTypes.PARAMETER, NodeTypes.CLASS_FIELD,
            NodeTypes.FOR_IN_STATEMENT,
        ):
            # Declared types only: an identifier node also carries its variable's type.
            self._bcu_check_type_text(getattr(node, "var_type", None), ctx, node)
        if nt in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_METHOD_DEFINITION):
            self._bcu_check_type_text(getattr(node, "return_type", None), ctx, node)
        if nt == NodeTypes.CLASS_DEFINITION:
            self._bcu_check_type_text(getattr(node, "base_class", None), ctx, node)
            for ref in getattr(node, "implements", None) or []:
                self._bcu_check_type_text(ref, ctx, node)
        elif nt in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
            self._bcu_check_type_text(node.name, ctx, node)
            for a in getattr(node, "type_args", None) or []:
                self._bcu_check_type_text(a, ctx, node)
        elif nt == NodeTypes.TYPE_METHOD_CALL:
            self._bcu_check_type_text(getattr(node, "class_name", None), ctx, node)
        for child in node.children or []:
            self._bcu_walk(child, ctx)

    def _check_conditional_static_call(self, node) -> None:
        """`C.method(...)`: the type arguments are spelled out (`C<X>.method()`), given on the
        call or inferred from the arguments."""
        cname = getattr(node, "class_name", None) or ""
        if "<" in cname:
            self._check_conditional_call(node, cname)
            return
        cdef = self.class_defs.get(cname)
        mdef = self.method_defs.get((cname, node.name))
        if cdef is None or not getattr(mdef, "conditions", None):
            return
        targs = list(getattr(node, "type_args", None) or [])
        if len(targs) != len(getattr(cdef, "type_params", None) or []):
            targs = self._inferred_class_arguments(cdef, mdef, node.children) or []
        ctx = self._bounds_current_fn()
        if not targs and getattr(ctx, "name", None) != cname:
            self._bounds_report(
                UnsatisfiedBoundError(
                    detail=(
                        f"Cannot infer the type arguments of '{cname}' for the conditional method "
                        f"'{node.name}'; spell them out ({cname}<...>.{node.name}(...))"
                    ),
                    source_file=getattr(ctx, "source_file", None),
                ),
                node,
            )
            return
        self._check_conditional_call(node, f"{cname}<{', '.join(targs)}>" if targs else cname)

    def _inferred_class_arguments(self, cdef, mdef, args) -> Optional[List[str]]:
        """The type arguments of the generic class `cdef` inferred from a call of `mdef` with
        `args`; None when they cannot all be determined."""
        tparams = list(getattr(cdef, "type_params", None) or [])
        params = [
            c for c in mdef.children
            if c.node_type == NodeTypes.PARAMETER and not (getattr(c, "is_receiver", False) or c.name == "this")
        ]
        mapping: Dict[str, str] = {}
        for param, arg in zip(params, args):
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

    def _check_inferred_class_call(self, node) -> None:
        """A constructor or static call of a bounded generic class whose type arguments are
        inferred (`Box(x)`, `Box.make(x)`) or given on the call: the arguments meet the bounds."""
        if node.node_type == NodeTypes.FUNCTION_CALL:
            cname, mname = node.name, node.name
            args = list(node.children)
            given: List[str] = []
        else:
            cname = getattr(node, "class_name", None) or ""
            mname = node.name
            args = list(node.children)
            given = list(getattr(node, "type_args", None) or [])
        if "<" in cname:
            return  # a spelled-out instance: _check_bounded_class_uses
        cdef = self.class_defs.get(cname)
        if cdef is None or not getattr(cdef, "interface_bounds", None):
            return
        tparams = list(getattr(cdef, "type_params", None) or [])
        if not tparams:
            return
        ctx = self._bounds_current_fn()
        if given and len(given) == len(tparams):
            self._bcu_check_instance(cname, given, ctx, node)
            return
        mdef = self.method_defs.get((cname, mname))
        if mdef is None:
            return
        inferred = self._inferred_class_arguments(cdef, mdef, args)
        if inferred is not None:
            self._bcu_check_instance(cname, inferred, ctx, node)

    # -- `==` / `!=` (lib.eq.1, T-IF-05) ----------------------------------------------------

    def _operand_type(self, node) -> Optional[str]:
        t = getattr(node, "_tc_result", None)
        if not (isinstance(t, str) and t):
            t = self._type_of(node)
        return t

    def _check_equality_operands(self, node) -> None:
        if len(node.children) != 2:
            return
        lt = self._operand_type(node.children[0])
        rt = self._operand_type(node.children[1])
        if not lt or lt != rt or lt == "null" or lt.endswith("?") or lt.endswith("[]"):
            return
        sf = getattr(node, "source_file", None)
        index = getattr(node, "index", None)
        fn = self._bounds_current_fn()
        if fn is not None and lt in (getattr(fn, "type_params", None) or []):
            if self._type_param_satisfies(lt, "Equatable", (), fn):
                return
            bounded = (getattr(fn, "interface_bounds", None) or {}).get(lt)
            if bounded and not self._bounds_resolved(fn, lt):
                return  # the bad bound is reported where it is declared
            self._conf_report(
                TypeParameterMemberError(
                    detail=(
                        f"Operator '{node.name}' cannot be applied to values of type '{lt}': "
                        f"type parameter '{lt}' is not bounded by 'Equatable' (declare '{lt}: Equatable')"
                    ),
                    source_file=sf,
                ),
                index, sf,
            )
            return
        base = self._split_type_args(lt)[0]
        if base in EQUATABLE_PRIMITIVES:
            return
        if base in self.class_defs or base in self.enum_variants:
            if not self._type_implements(lt, "Equatable", ()):
                self._conf_report(
                    InvalidOperatorError(operator=node.name, type_name=lt, source_file=sf), index, sf
                )

    # -- method calls on a built-in value type, an enum or an array (lib.eq.1, lib.eq.2) ------

    def _check_builtin_value_call(self, node, receiver_type: str, receiver_is_array: bool) -> bool:
        """`x.method(...)` where `x` is not a class or a type parameter. `equals` is rewritten
        to `x == y`, `hash` is marked (lowered to the compiler's hash of the value), and a
        method the type lacks is reported. Returns False when the ordinary method path
        applies: a class or unknown receiver, or a string or array builtin method."""
        t = receiver_type[:-1] if receiver_type.endswith("?") else receiver_type
        if receiver_is_array and not t.endswith("[]"):
            t = f"{t}[]"
        is_array = t.endswith("[]")
        base = self._split_type_args(t)[0]
        if not is_array and base not in EQUATABLE_PRIMITIVES and base not in self.enum_variants:
            return False
        name = node.name
        if name not in ("equals", "hash", "copy"):
            family = "array" if is_array else ("string" if t == "string" else None)
            if family and self._builtin_method_sig(family, name) is not None:
                return False
            if self.check_references:
                self._bounds_report(
                    MethodNotFoundError(type_name=t, method_name=name, source_file=self._bounds_source_file()),
                    node,
                )
            return True
        iface = {"equals": "Equatable", "hash": "Hashable"}.get(name)
        if iface and (is_array or not self._type_implements(t, iface, ())):
            self._bounds_report(
                UnsatisfiedBoundError(
                    detail=f"Type '{t}' does not implement interface '{iface}', which '{name}' needs",
                    source_file=self._bounds_source_file(),
                ),
                node,
            )
            return True
        expected = 1 if name == "equals" else 0
        args = node.children[1:]
        if len(args) != expected:
            self._invalid_type(
                f"Method '{name}' for '{t}' expected {expected} args, got {len(args)}", node
            )
        elif name == "hash":
            node.is_builtin_hash = True
            node.hash_type = t
            node.return_type = "int64"
        elif name == "equals":
            self._rewrite_builtin_equals(node, t, args[0])
        return True

    def _value_type_of(self, node) -> Optional[str]:
        """The type of a receiver or argument, including the shapes the parser could not
        type because they go through an imported class (a field, an element, a call)."""
        known = self._type_of(node)
        if known:
            return known
        if node.node_type == NodeTypes.ARRAY_ACCESS and node.children:
            array = self._value_type_of(node.children[0])
            if array == "string":
                return "char"
            return array[:-2] if array and array.endswith("[]") else None
        if node.node_type == NodeTypes.FIELD_ACCESS and node.children:
            owner = self._value_type_of(node.children[0])
            base, targs = self._split_type_args(owner.rstrip("?")) if owner else ("", [])
            seen: Set[str] = set()
            while base and base not in seen:
                seen.add(base)
                cdef = self.class_defs.get(base)
                if cdef is None:
                    break
                subst = dict(zip(getattr(cdef, "type_params", []) or [], targs))
                for field in cdef.children:
                    if field.node_type == NodeTypes.CLASS_FIELD and field.name == node.name:
                        ftype = substitute_type(field.var_type or "", subst)
                        return f"{ftype}[]" if field.is_array else ftype
                parent = getattr(cdef, "base_class", None)
                base, targs = self._split_type_args(substitute_type(parent, subst)) if parent else ("", [])
            return None
        return self._deferred_call_type(node)

    def _rewrite_builtin_equals(self, node, t: str, arg) -> None:
        """`a.equals(b)` on a built-in value type or an enum is `a == b` (lib.eq.1): the node
        becomes that expression, so both operands are only read."""
        actual = self._value_type_of(arg)
        kind, detail = self._argument_problem(t, False, arg, actual, True)
        if kind == "range":
            self._invalid_type(detail, arg)
            return
        if kind != "ok":
            self._invalid_type(
                f"Argument 1 for method 'equals' expected type {t}, got {actual}", arg
            )
            return
        node.node_type = NodeTypes.EQUALITY_EXPRESSION
        node.name = "=="
        node.return_type = "bool"
        node.is_builtin_equals = True

    def _bounds_source_file(self):
        return getattr(self._bounds_current_fn(), "source_file", None) or self.source_file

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
        if expr is None or (
            getattr(expr, "bound_proto", None) is None
            and not getattr(expr, "is_builtin_hash", False)
            and not getattr(expr, "is_builtin_equals", False)
        ):
            return
        actual = getattr(expr, "return_type", None)
        if not actual or not declared:
            return
        kind, detail = self._argument_problem(declared, False, expr, actual, False)
        if kind == "mismatch":
            self._invalid_type(f"{what}: expected {declared}, got {actual}", at)
        elif kind == "range":
            self._invalid_type(detail, at)
