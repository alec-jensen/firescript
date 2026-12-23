# 1. Lexical structure

> Draft. Source: [variables.md](../reference/variables.md), the literal decisions of
> [language_model_redesign.md](../internal/language_model_redesign.md) §15 and §16, and the behavior of
> fsc. Every open point is marked TBD; nothing here is verified until it is recorded in
> [review.json](review.json).

This chapter defines how the text of a source file is divided into tokens: names, keywords, literals,
operators, and punctuation. Chapter 2 defines how tokens form a program, and chapter 4 what literals mean.

## 1.1 Source text

### Encoding and lines

#### Syntax

r[lex.src.1]
A source file is a sequence of Unicode scalars encoded as UTF-8. A byte order mark at its start is ignored.

r[lex.src.2]
A line ends with a line feed, with a carriage return followed by a line feed, or with the end of the file.

#### Legality

r[lex.src.3]
A source file MUST be valid UTF-8 (FS-LEX-0001).

### White space and comments

#### Syntax

r[lex.space.1]
White space is a space, a horizontal tab, a carriage return, or a line feed. It separates tokens and has no
other meaning outside a literal. Indentation and line ends are not significant.

r[lex.comment.1]
A line comment starts with `//` and extends to the end of the line. A block comment starts with `/*` and
extends to the matching `*/`: block comments nest, so each `/*` inside one needs its own `*/`. A comment is treated as white space. Neither starts inside a literal.

```firescript valid
x: int32 = 1;   // a line comment
y: int32 = /* a block comment */ 2;
/* commented out:
z: int32 = /* an inner comment */ 3;
*/
```

#### Legality

r[lex.comment.2]
A block comment MUST be closed (FS-LEX-0002).

```firescript invalid FS-LEX-0002
/* never closed
fn main() -> void { }
```

## 1.2 Tokens

### Dividing text into tokens

#### Syntax

r[lex.token.1]
The text is divided into tokens from left to right, and each token is the longest one that can be formed at
its position. The one difference is a `>` that closes a list of type arguments or type parameters: it is a token of
its own, as in `ArrayList<ArrayList<int32>>`.

r[lex.token.2]
The operators and punctuation are: `+ - * / % ** ++ -- = += -= *= /= %= **= &= |= ^= <<= >>= == != < > <= >=`
`&& || ! & | ^ ~ << >> -> . , ; : ? @ ( ) [ ] { }`.

#### Legality

r[lex.token.3]
A character that cannot start a token MUST NOT appear outside a literal or a comment (FS-LEX-0003).

```firescript invalid FS-LEX-0003
price: int32 = 5 $ 2;
```

### Names and keywords

#### Syntax

r[lex.name.1]
A name is a letter from `a` to `z` or `A` to `Z`, or an underscore, followed by any number of such letters,
underscores, and digits from `0` to `9`. Names that differ only in case are different.

r[lex.name.2]
A name that consists of a single underscore is not a name but the discard marker ([[stmt.expr.1]]).

r[lex.key.1]
The keywords are `abstract`, `as`, `break`, `catch`, `class`, `const`, `continue`, `do`, `else`, `enum`, `export`,
`false`, `final`, `finally`, `fn`, `for`, `from`, `if`, `implements`, `import`, `in`, `interface`, `internal`,
`match`, `move`, `mut`, `override`, `private`, `protected`, `public`, `return`, `static`, `super`, `this`,
`throw`, `true`, `try`, `unique`, `where`, `while`, and `yield`.

r[lex.key.2]
The type names `int8`, `int16`, `int32`, `int64`, `uint8`, `uint16`, `uint32`, `uint64`, `float32`, `float64`,
`float128`, `bool`, `char`, `string`, `void`, `never`, `generator`, and `Self` are reserved like keywords.

#### Legality

r[lex.key.3]
A keyword or a reserved type name MUST NOT be declared as a name (FS-LEX-0004).

```firescript invalid FS-LEX-0004
return: int32 = 0;
```

#### Notes

`held` has a meaning only in a return type ([[value.ref.20]]) and is otherwise an ordinary name.

## 1.3 Literals

### Numbers

#### Syntax

r[lex.int.1]
An integer literal is a sequence of decimal digits, or `0x`, `0o`, or `0b` followed by hexadecimal, octal, or
binary digits. The prefix and hexadecimal digits may be written in either case. Without a prefix a number is
decimal, also when it starts with zeros.

```firescript valid
flags: int32 = 0b010;    // 2
mode: int32 = 0o32;      // 26
color: int32 = 0xE4;     // 228
agent: int32 = 007;      // 7
```

r[lex.float.1]
A floating-point literal is a sequence of decimal digits followed by a fraction, an exponent, or both. A
fraction is a `.` followed by at least one digit. An exponent is `e` or `E`, an optional sign, and digits.

```firescript valid
big: float64 = 1e7;
small: float64 = 2e-3;
```

r[lex.num.1]
A single underscore may be written between two digits of a number and after a base prefix. It has no meaning.

```firescript valid
million: int32 = 1_000_000;
mask: uint32 = 0xFF_FF;
tiny: float64 = 2.5e-10;
```

r[lex.num.2]
A numeric literal may end with a suffix that names its type: `i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, or
`u64` for an integer, and `f32`, `f64`, or `f128` for a floating-point number.

#### Legality

r[lex.num.3]
A numeric literal MUST NOT be directly followed by a letter, a digit, or an underscore that is not part of
it (FS-LEX-0008).

```firescript invalid FS-LEX-0008
a: int32 = 12abc;
```

```firescript invalid FS-LEX-0008
b: int32 = 1__000;
```

#### Notes

`1.` is not a number: the `.` starts a member access, as in `1.toString()`. A literal with an exponent is a
floating-point literal, so `1e7` does not fit an `int32` variable ([[expr.lit.6]]).

### Characters and strings

#### Syntax

r[lex.char.1]
A character literal is one character or one escape sequence between single quotes.

r[lex.str.1]
A string literal is a sequence of characters and escape sequences between double quotes. It ends on the line
it starts on.

r[lex.str.2]
A triple-quoted string literal is written between `"""` and `"""`. It may span lines and may contain double
quotes. Its text is taken as written, except that escape sequences are replaced and that a line end directly
after the opening `"""` is left out.

```firescript valid
help: string = """
Usage: tool "file"
  -v  verbose
""";
```

r[lex.raw.1]
A raw string literal is `r` directly followed by a string literal of either form. A backslash in it is an
ordinary character: there are no escape sequences. `r` and `f` are not combined.

```firescript valid
digits: string = r"\d+";
quoted: string = r"""say "\d+" """;
```

r[lex.str.3]
A line end inside a string literal is one line feed, however it is written in the source file.

r[lex.esc.1]
The escape sequences are `\n` (line feed), `\t` (tab), `\r` (carriage return), `\0` (U+0000), `\\`, `\'`,
`\"`, and `\u{H}`, where `H` is one to six hexadecimal digits: the Unicode scalar with that number.

```firescript valid
fire: string = "\u{1F525}";
```

r[lex.fstr.1]
An f-string literal is `f` directly followed by a string literal of either form. Its embedded expressions are
defined in chapter 4 ([[expr.fstr.1]]).

#### Legality

r[lex.str.4]
A character or string literal MUST be closed (FS-LEX-0005).

```firescript invalid FS-LEX-0005
s: string = "never closed;
```

r[lex.esc.2]
A backslash in a character literal, or in a string literal that is not raw, MUST start an escape sequence
(FS-LEX-0006).

```firescript invalid FS-LEX-0006
s: string = "\q";
```

r[lex.esc.3]
The number in `\u{H}` MUST be that of a Unicode scalar: at most 10FFFF, and not from D800 to DFFF
(FS-LEX-0009).

```firescript invalid FS-LEX-0009
s: string = "\u{D800}";
```

r[lex.char.2]
A character literal MUST contain exactly one character or escape sequence (FS-LEX-0007).

```firescript invalid FS-LEX-0007
c: char = 'ab';
```
