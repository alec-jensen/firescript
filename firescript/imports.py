import os
import re
import logging
from typing import Dict, List, Optional, Tuple, Iterable

from lexer import Lexer
from parser import Parser, ASTNode
from enums import NodeTypes
from errors import ImportNotFoundError, CyclicImportError, RejectedProgram
from compiler_types import SourceMap, MergedSymbolTable
from utils.file_utils import safe_relpath


class ImportFailure(RejectedProgram, RuntimeError):
    """An import the compiler refuses: a module that does not parse, or a form
    of import that is not supported."""


class CyclicImportException(RejectedProgram, RuntimeError):
    """Raised when module loading finds an import cycle. `error` is the
    structured CyclicImportError (FS-IMP-0002)."""

    def __init__(self, error: CyclicImportError) -> None:
        super().__init__(error.to_log_string())
        self.error = error


class ImportNotFoundException(RejectedProgram, FileNotFoundError):
    """Raised when an imported module's file does not exist. `error` is the
    structured ImportNotFoundError (FS-IMP-0001)."""

    def __init__(self, error: ImportNotFoundError) -> None:
        super().__init__(error.to_log_string())
        self.error = error


class ImportSpec:
    def __init__(self, module_path: str, kind: str, symbols: List[dict], alias: Optional[str],
                 span: Tuple[int, int]):
        self.module_path = module_path
        self.kind = kind  # "module" | "symbols" | "wildcard" | "external"
        self.symbols = symbols
        self.alias = alias
        self.span = span

    def _astuple(self) -> tuple:
        return (self.module_path, self.kind, self.symbols, self.alias, self.span)

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return self._astuple() == other._astuple()
        return NotImplemented

    __hash__ = None

    def __repr__(self) -> str:
        return (
            f"ImportSpec(module_path={self.module_path!r}, kind={self.kind!r}, "
            f"symbols={self.symbols!r}, alias={self.alias!r}, span={self.span!r})"
        )


def iter_imports(ast: ASTNode) -> Iterable[ImportSpec]:
    for c in ast.children:
        if c.node_type == NodeTypes.IMPORT_STATEMENT:
            module_path = getattr(c, "module_path", "")
            kind = getattr(c, "kind", "module")
            alias = getattr(c, "alias", None)
            symbols = getattr(c, "symbols", []) or []
            span = getattr(c, "span", (c.index, c.index))
            yield ImportSpec(module_path, kind, symbols, alias, span)


def _collect_symbol_alias_map(imports: Iterable[ImportSpec]) -> Dict[str, str]:
    """Map each locally-aliased imported symbol's alias back to its
    original (canonical) name, for both `import module.symbol as alias`
    and `import module.{a as x, b}` forms."""
    aliases: Dict[str, str] = {}
    for imp in imports:
        if imp.kind != "symbols":
            continue
        for sym in imp.symbols:
            alias = sym.get("alias")
            name = sym.get("name")
            if alias and name and alias != name:
                aliases[alias] = name
    return aliases


def _rewrite_symbol_aliases(node: ASTNode, alias_map: Dict[str, str]) -> None:
    if not alias_map:
        return
    if node.node_type in (NodeTypes.FUNCTION_CALL, NodeTypes.IDENTIFIER, NodeTypes.CONSTRUCTOR_CALL):
        # (`alias<int32>(x)` parsed as one name.)
        base, angle, type_args = node.name.partition("<")
        if base in alias_map:
            node.name = alias_map[base] + angle + type_args
    for child in getattr(node, "children", []) or []:
        _rewrite_symbol_aliases(child, alias_map)


def apply_symbol_aliases(mod: "Module") -> None:
    """Rewrite call-site references to a module's aliased imports back to
    the imported symbol's original name, in place.

    The parser records the alias on the IMPORT_STATEMENT node's symbol
    entries, but nothing downstream (ast_to_fir.py / flir/lowering.py)
    ever looks up a call by anything but the callee's real name --
    without this, `import x.y as z; z();` parsed and passed semantic
    analysis but failed at FLIR lowering with "call to unknown function z".
    """
    alias_map = _collect_symbol_alias_map(mod.imports)
    if alias_map:
        _rewrite_symbol_aliases(mod.ast, alias_map)


class Module:
    def __init__(self, dotted: str, path: str, ast: ASTNode, source_text: str = "",
                 exports: Optional[Dict[str, ASTNode]] = None, parser: Optional[Parser] = None):
        self.dotted = dotted
        self.path = path
        self.ast = ast
        self.source_text = source_text
        self.imports: List[ImportSpec] = list(iter_imports(self.ast))
        self.exports: Dict[str, ASTNode] = {} if exports is None else exports
        # The parser that produced `ast`; its registries seed importing files.
        self.parser = parser


def scan_imports(tokens: list, source_text: str, filename: str) -> List[Tuple[ImportSpec, int, int]]:
    """The top-level import statements of a token stream, read before the file
    itself is parsed: (spec, first token index, index after the statement).
    Malformed statements are left for the real parse to report."""
    found: List[Tuple[ImportSpec, int, int]] = []
    scanner = Parser(tokens, source_text, filename)
    # Reporting logs at once, so the scan must not report: the real parse will.
    failures: List[object] = []
    scanner.report_error = lambda *args, **kwargs: failures.append(None)
    depth = 0
    for index, token in enumerate(tokens):
        if token.type == "OPEN_BRACE":
            depth += 1
        elif token.type == "CLOSE_BRACE":
            depth -= 1
        if token.type != "IMPORT" or depth != 0:
            continue
        scanner._token_idx = index
        scanner.current_token = token
        failure_count = len(failures)
        node = scanner._parse_import()
        if node is None or len(failures) != failure_count:
            continue
        end = scanner._token_idx if scanner.current_token is not None else len(tokens)
        for spec in iter_imports(ASTNode(NodeTypes.ROOT, None, "program", [node], 0)):
            found.append((spec, index, end))
    return found


def _import_names(spec: ImportSpec, module: "Module") -> List[Tuple[str, str]]:
    """(exported name, local name) for everything `spec` brings into scope."""
    if spec.kind != "symbols":
        return [(name, name) for name in module.exports]
    return [
        (sym["name"], sym.get("alias") or sym["name"])
        for sym in spec.symbols
        if sym.get("name") in module.exports
    ]


def rename_type_aliases(
    tokens: list, imported: List[Tuple[ImportSpec, int, int]], modules: List[Optional["Module"]]
) -> None:
    """Spell every use of a class or enum imported `as` another name with its real
    name, before parsing: type names live in type strings all over the AST, and
    everything downstream looks them up by the name they were declared with."""
    renames: Dict[str, str] = {}
    for (spec, _start, _end), module in zip(imported, modules):
        if module is None:
            continue
        for name, local in _import_names(spec, module):
            if local != name and module.exports[name].node_type in (
                NodeTypes.CLASS_DEFINITION,
                NodeTypes.ENUM_DEFINITION,
            ):
                renames[local] = name
    if not renames:
        return
    in_import = {i for _spec, start, end in imported for i in range(start, end)}
    previous = None
    for index, token in enumerate(tokens):
        if (
            token.type == "IDENTIFIER"
            and token.value in renames
            and index not in in_import
            and (previous is None or previous.type != "DOT")
        ):
            token.value = renames[token.value]
        previous = token


_CLASS_REGISTRIES = (
    "user_classes",
    "user_methods",
    "user_class_bases",
    "_class_field_nodes",
    "_class_method_nodes",
)


def seed_parser(
    parser: Parser, imported: List[Tuple[ImportSpec, int, int]], modules: List[Optional["Module"]]
) -> None:
    """Register the classes and enums a file imports with its parser, as if they
    had been declared there, so constructors, inheritance and enum variants are
    understood while the file is parsed. The class entries are withdrawn again
    before the parser's type check (Parser.withdraw_imported_classes): uses of
    an imported class are checked after the modules are merged."""
    for (spec, _start, _end), module in zip(imported, modules):
        if module is None or module.parser is None:
            continue
        source = module.parser
        for name, _local in _import_names(spec, module):
            node = module.exports[name]
            if node.node_type == NodeTypes.ENUM_DEFINITION:
                parser.user_types.add(name)
                parser.user_enums[name] = source.user_enums[name]
            elif node.node_type == NodeTypes.CLASS_DEFINITION:
                parser.imported_classes[name] = source.user_methods.get(name, {})
                if name in source.generic_class_templates:
                    # Instances of an imported generic class are only checked
                    # after the merge; its name is all the parser needs.
                    continue
                for registry in _CLASS_REGISTRIES:
                    values = getattr(source, registry)
                    if name in values:
                        getattr(parser, registry)[name] = values[name]
                if name in source.user_types:
                    parser.user_types.add(name)


def _mark_origin(node: ASTNode, path: str) -> None:
    """Remember which file a node of an imported module was written in. A class
    that inherits from an imported one gets copies of its methods, which keep
    belonging to the base's file."""
    node.origin_file = path
    for child in node.children:
        if child is not None:
            _mark_origin(child, path)
    for proto in node.__dict__.get("prototypes") or ():
        _mark_origin(proto, path)


class ModuleResolver:
    def __init__(self, import_root: Optional[str] = None) -> None:
        # Default import root to project root (parent of firescript package)
        if import_root is None:
            import_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.import_root = os.path.abspath(import_root)
        self.modules: Dict[str, Module] = {}
        self._parsers: Dict[str, Parser] = {}
        self._load_stack: List[str] = []
        # Store the firescript package directory for @firescript/ imports
        self.firescript_root = os.path.dirname(os.path.abspath(__file__))

    def dotted_to_path(self, dotted: str) -> str:
        # Handle @firescript/std imports (module path will be firescript.std.xxx)
        if dotted.startswith("firescript.std.") or dotted == "firescript.std":
            # Resolve relative to the firescript package directory
            # Remove "firescript." prefix and resolve to std/ subdirectory
            rel_path = dotted[len("firescript."):].replace(".", os.sep)
            base_path = os.path.join(self.firescript_root, rel_path)
            
            # Try init.fire first (for package-style modules)
            init_path = os.path.join(base_path, "init.fire")
            if os.path.isfile(init_path):
                return init_path
            
            # Try as direct file
            file_path = base_path + ".fire"
            if os.path.isfile(file_path):
                return file_path
            
            # Return the init.fire path (will fail later with clearer error)
            return init_path
        
        # Regular import relative to import_root
        rel = dotted.replace(".", os.sep) + ".fire"
        return os.path.join(self.import_root, rel)

    def path_to_dotted(self, path: str) -> str:
        abs_path = os.path.abspath(path)
        if not abs_path.startswith(self.import_root + os.sep) and abs_path != self.import_root:
            # If file is outside import root, derive best-effort dotted from basename
            base = os.path.splitext(os.path.basename(abs_path))[0]
            return base
        rel = os.path.relpath(abs_path, self.import_root)
        no_ext = os.path.splitext(rel)[0]
        return no_ext.replace(os.sep, ".")

    def parse_file(self, file_path: str) -> tuple[ASTNode, str]:
        with open(file_path, "r", encoding="utf-8") as f:
            file_content = f.read()
        tokens = Lexer(file_content).tokenize()
        imported = scan_imports(tokens, file_content, safe_relpath(file_path))
        # Imported modules are parsed first: their exports seed this file's parser.
        dotted = self._load_stack[-1] if self._load_stack else self.path_to_dotted(file_path)
        dependencies: List[Optional[Module]] = []
        for spec, _start, _end in imported:
            base = spec.module_path
            if spec.kind == "external" or not base or base.startswith("."):
                dependencies.append(None)  # rejected by _load_module
                continue
            dependencies.append(self._load_module(self.dependency_dotted(dotted, base), self._load_stack))
        rename_type_aliases(tokens, imported, dependencies)
        parser = Parser(tokens, file_content, safe_relpath(file_path))
        seed_parser(parser, imported, dependencies)
        ast = parser.parse()
        if parser.errors:
            # Surface the first parser error to the caller
            err = parser.errors[0]
            raise ImportFailure(
                f"Parse error in {file_path}: {err.message} at {err.line}:{err.column}"
            )
        self._parsers[file_path] = parser
        return ast, file_content

    def collect_exports(self, mod: Module) -> Dict[str, ASTNode]:
        exports: Dict[str, ASTNode] = {}
        for c in mod.ast.children:
            if c.node_type in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_DEFINITION, NodeTypes.ENUM_DEFINITION, NodeTypes.INTERFACE_DEFINITION, NodeTypes.VARIABLE_DECLARATION) and bool(getattr(c, "is_exported", False)):
                exports[c.name] = c
        return exports

    def _stdlib_package_for(self, dotted: str) -> Optional[str]:
        """Return the stdlib package prefix used for relative resolution.

        For an init.fire module (the module IS the package), return dotted unchanged.
        For a regular stdlib file, strip the last component to get the parent package.
        Returns None if dotted is not a stdlib module.
        """
        if not dotted.startswith("firescript.std"):
            return None
        path = self.dotted_to_path(dotted)
        if os.path.basename(path) == "init.fire":
            return dotted
        parts = dotted.rsplit(".", 1)
        return parts[0] if len(parts) > 1 else dotted

    def _load_module(self, dotted: str, load_stack: List[str]) -> Module:
        # Cycle detection. A module is registered in self.modules before its
        # dependencies are loaded, so the in-progress (load_stack) check must
        # come before the already-loaded shortcut.
        if dotted in load_stack:
            cycle = load_stack[load_stack.index(dotted):] + [dotted]
            err = CyclicImportError(cycle=" -> ".join(cycle))
            raise CyclicImportException(err)
        if dotted in self.modules:
            return self.modules[dotted]

        path = self.dotted_to_path(dotted)
        if not os.path.isfile(path):
            err = ImportNotFoundError(module=f"{dotted} (looked in {path})")
            raise ImportNotFoundException(err)

        # The cycle check above needs this module on the stack while parse_file
        # loads its dependencies.
        outer_stack = self._load_stack
        self._load_stack = load_stack
        load_stack.append(dotted)
        ast, source_text = self.parse_file(path)
        self._load_stack = outer_stack
        _mark_origin(ast, path)
        mod = Module(dotted, path, ast, source_text, parser=self._parsers.get(path))
        apply_symbol_aliases(mod)
        self.modules[dotted] = mod

        # Resolve dependencies (DFS)
        for imp in mod.imports:
            if imp.kind == "external":
                raise ImportFailure(f"External packages are not supported: {imp.module_path}")
            base = imp.module_path
            if not base or base.startswith("."):
                raise ImportFailure(f"Relative imports are not supported: {base}")
            self._load_module(self.dependency_dotted(dotted, base), load_stack)
        load_stack.pop()

        mod.exports = self.collect_exports(mod)
        return mod

    def dependency_dotted(self, dotted: str, base: str) -> str:
        """The module `import base` names inside module `dotted`."""
        # For stdlib modules, try resolving the import relative to the module's
        # own package before falling back to an absolute lookup.
        pkg = self._stdlib_package_for(dotted)
        if pkg is not None and not base.startswith("firescript."):
            candidate = pkg + "." + base
            if os.path.isfile(self.dotted_to_path(candidate)):
                return candidate
        return base

    def resolve_for_entry(self, entry_file: str) -> Tuple[Module, List[Module]]:
        # Derive entry module dotted name from file path
        entry_abs = os.path.abspath(entry_file)
        entry_dotted = self.path_to_dotted(entry_abs)
        entry_mod = self._load_module(entry_dotted, [])

        # Topologically sort modules by DFS post-order
        visited: Dict[str, bool] = {}
        order: List[str] = []

        def visit(dotted: str):
            if visited.get(dotted):
                return
            visited[dotted] = True
            m = self.modules[dotted]
            deps = []
            for imp in m.imports:
                if imp.kind == "external":
                    continue  # already error during load
                deps.append(imp.module_path)
            for dep in deps:
                if dep in self.modules:
                    visit(dep)
            order.append(dotted)

        for dotted in list(self.modules.keys()):
            visit(dotted)

        topo = [self.modules[d] for d in order]
        return entry_mod, topo


_REFERENCE_DEFINITIONS = (
    NodeTypes.FUNCTION_DEFINITION,
    NodeTypes.GENERATOR_DEFINITION,
    NodeTypes.CLASS_DEFINITION,
    NodeTypes.ENUM_DEFINITION,
    NodeTypes.INTERFACE_DEFINITION,
    NodeTypes.VARIABLE_DECLARATION,
)
_TYPE_NAME = re.compile(r"[A-Za-z_]\w*")
_REFERENCED_TYPE_ATTRS = ("var_type", "return_type", "base_class", "class_name", "enum_name")


def import_statement_for(dotted_module: str, symbol: str) -> str:
    """The `import` line that brings `symbol` of `dotted_module` into scope."""
    if dotted_module.startswith("firescript."):
        return f"import @firescript/{dotted_module[len('firescript.'):]}.{symbol};"
    return f"import {dotted_module}.{symbol};"


def find_unimported_references(
    root: ASTNode, entry: Module, ordered: List[Module]
) -> List[Tuple[str, ASTNode, str]]:
    """References in the entry file to a top-level name that only another
    module defines and the entry never imports.

    Merging pulls in every export of each imported module (plus the private
    helpers those need), so such a name resolves in the merged AST even though
    the entry never asked for it. Returns (name, node, defining module), at
    most one per name, in source order.
    """
    module_of_path = {m.path: m.dotted for m in ordered}
    defined_elsewhere: Dict[str, str] = {}
    for child in root.children or []:
        name = getattr(child, "name", None)
        source = getattr(child, "source_file", None)
        if (
            name
            and child.node_type in _REFERENCE_DEFINITIONS
            and source is not None
            and source != entry.path
        ):
            defined_elsewhere.setdefault(name, module_of_path.get(source, source))
    if not defined_elsewhere:
        return []

    modules = {m.dotted: m for m in ordered}
    visible = {
        c.name
        for c in entry.ast.children
        if c.node_type in _REFERENCE_DEFINITIONS and getattr(c, "name", None)
    }
    for imp in entry.imports:
        if imp.kind == "symbols":
            for sym in imp.symbols:
                visible.add(sym.get("name"))
                if sym.get("alias"):
                    visible.add(sym["alias"])
        else:
            target = modules.get(imp.module_path)
            if target is not None:
                visible.update(target.exports)

    type_params: set[str] = set()
    found: Dict[str, Tuple[ASTNode, str]] = {}
    enums = {c.name for c in root.children or [] if c.node_type == NodeTypes.ENUM_DEFINITION}

    def note(name: str, node: ASTNode) -> None:
        if name in defined_elsewhere and name not in visible and name not in type_params:
            found.setdefault(name, (node, defined_elsewhere[name]))

    def note_type(type_str: Optional[str], node: ASTNode) -> None:
        if type_str:
            for name in _TYPE_NAME.findall(type_str):
                note(name, node)

    def collect_type_params(node: ASTNode) -> None:
        type_params.update(getattr(node, "type_params", None) or [])
        for child in node.children or []:
            if child is not None:
                collect_type_params(child)

    def walk(node: ASTNode) -> None:
        nt = node.node_type
        if nt in (NodeTypes.FUNCTION_CALL, NodeTypes.CONSTRUCTOR_CALL):
            note(node.name.split("<", 1)[0], node)
        elif nt in (NodeTypes.TYPE_METHOD_CALL, NodeTypes.ENUM_VARIANT_CONSTRUCT):
            note((getattr(node, "class_name", None) or "").split("<", 1)[0], node)
        elif nt == NodeTypes.MATCH_ARM:
            note(getattr(node, "enum_name", None) or "", node)
        elif nt == NodeTypes.IDENTIFIER and node.name in enums:
            # `Mode.On` of an enum this file never imported parses as a field access.
            note(node.name, node)
        elif nt in (NodeTypes.VARIABLE_DECLARATION, NodeTypes.PARAMETER, NodeTypes.CLASS_FIELD):
            note_type(node.var_type, node)
        elif nt in (
            NodeTypes.FUNCTION_DEFINITION,
            NodeTypes.GENERATOR_DEFINITION,
            NodeTypes.CLASS_METHOD_DEFINITION,
        ):
            note_type(node.return_type, node)
            for refs in (getattr(node, "where_bounds", None) or {}).values() if nt == NodeTypes.CLASS_METHOD_DEFINITION else ():
                for ref in refs:
                    note_type(ref, node)
        elif nt == NodeTypes.CLASS_DEFINITION:
            note_type(getattr(node, "base_class", None), node)
            for ref in getattr(node, "implements", None) or []:
                note_type(ref, node)
            for clause in getattr(node, "implements_where", None) or []:
                for items in clause.values():
                    for ref, _tok in items:
                        note_type(ref, node)
        elif nt == NodeTypes.INTERFACE_DEFINITION:
            for ref in getattr(node, "from_interfaces", None) or []:
                note_type(ref, node)
        for child in node.children or []:
            # (Methods inherited from an imported class belong to its file.)
            if child is not None and getattr(child, "source_file", entry.path) == entry.path:
                walk(child)

    for child in root.children or []:
        if getattr(child, "source_file", None) == entry.path:
            collect_type_params(child)
    for child in root.children or []:
        if getattr(child, "source_file", None) == entry.path:
            walk(child)

    return [(name, node, module) for name, (node, module) in sorted(found.items(), key=lambda kv: kv[1][0].index)]


_BUILTIN_TYPE_NAMES = frozenset(
    {
        "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
        "float32", "float64", "float128", "bool", "char", "string", "void",
        "generator", "null",
        "SyscallResult",  # the runtime's own result type, for `enable_syscalls`
    }
)
_STD_EXPORTED_CLASS = re.compile(
    r"^export(?:\s+@\w+\([^)]*\))*\s+(?:unique\s+)*class\s+(\w+)", re.MULTILINE
)


def std_module_exporting_class(name: str) -> Optional[str]:
    """Dotted path of the standard library module that exports class `name`."""
    std_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "std")
    for directory, subdirs, files in os.walk(std_root):
        subdirs[:] = sorted(d for d in subdirs if d != "internal")
        for file_name in sorted(files):
            if not file_name.endswith(".fire"):
                continue
            path = os.path.join(directory, file_name)
            with open(path, "r", encoding="utf-8") as f:
                if name not in _STD_EXPORTED_CLASS.findall(f.read()):
                    continue
            parts = os.path.relpath(path, std_root)[: -len(".fire")].split(os.sep)
            if parts[-1] == "init":
                parts = parts[:-1]
            return ".".join(["firescript", "std", *parts])
    return None


def find_unknown_types(root: ASTNode, entry: Module, ordered: List[Module]) -> List[Tuple[str, ASTNode]]:
    """Type names the entry file uses that nothing defines, after the merge.

    With imports present the parser accepts any type name, expecting an import
    to supply it; this catches one that no import did (e.g. `ArrayList` with
    nothing imported from std.collections). At most one per name.
    """
    known = set(_BUILTIN_TYPE_NAMES)
    interfaces: set[str] = set()
    for tree in (root, entry.ast):
        for child in tree.children or []:
            if child.node_type in (NodeTypes.CLASS_DEFINITION, NodeTypes.ENUM_DEFINITION):
                known.add(child.name)
            elif child.node_type == NodeTypes.INTERFACE_DEFINITION:
                interfaces.add(child.name)
    modules = {m.dotted: m for m in ordered}
    for imp in entry.imports:
        if imp.kind == "symbols":
            # A name the entry imports (even a bad one) is reported elsewhere.
            for sym in imp.symbols:
                known.add(sym.get("name"))
                known.add(sym.get("alias") or sym.get("name"))
        elif imp.module_path in modules:
            known.update(modules[imp.module_path].exports)
    # An interface has no type of its own yet, however it was brought in.
    known -= interfaces

    type_params: set[str] = set()
    found: Dict[str, ASTNode] = {}

    def note_type(type_str: Optional[str], node: ASTNode) -> None:
        for name in _TYPE_NAME.findall(type_str or ""):
            if name[0].isdigit() or name in known or name in type_params:
                continue
            found.setdefault(name, node)

    def walk(node: ASTNode) -> None:
        type_params.update(getattr(node, "type_params", None) or [])
        nt = node.node_type
        if nt == NodeTypes.CONSTRUCTOR_CALL or (nt == NodeTypes.FUNCTION_CALL and "<" in node.name):
            # A plain call to an unknown name is already "not defined".
            note_type(node.name, node)
        elif nt in (NodeTypes.VARIABLE_DECLARATION, NodeTypes.PARAMETER, NodeTypes.CLASS_FIELD):
            note_type(node.var_type, node)
        elif nt in (
            NodeTypes.FUNCTION_DEFINITION,
            NodeTypes.GENERATOR_DEFINITION,
            NodeTypes.CLASS_METHOD_DEFINITION,
        ):
            note_type(node.return_type, node)
        # Base classes are not checked here: the semantic analyzer does that.
        for child in node.children or []:
            if child is not None:
                walk(child)

    for child in root.children or []:
        if getattr(child, "source_file", None) == entry.path:
            walk(child)
    return sorted(found.items(), key=lambda kv: kv[1].index)


def build_merged_ast(entry: Module, ordered: List[Module]) -> ASTNode:
    """
    Build a merged AST suitable for single-file codegen by concatenating exported
    definitions of all modules in topological order, followed by the entry module's
    own non-import top-level statements.

    - Import statements are dropped.
    - Exports include functions, classes, and top-level variable declarations.
    - Conflicting top-level symbol names produce an error: every conflict is
      recorded as a dict on `root._import_conflicts` (keys: symbol, first,
      second, entry) and reported by the frontend as FS-IMP-0005.
    - For symbol-vs-symbol conflicts (same name), the first definition wins and
      later conflicting definitions are ignored.
    - An entry-module definition replaces an imported symbol of the same name;
      the frontend reports it as an error only when the entry explicitly
      imports that name (`entry` is True in the record).
    """
    # Create a new ROOT AST node
    root = ASTNode(NodeTypes.ROOT, None, "root", [], 0)
    
    # Store the entry file path on the root for directive filtering
    setattr(root, "entry_file", entry.path)
    
    # Store source code map for error reporting
    setattr(root, "source_map", SourceMap())  # file_path -> source_code

    def cache_source_text(path: str, source_text: str = "") -> None:
        source_map: SourceMap = getattr(root, "source_map")
        if source_text:
            source_map[path] = source_text
            return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                source_map[path] = f.read()
        except Exception:
            pass

    logging.debug(f"Merging {len(ordered)} modules: {[m.dotted for m in ordered]}")
    
    seen: Dict[str, ASTNode] = {}
    seen_module: Dict[str, str] = {}
    module_by_path: Dict[str, str] = {m.path: m.dotted for m in ordered}
    module_by_path[entry.path] = entry.dotted
    conflicts: List[dict] = []
    setattr(root, "_import_conflicts", conflicts)

    def annotate_source_file(node: ASTNode, source_file: str):
        """Annotate a node and all of its descendants with their source file"""
        stack = [node]
        while stack:
            n = stack.pop()
            attrs = n.__dict__
            attrs["source_file"] = attrs.get("origin_file", source_file)
            stack.extend(n.children)
            # Interface prototypes live beside `children`, not in it.
            prototypes = attrs.get("prototypes")
            if prototypes:
                stack.extend(prototypes)

    def append_export(node: ASTNode, source_file: str):
        name = getattr(node, "name", None)
        if not name:
            logging.debug(f"Skipping node with no name: {node.node_type}")
            return
        if name in seen:
            logging.debug(f"Skipping duplicate symbol: {name}")
            conflicts.append({
                "symbol": name,
                "first": seen_module[name],
                "second": module_by_path.get(source_file, source_file),
                "entry": False,
            })
            return
        logging.debug(f"Appending export: {name} (type: {node.node_type})")
        # Annotate this node and all its children with source file
        annotate_source_file(node, source_file)
        node.parent = root
        root.children.append(node)
        seen[name] = node
        seen_module[name] = module_by_path.get(source_file, source_file)

    def collect_referenced_names(node: ASTNode) -> Tuple[list, list]:
        """(called function names, referenced type names) of a definition."""
        # First-encounter order (not a set) so the merged AST is deterministic.
        calls: dict[str, None] = {}
        types: dict[str, None] = {}

        names_of: dict[str, list] = {}

        def note_types(text) -> None:
            if isinstance(text, str):
                names = names_of.get(text)
                if names is None:
                    names = names_of[text] = _TYPE_NAME.findall(text)
                for name in names:
                    types.setdefault(name)

        def walk(n: ASTNode):
            attrs = n.__dict__
            nt = n.node_type
            if nt == NodeTypes.FUNCTION_CALL:
                fn = n.name
                if isinstance(fn, str) and fn:
                    calls.setdefault(fn)
                    # `Point(1)` and `Box<int32>(1)` construct a class.
                    note_types(fn)
            elif nt == NodeTypes.CONSTRUCTOR_CALL:
                note_types(n.name)
            for attr in _REFERENCED_TYPE_ATTRS:
                text = attrs.get(attr)
                if text:
                    note_types(text)
            for type_arg in n.type_args:
                note_types(type_arg)
            payload_fields = attrs.get("payload_fields")
            if payload_fields:
                for _field, payload_type in payload_fields:
                    note_types(payload_type)
            for ch in n.children:
                if ch is not None:
                    walk(ch)

        walk(node)
        return list(calls), list(types)

    # Add exports from all modules in topo order (dependencies first)
    for mod in ordered:
        if mod is entry:
            # We'll handle entry's own items after imports to preserve user order later
            continue
        logging.debug(f"Adding exports from module {mod.dotted}: {list(mod.exports.keys())}")
        # Read source code for this module for error reporting
        cache_source_text(mod.path, mod.source_text)
        # Include directives from this module (for file-scoped directive tracking)
        for child in mod.ast.children:
            if child.node_type == NodeTypes.DIRECTIVE:
                annotate_source_file(child, mod.path)
                child.parent = root
                root.children.append(child)
        top_level_by_name: Dict[str, ASTNode] = {}
        for child in mod.ast.children:
            if child.node_type in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_DEFINITION, NodeTypes.ENUM_DEFINITION, NodeTypes.INTERFACE_DEFINITION, NodeTypes.VARIABLE_DECLARATION):
                child_name = getattr(child, "name", None)
                if child_name:
                    top_level_by_name[child_name] = child

        emitted_for_module: set[str] = set()
        resolving_for_module: set[str] = set()

        def append_symbol_with_deps(symbol_name: str) -> None:
            if symbol_name in emitted_for_module:
                return
            if symbol_name in resolving_for_module:
                return
            node = top_level_by_name.get(symbol_name)
            if node is None:
                return

            resolving_for_module.add(symbol_name)
            calls, types = collect_referenced_names(node)
            # A definition may use private helpers, classes and enums of its module.
            for dep_name in calls:
                append_symbol_with_deps(dep_name)
            for dep_name in types:
                dep = top_level_by_name.get(dep_name)
                if dep is not None and dep.node_type in (NodeTypes.CLASS_DEFINITION, NodeTypes.ENUM_DEFINITION):
                    append_symbol_with_deps(dep_name)
            resolving_for_module.remove(symbol_name)

            append_export(node, mod.path)
            emitted_for_module.add(symbol_name)

        for export_name, node in mod.exports.items():
            append_symbol_with_deps(export_name)

    # Read entry module source for error reporting
    cache_source_text(entry.path, entry.source_text)

    # Finally, include entry module's non-import top-level statements in order
    for c in entry.ast.children:
        if c.node_type == NodeTypes.IMPORT_STATEMENT:
            continue
        # Annotate entry nodes with source file
        annotate_source_file(c, entry.path)
        # Prevent duplicate symbol definitions when an import pulled in a symbol with same name
        if c.node_type in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION, NodeTypes.CLASS_DEFINITION, NodeTypes.ENUM_DEFINITION, NodeTypes.INTERFACE_DEFINITION, NodeTypes.VARIABLE_DECLARATION):
            if getattr(c, "name", None) in seen:
                conflicts.append({
                    "symbol": c.name,
                    "first": seen_module.get(c.name, ""),
                    "second": entry.dotted,
                    "entry": True,
                })
                # Prefer entry's definition: replace the imported one
                prev = seen[c.name]
                try:
                    idx = root.children.index(prev)
                    root.children[idx] = c
                    c.parent = root
                    seen[c.name] = c
                    seen_module[c.name] = entry.dotted
                except ValueError:
                    # If somehow not present, just append
                    append_export(c, entry.path)
                continue
        # For non-symbol statements, just append
        c.parent = root
        root.children.append(c)

    # Lightweight post-merge annotation: set return types for known function calls
    # and var types for identifiers based on merged top-level declarations.
    # Also build a symbol table for the merged scope to help with later type resolution.
    func_types: Dict[str, str] = {}
    var_types: Dict[str, str] = {}
    symbol_table: MergedSymbolTable = {}
    
    for node in root.children:
        if node.node_type in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.GENERATOR_DEFINITION):
            rt = getattr(node, "return_type", None) or "void"
            fname = getattr(node, "name", "")
            func_types[fname] = rt
            # Add function to symbol table as well (not an array)
            symbol_table[fname] = (rt, False)
        elif node.node_type == NodeTypes.VARIABLE_DECLARATION:
            vt = getattr(node, "var_type", None)
            vname = getattr(node, "name", None)
            is_arr = getattr(node, "is_array", False)
            if vname and vt:
                var_types[vname] = vt
                symbol_table[vname] = (vt, is_arr)

    def annotate(root_node: ASTNode):
        stack = [root_node]
        while stack:
            n = stack.pop()
            nt = n.node_type
            if nt == NodeTypes.FUNCTION_CALL:
                fname = n.name
                if fname and fname in func_types:
                    n.return_type = func_types[fname]
            elif nt == NodeTypes.IDENTIFIER:
                vname = n.name
                if vname and vname in var_types:
                    n.var_type = var_types[vname]
                if vname and vname in symbol_table:
                    vt, is_arr = symbol_table[vname]
                    n.var_type = vt
                    n.is_array = is_arr
            stack.extend(n.children)

    for ch in root.children:
        annotate(ch)
    
    # Attach the merged symbol table to root for downstream passes
    setattr(root, "_merged_symbols", symbol_table)

    return root
