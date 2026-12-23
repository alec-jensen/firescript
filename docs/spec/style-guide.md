# Annex A. Style guide

> **Not normative.** This annex recommends how to write firescript, as PEP 8 does for Python. A compiler
> accepts code that ignores it; a formatter or lint may check it. Parts marked *(proposed)* await the
> owner's confirmation; the rest was already the official style.

Code is read more often than it is written, so the first goal is that any firescript file looks familiar.
Inside one project, being consistent matters more than following this guide.

## A.1 Layout

**Braces.** An opening brace goes on its own line, aligned with the statement or declaration it belongs to.
This holds for functions, classes, methods, enums, and control flow.

```firescript
fn countOf(text: &string, letter: char) -> int32
{
    count: int32 = 0;

    for (ch in text)
    {
        if (ch == letter)
        {
            count++;
        }
    }

    return count;
}
```

**Indentation** *(proposed)*. Four spaces per level. No tabs.

**Line length** *(proposed)*. At most 100 characters. Break a longer parameter or argument list after the
opening parenthesis, with one item per line, a comma after the last one, and the closing parenthesis on its
own line:

```firescript
report: Result<Report, Box<Exception>> = buildReport(
    source,
    options,
    previous,
);
```

**Blank lines** *(proposed)*. One between functions, methods, and classes. One inside a function where a new
step begins. Never two in a row.

**Statements** *(proposed)*. One per line.

**End of file** *(proposed)*. One line end, and no spaces at the end of any line.

## A.2 Spaces *(proposed)*

| Write | Not | Why |
|---|---|---|
| `a + b`, `x = 5`, `a == b` | `a+b`, `x=5` | One space on each side of a binary operator |
| `-x`, `!done`, `i++` | `- x`, `i ++` | None next to a unary operator |
| `name: string` | `name : string` | After a colon, not before |
| `f(a, b)` | `f( a,b )` | After a comma, none inside parentheses |
| `if (ready)`, `for (x in xs)` | `if(ready)` | One after a keyword |
| `print(x)`, `xs[0]` | `print (x)` | None before a call or an index |
| `Pair<int32, string>` | `Pair < int32,string >` | Type arguments read like a call |

## A.3 Names

| What | Style | Example |
|---|---|---|
| Classes, interfaces, enums, and variants | `PascalCase` | `HttpServer`, `Color.DarkRed` |
| Type parameters *(proposed)* | One capital letter, or `PascalCase` | `T`, `Key` |
| Functions and methods | `camelCase` | `readLine` |
| Variables, fields, and parameters | `snake_case` | `line_count` |
| Constants | `UPPER_SNAKE_CASE` | `MAX_SIZE` |
| Modules and files | `snake_case` | `string_utils.fire` |

*(proposed)*

- Write an abbreviation as a word: `HttpServer`, `parseJson`.
- Name a function for what it does (`loadConfig`), and one that returns a `bool` as a question (`isEmpty`).
- Use a one-letter name only for a loop counter or a very short scope.

## A.4 Imports *(proposed)*

- Put imports at the top of the file, one per line, in three groups separated by a blank line: the standard
  library, other packages, and this program's own modules. Sort each group by path.
- Prefer importing the module and writing `io.println(...)` when several of its names are used, or when a name
  such as `parse` says little by itself. Import a single name when it is clear alone: `ArrayList`.
- Use `as` to avoid a clash, not to abbreviate.

## A.5 Declarations *(proposed)*

- Order a class: constants, fields, constructors, public methods, then the others.
- Give each member the narrowest visibility that works, and export only what other modules need.
- Declare a variable where it is first used, and `final` or `const` if it does not change.

## A.6 Values and errors *(proposed)*

- Take a parameter by `&T` when the function only reads it, by `&mut T` when it changes it, and by value when it
  keeps it.
- Prefer `move` over `copy()` when the source is not used again.
- Signal an expected failure with a `Result` or an `Option`, and pass it on with `?`. Leave exceptions to
  operations that fail because of a bug, and catch one only where the program can carry on.
- Catch the narrowest class that fits, never `Exception` to hide a problem.

## A.7 Comments *(proposed)*

- Write why, not what. If the code needs a comment to say what it does, try a better name first.
- Use `//` for comments, also for several lines in a row. Keep them up to date: a wrong comment is worse than
  none.
- Start with a capital letter and write whole sentences, except in a short note at the end of a line.
