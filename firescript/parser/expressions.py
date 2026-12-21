from typing import Optional

from enums import NodeTypes
from errors import InvalidMoveOperandError
from lexer import Token
from .ast_node import ASTNode
from .base import nesting_limited
from .base import ParserBase


class ExpressionsMixin(ParserBase):
    # Escape characters accepted after a backslash in string/char literals.
    _VALID_ESCAPES = frozenset("nrt0\\'\"")

    def _check_literal_escapes(self, token) -> None:
        """Report every unknown escape sequence in a string/char literal
        token, anchored at the offending backslash."""
        text = token.value
        literal = "string" if token.type == "STRING_LITERAL" else "char"
        i = text.find('"' if literal == "string" else "'") + 1
        end = len(text) - 1
        while i < end:
            if text[i] == "\\" and i + 1 < end + 1:
                nxt = text[i + 1]
                if nxt not in self._VALID_ESCAPES:
                    self.invalid_escape_error(
                        nxt, literal, Token("ESCAPE", text[i:i + 2], token.index + i)
                    )
                i += 2
                continue
            i += 1

    def parse_expression(self):
        """Parse an expression with full operator precedence."""
        return self.parse_logical_or()

    def parse_logical_or(self):
        """Parse logical OR expressions (handles ||)."""
        node = self.parse_logical_and()
        if node is None:
            return None

        while self.current_token and self.current_token.type == "OR":
            op_token = self.current_token
            self.advance()
            right = self.parse_logical_and()
            if right is None:
                return None
            node = ASTNode(
                NodeTypes.BINARY_EXPRESSION,
                op_token,
                op_token.value,
                [node, right],
                op_token.index,
            )
        return node

    def parse_logical_and(self):
        """Parse logical AND expressions (handles &&)."""
        node = self.parse_equality()
        if node is None:
            return None

        while self.current_token and self.current_token.type == "AND":
            op_token = self.current_token
            self.advance()
            right = self.parse_equality()
            if right is None:
                return None
            node = ASTNode(
                NodeTypes.BINARY_EXPRESSION,
                op_token,
                op_token.value,
                [node, right],
                op_token.index,
            )
        return node

    def _parse_postfix_cast(self, node: Optional[ASTNode]) -> Optional[ASTNode]:
        """Parse Rust-style postfix cast: <expr> as <type>."""
        if node is None:
            return None
        while self.current_token and self.current_token.type == "AS":
            self.advance()  # consume 'as'
            t_tok = self.current_token
            if t_tok is None:
                self.expected_token_error("type after 'as'", node.token)
                break
            if not (self._is_type_token(t_tok) or t_tok.type == "IDENTIFIER"):
                self.expected_token_error("type after 'as'", t_tok)
                break
            self.advance()

            # Normalize built-in type tokens; allow user-defined types via IDENTIFIER.
            if self._is_type_token(t_tok):
                target_type = self._normalize_type_name(t_tok)
            else:
                target_type = t_tok.value

            cast_node = ASTNode(
                NodeTypes.CAST_EXPRESSION,
                t_tok,
                target_type,
                [node],
                t_tok.index,
            )
            cast_node.return_type = target_type
            node = cast_node
        return node

    def parse_equality(self):
        """Parse equality and relational expressions (handles '==', '>', '<', etc)."""
        node = self.parse_additive()
        if node is None:  # If LHS is not parsable
            return None

        # Handle ==, !=, >, <, >=, <=
        while self.current_token and self.current_token.type in (
            "EQUALS",
            "NOT_EQUALS",
            "GREATER_THAN",
            "LESS_THAN",
            "GREATER_THAN_OR_EQUAL",
            "LESS_THAN_OR_EQUAL",
        ):
            op_token = self.current_token
            self.advance()
            right = self.parse_additive()
            if right is None:  # If RHS is not parsable
                # Error already logged by parse_additive or its children.
                return None  # Propagate failure.

            # Both node and right are valid ASTNodes here.
            if op_token.type in ("EQUALS", "NOT_EQUALS"):
                node = ASTNode(
                    NodeTypes.EQUALITY_EXPRESSION,
                    op_token,
                    op_token.value,
                    [node, right],
                    op_token.index,
                )
            else:
                node = ASTNode(
                    NodeTypes.RELATIONAL_EXPRESSION,
                    op_token,
                    op_token.value,
                    [node, right],
                    op_token.index,
                )
        return node

    def parse_additive(self):
        """Parse additive expressions (handles + and -)."""
        node = self.parse_multiplicative()
        if node is None:  # If LHS is not parsable
            return None

        while self.current_token and self.current_token.type in ("ADD", "SUBTRACT"):
            op_token = self.current_token
            self.advance()
            right = self.parse_multiplicative()
            if right is None:  # If RHS is not parsable
                # Error already logged by parse_multiplicative or its children.
                return None  # Propagate failure.

            # Both node and right are valid ASTNodes here.
            node = ASTNode(
                NodeTypes.BINARY_EXPRESSION,
                op_token,
                op_token.value,
                [node, right],
                op_token.index,
            )
        return node

    def parse_multiplicative(self):
        """Parse multiplicative expressions (handles *, /, and %)."""
        node = self.parse_power()
        if node is None:  # If LHS is not parsable
            return None

        while self.current_token and self.current_token.type in (
            "MULTIPLY",
            "DIVIDE",
            "MODULO",
        ):
            op_token = self.current_token
            self.advance()
            right = self.parse_power()
            if right is None:  # If RHS is not parsable
                # Error already logged by parse_unary.
                return None  # Propagate failure.

            # Both node and right are valid ASTNodes here.
            node = ASTNode(
                NodeTypes.BINARY_EXPRESSION,
                op_token,
                op_token.value,
                [node, right],
                op_token.index,
            )
        return node

    def parse_power(self):
        """Parse power expressions (handles **, right-associative)."""
        node = self.parse_unary()
        if node is None:
            return None

        if self.current_token and self.current_token.type == "POWER":
            op_token = self.current_token
            self.advance()
            right = self.parse_power()
            if right is None:
                return None
            node = ASTNode(
                NodeTypes.BINARY_EXPRESSION,
                op_token,
                op_token.value,
                [node, right],
                op_token.index,
            )
        return node

    @nesting_limited
    def parse_unary(self):
        """Parse unary expressions (handles unary -, +, and !)."""
        if self.current_token and self.current_token.type in ("SUBTRACT", "ADD", "NOT"):
            op_token = self.current_token
            self.advance()
            operand = self.parse_unary()  # Right-associative for chained unary ops
            if operand is None:
                self.expected_token_error(f"expression after unary '{op_token.value}'", op_token)
                return None
            return ASTNode(
                NodeTypes.UNARY_EXPRESSION,
                op_token,
                op_token.value,
                [operand],
                op_token.index,
            )
        if self.current_token and self.current_token.type == "MOVE":
            return self._parse_move_expression()
        return self.parse_primary()

    def _parse_move_expression(self):
        """Parse `move x`: the prefix keyword and the name of a local binding or by-value
        parameter. The result is the operand's identifier node flagged `is_explicit_move`;
        anything else as the operand (a field, element, call result, parenthesized
        expression, ...) is FS-VAL-0004. Globals and borrowed names are checked by the
        semantic analyzer, which knows the bindings."""
        move_tok = self.current_token
        self.advance()
        if not (self.current_token and self.current_token.type == "IDENTIFIER"):
            self.report_error(
                InvalidMoveOperandError(
                    detail="The operand of 'move' must be the name of a local variable or a by-value parameter",
                    source_file=self.filename,
                ),
                token=self.current_token or move_tok,
            )
            return self.parse_unary()
        operand_tok = self.current_token
        operand = self.parse_unary()
        if operand is None:
            return None
        if operand.node_type != NodeTypes.IDENTIFIER or operand.name == "this":
            self.report_error(
                InvalidMoveOperandError(
                    detail="The operand of 'move' must be the name of a local variable or a by-value "
                    "parameter, not a field, array element, call result, or other expression",
                    source_file=self.filename,
                ),
                token=operand_tok,
            )
            return operand
        operand.is_explicit_move = True
        operand.move_token = move_tok
        return operand

    def parse_primary(self):
        # Comments are ordinary tokens: step over them so a comment between an
        # operator and its operand (or at EOF) is never parsed as an operand.
        while self.current_token and self.current_token.type in (
            "SINGLE_LINE_COMMENT",
            "MULTI_LINE_COMMENT_START",
        ):
            self._skip_comment()
        token = self.current_token
        if token is None:
            return None
        if token.type == "MATCH":
            return self._parse_match_expression()
        # Java-like constructor: new ClassName(args)  or  new Generic<T1,T2>(args)
        if token.type == "NEW":
            self.advance()
            cls_tok = self.consume("IDENTIFIER")
            if cls_tok is None:
                self.expected_token_error("class name after 'new'", self.current_token)
                return None
            # Generic class constructor: new Pair<int32, string>(args)
            composite_class_name: Optional[str] = None
            if (
                (cls_tok.value in self.generic_class_templates or cls_tok.value in self.imported_classes)
                and self.current_token
                and self.current_token.type == "LESS_THAN"
            ):
                type_args = self._parse_type_arg_list()
                if type_args is None:
                    return None
                composite_class_name = self._register_generic_class_instance(cls_tok.value, type_args, cls_tok)
            else:
                if cls_tok.value not in self.user_types and cls_tok.value not in self.imported_classes:
                    self.invalid_expression_error(f"Unknown type '{cls_tok.value}' in constructor", cls_tok)
            if not self.consume("OPEN_PAREN"):
                self.expected_token_error("'(' after constructor type", self.current_token)
                return None
            args = self._parse_argument_list()
            used_name = composite_class_name if composite_class_name else cls_tok.value
            node = ASTNode(NodeTypes.CONSTRUCTOR_CALL, cls_tok, used_name, args, cls_tok.index)
            node.return_type = used_name
            return node
        if token.type == "OPEN_PAREN":
            self.advance()  # skip '('
            expr = self.parse_expression()
            if not self.current_token or self.current_token.type != "CLOSE_PAREN":
                self.expected_token_error("closing parenthesis", self.current_token)
                return self._parse_postfix_cast(expr)
            self.advance()  # skip ')'
            return self._parse_postfix_cast(expr)
        elif token.type == "OPEN_BRACKET":
            # Parse an array literal [elem1, elem2, ...]
            return self.parse_array_literal()
        elif token.type in (
            "BOOLEAN_LITERAL",
            "INTEGER_LITERAL",
            "DOUBLE_LITERAL",
            "FLOAT_LITERAL",
            "STRING_LITERAL",
            "CHAR_LITERAL",
            "NULL_LITERAL",
        ):
            self.advance()
            if token.type in ("STRING_LITERAL", "CHAR_LITERAL"):
                self._check_literal_escapes(token)
            node = ASTNode(NodeTypes.LITERAL, token, token.value, [], token.index)
            # Set precise type for literals where applicable
            if token.type == "BOOLEAN_LITERAL":
                node.return_type = "bool"
            elif token.type == "STRING_LITERAL":
                node.return_type = "string"
            elif token.type == "CHAR_LITERAL":
                node.return_type = "char"
            elif token.type == "NULL_LITERAL":
                node.return_type = "null"
            elif token.type in ("INTEGER_LITERAL", "FLOAT_LITERAL", "DOUBLE_LITERAL"):
                node.return_type = self._infer_literal_type(token)
            return self._parse_postfix_cast(node)
        elif token.type in ("IDENTIFIER", "AS", "OWNED") or token.value in self.builtin_functions:
            self.advance()
            # Special-case: enum variant construction like EnumName.Variant
            if token.value in self.user_enums and self.current_token and self.current_token.type == "DOT":
                self.consume("DOT")
                variant_tok = self.consume("IDENTIFIER")
                if not variant_tok:
                    self.expected_token_error("variant name after enum type '.'", self.current_token)
                    return None
                variant_payloads = self.user_enums[token.value]
                if variant_tok.value not in variant_payloads:
                    self.invalid_expression_error(
                        f"Unknown variant '{variant_tok.value}' in enum '{token.value}'", variant_tok
                    )
                    expected_arity = 0
                else:
                    expected_arity = len(variant_payloads[variant_tok.value])
                args: list[ASTNode] = []
                if self.current_token and self.current_token.type == "OPEN_PAREN":
                    self.advance()  # consume '('
                    args = self._parse_argument_list()
                if len(args) != expected_arity:
                    self.invalid_expression_error(
                        f"Variant '{token.value}.{variant_tok.value}' expects {expected_arity} "
                        f"argument(s), got {len(args)}",
                        variant_tok,
                    )
                node = ASTNode(
                    NodeTypes.ENUM_VARIANT_CONSTRUCT, variant_tok, variant_tok.value, args, variant_tok.index
                )
                setattr(node, "class_name", token.value)
                node.return_type = token.value
                return self._parse_postfix_cast(node)
            # Special-case: type-level method call like Type.method(...).
            # A generic class's bare template name (e.g. "Box" for
            # `class Box<T>`) is deliberately absent from self.user_types
            # (declarations.py registers it as a generic_class_templates
            # entry instead, discarding any user_types registration) --
            # without also checking generic_class_templates here, `Box.
            # make(5)` (no explicit type arguments) fell through to being
            # parsed as an ordinary postfix method call on an IDENTIFIER
            # named "Box", crashing FIR conversion downstream ("'Box' has
            # no dominating parameter, DeclareLocal, or global constant" --
            # the bare class name lowered as a variable load).
            if (
                (
                    token.value in self.user_types
                    or token.value in self.generic_class_templates
                    or token.value == self._current_generic_class_name
                    # Deferred-import mode: a class imported from another,
                    # not-yet-merged module (generic or not) is equally
                    # unknown here -- e.g. `Widget.make(7)` (Widget imported,
                    # no explicit type arguments) previously fell through to
                    # being misparsed as an ordinary instance method call on
                    # an IDENTIFIER named "Widget", crashing FIR conversion
                    # the same way the same-file generic case above used to.
                    # There's no syntactic way to tell a type-qualified
                    # static call from an ordinary `variable.method()` call
                    # here (both are `IDENTIFIER . IDENTIFIER (`) without
                    # knowing whether "Widget" is a type or a variable, which
                    # isn't resolved until after import merge -- fall back to
                    # the codebase-wide PascalCase-for-types convention
                    # (every type name in this codebase starts uppercase;
                    # every local variable starts lowercase) the same way
                    # user code already relies on it to read unambiguously.
                    or (
                        self.defer_undefined_identifiers
                        and token.value[:1].isupper()
                        and token.value not in self._declared_value_names
                        and self._looks_like_bare_type_method_call()
                    )
                )
                and self.current_token
                and self.current_token.type == "DOT"
            ):
                self.consume("DOT")
                method_name = self.consume("IDENTIFIER")
                if not method_name:
                    self.expected_token_error("method name after type '.'", self.current_token)
                    return None
                if not self.consume("OPEN_PAREN"):
                    self.expected_token_error("'(' after type method name", self.current_token)
                    return None
                args = self._parse_argument_list()
                node = ASTNode(NodeTypes.TYPE_METHOD_CALL, method_name, method_name.value, args, method_name.index)
                setattr(node, "class_name", token.value)
                return node

            node = ASTNode(NodeTypes.IDENTIFIER, token, token.value, [], token.index)
            # Handle postfix operations in a loop: array access, field access, method call, function call
            while True:
                # Array access
                if self.current_token and self.current_token.type == "OPEN_BRACKET":
                    node = self.parse_array_access(node)
                    if node is None:
                        return None
                    continue
                # Field access or method call starting with '.'
                elif self.current_token and self.current_token.type == "DOT":
                    if node is None:
                        return None
                    # Lookahead to distinguish field vs method call
                    dot_tok = self.consume("DOT")
                    ident_tok = self.consume("IDENTIFIER")
                    if not ident_tok:
                        self.expected_token_error("identifier after '.'", self.current_token or dot_tok)
                        break
                    # Method call if next is '('
                    if self.current_token and self.current_token.type == "OPEN_PAREN":
                        # Parse arguments
                        self.consume("OPEN_PAREN")
                        arguments = self._parse_argument_list()

                        # Special-case: `this.super(...)` inside constructors.
                        cls_name, in_ctor, super_class = self._current_class_context()
                        if (
                            ident_tok.value == "super"
                            and in_ctor
                            and node.node_type == NodeTypes.IDENTIFIER
                            and node.name == "this"
                        ):
                            super_node = ASTNode(NodeTypes.SUPER_CALL, ident_tok, "super", arguments, ident_tok.index)
                            setattr(super_node, "enclosing_class", cls_name)
                            setattr(super_node, "super_class", super_class)
                            setattr(super_node, "in_constructor", True)
                            return super_node

                        node = ASTNode(
                            NodeTypes.METHOD_CALL,
                            ident_tok,
                            ident_tok.value,
                            [node] + arguments,
                            ident_tok.index,
                        )
                        # Array methods: handled in type checker later
                        # Keep looping so a call can be chained off a method call's
                        # result (`a.b().c()`), not only off a field access.
                        continue
                    else:
                        # Field access: chainable
                        node = ASTNode(
                            NodeTypes.FIELD_ACCESS,
                            ident_tok,
                            ident_tok.value,
                            [node],
                            ident_tok.index,
                        )
                        # Continue loop to allow chaining a.b.c
                        continue
                # Function call (identifier followed by '(')
                elif self.current_token and self.current_token.type == "OPEN_PAREN":
                    self.consume("OPEN_PAREN")
                    arguments = self._parse_argument_list()
                    node = ASTNode(
                        NodeTypes.FUNCTION_CALL, token, token.value, arguments, token.index
                    )
                    self._check_std_only_call(token)
                    if token.value in self.builtin_functions:
                        node.return_type = self.builtin_functions[token.value]
                    elif token.value in getattr(self, "user_functions", {}):
                        node.return_type = self.user_functions[token.value]
                    # Allow zero-arg constructor call for user-defined classes
                    elif token.type == "IDENTIFIER" and token.value in self.user_types:
                        # Constructor call: validate in type checker; return type will be set there
                        pass
                    continue
                
                # Explicit generic type arguments: func<T1, T2>(...)  or  GenericClass<T1,T2>(args)
                elif self.current_token and self.current_token.type == "LESS_THAN":
                    # Check if this is a generic class positional constructor.
                    # Also matches a self-referential use of the enclosing
                    # generic class inside its own body (e.g. `Option<T>(v)`
                    # inside `class Option<T?>`'s own static factory) --
                    # generic_class_templates isn't populated for it until
                    # its whole body finishes parsing.
                    if token.value in self.generic_class_templates or token.value == self._current_generic_class_name:
                        type_args = self._parse_type_arg_list()
                        if type_args is None:
                            break

                        composite_name = self._register_generic_class_instance(token.value, type_args, token)

                        # Explicit-type-argument static method call:
                        # Box<int32>.make(5) -- as opposed to the
                        # constructor-call form immediately below
                        # (Box<int32>(5)). class_name carries the already-
                        # resolved composite instantiation, so
                        # type_system.py/ast_to_fir.py use these type_args
                        # directly instead of inferring them from arguments
                        # (as they must for the no-type-args form,
                        # Box.make(5), parsed via parse_primary's
                        # user_types/generic_class_templates special case).
                        if self.current_token and self.current_token.type == "DOT":
                            self.consume("DOT")
                            method_name = self.consume("IDENTIFIER")
                            if not method_name:
                                self.expected_token_error("method name after type '.'", self.current_token)
                                return None
                            if not self.consume("OPEN_PAREN"):
                                self.expected_token_error("'(' after type method name", self.current_token)
                                return None
                            arguments = self._parse_argument_list()
                            node = ASTNode(NodeTypes.TYPE_METHOD_CALL, method_name, method_name.value, arguments, method_name.index)
                            setattr(node, "class_name", composite_name)
                            node.type_args = type_args
                            continue

                        # Now parse constructor argument list
                        if not (self.current_token and self.current_token.type == "OPEN_PAREN"):
                            self.expected_token_error("'(' after generic class type arguments", self.current_token)
                            break
                        self.consume("OPEN_PAREN")
                        arguments = self._parse_argument_list()
                        node = ASTNode(NodeTypes.FUNCTION_CALL, token, composite_name, arguments, token.index)
                        node.return_type = composite_name
                        continue
                    # Check if this is a generic function call
                    elif token.value in self.generic_functions:
                        type_args = self._parse_type_arg_list()
                        if type_args is None:
                            break
                        
                        # Now parse the function call
                        if not (self.current_token and self.current_token.type == "OPEN_PAREN"):
                            self.expected_token_error("'(' after generic type arguments", self.current_token)
                            break
                        
                        self.consume("OPEN_PAREN")
                        arguments = self._parse_argument_list()
                        
                        node = ASTNode(
                            NodeTypes.FUNCTION_CALL, token, token.value, arguments, token.index
                        )
                        node.type_args = type_args
                        node.return_type = self.user_functions.get(token.value, "void")
                        continue
                    elif self.defer_undefined_identifiers and (
                        self._looks_like_generic_constructor_call()
                        or self._looks_like_generic_type_method_call()
                    ):
                        # Deferred-import mode: the identifier is not yet known as a generic class
                        # or function (it comes from an imported module).  Parse it as a generic
                        # class constructor call so parsing can succeed; the semantic checks will
                        # be completed after imports are merged.
                        self.advance()  # consume <
                        type_args = []
                        while True:
                            # An unregistered IDENTIFIER is a forward reference to an
                            # imported class (e.g. `ArrayList<Match>()`), as in
                            # _parse_generic_instantiation's deferred-import handling.
                            if not (
                                self.current_token
                                and (
                                    self._is_type_token(self.current_token)
                                    or self.current_token.type == "IDENTIFIER"
                                )
                            ):
                                break
                            targ_tok = self.current_token
                            self.advance()
                            if (
                                targ_tok.type == "IDENTIFIER"
                                and self.current_token
                                and self.current_token.type == "LESS_THAN"
                            ):
                                # A nested generic type argument, e.g. the
                                # `Pair<int32, int32>` in `Pair<Pair<int32, int32>, int32>(...)`.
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
                            self.expected_token_error("'>' to close generic type arguments", self.current_token)
                        else:
                            self.advance()  # consume >
                        composite_name = self._register_generic_class_instance(token.value, type_args, token)

                        # Explicit-type-argument static method call:
                        # Option<int32>.None() -- as opposed to the
                        # constructor-call form immediately below
                        # (Option<int32>(...)). Mirrors the equivalent
                        # branch for an already-known (same-file) generic
                        # template above.
                        if self.current_token and self.current_token.type == "DOT":
                            self.consume("DOT")
                            method_name = self.consume("IDENTIFIER")
                            if not method_name:
                                self.expected_token_error("method name after type '.'", self.current_token)
                                return None
                            if not self.consume("OPEN_PAREN"):
                                self.expected_token_error("'(' after type method name", self.current_token)
                                return None
                            arguments = self._parse_argument_list()
                            node = ASTNode(NodeTypes.TYPE_METHOD_CALL, method_name, method_name.value, arguments, method_name.index)
                            setattr(node, "class_name", composite_name)
                            node.type_args = type_args
                            continue

                        if not (self.current_token and self.current_token.type == "OPEN_PAREN"):
                            self.expected_token_error("'(' after generic type arguments", self.current_token)
                            break
                        self.consume("OPEN_PAREN")
                        arguments = self._parse_argument_list()
                        node = ASTNode(NodeTypes.FUNCTION_CALL, token, composite_name, arguments, token.index)
                        # A name that is not an imported class is most likely a
                        # generic function from another module: the semantic
                        # analyzer decides, and types it, once the imports are
                        # merged.
                        node.return_type = composite_name if token.value in self.imported_classes else None
                        node.deferred_generic = True
                        continue
                    else:
                        # Not a generic function or class, this is a comparison operator
                        break

                # Postfix cast: <expr> as <type>
                elif self.current_token and self.current_token.type == "AS":
                    node = self._parse_postfix_cast(node)
                    continue
                # Postfix increment/decrement: x++ or x--
                elif self.current_token and self.current_token.type in ("INCREMENT", "DECREMENT"):
                    op_token = self.current_token
                    self.advance()
                    if node is not None and node.node_type != NodeTypes.IDENTIFIER:
                        # Only a plain variable can be incremented. Without
                        # this, `m.get(k)++` or `a[0]++` built an increment
                        # of whatever name the operand's last token held
                        # and failed later as "Variable 'get' not defined".
                        self.invalid_expression_error(
                            f"'{op_token.value}' can only be applied to a variable, not to this expression; "
                            f"use an assignment such as 'x = x + 1'",
                            op_token,
                        )
                        continue
                    node = ASTNode(
                        NodeTypes.UNARY_EXPRESSION,
                        node.token if node else op_token,
                        op_token.value,  # "++" or "--"
                        [],  # No children for postfix increment/decrement
                        op_token.index,
                    )
                    continue
                break
            return self._parse_postfix_cast(node)
        else:
            self.invalid_expression_error(f"Unexpected token {token.value}", token)
            self.advance()
            return None

    def _parse_match_expression(self):
        """Parse a match expression: match <expr> { <pattern> -> <body>, ... }

        Pure syntax at this stage: pattern validity (enum/variant existence,
        binding arity, exhaustiveness, wildcard placement, duplicate arms)
        is checked during semantic analysis, not here.
        """
        match_tok = self.consume("MATCH")
        if match_tok is None:
            return None
        scrutinee = self.parse_expression()
        if scrutinee is None:
            self.expected_token_error("expression to match on", self.current_token)
            return None
        if not self.consume("OPEN_BRACE"):
            self.expected_token_error("'{' to start match body", self.current_token)
            return None

        arms: list[ASTNode] = []
        while self.current_token and self.current_token.type != "CLOSE_BRACE":
            if self.current_token.type in ("SINGLE_LINE_COMMENT", "MULTI_LINE_COMMENT_START"):
                self._skip_comment()
                continue
            if self.current_token.type == "COMMA":
                self.advance()
                continue
            arm = self._parse_match_arm()
            if arm is None:
                # Recover: skip to the next arm boundary.
                while self.current_token and self.current_token.type not in ("COMMA", "CLOSE_BRACE"):
                    self.advance()
                continue
            arms.append(arm)
            if self.current_token and self.current_token.type == "COMMA":
                self.advance()

        if not self.consume("CLOSE_BRACE"):
            self.expected_token_error("'}' to close match body", self.current_token)
            return None

        node = ASTNode(NodeTypes.MATCH_EXPRESSION, match_tok, "match", [scrutinee, *arms], match_tok.index)
        return self._parse_postfix_cast(node)

    def _parse_match_arm(self) -> Optional[ASTNode]:
        """Parse one match arm: pattern -> body.

        pattern := '_' | EnumName '.' Variant | EnumName '.' Variant '(' bindings ')'
        bindings := binding (',' binding)*
        binding  := field_name (':' local_name)?

        Payload fields are bound by declared field name (not position); a
        field can be renamed to a different local with `field: local`.
        Fields omitted from the pattern are simply not bound in the arm body.
        """
        is_wildcard = False
        enum_name: Optional[str] = None
        variant_name: Optional[str] = None
        bindings: list[tuple[str, str]] = []

        if self.current_token and self.current_token.type == "IDENTIFIER" and self.current_token.value == "_":
            pattern_tok = self.current_token
            self.advance()
            is_wildcard = True
        else:
            enum_tok = self.consume("IDENTIFIER")
            if enum_tok is None:
                self.expected_token_error("pattern (enum variant or '_') in match arm", self.current_token)
                return None
            if not self.consume("DOT"):
                self.expected_token_error("'.' after enum type in match pattern", self.current_token)
                return None
            variant_tok = self.consume("IDENTIFIER")
            if variant_tok is None:
                self.expected_token_error("variant name in match pattern", self.current_token)
                return None
            pattern_tok = enum_tok
            enum_name = enum_tok.value
            variant_name = variant_tok.value

            if self.current_token and self.current_token.type == "OPEN_PAREN":
                self.advance()  # consume '('
                if self.current_token and self.current_token.type != "CLOSE_PAREN":
                    while True:
                        field_tok = self.consume("IDENTIFIER")
                        if field_tok is None:
                            self.expected_token_error(
                                "payload field name in match pattern", self.current_token
                            )
                            break
                        local_name = field_tok.value
                        if self.current_token and self.current_token.type == "COLON":
                            self.advance()  # consume ':'
                            local_tok = self.consume("IDENTIFIER")
                            if local_tok is None:
                                self.expected_token_error(
                                    "local binding name after ':' in match pattern", self.current_token
                                )
                                break
                            local_name = local_tok.value
                        bindings.append((field_tok.value, local_name))
                        if self.current_token and self.current_token.type == "COMMA":
                            self.advance()
                            continue
                        break
                if not self.consume("CLOSE_PAREN"):
                    self.expected_token_error("')' to close match pattern bindings", self.current_token)

        if not self.consume("ARROW"):
            self.expected_token_error("'->' after match pattern", self.current_token)
            return None

        if self.current_token and self.current_token.type == "OPEN_BRACE":
            body = self.parse_scope()
        else:
            body = self.parse_expression()
        if body is None:
            self.expected_token_error("match arm body", self.current_token)
            return None

        arm_node = ASTNode(NodeTypes.MATCH_ARM, pattern_tok, variant_name or "_", [body], pattern_tok.index)
        setattr(arm_node, "is_wildcard", is_wildcard)
        setattr(arm_node, "enum_name", enum_name)
        setattr(arm_node, "variant_name", variant_name)
        setattr(arm_node, "bindings", bindings)
        return arm_node

    def parse_array_literal(self):
        """Parse an array literal expression like [1, 2, 3]"""
        open_bracket = self.consume("OPEN_BRACKET")
        if not open_bracket:
            self.expected_token_error("'[' to start array literal", self.current_token)
            return None

        elements = []
        # Parse comma-separated expressions until closing bracket
        if self.current_token and self.current_token.type != "CLOSE_BRACKET":
            while True:
                element = self.parse_expression()
                if element:
                    elements.append(element)

                if self.current_token and self.current_token.type == "COMMA":
                    self.consume("COMMA")
                    continue
                break

        close_bracket = self.consume("CLOSE_BRACKET")
        if not close_bracket:
            self.expected_token_error("']' to end array literal", self.current_token)
            return None

        return ASTNode(
            NodeTypes.ARRAY_LITERAL, open_bracket, "array", elements, open_bracket.index
        )

    def parse_array_access(self, array_node):
        """Parse array access expression like arr[0]"""
        open_bracket = self.consume("OPEN_BRACKET")
        if not open_bracket:
            self.expected_token_error("'[' for array access", self.current_token)
            return None

        start_or_index_expr = self.parse_expression()
        if not start_or_index_expr:
            self.expected_token_error("expression for array index", self.current_token)
            return None

        # Slicing is intentionally unsupported in core arrays.
        if self.current_token and self.current_token.type == "COLON":
            self.invalid_array_access_error(
                "Array slicing is not supported in core arrays; use fixed-size indexing",
                self.current_token,
            )
            return None

        close_bracket = self.consume("CLOSE_BRACKET")
        if not close_bracket:
            self.expected_token_error("']' to close array access", self.current_token)
            return None

        return ASTNode(
            NodeTypes.ARRAY_ACCESS,
            open_bracket,
            "arrayAccess",
            [array_node, start_or_index_expr],
            open_bracket.index,
        )

    def parse_compound_assignment(self):
        """Parse compound assignment statements like x += y, x -= y, etc."""
        identifier = self.consume_name()
        if identifier is None:
            self.expected_token_error("identifier", self.current_token)
            self._sync_to_semicolon()
            return None

        # Check for compound assignment operators
        if self.current_token and self.current_token.type in (
            "ADD_ASSIGN",
            "SUBTRACT_ASSIGN",
            "MULTIPLY_ASSIGN",
            "DIVIDE_ASSIGN",
            "MODULO_ASSIGN",
            "POWER_ASSIGN",
        ):
            op_token = self.current_token
            self.advance()
            value = self.parse_expression()
            if value is None:
                self.expected_token_error("expression after compound assignment operator",
                    self.current_token,
                )
                self._sync_to_semicolon()
                return None

            node = ASTNode(
                NodeTypes.COMPOUND_ASSIGNMENT,
                identifier,
                identifier.value,
                [value],
                identifier.index,
                is_ref_counted=True,
            )
            node.token = op_token  # Store the operator token for code generation
            return node
        else:
            self.invalid_expression_error(
                f"Expected compound assignment operator, got {self.current_token.type if self.current_token else 'None'}",
                self.current_token or identifier,
            )
            return None

    def parse_increment_or_decrement(self):
        """Parse increment (x++) or decrement (x--) operations."""
        identifier = self.consume_name()
        if identifier is None:
            self.expected_token_error("identifier", self.current_token)
            self._sync_to_semicolon()
            return None

        if self.current_token and self.current_token.type in ("INCREMENT", "DECREMENT"):
            op_token = self.current_token
            op_value = op_token.value  # This will be "++" or "--"
            self.advance()

            # Create a node with identifier as token and "++" as name
            node = ASTNode(
                NodeTypes.UNARY_EXPRESSION,
                identifier,  # Store the identifier token here
                op_value,  # Store the operator value (++ or --) as the name
                [],  # No children for a simple increment/decrement
                identifier.index,
            )
            return node
        else:
            self.invalid_expression_error(
                f"Expected increment or decrement operator, got {self.current_token.type if self.current_token else 'None'}",
                self.current_token or identifier,
            )
            return None
