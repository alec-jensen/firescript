# Style Guide

The official style for firescript code. Style is a convention, not part of the language: code that
does not follow it still compiles.

The full guide is [Annex A of the specification](../spec/style-guide.md). This page shows the parts that apply to
the language as it is today.

## Braces

The official brace style is **next-line**: an opening brace goes on its own line, aligned with the
statement or declaration it belongs to. This applies to functions, classes, methods, enums, and
control flow.

```firescript
fn countOf(&text: string, letter: char) -> int32
{
    count: int32 = 0;

    for (ch: char in text)
    {
        if (ch == letter)
        {
            count++;
        }
        else
        {
            continue;
        }
    }

    return count;
}
```

Braces are required on every body, even a one-line one.

## Naming

| What | Style |
|------|-------|
| Types and enum variants | `PascalCase` |
| Variables, fields, and parameters | `snake_case` |
| Functions and methods | `camelCase` |
| Constants | `UPPER_SNAKE_CASE` |
| Modules and files | `snake_case` |

A lint that checks these names is [PLANNED].
