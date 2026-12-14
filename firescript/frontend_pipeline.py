"""Shared frontend pipeline helpers for parse/import resolution.

This module centralizes lex/parse/import-merge logic so compile and lint paths
stay in sync.
"""

import os
import re
from typing import Tuple

from lexer import Lexer, Token
from parser import Parser, ASTNode
from enums import NodeTypes
from errors import (
    UndefinedIdentifierError,
    ImportSymbolNotFoundError,
    ImportSymbolNotExportedError,
    ImportSymbolConflictError,
    SymbolNotImportedError,
    InvalidTypeError,
    SelfInterfaceTypeError,
)
from interface_conformance import interface_uses_self
from imports import (
    ModuleResolver,
    Module,
    build_merged_ast,
    find_unimported_references,
    find_unknown_types,
    std_module_exporting_class,
    import_statement_for,
    apply_symbol_aliases,
    scan_imports,
    seed_parser,
    rename_type_aliases,
    CyclicImportException,
    ImportNotFoundException,
)

_DEFINITION_TYPES = (
    NodeTypes.FUNCTION_DEFINITION,
    NodeTypes.GENERATOR_DEFINITION,
    NodeTypes.CLASS_DEFINITION,
    NodeTypes.ENUM_DEFINITION,
    NodeTypes.INTERFACE_DEFINITION,
    NodeTypes.VARIABLE_DECLARATION,
)


def _hydrate_parser_symbols_from_merged_ast(parser_instance: Parser, merged_ast: ASTNode) -> None:
    """Populate parser symbol registries from merged AST after import resolution.

    This ensures imported classes/methods/functions are visible to subsequent
    type resolution and method-call validation.
    """
    for node in merged_ast.children or []:
        if node.node_type == NodeTypes.FUNCTION_DEFINITION:
            if getattr(node, "name", None):
                parser_instance.user_functions[node.name] = node.return_type
            continue

        if node.node_type == NodeTypes.ENUM_DEFINITION:
            enum_name = getattr(node, "name", None)
            if enum_name:
                parser_instance.user_types.add(enum_name)
                parser_instance.user_enums[enum_name] = {
                    child.name: list(getattr(child, "payload_types", []) or [])
                    for child in (node.children or [])
                    if child.node_type == NodeTypes.ENUM_VARIANT
                }
            continue

        if node.node_type != NodeTypes.CLASS_DEFINITION:
            continue

        class_name = getattr(node, "name", None)
        if not class_name:
            continue

        parser_instance.user_types.add(class_name)
        parser_instance.user_class_bases[class_name] = getattr(node, "base_class", None)

        fields: dict[str, str] = {}
        methods_sig: dict[str, dict[str, object]] = parser_instance.user_methods.get(class_name, {})

        for child in node.children or []:
            if child.node_type == NodeTypes.CLASS_FIELD:
                field_name = getattr(child, "name", None)
                if field_name:
                    fields[field_name] = getattr(child, "var_type", None)
                continue

            if child.node_type == NodeTypes.CLASS_METHOD_DEFINITION:
                param_nodes = [p for p in (child.children[:-1] if child.children else []) if p.node_type == NodeTypes.PARAMETER]
                effective_params = param_nodes[1:] if (param_nodes and getattr(param_nodes[0], "name", None) == "this") else param_nodes
                params_types = [getattr(p, "var_type", None) for p in effective_params]
                methods_sig[child.name] = {
                    "return": getattr(child, "return_type", None),
                    "params": params_types,
                    "is_static": bool(getattr(child, "is_static", False)),
                }

        parser_instance.user_classes[class_name] = fields
        parser_instance.user_methods[class_name] = methods_sig


def tokenize_and_parse(source_text: str, file_path: str) -> Tuple[Parser, ASTNode, bool]:
    """Run lexer + parser and return (parser, ast, has_import_tokens)."""
    lexer = Lexer(source_text)
    tokens = lexer.tokenize()

    has_import_tokens = any(getattr(t, "type", None) == "IMPORT" for t in tokens)
    # The imported modules are parsed first: their exports seed this file's parser.
    resolver, imported, dependencies, failure = None, [], [], None
    if has_import_tokens:
        resolver, imported, dependencies, failure = _load_dependencies(tokens, source_text, file_path)
        rename_type_aliases(tokens, imported, dependencies)
    parser_instance = Parser(
        tokens,
        source_text,
        file_path,
        defer_undefined_identifiers=has_import_tokens,
    )
    seed_parser(parser_instance, imported, dependencies)
    parser_instance.import_resolver = resolver
    parser_instance.import_failure = failure
    ast = parser_instance.parse()
    return parser_instance, ast, has_import_tokens


def _load_dependencies(tokens: list, source_text: str, file_path: str):
    """Load the modules the entry file imports. Returns (resolver, import
    statements, their modules, failure). A module that fails to load is left
    out (None). `failure` is the error of one that does not parse, already
    reported; a missing module or a cycle is reported later, at the import
    (resolve_imports_and_deferred_identifiers)."""
    entry_abs = os.path.abspath(file_path)
    import_root = os.path.dirname(entry_abs)
    resolver = ModuleResolver(import_root)
    dotted = resolver.path_to_dotted(entry_abs)
    imported = scan_imports(tokens, source_text, file_path)
    dependencies = []
    retry, failure = False, None
    for spec, _start, _end in imported:
        module = None
        if spec.kind != "external" and failure is None:
            try:
                module = resolver._load_module(spec.module_path, [dotted])
            except (CyclicImportException, ImportNotFoundException):
                retry = True
                resolver = ModuleResolver(import_root)  # nothing to reuse
            except Exception as e:
                failure = e
        dependencies.append(module)
    return (None if retry else resolver), imported, dependencies, failure


def _locate_name(source: str, name: str, start: int) -> int:
    """Offset of the first whole-word `name` at or after `start`, so a
    diagnostic about a type annotation points at the type, not the variable."""
    match = re.compile(r"\b" + re.escape(name) + r"\b").search(source or "", start)
    return match.start() if match else start


def resolve_imports_and_deferred_identifiers(
    ast: ASTNode,
    parser_instance: Parser,
    file_path: str,
) -> ASTNode:
    """Resolve imports into a merged AST and validate deferred identifiers.

    Raises RuntimeError when import resolution fails.
    """
    has_imports = any(c.node_type == NodeTypes.IMPORT_STATEMENT for c in ast.children)
    if not has_imports:
        return ast

    if getattr(parser_instance, "import_failure", None) is not None:
        raise parser_instance.import_failure

    import_root = os.path.dirname(os.path.abspath(file_path))
    resolver = getattr(parser_instance, "import_resolver", None) or ModuleResolver(import_root)

    # Reuse already-parsed entry AST to avoid reparsing entry failures.
    entry_abs = os.path.abspath(file_path)
    dotted = resolver.path_to_dotted(entry_abs)
    entry_mod_obj = Module(dotted=dotted, path=entry_abs, ast=ast)
    apply_symbol_aliases(entry_mod_obj)
    resolver.modules[dotted] = entry_mod_obj

    # Cycles and missing modules are reported as coded diagnostics anchored
    # at the entry file's import statement that led to them.
    # When the entry file already has syntax errors, an unresolvable import is
    # likely fallout from a malformed import statement, so it is not reported
    # separately (the merge is still skipped).
    had_parse_errors = bool(parser_instance.errors)
    load_failed = False
    for imp in entry_mod_obj.imports:
        if imp.kind == "external":
            continue
        try:
            resolver._load_module(imp.module_path, [dotted])
        except (CyclicImportException, ImportNotFoundException) as e:
            if not had_parse_errors:
                parser_instance.report_error(
                    e.error, token=Token("IMPORT", "import", imp.span[0])
                )
            load_failed = True
    if load_failed:
        return ast

    entry_mod, topo = resolver.resolve_for_entry(file_path)

    failed_import_names: set[str] = set()
    for mod in topo:
        for imp in getattr(mod, "imports", []) or []:
            if imp.kind != "symbols":
                continue
            source_mod = resolver.modules.get(imp.module_path)
            if source_mod is None:
                continue
            source_exports = source_mod.exports or {}
            defined_names = {
                getattr(c, "name", None)
                for c in source_mod.ast.children
                if c.node_type in _DEFINITION_TYPES
            }
            for symbol in imp.symbols:
                symbol_name = symbol.get("name")
                if symbol_name and symbol_name not in source_exports:
                    err_cls = (
                        ImportSymbolNotExportedError
                        if symbol_name in defined_names
                        else ImportSymbolNotFoundError
                    )
                    if mod is entry_mod:
                        failed_import_names.add(symbol_name)
                    parser_instance.report_error(
                        err_cls(
                            symbol=symbol_name,
                            module=imp.module_path,
                            source_file=mod.path,
                        ),
                        token=Token("IDENTIFIER", symbol_name, int(symbol.get("index", 0))),
                    )

    merged_ast = build_merged_ast(entry_mod, topo)

    for conflict in getattr(merged_ast, "_import_conflicts", []) or []:
        name = conflict["symbol"]
        if conflict["entry"]:
            # An entry definition silently replaces a transitively imported
            # symbol; it is only a conflict when the entry explicitly
            # imports that name.
            anchor = next(
                (
                    imp for imp in entry_mod.imports
                    if (imp.kind == "symbols" and any(s.get("name") == name for s in imp.symbols))
                    or (imp.kind == "wildcard" and imp.module_path == conflict["first"])
                ),
                None,
            )
        else:
            anchor = next(
                (imp for imp in entry_mod.imports if imp.module_path == conflict["second"]),
                entry_mod.imports[0] if entry_mod.imports else None,
            )
        if anchor is None:
            continue
        parser_instance.report_error(
            ImportSymbolConflictError(
                symbol=name,
                first=conflict["first"],
                second=conflict["second"],
                source_file=entry_mod.path,
            ),
            token=Token("IMPORT", "import", anchor.span[0]),
        )
    unimported: set[str] = set()
    for name, node, module in find_unimported_references(merged_ast, entry_mod, topo):
        unimported.add(name)
        parser_instance.report_error(
            SymbolNotImportedError(
                symbol=name,
                module=module,
                suggestion=import_statement_for(module, name),
                source_file=entry_mod.path,
            ),
            token=Token("IDENTIFIER", name, _locate_name(parser_instance.file, name, node.index)),
        )
    # An exported class may not name a private interface of its module in `implements`
    # (the interface would not be importable, so no importer could see what the class implements).
    # (A class of the entry file itself is checked by the semantic analyzer.)
    for mod in topo:
        if mod is entry_mod:
            continue
        local_interfaces = {
            c.name: c for c in mod.ast.children if c.node_type == NodeTypes.INTERFACE_DEFINITION
        }
        for c in mod.ast.children:
            if c.node_type != NodeTypes.CLASS_DEFINITION or not getattr(c, "is_exported", False):
                continue
            for ref in getattr(c, "implements", None) or []:
                iface = local_interfaces.get(ref.split("<", 1)[0])
                if iface is None or getattr(iface, "is_exported", False):
                    continue
                error = InvalidTypeError(
                    detail=(
                        f"Exported class '{c.name}' implements interface '{iface.name}', which is not "
                        f"exported (module '{mod.dotted}')"
                    ),
                    source_file=entry_mod.path,
                )
                anchor = next(
                    (imp for imp in entry_mod.imports if imp.module_path == mod.dotted),
                    entry_mod.imports[0] if entry_mod.imports else None,
                )
                if anchor is not None:
                    parser_instance.report_error(error, token=Token("IMPORT", "import", anchor.span[0]))
    for name, node in find_unknown_types(merged_ast, entry_mod, topo):
        if any(f"'{name}'" in str(e.message) for e in parser_instance.errors):
            continue  # already reported
        module = std_module_exporting_class(name)
        if any(
            c.node_type == NodeTypes.INTERFACE_DEFINITION and c.name == name
            for c in (merged_ast.children or [])
        ):
            iface_node = next(
                c for c in merged_ast.children
                if c.node_type == NodeTypes.INTERFACE_DEFINITION and c.name == name
            )
            if interface_uses_self(iface_node):
                error = SelfInterfaceTypeError(
                    detail=(
                        f"Interface '{name}' uses 'Self' in a parameter or return type and "
                        f"cannot be used as a type"
                    ),
                    source_file=entry_mod.path,
                )
            else:
                error = InvalidTypeError(
                    detail=f"Interface '{name}' cannot be used as a type yet", source_file=entry_mod.path
                )
        elif module is not None:
            error = SymbolNotImportedError(
                symbol=name,
                module=module,
                suggestion=import_statement_for(module, name),
                source_file=entry_mod.path,
            )
        else:
            error = InvalidTypeError(detail=f"Unknown type '{name}'", source_file=entry_mod.path)
        parser_instance.report_error(
            error,
            token=Token("IDENTIFIER", name, _locate_name(parser_instance.file, name, node.index)),
        )
    setattr(merged_ast, "_resolver", resolver)
    _hydrate_parser_symbols_from_merged_ast(parser_instance, merged_ast)

    deferred = getattr(parser_instance, "deferred_undefined_identifiers", [])
    if deferred:
        merged_symbols = getattr(merged_ast, "_merged_symbols", {}) or {}
        for name, tok in deferred:
            if name in merged_symbols or name in failed_import_names or name in unimported:
                continue
            if any(
                c.node_type == NodeTypes.CLASS_DEFINITION and getattr(c, "name", None) == name
                for c in (merged_ast.children or [])
            ):
                continue
            parser_instance.report_error(
                UndefinedIdentifierError(identifier=name, source_file=file_path),
                token=tok,
            )

    return merged_ast
