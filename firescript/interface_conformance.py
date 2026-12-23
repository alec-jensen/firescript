# firescript/interface_conformance.py
"""
Interface conformance checks for the semantic analyzer (docs/spec/06-declarations.md,
decl.iface.*, decl.over.*, decl.class.6).

The checks run on the merged AST, so they cover interfaces and classes imported from
other modules as well as ones in the same file:

- names in an `implements` list or an interface's `from` list must be interfaces;
- a class declares every prototype of every interface it implements (and of their
  `from` interfaces, transitively), with an exactly matching signature, `public` and
  marked `override`;
- `override` on a method that overrides nothing is an error.

Conditional conformance (`implements I where T: Bound`): every prototype must be declared
whatever the clause. A method that implements prototypes only of conditional interfaces is
itself conditional: its `conditions` (type parameter -> [(interface text, token)]) is the
weakest clause among the groups that require it (interface_bounds.py gives it those bounds
and rejects calls that do not meet them).
"""
import logging
import os
import re
from typing import Dict, List, Optional, Set, Tuple

from enums import NodeTypes
from errors import (
    CompileTimeError,
    FromNotInterfaceError,
    InvalidTypeError,
    MissingInterfaceMethodError,
    MissingOverrideError,
    NotAnInterfaceError,
    OverrideSignatureError,
    StrayOverrideError,
)
from utils.file_utils import get_line, get_line_and_coumn_from_index
from utils.type_utils import substitute_type

_SELF_WORD = re.compile(r"\bSelf\b")
_BUILTIN_NON_INTERFACES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char", "string", "void",
    }
)

Signature = Tuple[str, Tuple[str, ...], str]


def interface_uses_self(node) -> bool:
    """Whether an interface uses `Self` in a parameter type or a return type (decl.iface.8)."""
    for proto in getattr(node, "prototypes", None) or []:
        if proto.return_type and _SELF_WORD.search(proto.return_type):
            return True
        for p in proto.children:
            if p.node_type != NodeTypes.PARAMETER or getattr(p, "is_receiver", False):
                continue
            if p.var_type and _SELF_WORD.search(p.var_type):
                return True
    return False


def _norm(text: Optional[str]) -> str:
    return re.sub(r"\s+", "", text or "")


def _describe(name: str, sig: Signature) -> str:
    receiver, params, ret = sig
    parts = ([receiver] if receiver != "none" else []) + list(params)
    return f"fn {name}({', '.join(parts)}) -> {ret}"


class ConformanceMixin:
    """Mixed into SemanticAnalyzer; relies on its class_defs, interface_defs,
    enum_variants, _split_type_args and error list."""

    # -- reporting ----------------------------------------------------------------

    def _conf_report(self, err: CompileTimeError, index: Optional[int], source_file: Optional[str]) -> None:
        """Record `err` at `index` of `source_file`."""
        self._conf_locate(err, index, source_file)
        logging.error(err)
        self.errors.append(err)

    def _conf_locate(self, err: CompileTimeError, index: Optional[int], source_file: Optional[str]) -> None:
        """Set the location of `err` (a node of another module is located in that module's own
        source, not the entry file's)."""
        text = self.source_code
        foreign = bool(
            source_file and self.source_file
            and os.path.abspath(source_file) != os.path.abspath(self.source_file)
        )
        if foreign:
            text = (getattr(self.ast, "source_map", None) or {}).get(source_file)
            err.source_file = source_file
        elif not err.source_file:
            err.source_file = self.source_file
        if text is not None and index is not None:
            try:
                line_num, column_num = get_line_and_coumn_from_index(text, index)
                err.line = line_num
                err.column = column_num
                err.snippet = get_line(text, line_num)
            except (IndexError, ValueError):
                pass

    def _conf_is_foreign(self, node) -> bool:
        sf = getattr(node, "source_file", None)
        return bool(sf and self.source_file and os.path.abspath(sf) != os.path.abspath(self.source_file))

    def _check_interface_conformance(self) -> None:
        for iname, idef in self.interface_defs.items():
            self._conf_check_from_list(iname, idef)
        for cname, cdef in self.class_defs.items():
            self._conf_check_class(cname, cdef)

    # -- signature helpers -----------------------------------------------------------

    def _conf_signature(self, method, self_text: str, subst: Dict[str, str]) -> Signature:
        """(receiver, parameters, return type) of a class method or interface prototype as
        normalized text, with interface type arguments and `Self` substituted."""
        full = dict(subst)
        full["Self"] = self_text

        def fix(text: str) -> str:
            return _norm(substitute_type(text, full))

        params = [c for c in method.children if c.node_type == NodeTypes.PARAMETER]
        receiver = "none"
        if params and (getattr(params[0], "is_receiver", False) or params[0].name == "this"):
            r = params.pop(0)
            if getattr(r, "is_borrowed", False):
                receiver = "&mut this" if getattr(r, "is_mutable_borrow", False) else "&this"
            else:
                receiver = "owned this"
        texts: List[str] = []
        for p in params:
            prefix = ""
            if getattr(p, "is_borrowed", False):
                prefix = "&mut " if getattr(p, "is_mutable_borrow", False) else "&"
            elif getattr(p, "is_owned", False):
                prefix = "owned "
            type_text = fix((p.var_type or "") + ("[]" if p.is_array else "")) + ("?" if p.is_nullable else "")
            texts.append(f"{prefix}{p.name}: {type_text}")
        ret = fix(method.return_type or "void")
        return receiver, tuple(texts), ret

    @staticmethod
    def _conf_same_signature(a: Signature, b: Signature) -> bool:
        """Receiver, parameter modes and types, and return type are equal (names are not compared)."""
        if a[0] != b[0] or a[2] != b[2] or len(a[1]) != len(b[1]):
            return False
        return all(_mode(x) == _mode(y) and x.partition(": ")[2] == y.partition(": ")[2]
                   for x, y in zip(a[1], b[1]))

    # -- interface references --------------------------------------------------------

    def _conf_resolve(self, ref: str, err_index: Optional[int], source_file: Optional[str],
                      kind: str, report: bool) -> Optional[Tuple[str, List[str]]]:
        """Resolve a name in an `implements` list (kind 'implements') or an interface's `from`
        list (kind 'from') to (interface name, type arguments); report it when it is not an
        interface. None when unusable."""
        base, args = self._split_type_args(ref)
        if base in self.interface_defs:
            expected = len(getattr(self.interface_defs[base], "type_params", []) or [])
            if len(args) != expected:
                if report:
                    self._conf_report(
                        InvalidTypeError(
                            detail=f"Interface '{base}' expects {expected} type argument(s), got {len(args)}",
                            source_file=source_file,
                        ),
                        err_index, source_file,
                    )
                return None
            return base, args
        if not report:
            return None
        if base in self.class_defs or base in self.enum_variants or base in _BUILTIN_NON_INTERFACES:
            if kind == "from":
                err = FromNotInterfaceError(
                    detail=f"'{base}' is not an interface, but is named in the 'from' clause of an interface",
                    source_file=source_file,
                )
            else:
                err = NotAnInterfaceError(
                    detail=f"'{base}' is not an interface, but is named in an 'implements' clause",
                    source_file=source_file,
                )
            self._conf_report(err, err_index, source_file)
        else:
            self._conf_report(
                InvalidTypeError(detail=f"Unknown interface '{base}'", source_file=source_file),
                err_index, source_file,
            )
        return None

    def _conf_check_from_list(self, iname: str, idef) -> None:
        sf = getattr(idef, "source_file", None)
        # An interface's own `from` names are checked once, where it is declared.
        for ref, tok in zip(getattr(idef, "from_interfaces", None) or [], getattr(idef, "from_tokens", None) or []):
            base = self._split_type_args(ref)[0]
            if base in self.interface_defs:
                self._conf_resolve(ref, getattr(tok, "index", idef.index), sf, "from", True)
            elif not self._conf_is_foreign(idef):
                self._conf_resolve(ref, getattr(tok, "index", idef.index), sf, "from", True)

    def _conf_collect(self, ref: str, out: List[Tuple[object, Dict[str, str]]], seen: Set[str]) -> None:
        """Append the interface `ref` and (transitively) its `from` interfaces to `out`."""
        resolved = self._conf_resolve(ref, None, None, "implements", False)
        if resolved is None:
            return
        base, args = resolved
        key = f"{base}<{','.join(_norm(a) for a in args)}>"
        if key in seen:
            return
        seen.add(key)
        idef = self.interface_defs[base]
        subst = dict(zip(getattr(idef, "type_params", []) or [], args))
        out.append((idef, subst))
        for parent in getattr(idef, "from_interfaces", None) or []:
            self._conf_collect(substitute_type(parent, subst), out, seen)

    # -- conditional conformance --------------------------------------------------------

    def _conf_guarantees(self, cdef, clause: Dict[str, list]) -> Set[tuple]:
        """(type parameter, interface key) for everything that holds inside `cdef` when
        `clause` does: its inline bounds and the clause, through `from`."""
        out: Set[tuple] = set()
        for bounds in (getattr(cdef, "interface_bounds", None) or {}, clause):
            for tparam, items in bounds.items():
                protos: List[Tuple[object, Dict[str, str]]] = []
                for text, _tok in items:
                    self._conf_collect(text, protos, set())
                out.update((tparam, self._interface_key(idef, sub)) for idef, sub in protos)
        return out

    def _conf_method_where(self, cdef, method) -> Dict[str, list]:
        """A method's own `where` clause in the `conditions` form (type parameter ->
        [(interface text, token)]); names that are not class type parameters are dropped
        (the parser reported them)."""
        bounds = getattr(method, "where_bounds", None) or {}
        tokens = getattr(method, "where_tokens", None) or {}
        params = set(getattr(cdef, "type_params", None) or [])
        return {
            tparam: list(zip(refs, tokens.get(tparam, [])))
            for tparam, refs in bounds.items() if tparam in params
        }

    def _conf_set_method_conditions(self, cdef, own: Dict[str, object]) -> None:
        """Record on each of `cdef`'s own methods the condition under which it exists
        (`conditions`). Without its own `where`, an interface method takes the weakest clause
        among the `implements` groups that require it (none when one is unconditional). A
        method's own `where` is its condition, and every such group must imply it."""
        clauses = getattr(cdef, "implements_where", None) or []
        required: Dict[str, List[Dict[str, list]]] = {}
        for ref, clause in zip(getattr(cdef, "implements", None) or [], clauses):
            protos: List[Tuple[object, Dict[str, str]]] = []
            self._conf_collect(ref, protos, set())
            for idef, _subst in protos:
                for proto in getattr(idef, "prototypes", None) or []:
                    required.setdefault(proto.name, []).append(clause)
        for name, method in own.items():
            clause = self._conf_method_where(cdef, method)
            if clause and name not in required:
                setattr(method, "conditions", clause)
        for name, candidates in required.items():
            method = own.get(name)
            if method is None:
                continue
            guarantees = [self._conf_guarantees(cdef, c) for c in candidates]
            weakest = next(
                (c for c, g in zip(candidates, guarantees) if all(g <= other for other in guarantees)), None
            )
            if weakest is None:
                texts = sorted({_clause_text(c) for c in candidates})
                sf = getattr(cdef, "source_file", None)
                self._conf_report(
                    InvalidTypeError(
                        detail=(
                            f"Method '{name}' of class '{cdef.name}' is required under unrelated conditions "
                            f"({'; '.join(texts)}): one 'where' clause must be implied by all the others"
                        ),
                        source_file=sf,
                    ),
                    method.index, sf,
                )
                weakest = candidates[0]
            clause = self._conf_method_where(cdef, method)
            if clause:
                if self._conf_guarantees(cdef, clause) <= self._conf_guarantees(cdef, weakest):
                    weakest = clause
                else:
                    sf = getattr(cdef, "source_file", None)
                    group = f"'where {_clause_text(weakest)}'" if weakest else "no 'where' clause"
                    self._conf_report(
                        InvalidTypeError(
                            detail=(
                                f"Method '{name}' of class '{cdef.name}' implements an interface prototype, so "
                                f"its 'where {_clause_text(clause)}' must be implied by the 'implements' list, "
                                f"which has {group}"
                            ),
                            source_file=sf,
                        ),
                        method.index, sf,
                    )
            if weakest:
                setattr(method, "conditions", weakest)

    # -- classes ---------------------------------------------------------------------

    def _conf_base_has_method(self, cname: str, mname: str) -> bool:
        """Whether a base class of `cname` declares a non-private, non-static method `mname`."""
        seen: Set[str] = {cname}
        cdef = self.class_defs.get(cname)
        cur = (getattr(cdef, "base_class", None) or "").split("<", 1)[0] if cdef is not None else ""
        while cur and cur not in seen:
            seen.add(cur)
            bdef = self.class_defs.get(cur)
            if bdef is None:
                return False
            for m in bdef.children:
                if (
                    m.node_type == NodeTypes.CLASS_METHOD_DEFINITION and m.name == mname
                    and not getattr(m, "is_constructor", False)
                    and not getattr(m, "is_static", False)
                    and getattr(m, "visibility", "private") != "private"
                ):
                    return True
            cur = (getattr(bdef, "base_class", None) or "").split("<", 1)[0]
        return False

    def _conf_check_class(self, cname: str, cdef) -> None:
        sf = getattr(cdef, "source_file", None)
        foreign = self._conf_is_foreign(cdef)
        type_params = list(getattr(cdef, "type_params", []) or [])
        self_text = f"{cname}<{','.join(type_params)}>" if type_params else cname

        methods = [m for m in cdef.children if m.node_type == NodeTypes.CLASS_METHOD_DEFINITION]
        own: Dict[str, object] = {}
        inherited: Dict[str, object] = {}
        for m in methods:
            if getattr(m, "is_constructor", False):
                continue
            target = own if getattr(m, "declaring_class", cname) == cname else inherited
            target.setdefault(m.name, m)

        # The interfaces this class implements, with their `from` interfaces.
        protos: List[Tuple[object, Dict[str, str]]] = []
        seen: Set[str] = set()
        implements = getattr(cdef, "implements", None) or []
        tokens = getattr(cdef, "implements_tokens", None) or []
        for i, ref in enumerate(implements):
            tok = tokens[i] if i < len(tokens) else None
            idx = getattr(tok, "index", cdef.index)
            base = self._split_type_args(ref)[0]
            if base not in self.interface_defs and foreign and not (
                base in self.class_defs or base in self.enum_variants or base in _BUILTIN_NON_INTERFACES
            ):
                continue  # a private interface of the other module is not merged; reported elsewhere
            if self._conf_resolve(ref, idx, sf, "implements", True) is not None:
                self._conf_collect(ref, protos, seen)
                iface = self.interface_defs[base]
                if getattr(cdef, "is_exported", False) and not foreign and not getattr(iface, "is_exported", False):
                    self._conf_report(
                        InvalidTypeError(
                            detail=f"Exported class '{cname}' implements interface '{base}', which is not exported",
                            source_file=sf,
                        ),
                        idx, sf,
                    )

        self._conf_set_method_conditions(cdef, own)

        required: Set[str] = set()
        reported_missing_override: Set[str] = set()
        for idef, subst in protos:
            for proto in getattr(idef, "prototypes", None) or []:
                required.add(proto.name)
                expected = self._conf_signature(proto, self_text, subst)
                method = own.get(proto.name) or inherited.get(proto.name)
                if method is None:
                    self._conf_report(
                        MissingInterfaceMethodError(
                            detail=(
                                f"Class '{cname}' does not implement '{proto.name}' required by interface "
                                f"'{idef.name}': expected `public override {_describe(proto.name, expected)}`"
                            ),
                            source_file=sf,
                        ),
                        cdef.index, sf,
                    )
                    continue
                actual = self._conf_signature(method, self_text, {})
                problems: List[str] = []
                if getattr(method, "is_static", False):
                    problems.append("it is static")
                elif not self._conf_same_signature(expected, actual):
                    problems.append(f"found `{_describe(method.name, actual)}`")
                if getattr(method, "visibility", "private") != "public":
                    problems.append(f"it is {getattr(method, 'visibility', 'private')}, not public")
                if problems:
                    self._conf_report(
                        OverrideSignatureError(
                            detail=(
                                f"Method '{proto.name}' of class '{cname}' does not match interface "
                                f"'{idef.name}': expected `public {_describe(proto.name, expected)}`, "
                                + "; ".join(problems)
                            ),
                            source_file=sf,
                        ),
                        method.index, sf,
                    )
                if (
                    proto.name in own
                    and not getattr(method, "is_override", False)
                    and proto.name not in reported_missing_override
                ):
                    reported_missing_override.add(proto.name)
                    self._conf_report(
                        MissingOverrideError(
                            detail=(
                                f"Method '{proto.name}' of class '{cname}' implements a prototype of interface "
                                f"'{idef.name}' and must be declared 'override'"
                            ),
                            source_file=sf,
                        ),
                        method.index, sf,
                    )

        for m in methods:
            if not getattr(m, "is_override", False) or getattr(m, "declaring_class", cname) != cname:
                continue
            if (
                not getattr(m, "is_constructor", False)
                and not getattr(m, "is_static", False)
                and (m.name in required or self._conf_base_has_method(cname, m.name))
            ):
                continue
            self._conf_report(
                StrayOverrideError(
                    detail=(
                        f"Method '{m.name}' of class '{cname}' is declared 'override' but does not override "
                        f"a base class method or implement an interface prototype"
                    ),
                    source_file=sf,
                ),
                m.index, sf,
            )


def _clause_text(clause: Dict[str, list]) -> str:
    return ", ".join(f"{tp}: {' + '.join(t for t, _ in items)}" for tp, items in clause.items())


def _mode(param_text: str) -> str:
    name = param_text.partition(": ")[0]
    if name.startswith("&mut "):
        return "&mut"
    if name.startswith("&"):
        return "&"
    if name.startswith("owned "):
        return "owned"
    return ""
