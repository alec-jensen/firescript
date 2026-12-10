import logging
import re


class Token:
    type: str
    value: str
    index: int

    def __init__(self, type: str, value: str, index: int) -> None:
        self.type = type
        self.value = value
        self.index = index

    def __str__(self):
        return f"Token('{self.type}', '{self.value}', {self.index})"


class Lexer:
    identifier: str = r"[a-zA-Z_][a-zA-Z0-9_]*"

    keywords: dict[str, str] = {
        "IF": r"if\b",
        "ELSE": r"else\b",
        "ELIF": r"elif\b",
        "WHILE": r"while\b",
        "FOR": r"for\b",
        "IN": r"in\b",
        "BREAK": r"break\b",
        "CONTINUE": r"continue\b",
        "RETURN": r"return\b",
        "IMPORT": r"import\b",
        "EXPORT": r"export\b",
        "FROM": r"from\b",
        "NEW": r"new\b",
        "CLASS": r"class\b",
        "INTERFACE": r"interface\b",
        "IMPLEMENTS": r"implements\b",
        "OVERRIDE": r"override\b",
        "WHERE": r"where\b",
        "PUBLIC": r"public\b",
        "PRIVATE": r"private\b",
        "PROTECTED": r"protected\b",
        "ENUM": r"enum\b",
        "MATCH": r"match\b",
        "STATIC": r"static\b",
        "CONSTRAINT": r"constraint\b",
        "DIRECTIVE": r"directive\b",
        "GENERATOR": r"generator\b",
        "YIELD": r"yield\b",
        "FN": r"fn\b",
        "CONST": r"const\b",
        "TERNARY": r"ternary\b",
        # Removed modifier, still a reserved word so that writing it gives a clear diagnostic.
        "COPYABLE": r"copyable\b",
        "UNIQUE": r"unique\b",
        "MUT": r"mut\b",
        "OWNED": r"owned\b",
        "AS": r"as\b",
        "MOVE": r"move\b",
    }

    types: dict[str, str] = {
        "INT8": r"int8\b",
        "INT16": r"int16\b",
        "INT32": r"int32\b",
        "INT64": r"int64\b",
        "UINT8": r"uint8\b",
        "UINT16": r"uint16\b",
        "UINT32": r"uint32\b",
        "UINT64": r"uint64\b",
        "FLOAT32": r"float32\b",
        "FLOAT64": r"float64\b",
        "FLOAT128": r"float128\b",
        "BOOL": r"bool\b",
        "STRING": r"string\b",
        "CHAR": r"char\b",
        "VOID": r"void\b",
    }

    keywords = keywords | types

    seperators: dict[str, str] = {
        "OPEN_PAREN": r"\(",
        "CLOSE_PAREN": r"\)",
        "OPEN_BRACE": r"\{",
        "CLOSE_BRACE": r"\}",
        "OPEN_BRACKET": r"\[",
        "CLOSE_BRACKET": r"\]",
        "COMMA": r",",
        "SEMICOLON": r";",
        "COLON": r":",
        "PIPE": r"\|",
        "DOT": r"\.",
        "AT": r"\@",
        "GREATER_THAN": r"\>",
        "LESS_THAN": r"\<",
        "QUESTION": r"\?",
    }

    operators: dict[str, str] = {
        "POWER_ASSIGN": r"\*\*=",
        "POWER": r"\*\*",
        "ADD_ASSIGN": r"\+=",
        "INCREMENT": r"\+\+",
        "ADD": r"\+",
        "ARROW": r"\-\>",
        "SUBTRACT_ASSIGN": r"\-=",
        "DECREMENT": r"\-\-",
        "SUBTRACT": r"\-",
        "MULTIPLY_ASSIGN": r"\*=",
        "MULTIPLY": r"\*",
        "DIVIDE_ASSIGN": r"\/=",
        "DIVIDE": r"\/",
        "MODULO_ASSIGN": r"\%=",
        "MODULO": r"\%",
        "EQUALS": r"\=\=",
        "NOT_EQUALS": r"\!\=",
        "GREATER_THAN_OR_EQUAL": r"\>\=",
        "LESS_THAN_OR_EQUAL": r"\<\=",
        "ASSIGN": r"\=",
        "AND": r"\&\&",
        "AMPERSAND": r"\&",
        "OR": r"\|\|",
        "NOT": r"\!",
    }

    # Literal patterns
    # Notes:
    # - Support underscores in numeric literals (e.g., 1_000, 0xFF_FF)
    # - Support bases for integers: 0b, 0o, 0x (with underscores)
    # - Support integer suffixes: i8|i16|i32|i64|u8|u16|u32|u64
    # - Support float forms with decimal and/or exponent, with suffixes: f|f32|f64|f128
    #   (legacy 'f' is treated as float32 downstream)
    # - Keep token categories aligned with parser expectations. The parser will further
    #   interpret suffixes to determine precise types.
    float_core = r"(?:[0-9](?:_?[0-9])*\.(?:[0-9](?:_?[0-9])*)?(?:[eE][+\-]?(?:[0-9](?:_?[0-9])*))?|[0-9](?:_?[0-9])*(?:[eE][+\-]?(?:[0-9](?:_?[0-9])*)))"
    int_core = r"(?:0[bB](?:_?[01])+|0[oO](?:_?[0-7])+|0[xX](?:_?[0-9a-fA-F])+|[0-9](?:_?[0-9])*)"

    literals: dict[str, str] = {
        "BOOLEAN_LITERAL": r"true\b|false\b",
        "NULL_LITERAL": r"null\b",
        "VOID_LITERAL": r"void\b",
        # Float literal with explicit suffix (f, f32, f64, f128) - longest first to avoid premature 'f' match
        "FLOAT_LITERAL": rf"-?{float_core}(?:f128|f64|f32|f)",
        # Float literal without suffix
        "DOUBLE_LITERAL": rf"-?{float_core}",
        # Integer literal (bases with underscores) with optional width/unsigned suffix
        "INTEGER_LITERAL": rf"-?{int_core}(?:i8|i16|i32|i64|u8|u16|u32|u64)?",
        "STRING_LITERAL": r"(?:[rfb](?!.*[rfb])){0,3}\"(?:\\.|[^\\\"])*\"",
        "CHAR_LITERAL": r"'(?:\\.|[^\\'])'",
    }

    comments: dict[str, str] = {
        "SINGLE_LINE_COMMENT": r"\/\/.*",
        "MULTI_LINE_COMMENT_START": r"\/\*",
        "MULTI_LINE_COMMENT_END": r"\*\/",
    }

    def __init__(self, file: str) -> None:
        self.file: str = file
        self.all_token_types = (
            self.comments
            | self.keywords
            | self.operators
            | self.seperators
            | self.literals
        )
        # Build one master scanner regex with named groups while preserving precedence.
        ordered_token_items = list(self.all_token_types.items()) + [("IDENTIFIER", self.identifier)]
        master_pattern = "|".join(
            f"(?P<{token_type}>{token_regex})" for token_type, token_regex in ordered_token_items
        )
        self._master_token_regex = re.compile(master_pattern)

    def tokenize(self):
        logging.debug(f"tokenizing file")

        tokens: list[Token] = []
        index = 0
        file_text = self.file
        file_len = len(file_text)

        while index < file_len:
            # Fast path for whitespace to avoid regex work on the most common separators.
            ch = file_text[index]
            if ch in (" ", "\t", "\n", "\r"):
                index += 1
                continue

            match = self._master_token_regex.match(file_text, index)
            if match:
                token_type = match.lastgroup
                if token_type is None:
                    token_type = "UNKNOWN"
                    token_value = ch
                    index += 1
                else:
                    token_value = match.group(token_type)
                    index += len(token_value)
            else:
                # Emit UNKNOWN token for any other unexpected single character.
                token_type = "UNKNOWN"
                token_value = ch
                index += 1

            tokens.append(Token(token_type, token_value, index - len(token_value)))

        return tokens
