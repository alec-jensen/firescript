"""Member (`expr.`) completion for the firescript LSP.

Pure logic with no LSP-library dependency: results are plain
(name, kind, detail, parameter names) tuples whose kind is a string the server
maps onto `CompletionItemKind`.

A value of a type parameter lists the methods of its interface bounds, and a
method of a generic class that exists only under a `where` clause is left out
when the receiver's type arguments do not meet it. A type the parse-only view
cannot judge keeps the method.
"""

import os
import re
from dataclasses import dataclass
from typing import Optional

from builtin_interfaces import EQUATABLE_PRIMITIVES, HASHABLE_PRIMITIVES, get_builtin_interfaces
from enums import NodeTypes
from imports import ModuleResolver
from parser import ASTNode
from firescript.lsp.lsp_utils import find_block_end, try_parse

# (name, kind, detail, parameter names); the names are set for methods only,
# so completion can insert `name(...)`.
MemberEntry = tuple[str, str, str, Optional[list[str]]]

_IDENT = re.compile(r"[A-Za-z_]\w*")
_CLOSERS = {")": "(", "]": "["}


@dataclass(frozen=True)
class _Segment:
    name: str
    is_call: bool
    index_count: int


@dataclass(frozen=True)
class _Type:
    name: str
    is_array: bool = False


def call_follows(source: str, offset: int) -> bool:
    """True when the word at the cursor is already followed by `(`, so a
    completion must not add a second pair."""
    i = min(offset, len(source))
    while i < len(source) and (source[i].isalnum() or source[i] == "_"):
        i += 1
    return source[i : i + 1] == "("


def call_snippet(name: str, params: Optional[list[str]], already_called: bool) -> Optional[str]:
    """LSP snippet text that inserts a call: `name(${1:a}, ${2:b})` with one
    tab stop per parameter, or `name()` when there are none. None (insert the
    bare name) for something that is not callable or is already followed by `(`."""
    if params is None or already_called:
        return None
    if not params:
        return f"{name}()"
    stops = ", ".join("${" + f"{i}:{p}" + "}" for i, p in enumerate(params, start=1))
    return f"{name}({stops})"


def member_context(source: str, offset: int) -> Optional[tuple[str, str]]:
    """If the cursor sits right after `receiver.prefix`, return (receiver, prefix)."""
    offset = min(offset, len(source))
    i = offset
    while i > 0 and (source[i - 1].isalnum() or source[i - 1] == "_"):
        i -= 1
    if i == 0 or source[i - 1] != ".":
        return None
    dot = i - 1
    start = _receiver_start(source, dot)
    if start is None or start >= dot:
        return None
    return source[start:dot], source[i:offset]


def _receiver_start(source: str, dot: int) -> Optional[int]:
    j = dot
    while j > 0:
        c = source[j - 1]
        if c in _CLOSERS:
            j = _match_open(source, j - 1)
            if j is None:
                return None
        elif c.isalnum() or c in "_.":
            j -= 1
        else:
            break
    return j


def _match_open(source: str, close_idx: int) -> Optional[int]:
    depth = 0
    k = close_idx
    while k >= 0:
        c = source[k]
        if c in ")]":
            depth += 1
        elif c in "([":
            depth -= 1
            if depth == 0:
                return k
        k -= 1
    return None


def _skip_group(text: str, pos: int) -> Optional[int]:
    depth = 0
    k = pos
    while k < len(text):
        c = text[k]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return None


def _parse_receiver(text: str) -> Optional[list[_Segment]]:
    segments: list[_Segment] = []
    pos = 0
    while pos < len(text):
        m = _IDENT.match(text, pos)
        if m is None:
            return None
        name = m.group()
        pos = m.end()
        is_call = False
        index_count = 0
        if pos < len(text) and text[pos] == "(":
            pos_after = _skip_group(text, pos)
            if pos_after is None:
                return None
            is_call = True
            pos = pos_after
        while pos < len(text) and text[pos] == "[":
            pos_after = _skip_group(text, pos)
            if pos_after is None:
                return None
            index_count += 1
            pos = pos_after
        segments.append(_Segment(name, is_call, index_count))
        if pos < len(text):
            if text[pos] != ".":
                return None
            pos += 1
            if pos >= len(text):
                return None
    return segments or None


def _split_generic(type_str: str) -> tuple[str, list[str]]:
    """'Pair<int32, ArrayList<string>>' -> ('Pair', ['int32', 'ArrayList<string>'])."""
    if "<" not in type_str or not type_str.endswith(">"):
        return type_str, []
    base, rest = type_str.split("<", 1)
    inner = rest[:-1]
    args: list[str] = []
    depth = 0
    current = ""
    for c in inner:
        if c == "<":
            depth += 1
        elif c == ">":
            depth -= 1
        if c == "," and depth == 0:
            args.append(current.strip())
            current = ""
        else:
            current += c
    if current.strip():
        args.append(current.strip())
    return base.strip(), args


def _substitute(type_str: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return type_str
    return re.sub(r"\b\w+\b", lambda m: mapping.get(m.group(), m.group()), type_str)


def _type_text(name: str, is_array: bool) -> str:
    return name + ("[]" if is_array else "")


_MODULE_CACHE: dict[str, tuple[float, Optional[ASTNode]]] = {}


def _parse_module(path: str) -> Optional[ASTNode]:
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    cached = _MODULE_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    ast = try_parse(text, path)
    _MODULE_CACHE[path] = (mtime, ast)
    return ast


def _imported_modules(ast: ASTNode, file_path: str) -> list[ASTNode]:
    """Parsed ASTs of the modules the file imports from (a symbol import
    names a class or function inside its parent module)."""
    import_root = os.path.dirname(os.path.abspath(file_path)) if file_path else None
    try:
        resolver = ModuleResolver(import_root)
    except Exception:
        return []
    modules: list[ASTNode] = []
    seen: set[str] = set()
    for child in ast.children or []:
        if child is None or child.node_type != NodeTypes.IMPORT_STATEMENT:
            continue
        module_path: str = getattr(child, "module_path", "") or ""
        if getattr(child, "kind", "module") == "external" or not module_path:
            continue
        candidates = [module_path]
        if "." in module_path:
            candidates.append(module_path.rsplit(".", 1)[0])
        for dotted in candidates:
            try:
                mod_file = resolver.dotted_to_path(dotted)
            except Exception:
                continue
            if not os.path.isfile(mod_file):
                continue
            if mod_file not in seen:
                seen.add(mod_file)
                mod_ast = _parse_module(mod_file)
                if mod_ast is not None:
                    modules.append(mod_ast)
            break
    return modules


class _Env:
    """Everything name lookup needs for one completion request."""

    def __init__(self, ast: ASTNode, source: str, offset: int, file_path: str):
        self.roots = [ast, *_imported_modules(ast, file_path)]
        # One view of every top-level definition, for lookups that take an AST.
        self.merged = ASTNode(ast.node_type, ast.token, ast.name,
                              [c for root in self.roots for c in root.children or []], ast.index)
        self.scope: dict[str, ASTNode] = {}
        _collect_scope(ast, source, offset, self.scope, True)
        self.current_class = _enclosing_class(ast, source, offset)
        # Type parameters visible at the cursor -> the interfaces bounding them.
        self.type_params: dict[str, list[str]] = _visible_type_params(ast, source, offset, self.current_class)

    def find_top_level(self, name: str, *kinds: NodeTypes) -> Optional[ASTNode]:
        for root in self.roots:
            for child in root.children or []:
                if child is not None and child.node_type in kinds and child.name == name:
                    return child
        return None

    def find_class(self, name: str) -> Optional[ASTNode]:
        return self.find_top_level(name, NodeTypes.CLASS_DEFINITION)

    def find_interface(self, name: str) -> Optional[ASTNode]:
        found = self.find_top_level(name, NodeTypes.INTERFACE_DEFINITION)
        return found if found is not None else get_builtin_interfaces().get(name)


def _collect_scope(node: ASTNode, source: str, offset: int, out: dict[str, ASTNode], in_scope: bool) -> None:
    """Variables and parameters visible at offset; a later declaration shadows an earlier one."""
    for child in node.children or []:
        if child is None:
            continue
        nt = child.node_type
        if nt == NodeTypes.VARIABLE_DECLARATION or nt == NodeTypes.PARAMETER:
            if in_scope and child.name and (nt == NodeTypes.PARAMETER or child.index <= offset):
                out[child.name] = child
        elif nt in (
            NodeTypes.FUNCTION_DEFINITION,
            NodeTypes.GENERATOR_DEFINITION,
            NodeTypes.CLASS_METHOD_DEFINITION,
            NodeTypes.SCOPE,
        ):
            end = find_block_end(source, child.index)
            _collect_scope(child, source, offset, out, child.index <= offset <= end)
        elif nt == NodeTypes.CLASS_DEFINITION:
            end = find_block_end(source, child.index)
            if child.index <= offset <= end:
                _collect_scope(child, source, offset, out, False)
        else:
            _collect_scope(child, source, offset, out, in_scope)


def _enclosing_class(ast: ASTNode, source: str, offset: int) -> Optional[ASTNode]:
    for child in ast.children or []:
        if child is not None and child.node_type == NodeTypes.CLASS_DEFINITION:
            if child.index <= offset <= find_block_end(source, child.index):
                return child
    return None


def _bound_texts(bounds: dict) -> dict[str, list[str]]:
    """`interface_bounds` / `implements` clause form (text, token) -> interface texts."""
    return {tparam: [text for text, _tok in items] for tparam, items in bounds.items()}


def _enclosing_function(node: ASTNode, source: str, offset: int) -> Optional[ASTNode]:
    for child in node.children or []:
        if child is None:
            continue
        if child.node_type in (
            NodeTypes.FUNCTION_DEFINITION,
            NodeTypes.GENERATOR_DEFINITION,
            NodeTypes.CLASS_METHOD_DEFINITION,
        ):
            if child.index <= offset <= find_block_end(source, child.index):
                return child
    return None


def _visible_type_params(
    ast: ASTNode, source: str, offset: int, class_node: Optional[ASTNode]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}

    def add(names, bounds: dict[str, list[str]]) -> None:
        for name in names:
            out.setdefault(name, [])
        for name, refs in bounds.items():
            out.setdefault(name, []).extend(refs)

    if class_node is None:
        fn = _enclosing_function(ast, source, offset)
        if fn is not None:
            add(getattr(fn, "type_params", None) or [], _bound_texts(getattr(fn, "interface_bounds", None) or {}))
        return out
    add(getattr(class_node, "type_params", None) or [], _bound_texts(getattr(class_node, "interface_bounds", None) or {}))
    method = _enclosing_function(class_node, source, offset)
    if method is not None:
        own = getattr(method, "where_bounds", None) or {}
        if own:
            add([], own)
        else:
            # A method that only conditional interfaces require has their clause's bounds.
            clauses = _requiring_clauses(ast, class_node, method.name)
            if clauses and all(clauses):
                add([], _bound_texts(clauses[0]))
    return out


def _interface_closure(find, ref: str, subst: dict[str, str]) -> list[tuple[ASTNode, dict[str, str]]]:
    """The interface `ref` and (transitively) its `from` interfaces, each with its type-argument map."""
    out: list[tuple[ASTNode, dict[str, str]]] = []
    seen: set[str] = set()
    pending = [_substitute(ref, subst)]
    while pending:
        base, args = _split_generic(pending.pop(0))
        node = find(base)
        key = f"{base}<{','.join(args)}>"
        if node is None or key in seen:
            continue
        seen.add(key)
        mapping = _type_map(node, args)
        out.append((node, mapping))
        pending.extend(_substitute(p, mapping) for p in getattr(node, "from_interfaces", None) or [])
    return out


def _requiring_clauses(ast: ASTNode, class_node: ASTNode, method: str) -> list[dict]:
    """The `where` clause ({} when unconditional) of every `implements` entry of
    `class_node` whose interface declares `method`."""

    def find(name: str) -> Optional[ASTNode]:
        for child in ast.children or []:
            if child is not None and child.node_type == NodeTypes.INTERFACE_DEFINITION and child.name == name:
                return child
        return get_builtin_interfaces().get(name)

    names = getattr(class_node, "implements", None) or []
    clauses = getattr(class_node, "implements_where", None) or []
    return [
        clause
        for ref, clause in zip(names, clauses)
        if any(
            proto.name == method
            for idef, _ in _interface_closure(find, ref, {})
            for proto in getattr(idef, "prototypes", None) or []
        )
    ]


def _bound_interfaces(env: _Env, tparam: str) -> list[tuple[ASTNode, dict[str, str]]]:
    out: list[tuple[ASTNode, dict[str, str]]] = []
    for ref in env.type_params.get(tparam, []):
        for idef, mapping in _interface_closure(env.find_interface, ref, {}):
            out.append((idef, {**mapping, "Self": tparam}))
    return out


def _bound_entries(env: _Env, tparam: str) -> list[MemberEntry]:
    entries: list[MemberEntry] = []
    seen: set[str] = set()
    for idef, mapping in _bound_interfaces(env, tparam):
        for proto in getattr(idef, "prototypes", None) or []:
            if not proto.name or proto.name in seen:
                continue
            seen.add(proto.name)
            ret = _method_return(proto, mapping)
            detail = f"({_method_params(proto, mapping)}) -> {_type_text(ret.name, ret.is_array)}"
            entries.append((proto.name, "Method", detail, _method_param_names(proto)))
    return entries


def _bound_member(env: _Env, tparam: str, name: str) -> Optional[_Type]:
    for idef, mapping in _bound_interfaces(env, tparam):
        for proto in getattr(idef, "prototypes", None) or []:
            if proto.name == name:
                return _method_return(proto, mapping)
    return None


def _payloads_implement(env: _Env, enum: ASTNode, iname: str, seen: set) -> bool:
    return all(
        _implements(env, ftype.rstrip("?"), iname, seen)
        for variant in enum.children or []
        if variant is not None and variant.node_type == NodeTypes.ENUM_VARIANT
        for _fname, ftype in getattr(variant, "payload_fields", None) or []
    )


def _implements(env: _Env, type_text: str, iname: str, seen: set) -> bool:
    """Whether the type implements the interface named `iname`; True when unknown."""
    if (type_text, iname) in seen:
        return True
    seen = seen | {(type_text, iname)}
    if type_text in env.type_params:
        return any(idef.name == iname for idef, _ in _bound_interfaces(env, type_text))
    builtin = {"Equatable": EQUATABLE_PRIMITIVES, "Hashable": HASHABLE_PRIMITIVES}.get(iname)
    if type_text.endswith("[]"):
        return False
    if type_text in EQUATABLE_PRIMITIVES:
        return builtin is not None and type_text in builtin
    base, args = _split_generic(type_text)
    enum = env.find_top_level(base, NodeTypes.ENUM_DEFINITION)
    if enum is not None:
        return builtin is not None and _payloads_implement(env, enum, iname, seen)
    class_node = env.find_class(base)
    if class_node is None:
        return True
    for cls, mapping in _class_chain(env, class_node, args):
        names = getattr(cls, "implements", None) or []
        for ref, clause in zip(names, getattr(cls, "implements_where", None) or []):
            if any(idef.name == iname for idef, _ in _interface_closure(env.find_interface, ref, mapping)):
                if _clause_holds(env, _bound_texts(clause), mapping, seen):
                    return True
    return False


def _clause_holds(env: _Env, clause: dict[str, list[str]], mapping: dict[str, str], seen: set) -> bool:
    return all(
        _implements(env, mapping.get(tparam, tparam), _split_generic(ref)[0], seen)
        for tparam, refs in clause.items()
        for ref in refs
    )


def _method_exists(env: _Env, class_node: ASTNode, method: ASTNode, mapping: dict[str, str]) -> bool:
    """Whether a method of the instance described by `mapping` meets its `where` clause."""
    own = getattr(method, "where_bounds", None) or {}
    if own:
        return _clause_holds(env, own, mapping, set())
    clauses = _requiring_clauses(env.merged, class_node, method.name)
    return not clauses or any(_clause_holds(env, _bound_texts(c), mapping, set()) for c in clauses)


def _type_map(class_node: ASTNode, type_args: list[str]) -> dict[str, str]:
    return dict(zip(getattr(class_node, "type_params", None) or [], type_args))


def _method_param_names(method: ASTNode) -> list[str]:
    return [
        p.name
        for p in method.children or []
        if p is not None
        and p.node_type == NodeTypes.PARAMETER
        and p.name != "this"
        and not getattr(p, "is_receiver", False)
    ]


def _method_params(method: ASTNode, type_map: dict[str, str]) -> str:
    parts = []
    for p in method.children or []:
        if p is None or p.node_type != NodeTypes.PARAMETER:
            continue
        if p.name == "this" or getattr(p, "is_receiver", False):
            continue
        t = _type_text(_substitute(p.var_type or "?", type_map), bool(getattr(p, "is_array", False)))
        parts.append(f"{p.name}: {t}")
    return ", ".join(parts)


def _method_return(method: ASTNode, type_map: dict[str, str]) -> _Type:
    ret = _substitute(method.return_type or "void", type_map)
    return _Type(ret, bool(getattr(method, "is_array", False)))


def _class_chain(env: _Env, class_node: ASTNode, type_args: list[str]) -> list[tuple[ASTNode, dict[str, str]]]:
    """The class followed by its base classes, each with its type-argument map."""
    chain: list[tuple[ASTNode, dict[str, str]]] = []
    seen: set[str] = set()
    current: Optional[ASTNode] = class_node
    args = type_args
    while current is not None and current.name not in seen:
        seen.add(current.name)
        chain.append((current, _type_map(current, args)))
        base = getattr(current, "base_class", None)
        if not base:
            break
        base_name, base_args = _split_generic(base)
        if chain[-1][1]:
            base_args = [_substitute(a, chain[-1][1]) for a in base_args]
        current = env.find_class(base_name)
        args = base_args
    return chain


def _find_member(
    env: _Env, class_node: ASTNode, type_args: list[str], name: str, want_call: bool, want_static: bool
) -> Optional[_Type]:
    for cls, tmap in _class_chain(env, class_node, type_args):
        for ch in cls.children or []:
            if ch is None or ch.name != name:
                continue
            if want_call and ch.node_type == NodeTypes.CLASS_METHOD_DEFINITION:
                if getattr(ch, "is_constructor", False):
                    continue
                if bool(getattr(ch, "is_static", False)) != want_static:
                    continue
                return _method_return(ch, tmap)
            if not want_call and ch.node_type == NodeTypes.CLASS_FIELD:
                return _Type(
                    _substitute(ch.var_type or "", tmap), bool(getattr(ch, "is_array", False))
                )
    return None


def _class_member_entries(env: _Env, class_node: ASTNode, type_args: list[str], static: bool) -> list[MemberEntry]:
    entries: list[MemberEntry] = []
    seen: set[str] = set()
    for cls, tmap in _class_chain(env, class_node, type_args):
        for ch in cls.children or []:
            if ch is None or not ch.name or ch.name.startswith("_") or ch.name in seen:
                continue
            if ch.node_type == NodeTypes.CLASS_METHOD_DEFINITION:
                if getattr(ch, "is_constructor", False):
                    continue
                if bool(getattr(ch, "is_static", False)) != static:
                    continue
                # `Box.` names no type arguments, so nothing can be ruled out.
                if not (static and not type_args) and not _method_exists(env, cls, ch, tmap):
                    continue
                ret = _method_return(ch, tmap)
                detail = f"({_method_params(ch, tmap)}) -> {_type_text(ret.name, ret.is_array)}"
                entries.append((ch.name, "Method", detail, _method_param_names(ch)))
                seen.add(ch.name)
            elif ch.node_type == NodeTypes.CLASS_FIELD and not static:
                t = _type_text(_substitute(ch.var_type or "?", tmap), bool(getattr(ch, "is_array", False)))
                entries.append((ch.name, "Field", t, None))
                seen.add(ch.name)
    return entries


def _builtin_entries(family: str, element_type: str) -> list[MemberEntry]:
    try:
        from builtin_methods import get_builtin_method_registry

        specs = get_builtin_method_registry().methods_for(family)
    except Exception:
        return []
    entries: list[MemberEntry] = []
    for name in sorted(specs):
        spec = specs[name]
        mapping = {tp: element_type for tp in spec.type_params}
        params = ", ".join(_substitute(t, mapping) for t in spec.public_param_types)
        # The registry records parameter types but not names.
        names = [f"arg{i + 1}" for i in range(len(spec.public_param_types))]
        entries.append((name, "Method", f"({params}) -> {_substitute(spec.return_type, mapping)}", names))
    return entries


def _builtin_return(family: str, name: str, element_type: str) -> Optional[_Type]:
    try:
        from builtin_methods import get_builtin_method_registry

        spec = get_builtin_method_registry().lookup(family, name)
    except Exception:
        return None
    if spec is None:
        return None
    ret = _substitute(spec.return_type, {tp: element_type for tp in spec.type_params})
    if ret.endswith("[]"):
        return _Type(ret[:-2], True)
    return _Type(ret)


def member_completions(ast: Optional[ASTNode], source: str, offset: int, file_path: str) -> Optional[list[MemberEntry]]:
    """Members of the expression before the `.` at the cursor.

    Returns None when the cursor is not in a member position (the caller does
    ordinary completion), and a possibly empty list when it is.
    """
    ctx = member_context(source, offset)
    if ctx is None:
        return None
    receiver, _prefix = ctx
    segments = _parse_receiver(receiver)
    if ast is None or not segments:
        return []

    env = _Env(ast, source, offset, file_path)
    first = segments[0]
    static = False
    current: Optional[_Type] = None

    if first.name == "this" and not first.is_call:
        if env.current_class is None:
            return []
        current = _Type(env.current_class.name)
    elif first.name in env.scope and not first.is_call:
        node = env.scope[first.name]
        current = _Type(node.var_type or "", bool(getattr(node, "is_array", False)))
    elif first.is_call:
        fn = env.find_top_level(first.name, NodeTypes.FUNCTION_DEFINITION)
        if fn is None:
            return []
        current = _Type(fn.return_type or fn.var_type or "", bool(getattr(fn, "is_array", False)))
    else:
        enum = env.find_top_level(first.name, NodeTypes.ENUM_DEFINITION)
        if enum is not None and len(segments) == 1:
            return [
                (v.name, "EnumMember", "", None)
                for v in (enum.children or [])
                if v is not None and v.node_type == NodeTypes.ENUM_VARIANT
            ]
        if env.find_class(first.name) is None:
            return []
        static = True
        current = _Type(first.name)

    def apply_indexing(t: _Type, count: int) -> Optional[_Type]:
        for _ in range(count):
            if not t.is_array:
                return None
            t = _Type(t.name)
        return t

    current = apply_indexing(current, first.index_count)
    for seg in segments[1:]:
        if current is None:
            return []
        if current.is_array or current.name == "string":
            if not seg.is_call:
                return []
            family = "array" if current.is_array else "string"
            current = _builtin_return(family, seg.name, current.name if current.is_array else "")
            static = False
            if current is None:
                return []
            current = apply_indexing(current, seg.index_count)
            continue
        if current.name.rstrip("?") in env.type_params:
            current = _bound_member(env, current.name.rstrip("?"), seg.name) if seg.is_call else None
            if current is None:
                return []
            current = apply_indexing(current, seg.index_count)
            continue
        base, args = _split_generic(current.name)
        class_node = env.find_class(base)
        if class_node is None:
            return []
        current = _find_member(env, class_node, args, seg.name, seg.is_call, static)
        static = False
        if current is None:
            return []
        current = apply_indexing(current, seg.index_count)
    if current is None:
        return []

    if current.is_array:
        return _builtin_entries("array", current.name)
    if current.name == "string":
        return _builtin_entries("string", "")
    if current.name.rstrip("?") in env.type_params:
        return _bound_entries(env, current.name.rstrip("?"))
    base, args = _split_generic(current.name)
    class_node = env.find_class(base)
    if class_node is None:
        return []
    return _class_member_entries(env, class_node, args, static)
