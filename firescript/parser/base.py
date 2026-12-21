import functools
import logging
import sys
from typing import Optional

from lexer import Token
from builtin_interfaces import BUILTIN_INTERFACE_NAMES, BUILTIN_SELF_INTERFACE_NAMES
from utils.type_utils import split_type_args, substitute_type
from utils.file_utils import get_line_and_coumn_from_index, get_line
from enums import NodeTypes, CompilerDirective
from errors import (
    CompileTimeError,
    DropHookCallError,
    ParserError,
    UnexpectedTokenError,
    TypeError,
    UndefinedIdentifierError,
    ExpectedTokenError,
    MissingBracesError,
    InvalidEscapeError,
    ConstantOverflowError,
    ConstantIndexError,
    ConstantDivisionByZeroError,
    MissingIdentifierError,
    InvalidExpressionError,
    InvalidArrayAccessError,
    InvalidFieldAccessError,
    InvalidTypeError,
    NestingLimitError,
    FieldNotFoundError,
    MethodNotFoundError,
    ConstructorNotFoundError,
    InvalidOperatorError,
    ControlFlowError,
    InvalidSuperError,
    SelfInterfaceTypeError,
)
from .ast_node import ASTNode


class ParsedType:
    """Result of parsing a postfix TypeExpr (see ParserBase._parse_type_expression)."""

    __slots__ = (
        "base",
        "is_array",
        "array_size",
        "is_nullable",
        "token",
    )

    def __init__(
        self,
        base: str,
        is_array: bool = False,
        array_size: Optional[int] = None,
        is_nullable: bool = False,
        token: Optional[Token] = None,
    ):
        self.base = base
        self.is_array = is_array
        self.array_size = array_size
        self.is_nullable = is_nullable
        self.token = token


# Deepest nesting accepted. The parser and every later pass walk the syntax tree
# recursively, so deeper input is reported instead of exhausting the Python stack.
MAX_PARSE_NESTING = 256  # parentheses, blocks, unary operators, type arguments
MAX_AST_DEPTH = 1000  # also bounds long operator chains, which nest one level per operator

if sys.getrecursionlimit() < 20000:
    sys.setrecursionlimit(20000)


class NestingLimitExceeded(Exception):
    """The nesting limit was reported; parsing stops."""


def nesting_limited(method):
    """Counts the recursion depth of a parse method against MAX_PARSE_NESTING."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        self._nesting += 1
        try:
            if self._nesting > MAX_PARSE_NESTING:
                self._report_nesting_limit(self.current_token)
            return method(self, *args, **kwargs)
        finally:
            self._nesting -= 1

    return wrapper


class ParserBase:
    _nesting = 0

    def _exceeds_ast_depth(self, root) -> bool:
        """Report (once) a syntax tree deeper than MAX_AST_DEPTH. Iterative: the tree may be
        too deep to walk recursively."""
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > MAX_AST_DEPTH:
                self.report_error(
                    NestingLimitError(limit=MAX_AST_DEPTH, source_file=self.filename), token=node.token
                )
                return True
            stack.extend((child, depth + 1) for child in reversed(node.children or []))
        return False

    def _report_nesting_limit(self, token) -> None:
        self.report_error(
            NestingLimitError(limit=MAX_PARSE_NESTING, source_file=self.filename), token=token
        )
        raise NestingLimitExceeded()

    # Recognized type token names emitted by the lexer
    TYPE_TOKEN_NAMES = {
        "INT8", "INT16", "INT32", "INT64",
        "UINT8", "UINT16", "UINT32", "UINT64",
        "FLOAT32", "FLOAT64", "FLOAT128",
        "BOOL", "STRING", "CHAR", "VOID",
    }

    # No legacy type aliases: require explicit widths like 'float32' and 'float64'.
    LEGACY_TYPE_ALIASES = {}

    # Integer family types accepted for indices and similar contexts
    INTEGER_TYPES = {
        "int8",
        "int16",
        "int32",
        "int64",
        "uint8",
        "uint16",
        "uint32",
        "uint64",
    }

    # Directive-gated intrinsics: available only when the corresponding directive is active.
    # The parser accepts calls to these names without erroring; the code generator enforces
    # the directive requirement at emit time.
    builtin_functions: dict[str, str] = {
        "stdout": "void",          # requires directive enable_lowlevel_stdout
        "__drop": "void",          # std-only (see parser: user code cannot call it)
        "process_argc": "int32",   # requires directive enable_process_args
        "process_argv_at": "string",  # requires directive enable_process_args
        "str_length": "int32",     # requires directive enable_process_args
        "str_char_at": "string",   # requires directive enable_process_args
        "str_index_of": "int32",   # requires directive enable_process_args
        "str_slice": "string",     # requires directive enable_process_args
        "syscall_open": "SyscallResult",   # requires directive enable_syscalls
        "syscall_read": "SyscallResult",   # requires directive enable_syscalls
        "syscall_write": "SyscallResult",  # requires directive enable_syscalls
        "syscall_close": "SyscallResult",  # requires directive enable_syscalls
        "syscall_remove": "SyscallResult",  # requires directive enable_syscalls
        "syscall_rename": "SyscallResult",  # requires directive enable_syscalls
        "syscall_move": "SyscallResult",    # requires directive enable_syscalls
        "syscall_exit": "void",             # requires directive enable_syscalls
        # Low-level runtime primitives (requires directive enable_lowlevel_runtime).
        # For the firescript-implemented runtime (std/internal/*.fire) only.
        "f64_bits": "uint64",
        "mem_load_u8": "uint8",
        "mem_store_u8": "void",
        "mem_load_u64": "uint64",
        "mem_store_u64": "void",
        "mem_copy": "void",
        "str_to_addr": "uint64",
        "addr_to_str": "string",
        "runtime_state_get": "uint64",
        "runtime_state_set": "void",
        # Win32 externs (kernel32.dll imports; requires enable_lowlevel_runtime).
        "win_get_process_heap": "uint64",
        "win_heap_alloc": "uint64",
        "win_heap_free": "uint32",
        "win_get_std_handle": "uint64",
        "win_write_file": "int32",
        "win_read_file": "int32",
        "win_create_file_a": "uint64",
        "win_close_handle": "int32",
        "win_delete_file_a": "int32",
        "win_move_file_ex_a": "int32",
        "win_copy_file_a": "int32",
        "win_get_last_error": "uint32",
        "win_get_command_line_a": "uint64",
        "win_get_file_size": "uint32",
        "win_set_file_pointer": "uint32",
        "win_exit_process": "void",
    }

    # Register for user-defined methods (className -> methodName -> signature)
    user_methods = {}

    def __init__(
        self,
        tokens: list[Token],
        file: str,
        filename: str,
        defer_undefined_identifiers: Optional[bool] = None,
    ):
        self.tokens: list[Token] = tokens
        # The lexer never emits whitespace-only IDENTIFIER tokens; advance/peek only
        # have to skip them when a caller hands in a token list that has some.
        self._has_blank_tokens: bool = any(
            t.type == "IDENTIFIER" and t.value.strip() == "" for t in tokens
        )
        self._token_idx: int = 0
        self.current_token: Optional[Token] = self.tokens[0] if tokens else None
        self.ast = ASTNode(NodeTypes.ROOT, None, "program", [], 0)
        self.file = file
        self.filename = filename
        self.errors: list[CompileTimeError] = []
        if defer_undefined_identifiers is None:
            self.defer_undefined_identifiers = any(t.type == "IMPORT" for t in tokens)
        else:
            self.defer_undefined_identifiers = defer_undefined_identifiers
        # Names this file declares as variables/parameters (`NAME :` not
        # reached through a `.`, or `const NAME`). The deferred-import
        # "PascalCase means a type" heuristic must not treat these as type
        # names (an uppercase `const TITLE: string` is a variable).
        self._declared_value_names: set[str] = set()
        prev_tok: Optional[Token] = None
        for i, t in enumerate(tokens):
            if t.type == "IDENTIFIER" and prev_tok is not None and prev_tok.type != "DOT":
                nxt = tokens[i + 1] if i + 1 < len(tokens) else None
                if prev_tok.type == "CONST" or (nxt is not None and nxt.type == "COLON"):
                    self._declared_value_names.add(t.value)
            prev_tok = t
        # Track identifier uses we deferred checking (typically because imports are present).
        self.deferred_undefined_identifiers: list[tuple[str, Optional[Token]]] = []
        # Registry for user-defined functions discovered during parsing
        # Maps function name -> return type string (e.g., "int", "void")
        self.user_functions = {}
        # Collected compiler directives in this file
        self.directives: set[str] = set()
        # User-defined class registry and type names
        self.user_classes: dict[str, dict[str, str]] = {}
        self.user_types: set[str] = set()
        # Names of interfaces declared in this file (no type of their own yet).
        self.user_interfaces: set[str] = set(BUILTIN_INTERFACE_NAMES)
        # The subset of those that use `Self` in a parameter or return type (decl.iface.8).
        self.self_interfaces: set[str] = set(BUILTIN_SELF_INTERFACE_NAMES)
        # The class whose definition is being parsed (so `Self` can name it) and its type parameters.
        self._defining_class_name: Optional[str] = None
        self._defining_class_params: list[str] = []
        # Only the compiler's own parse of the built-in interface source may declare them.
        self.allow_builtin_names: bool = False
        # User-defined enum registry: enum name -> {variant name -> [(field_name, field_type), ...]}
        # (declaration order preserved; empty list means a tag-only variant)
        self.user_enums: dict[str, dict[str, list[tuple[str, str]]]] = {}
        # className -> methodName -> {"return": str, "params": [str, ...]}
        self.user_methods = {}

        # Inheritance metadata: class -> base class (single inheritance)
        self.user_class_bases: dict[str, Optional[str]] = {}
        # Keep parsed class field/method nodes around so we can synthesize inherited members.
        self._class_field_nodes: dict[str, list[ASTNode]] = {}
        self._class_method_nodes: dict[str, list[ASTNode]] = {}

        # Parsing context for class bodies (used for `super.*` parsing)
        self._class_context_stack: list[tuple[str, bool, Optional[str]]] = []  # (class_name, in_constructor, base_class)
        
        # Generic function tracking
        # Maps function name -> list of type parameter names
        self.generic_functions: dict[str, list[str]] = {}
        # Maps function name -> dict of type param -> constraint
        self.generic_constraints: dict[str, dict[str, str]] = {}
        # Compiler-magic generic intrinsics with no real firescript function
        # definition to scan (fs_rt_array_new<T>/fs_rt_array_copy<T>: dynamic
        # array allocation/copy, gated behind `directive
        # enable_lowlevel_runtime;`; see ast_to_fir.py's
        # DIRECTIVE_GATED_INTRINSICS and _convert_function_call's special
        # case). Pre-registered here (like the hardcoded SyscallResult type
        # in declarations.py) so the ordinary generic-function-call parsing
        # path (expressions.py's `name<T>(...)` branch, type_system.py's
        # FUNCTION_CALL generic-arg checks) accepts them without needing a
        # matching FUNCTION_DEFINITION AST node.
        self.generic_functions["fs_rt_array_new"] = ["T"]
        self.user_functions["fs_rt_array_new"] = "T[]"
        self.generic_functions["fs_rt_array_copy"] = ["T"]
        self.user_functions["fs_rt_array_copy"] = "void"
        # Track monomorphized instances: (func_name, tuple of concrete types) -> mangled name
        self.monomorphized_functions: dict[tuple[str, tuple[str, ...]], str] = {}
        # Track type parameters in current scope (for parsing inside generic functions/classes)
        self._current_type_params: list[str] = []
        # Name of the generic class currently being parsed (None outside one),
        # so a self-referential composite type in its own body/signatures --
        # e.g. `static fn Some(value: T) -> Option<T>` inside `class
        # Option<T?>` -- parses correctly. generic_class_templates isn't
        # populated for the enclosing class until its whole body finishes
        # parsing (see declarations.py's _parse_class_definition), so a bare
        # `token.value in self.generic_class_templates` check can't see it
        # yet; this is consulted alongside that check wherever composite
        # generic-instantiation syntax (Name<Args>) is recognized.
        self._current_generic_class_name: Optional[str] = None
        # Imported classes (name -> method signatures), seeded for parsing by
        # imports.seed_parser.
        self.imported_classes: dict[str, dict] = {}
        # Generic class tracking: template name -> AST node / type param list
        self.generic_class_templates: dict[str, ASTNode] = {}
        self.generic_class_params: dict[str, list[str]] = {}
        
        # Custom type constraint aliases: constraint_name -> type_union_string
        self.constraint_aliases: dict[str, str] = {}

    def withdraw_imported_classes(self) -> None:
        """Forget what was registered about imported classes so that parsing could
        succeed. The type check leaves their uses to the checks that run on the
        merged modules."""
        local = {c.name for c in self.ast.children if c.node_type == NodeTypes.CLASS_DEFINITION}
        names = set(self.imported_classes) - local
        for registry in (
            self.user_classes, self.user_methods, self.user_class_bases,
            self._class_field_nodes, self._class_method_nodes,
        ):
            for key in [k for k in registry if k.split("<", 1)[0] in names]:
                del registry[key]
        self.user_types -= {t for t in self.user_types if t.split("<", 1)[0] in names}

    def _current_class_context(self) -> tuple[Optional[str], bool, Optional[str]]:
        if not self._class_context_stack:
            return (None, False, None)
        return self._class_context_stack[-1]

    def _is_type_token(self, tok: Optional[Token]) -> bool:
        """Return True if the token denotes a type keyword."""
        if tok is None:
            return False
        if tok.type in self.TYPE_TOKEN_NAMES:
            return True
        if tok.type == "IDENTIFIER":
            return (
                tok.value in self.user_types
                or tok.value in self._current_type_params
                or tok.value in self.generic_class_templates
            )
        return False

    def _is_class_self(self, tok) -> bool:
        """Whether `tok` is the reserved type name `Self` used inside a class definition."""
        return bool(
            tok is not None
            and tok.type == "IDENTIFIER"
            and tok.value == "Self"
            and self._defining_class_name
            and "Self" not in self._current_type_params
        )

    def _normalize_type_name(self, tok: Token) -> str:
        """Normalize token.value to canonical firescript type name (handles legacy aliases)."""
        val = tok.value
        return self.LEGACY_TYPE_ALIASES.get(val, val)

    @nesting_limited
    def _parse_generic_instantiation(self, base_tok: Token) -> Optional[str]:
        """Parse '<' TypeArg (',' TypeArg)* '>' after a generic class/template name has
        already been consumed. Assumes current_token is '<' on entry. Type arguments may
        themselves be nested generic instantiations (e.g. Pair<Pair<int32, int32>, string>).
        Registers the monomorphized instance and returns the composite type string, e.g.
        'Pair<int32, string>', or None on error.
        """
        self.advance()  # consume '<'
        type_args: list[str] = []
        while True:
            # In deferred-import mode a bare IDENTIFIER not yet registered as a type is
            # accepted as a type argument too (forward reference to an imported class,
            # e.g. `ArrayList<Match>` with `Match` imported), as in _parse_type_expression.
            deferred_arg_ok = (
                self.defer_undefined_identifiers
                and self.current_token is not None
                and self.current_token.type == "IDENTIFIER"
                and bool(self.current_token.value.strip())
            )
            if not (self.current_token and (self._is_type_token(self.current_token) or deferred_arg_ok)):
                self.expected_token_error("type argument in generic instantiation", self.current_token)
                return None
            arg_tok = self.current_token
            self.advance()
            arg_name = self._normalize_type_name(arg_tok)
            if (
                arg_tok.type == "IDENTIFIER"
                # In deferred-import mode the nested template may be an imported
                # class that is not registered yet; inside type arguments a `<`
                # after a name can only open its own type arguments.
                and (arg_tok.value in self.generic_class_templates or self.defer_undefined_identifiers)
                and self.current_token
                and self.current_token.type == "LESS_THAN"
            ):
                nested = self._parse_generic_instantiation(arg_tok)
                if nested is None:
                    return None
                arg_name = nested
            type_args.append(arg_name)
            if self.current_token and self.current_token.type == "COMMA":
                self.advance()
                continue
            break
        if not (self.current_token and self.current_token.type == "GREATER_THAN"):
            self.expected_token_error("'>' to close generic type arguments", self.current_token)
            return None
        self.advance()  # consume '>'
        return self._register_generic_class_instance(base_tok.value, type_args, base_tok)

    @nesting_limited
    def _parse_type_expression(self) -> Optional["ParsedType"]:
        """Parse a postfix type expression: BaseType [ArraySuffix] ['?']

        BaseType is a primitive type, a user type (incl. generic instantiations like
        Name<T1, T2>), or 'generator<T>'. This is the single place a type is parsed
        everywhere one appears after a colon or '->': variable/const declarations,
        parameters, fields, for-loop variables, enum payload fields, and return types.
        Ownership/borrow modifiers ('owned', '&', '&mut') are not part of a type
        expression -- they're parsed separately, before the name, wherever they're
        legal (parameters and receivers; see ParserDeclarationsMixin._parse_param_list).
        """
        if self.current_token and self.current_token.type == "GENERATOR":
            type_tok = self.current_token
            self.advance()
            if not self.consume("LESS_THAN"):
                self.expected_token_error("'<' after 'generator'", self.current_token)
                return None
            inner = self._parse_type_expression()
            if inner is None:
                return None
            if not self.consume("GREATER_THAN"):
                self.expected_token_error("'>' to close generator type", self.current_token)
                return None
            base = f"generator<{inner.base}>"
        else:
            # A bare IDENTIFIER not yet registered as a known type is still accepted as a
            # type name in deferred-import mode (forward reference to an imported class).
            deferred_ok = (
                self.defer_undefined_identifiers
                and self.current_token is not None
                and self.current_token.type == "IDENTIFIER"
                and bool(self.current_token.value.strip())
            )
            if (
                self.current_token
                and self.current_token.type == "IDENTIFIER"
                and self.current_token.value in self.user_interfaces
            ):
                # Reported once; parsing carries on as if it were a type so the
                # rest of the declaration does not cascade.
                if self.current_token.value in self.self_interfaces:
                    self.report_error(
                        SelfInterfaceTypeError(
                            detail=(
                                f"Interface '{self.current_token.value}' uses 'Self' in a parameter or return "
                                f"type and cannot be used as a type"
                            ),
                            source_file=self.filename,
                        ),
                        token=self.current_token,
                    )
                else:
                    self.invalid_type_error(
                        f"Interface '{self.current_token.value}' cannot be used as a type yet", self.current_token
                    )
            elif not (
                self.current_token
                and (self._is_type_token(self.current_token) or deferred_ok or self._is_class_self(self.current_token))
            ):
                self.expected_token_error("type", self.current_token)
                return None
            type_tok = self.current_token
            self.advance()
            base = self._normalize_type_name(type_tok)
            if self._is_class_self(type_tok):
                # `Self` inside a class body names the class (`&other: Self`), as in an interface.
                base = self._defining_class_name
                if self._defining_class_params:
                    composite = self._register_generic_class_instance(
                        self._defining_class_name, list(self._defining_class_params), type_tok
                    )
                    if composite is None:
                        return None
                    base = composite

            if (
                type_tok.type == "IDENTIFIER"
                and self.current_token
                and self.current_token.type == "LESS_THAN"
                and (
                    type_tok.value in self.generic_class_templates
                    or type_tok.value == self._current_generic_class_name
                    or self.defer_undefined_identifiers
                )
            ):
                composite = self._parse_generic_instantiation(type_tok)
                if composite is None:
                    return None
                base = composite

        is_array = False
        array_size: Optional[int] = None
        if self.current_token and self.current_token.type == "OPEN_BRACKET":
            self.advance()
            if self.current_token and self.current_token.type == "INTEGER_LITERAL":
                try:
                    array_size = int(self.current_token.value)
                except ValueError:
                    self.expected_token_error("integer size in array type", self.current_token)
                    return None
                self.advance()
            if not self.consume("CLOSE_BRACKET"):
                self.expected_token_error("']' after '[' in array type", self.current_token)
                return None
            is_array = True

        is_nullable = False
        if self.current_token and self.current_token.type == "QUESTION":
            is_nullable = True
            self.advance()

        return ParsedType(
            base=base,
            is_array=is_array,
            array_size=array_size,
            is_nullable=is_nullable,
            token=type_tok,
        )

    def _validate_return_type(self, parsed: "ParsedType") -> bool:
        """Ownership/borrow modifiers can't appear on a return type at all --
        they're not part of TypeExpr's grammar. Nullable ('?') return types
        are allowed; ast_to_fir.py threads them through (see the "Nullable
        scalars" section there)."""
        return False

    def advance(self):
        """Advance the current token to the next non-whitespace token."""
        if self.current_token is None:
            return

        tokens = self.tokens
        new_index = self._token_idx + 1
        if self._has_blank_tokens:
            while (
                new_index < len(tokens)
                and tokens[new_index].type == "IDENTIFIER"
                and tokens[new_index].value.strip() == ""
            ):
                new_index += 1
        self._token_idx = new_index
        self.current_token = tokens[new_index] if new_index < len(tokens) else None

    def peek(self, offset: int = 1) -> Optional[Token]:
        """Peek at the non-whitespace token at the given offset."""
        if self.current_token is None:
            return None

        if not self._has_blank_tokens:
            i = self._token_idx + offset
            return self.tokens[i] if offset >= 1 and i < len(self.tokens) else None
        count = 0
        for i in range(self._token_idx + 1, len(self.tokens)):
            token = self.tokens[i]
            if token.type == "IDENTIFIER" and token.value.strip() == "":
                continue
            count += 1
            if count == offset:
                return token
        return None

    def _current_token_index(self) -> int:
        """Return the index of current_token in self.tokens, or -1 if not present."""
        if self.current_token is None:
            return -1
        return self._token_idx

    def _skip_ws_from(self, i: int) -> int:
        """Skip whitespace-placeholder IDENTIFIER tokens starting at index i."""
        n = len(self.tokens)
        while i < n and self.tokens[i].type == "IDENTIFIER" and not self.tokens[i].value.strip():
            i += 1
        return i

    def _scan_matching_gt(self, lt_index: int) -> int:
        """From index lt_index (a LESS_THAN token), find the matching GREATER_THAN.

        Returns the index of the matching GREATER_THAN, or -1 if not found before a
        statement boundary (;, {, }).
        """
        depth = 0
        n = len(self.tokens)
        i = lt_index
        while i < n:
            tt = self.tokens[i].type
            if tt == "LESS_THAN":
                depth += 1
            elif tt == "GREATER_THAN":
                depth -= 1
                if depth == 0:
                    return i
            elif tt in ("SEMICOLON", "OPEN_BRACE", "CLOSE_BRACE"):
                return -1  # hit a statement boundary — can't be a type param list
            i += 1
        return -1

    def _looks_like_generic_call_statement(self) -> bool:
        """Lookahead: current token is a name followed by '<'. True for
        ``name<TYPE_ARGS>(`` and ``Name<TYPE_ARGS>.method(``."""
        start_idx, start_token = self._token_idx, self.current_token
        self.advance()
        after = self.peek(1)
        if after is None or after.type == "GREATER_THAN":
            found = False
        else:
            found = self._looks_like_generic_constructor_call() or self._looks_like_generic_type_method_call()
        self._token_idx, self.current_token = start_idx, start_token
        return found

    def _looks_like_generic_constructor_call(self) -> bool:
        """Lookahead: current token is '<'.

        Returns True when the token stream from the current position matches
        ``< TYPE_ARGS > (`` (a generic class constructor argument list), as
        opposed to a plain less-than comparison.  Used in deferred-import mode.
        """
        idx = self._current_token_index()
        if idx < 0 or self.tokens[idx].type != "LESS_THAN":
            return False
        gt_idx = self._scan_matching_gt(idx)
        if gt_idx < 0:
            return False
        i = self._skip_ws_from(gt_idx + 1)
        n = len(self.tokens)
        return i < n and self.tokens[i].type == "OPEN_PAREN"

    def _looks_like_generic_type_method_call(self) -> bool:
        """Lookahead: current token is '<'.

        Returns True when the token stream from the current position matches
        ``< TYPE_ARGS > . IDENTIFIER (`` (an explicit-type-argument static
        method call, e.g. ``Option<int32>.None()``), as opposed to a plain
        less-than comparison. Used in deferred-import mode, mirroring
        _looks_like_generic_constructor_call's '(' lookahead for the
        constructor-call form.
        """
        idx = self._current_token_index()
        if idx < 0 or self.tokens[idx].type != "LESS_THAN":
            return False
        gt_idx = self._scan_matching_gt(idx)
        if gt_idx < 0:
            return False
        i = self._skip_ws_from(gt_idx + 1)
        n = len(self.tokens)
        if i >= n or self.tokens[i].type != "DOT":
            return False
        i = self._skip_ws_from(i + 1)
        if i >= n or self.tokens[i].type != "IDENTIFIER":
            return False
        i = self._skip_ws_from(i + 1)
        return i < n and self.tokens[i].type == "OPEN_PAREN"

    def _looks_like_bare_type_method_call(self) -> bool:
        """Lookahead: current token is '.'.

        Returns True when the token stream matches ``. IDENTIFIER (``
        (a type-qualified static method call with no explicit type
        arguments, e.g. ``Widget.make(7)``), as opposed to a plain field
        access or instance method call. Used in deferred-import mode,
        alongside a PascalCase-name check (see the caller) since nothing
        else here can tell a type-qualified call apart from an ordinary
        one syntactically.
        """
        idx = self._current_token_index()
        if idx < 0 or self.tokens[idx].type != "DOT":
            return False
        i = self._skip_ws_from(idx + 1)
        n = len(self.tokens)
        if i >= n or self.tokens[i].type != "IDENTIFIER":
            return False
        i = self._skip_ws_from(i + 1)
        return i < n and self.tokens[i].type == "OPEN_PAREN"

    def consume(self, token_type: str) -> Optional[Token]:
        """Consume the current token if it is of the given type."""
        if self.current_token is None:
            return None

        if self.current_token.type == token_type:
            token = self.current_token
            self.advance()
            return token
        return None

    def consume_name(self) -> Optional[Token]:
        """Consume a name token: either IDENTIFIER or keywords allowed as names (AS, OWNED)."""
        if self.current_token is None:
            return None
        
        if self.current_token.type in ("IDENTIFIER", "AS", "OWNED"):
            token = self.current_token
            self.advance()
            return token
        return None

    def expect(self, token_type: str) -> Optional[Token]:
        """Expect the current token to be of the given type."""
        if self.current_token is None:
            return None

        if self.current_token.type == token_type:
            token = self.current_token
            self.advance()
            return token
        self.report_error(
            UnexpectedTokenError(
                expected=token_type,
                actual=self.current_token.type,
                source_file=self.filename,
                line=0,
                column=0,
            ),
            token=self.current_token,
        )
        return None

    _COMMENT_TOKEN_TYPES = ("SINGLE_LINE_COMMENT", "MULTI_LINE_COMMENT_START", "MULTI_LINE_COMMENT_END")

    def _last_non_comment_token(self, start_idx: Optional[int] = None) -> Optional[Token]:
        """Scan self.tokens backward from `start_idx` (default: the end of
        the stream) for the last token that isn't part of a comment.

        Comments are ordinary tokens here (stripped ad hoc by each parse loop
        that calls _skip_comment(), not by the lexer), so a stray recovery
        path can leave self.current_token -- or self.tokens[-1] at EOF --
        sitting on a comment token, e.g. a trailing //~ diagnostic-annotation
        comment. Anchoring a diagnostic to that token's position would make
        the reported position depend on how many trailing comment lines
        happen to follow the real code, which is exactly the instability
        this method exists to avoid.
        """
        i = len(self.tokens) - 1 if start_idx is None else start_idx
        while i >= 0:
            t = self.tokens[i]
            if t.type == "MULTI_LINE_COMMENT_END":
                # Skip back through the whole block comment, including its
                # start marker.
                i -= 1
                while i >= 0 and self.tokens[i].type != "MULTI_LINE_COMMENT_START":
                    i -= 1
                i -= 1
                continue
            if t.type in ("SINGLE_LINE_COMMENT", "MULTI_LINE_COMMENT_START"):
                i -= 1
                continue
            return t
        return None

    def report_error(self, err: CompileTimeError, token: Optional[Token] = None) -> None:
        if self.file is not None:
            # At EOF the current token is None; anchor right after the last
            # real (non-comment) token instead of leaving line/column at
            # their 0 defaults (which could never be expressed as a //~
            # line-anchored diagnostic annotation). Anchoring off the last
            # real token rather than len(self.file) keeps the position
            # stable regardless of what trailing text (e.g. a //~ comment)
            # follows it in the file.
            if token is not None and token.type in self._COMMENT_TOKEN_TYPES:
                # A stray recovery path left the caller pointing at a
                # comment token instead of skipping past it -- resolve to
                # the last real token before it instead of anchoring to the
                # comment (see _last_non_comment_token).
                start_idx = self._current_token_index()
                if start_idx < 0:
                    start_idx = len(self.tokens) - 1
                last = self._last_non_comment_token(start_idx)
                index = last.index + len(last.value or "") if last is not None else 0
            elif token is not None:
                index = token.index
            else:
                last = self._last_non_comment_token()
                index = last.index + len(last.value or "") if last is not None else 0
            try:
                line_num, column_num = get_line_and_coumn_from_index(self.file, index)
                line_text = get_line(self.file, line_num)
                err.line = line_num
                err.column = column_num
                err.snippet = line_text
            except Exception:
                pass
        if not err.source_file:
            err.source_file = self.filename
        logging.error(err)
        self.errors.append(err)

    def _check_std_only_call(self, token: Token) -> None:
        """The built-in drop (`__drop`) is called only by the language and the standard library."""
        if token.value == "__drop" and not self._in_std_library():
            self.report_error(
                DropHookCallError(
                    detail="drop is called only by the language; user code cannot call '__drop'",
                    source_file=self.filename,
                ),
                token=token,
            )

    def _in_std_library(self) -> bool:
        """True when the file being parsed is part of the standard library (firescript/std)."""
        normalized = "/" + (self.filename or "").replace("\\", "/")
        return "/firescript/std/" in normalized

    def error(self, text: str, token: Optional[Token] = None):
        self.report_error(ParserError(message=text, source_file=self.filename), token=token)

    def expected_token_error(self, expected: str, token: Optional[Token] = None) -> None:
        self.report_error(ExpectedTokenError(expected=expected, source_file=self.filename), token=token)

    def missing_braces_error(self, construct: str, token: Optional[Token] = None) -> None:
        self.report_error(MissingBracesError(construct=construct, source_file=self.filename), token=token)

    def invalid_escape_error(self, char: str, literal: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidEscapeError(char=char, literal=literal, source_file=self.filename), token=token)

    def constant_overflow_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(ConstantOverflowError(detail=detail, source_file=self.filename), token=token)

    def constant_index_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(ConstantIndexError(detail=detail, source_file=self.filename), token=token)

    def constant_division_by_zero_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(ConstantDivisionByZeroError(detail=detail, source_file=self.filename), token=token)

    def missing_identifier_error(self, token: Optional[Token] = None) -> None:
        self.report_error(MissingIdentifierError(source_file=self.filename), token=token)

    def invalid_expression_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidExpressionError(detail=detail, source_file=self.filename), token=token)

    def invalid_array_access_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidArrayAccessError(detail=detail, source_file=self.filename), token=token)

    def invalid_field_access_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidFieldAccessError(detail=detail, source_file=self.filename), token=token)

    def type_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(TypeError(detail=detail, source_file=self.filename), token=token)

    def invalid_type_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidTypeError(detail=detail, source_file=self.filename), token=token)

    def field_not_found_error(self, type_name: str, field_name: str, token: Optional[Token] = None) -> None:
        self.report_error(FieldNotFoundError(type_name=type_name, field_name=field_name, source_file=self.filename), token=token)

    def method_not_found_error(self, type_name: str, method_name: str, token: Optional[Token] = None) -> None:
        self.report_error(MethodNotFoundError(type_name=type_name, method_name=method_name, source_file=self.filename), token=token)

    def constructor_not_found_error(self, type_name: str, token: Optional[Token] = None) -> None:
        self.report_error(ConstructorNotFoundError(type_name=type_name,source_file=self.filename), token=token)

    def invalid_operator_error(self, operator: str, type_name: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidOperatorError(operator=operator, type_name=type_name, source_file=self.filename), token=token)

    def control_flow_error(self, statement: str, token: Optional[Token] = None) -> None:
        self.report_error(ControlFlowError(statement=statement, source_file=self.filename), token=token)

    def invalid_super_error(self, detail: str, token: Optional[Token] = None) -> None:
        self.report_error(InvalidSuperError(detail=detail, source_file=self.filename), token=token)

    def undefined_identifier_error(self, identifier: str, token: Optional[Token] = None) -> None:
        self.report_error(
            UndefinedIdentifierError(identifier=identifier, source_file=self.filename),
            token=token,
        )

    def _skip_comment(self):
        """Advances past single or multi-line comments."""
        if self.current_token is None:
            return

        if self.current_token.type == "SINGLE_LINE_COMMENT":
            self.advance()
        elif self.current_token.type == "MULTI_LINE_COMMENT_START":
            while (
                self.current_token
                and self.current_token.type != "MULTI_LINE_COMMENT_END"
            ):
                self.advance()
            if (
                self.current_token
                and self.current_token.type == "MULTI_LINE_COMMENT_END"
            ):
                self.advance()  # Consume the end comment token

    def _sync_to_semicolon(self):
        """Advance tokens until we reach a semicolon or run out of tokens."""
        while self.current_token and self.current_token.type != "SEMICOLON":
            self.advance()
        self.consume("SEMICOLON")

    def _recover_to_statement_boundary(self):
        """Panic-mode recovery to the next likely statement boundary.

        Always advances at least one token, then skips until a semicolon,
        closing brace, or a strong statement starter token is found.
        """
        strong_starters = {
            "IF",
            "ELSE",
            "WHILE",
            "FOR",
            "RETURN",
            "BREAK",
            "CONTINUE",
            "IMPORT",
            "EXPORT",
            "DIRECTIVE",
            "CLASS",
            "COPYABLE",
            "UNIQUE",
            "CONSTRAINT",
        }

        start_idx = self._token_idx
        if self.current_token is not None:
            self.advance()

        while self.current_token is not None:
            t = self.current_token.type
            if t == "SEMICOLON":
                self.advance()
                break
            if t == "CLOSE_BRACE":
                break
            if t in strong_starters:
                break
            self.advance()

        if self._token_idx == start_idx and self.current_token is not None:
            self.advance()

    def _parse_argument_list(self) -> list:
        """Parse a comma-separated list of expressions inside already-consumed '('.

        Consumes tokens up to and including ')'. Returns the list of argument nodes.
        Any argument that parses to None is skipped silently (error already logged).
        """
        args = []
        if self.current_token and self.current_token.type != "CLOSE_PAREN":
            while True:
                arg = self.parse_expression()
                if arg:
                    args.append(arg)
                if self.current_token and self.current_token.type == "COMMA":
                    self.consume("COMMA")
                    continue
                break
        if not self.consume("CLOSE_PAREN"):
                self.expected_token_error("')' after argument list", self.current_token)
        return args

    def parse_expression(self) -> Optional[ASTNode]:
        """Implemented by expression mixins; declared here for static type checking."""
        raise NotImplementedError("parse_expression must be implemented by parser mixins")

    def _parse_type_arg_list(self) -> Optional[list[str]]:
        """Parse a comma-separated list of type arguments inside '<' ... '>'.

        Assumes current_token is '<' on entry. Consumes '<', the type arguments,
        and '>'. Returns the list of canonical type-name strings, or None on error.
        """
        self.advance()  # consume '<'
        type_args: list[str] = []
        while True:
            if not (self.current_token and self._is_type_token(self.current_token)):
                self.expected_token_error("type argument", self.current_token)
                return None
            targ_tok = self.current_token
            self.advance()
            if (
                targ_tok.type == "IDENTIFIER"
                and self.current_token
                and self.current_token.type == "LESS_THAN"
                and (targ_tok.value in self.generic_class_templates or self.defer_undefined_identifiers)
            ):
                # A nested generic type argument, e.g. the `Pair<int32, int32>`
                # in `Pair<Pair<int32, int32>, int32>(...)`.
                nested = self._parse_generic_instantiation(targ_tok)
                if nested is None:
                    return None
                type_args.append(nested)
            else:
                type_args.append(self._normalize_type_name(targ_tok))
            if self.current_token and self.current_token.type == "COMMA":
                self.advance()
                continue
            break
        if not (self.current_token and self.current_token.type == "GREATER_THAN"):
            self.expected_token_error("'>' after type arguments", self.current_token)
            return None
        self.advance()  # consume '>'
        return type_args

    def _register_generic_class_instance(
        self, class_name: str, type_args: list[str], token: Optional[Token] = None
    ) -> str:
        """Register a monomorphized generic class instance for type checking.

        Substitutes the template's type parameters with the concrete type arguments
        and registers the result in user_types, user_classes, and user_methods so that
        the type-checker and downstream codegen can treat it like a normal class.

        Returns the composite type name, e.g. ``'Pair<int32, string>'``.
        """
        composite = f"{class_name}<{', '.join(type_args)}>"
        if composite in self.user_types:
            return composite  # Already registered

        template = self.generic_class_templates.get(class_name)
        if template is None:
            return composite

        type_params = getattr(template, "type_params", [])
        if len(type_args) != len(type_params):
            self.invalid_type_error(
                f"Generic class '{class_name}' expects {len(type_params)} type argument(s), got {len(type_args)}",
                token,
            )
        type_map = dict(zip(type_params, type_args))

        def substitute(t: str) -> str:
            return substitute_type(t, type_map)

        # Build concrete field types from stored template field nodes
        field_types: dict[str, str] = {}
        for child in self._class_field_nodes.get(class_name, []):
            if child.node_type == NodeTypes.CLASS_FIELD:
                field_types[child.name] = substitute(child.var_type or "int32") + ("[]" if child.is_array else "")

        # Register composite type for type-checking
        self.user_types.add(composite)
        self.user_classes[composite] = field_types
        self.user_class_bases[composite] = None

        # Build concrete method signatures
        self.user_methods[composite] = {}
        for m in self._class_method_nodes.get(class_name, []):
            param_nodes = [p for p in m.children[:-1] if p.node_type == NodeTypes.PARAMETER]
            # Exclude receiver 'this' from the external parameter list
            effective_params = (
                param_nodes[1:] if (param_nodes and param_nodes[0].name == "this") else param_nodes
            )
            params_types = [substitute(p.var_type or "int32") for p in effective_params]
            ret_type = substitute(m.return_type or "void")
            self.user_methods[composite][m.name] = {"return": ret_type, "params": params_types}

        from utils.type_utils import register_class
        register_class(composite)

        return composite

    def _ensure_generic_instance(self, type_str: str) -> None:
        """Register a generic instance that no source text spelled out, such
        as the `Cell<int32>` returned by `build<int32>(7)`, before looking up
        its members."""
        base, _, rest = type_str.partition("<")
        if rest.endswith(">") and base in self.generic_class_templates:
            self._register_generic_class_instance(base, split_type_args(rest[:-1]))

    def _infer_literal_type(self, token: Token) -> str:
        """Infer type for numeric literal based on suffix and defaults.
        INTEGER_LITERAL default: int32. Supports i8/i16/i32/i64/u8/u16/u32/u64 suffixes.
        FLOAT_LITERAL supports f|f32|f64|f128; DOUBLE_LITERAL default: float64.
        """
        val = token.value
        if token.type == "INTEGER_LITERAL":
            for suf, tname in (
                ("i8", "int8"), ("i16", "int16"), ("i32", "int32"), ("i64", "int64"),
                ("u8", "uint8"), ("u16", "uint16"), ("u32", "uint32"), ("u64", "uint64"),
            ):
                if val.endswith(suf):
                    return tname
            return "int32"
        if token.type == "FLOAT_LITERAL":
            if val.endswith("f128"):
                return "float128"
            if val.endswith("f64"):
                return "float64"
            if val.endswith("f32") or val.endswith("f"):
                return "float32"
            return "float32"
        if token.type == "DOUBLE_LITERAL":
            return "float64"
        return ""
