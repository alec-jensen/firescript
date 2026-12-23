# 5. Statements and control flow

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §19, with
> the iteration rules of §18 and the drop rules of §1. Every open point is marked TBD; nothing here is
> verified until it is recorded in [review.json](review.json).

A statement is a unit of execution. This chapter defines blocks and scopes, variable declarations,
unpacking, expression statements, the conditional and loop statements, `match`, and `return`. Assignment and
`++`/`--` are in chapter 4, `throw` and `try` in chapter 8, and `yield` in chapter 6.

## 5.1 Blocks, scopes, and declarations

### Blocks and scopes

#### Syntax

r[stmt.block.1]
A block is a sequence of statements in braces. A block is itself a statement. The bodies of functions,
lambdas, and of the `if`, `else`, `while`, `do`, `for`, and `match` statements are blocks, and braces are
required.

#### Static semantics

r[stmt.scope.1]
A block is a scope. A name declared in a scope is visible from its declaration to the end of that
scope, including the scopes nested in it. A function's parameters are visible throughout its body.

r[stmt.scope.2]
A [[binding]] declared in a scope is [[drop|dropped]] at the end of that scope ([[value.drop.2]]).

#### Legality

r[stmt.scope.3]
A name MUST NOT be used before its declaration (FS-STMT-0001).

```firescript invalid FS-STMT-0001
fn f() -> int32 {
    y: int32 = x + 1;
    x: int32 = 2;
    return y;
}
```

r[stmt.scope.4]
A declaration MUST NOT reuse a name that is visible from an enclosing scope, whether that name is a
local variable, a parameter, a module-level name, or an imported name (FS-STMT-0002). The
declarations of one [[overload set]] are exempt, and so are the names the core library provides
([[lib.scope.4]]).

```firescript invalid FS-STMT-0002
count: int32 = 0;
fn f(n: int32) -> void {
    count: int32 = 1;
    {
        n: int32 = 2;
    }
}
```

### Variable declarations

#### Syntax

r[stmt.decl.1]
A variable is declared as `name: Type = initializer;`, optionally preceded by `final` or `const`
(chapter 6). A variable declaration is a statement and may appear in any block.

```firescript valid
count: int32 = 0;
final name: string = "ann";
```

#### Legality

r[stmt.decl.2]
A variable declaration MUST have an initializer (FS-STMT-0003).

```firescript invalid FS-STMT-0003
total: int32;
```

#### Dynamic semantics

r[stmt.decl.3]
The initializer is evaluated, and its [[value]] becomes the [[value]] of the new [[binding]].

### Unpacking

#### Syntax

r[stmt.unpack.1]
A variable declaration may declare a list of variables, `a: A, b: B = initializer;`, optionally preceded
by `final` or `const`, which then applies to every variable in the list. Each variable has its own type.

```firescript valid
low: int32, high: int32 = Pair<int32, int32>(1, 9);
```

r[stmt.unpack.2]
A `for` clause ([[expr.iter.1]]) may name a list of variables instead of one, as in
`for (i, name in source)`. Each variable may have its own annotation.

#### Static semantics

r[stmt.unpack.3]
A list of variables unpacks a [[value]] of an [[unpackable]] type: the variable in each position receives
the part in the same position. The core library contract states which types are [[unpackable]], and their
parts ([[lib.pair.2]]).

r[stmt.unpack.4]
In a declaration whose initializer is a [[place]], each variable is initialized as it would be by its own
declaration from that part of the [[place]]. When the initializer is not a [[place]], each variable takes its
part by [[move]], and the unpacked [[value]] is not [[drop|dropped]] as a whole.

r[stmt.unpack.5]
In a `for` clause, the rules of [[expr.iter.2]] and [[expr.iter.3]] apply to each part as they would to an
element: an unannotated variable is a [[shared reference]] to its part, a [[mutable reference]] to it, or
its owner, according to the source.

#### Legality

r[stmt.unpack.6]
A [[value]] unpacked into a list of variables MUST have an [[unpackable]] type (FS-STMT-0014).

```firescript invalid FS-STMT-0014
a: int32, b: int32 = 5;
```

r[stmt.unpack.7]
The number of variables in the list MUST equal the number of parts (FS-STMT-0015).

```firescript invalid FS-STMT-0015
a: int32, b: int32, c: int32 = Pair<int32, int32>(1, 2);
```

r[stmt.unpack.8]
The names in a list of variables MUST differ from one another (FS-STMT-0016).

```firescript invalid FS-STMT-0016
a: int32, a: int32 = Pair<int32, int32>(1, 2);
```

r[stmt.unpack.9]
A variable of [[reference]] type in an unpacking declaration MUST have an initializer that is a [[place]]
(FS-STMT-0017).

```firescript invalid FS-STMT-0017
a: &string, b: &string = Pair<string, string>("a", "b");
```

#### Dynamic semantics

r[stmt.unpack.10]
The initializer, or each element, is evaluated once. The variables are then initialized in the order of
the list.

#### Notes

Unpacking is one level deep: a part that is itself unpackable is bound as a whole. A list of variables
declares new names; it does not assign to existing ones. A module-level declaration cannot unpack, because no
[[unpackable]] type has a constant expression for its values ([[decl.var.3]]).

### Expression statements

#### Syntax

r[stmt.expr.1]
An expression followed by `;` is a statement. `_ = expression;` evaluates the expression and discards its
[[value]].

#### Static semantics

r[stmt.expr.2]
The [[value]] of an expression statement is [[drop|dropped]] at the end of the statement
([[value.drop.9]]).

#### Legality

r[stmt.expr.3]
An expression statement whose type is `Result` MUST be discarded explicitly with `_ = expression;`
(FS-STMT-0004).

```firescript invalid FS-STMT-0004
file.close();
```

```firescript valid
_ = file.close();
```

## 5.2 Conditionals

### if

#### Syntax

r[stmt.if.1]
An `if` statement is `if (condition) { ... }`, optionally followed by any number of
`else if (condition) { ... }` and optionally by `else { ... }`. `else if` is the only form that may
follow `else` without its own braces.

#### Legality

r[stmt.cond.1]
The condition of an `if`, a `while`, a `do ... while`, and a `for` statement, and the guard of a `match`
arm, MUST be a `bool` (FS-STMT-0005).

```firescript invalid FS-STMT-0005
n: int32 = 1;
if (n) { }
```

#### Dynamic semantics

r[stmt.if.2]
The conditions are evaluated in order until one is true, and the block that follows it runs. If none is
true, the `else` block runs, if there is one.

## 5.3 Loops

### while and do

#### Syntax

r[stmt.while.1]
`while (condition) { ... }` is the `while` statement. `do { ... } while (condition);` is the `do`
statement.

#### Static semantics

r[stmt.while.2]
The names declared in the block of a `do` statement are not visible in its condition.

#### Dynamic semantics

r[stmt.while.3]
A `while` statement evaluates its condition before each iteration, and runs its block while the condition
is true.

r[stmt.while.4]
A `do` statement runs its block, then evaluates its condition, and repeats while the condition is true,
so the block runs at least once.

r[stmt.while.5]
The block of a loop is a new scope for each iteration: what it declares is [[drop|dropped]] at the end of
that iteration.

### for

#### Syntax

r[stmt.for.1]
`for (init; condition; step) { ... }` is the C-style `for` statement. Each of `init`, `condition`, and
`step` may be left out. `init` is a variable declaration, an assignment, or an expression. `step` is an
assignment, a compound assignment, or an expression, written without a `;`.

```firescript valid
for (i: int32 = 0; i < n; i++) {
    println(i);
}
```

#### Static semantics

r[stmt.for.2]
A variable declared in `init` is visible in the condition, the step, and the block, and not after the
statement.

#### Dynamic semantics

r[stmt.for.3]
`init` runs once. Then, before each iteration, the condition is evaluated, and an omitted condition is
true. After each iteration the step runs.

### for-in

#### Syntax

r[stmt.forin.1]
`for (x in source) { ... }` and `for (x: T in source) { ... }` run the block once for each element of
`source`.

```firescript valid
for (name in names) {
    println(name);
}
for (n: int64 in nums32) {
    total += n;
}
```

#### Static semantics

r[stmt.forin.2]
The source, the type of `x`, and whether the elements are borrowed, mutably borrowed, or consumed are
given by [[expr.iter.1]], [[expr.iter.2]], and [[expr.iter.3]]. The variable `x` is visible in the block
only, and is a new variable for each iteration.

#### Dynamic semantics

r[stmt.forin.3]
The source is evaluated once. The block runs for each element in order, with `x` set to that element.

#### Notes

While the loop borrows its source, the source cannot be changed or moved in the block
([[value.excl.5]]). A loop that must change the source uses an index with `while` or the C-style `for`.

### break and continue

#### Syntax

r[stmt.brk.1]
`break;` and `continue;` are statements. There are no labels in this draft.

#### Legality

r[stmt.brk.2]
`break` and `continue` MUST appear inside the block of a loop, within the same function or lambda
(FS-STMT-0006).

```firescript invalid FS-STMT-0006
fn f() -> void {
    break;
}
```

#### Dynamic semantics

r[stmt.brk.3]
`break` ends the innermost loop. `continue` ends the current iteration of the innermost loop: it goes to
the condition in `while` and `do`, runs the step in `for`, and goes to the next element in `for-in`. Both
leave their scopes as for an early exit ([[value.drop.5]]).

## 5.4 match

### Arms and patterns

#### Syntax

r[stmt.match.1]
`match scrutinee { arm ... }` selects an arm. An arm is `pattern -> body` or `pattern if guard -> body`.
In the statement form the body of every arm is a block. In the expression form the body of every arm is
an expression, and the arms are separated by commas.

```firescript valid
match level {
    Level.Low | Level.Mid -> { quiet(); }
    Level.High -> { loud(); }
}
label: string = match n { 0 -> "zero", v if v < 0 -> "negative", _ -> "positive" };
```

r[stmt.pat.1]
A pattern is a variant pattern `EnumName.Variant` or `EnumName.Variant(fields)`; a literal pattern; a
name, which matches anything and binds it; the wildcard `_`, which matches anything and binds nothing; or
alternatives `p1 | p2 | ...` of these.

r[stmt.pat.2]
In `EnumName.Variant(fields)` each field is written `name`, which binds the payload field of that
declared name to `name`, or `field: name`, which binds the payload field `field` to `name`. Fields may be
left out, and the order does not matter.

#### Static semantics

r[stmt.pat.3]
A literal pattern matches a scrutinee that is equal to it. The scrutinee has an integer type, `char`,
`bool`, or `string`, and a numeric literal takes the type of the scrutinee ([[expr.lit.1]]).

r[stmt.pat.4]
A [[binding]] of a pattern is visible in the guard and the body of its arm only. It is a [[shared reference]]
when the scrutinee is a plain [[place]], a [[mutable reference]] when it is `&mut` followed by a
[[place]], and owned when it is `move` followed by a [[place]] or a temporary ([[expr.iter.2]]).

r[stmt.pat.5]
A scrutinee is an enum, an integer, a `char`, a `bool`, or a `string`.

#### Legality

r[stmt.pat.6]
Every alternative of an or-pattern MUST bind the same names, with the same types (FS-STMT-0007).

```firescript invalid FS-STMT-0007
match shape {
    Shape.Circle(radius: size) | Shape.Rectangle(width: size, height: other) -> { }
    Shape.Point -> { }
}
```

r[stmt.match.2]
The arms MUST cover every [[value]] of the scrutinee: every variant of an enum, and for any other type an
arm with a catch-all name or `_`. An arm with a guard does not count (FS-STMT-0008).

```firescript invalid FS-STMT-0008
match level {
    Level.Low -> { }
    Level.High -> { }
}
```

r[stmt.match.3]
An arm MUST NOT be unreachable because earlier arms without guards already cover every [[value]] it
matches, including a repeated pattern and any arm after a catch-all name or `_` (FS-STMT-0009).

```firescript invalid FS-STMT-0009
match n {
    _ -> { }
    0 -> { }
}
```

r[stmt.match.4]
A pattern MUST be valid for the type of the scrutinee: a variant of the enum of the scrutinee, a field
that the variant declares and that is named at most once, and a literal of the type of the scrutinee
(FS-STMT-0010).

```firescript invalid FS-STMT-0010
match level {
    Shape.Point -> { }
    _ -> { }
}
```

r[stmt.match.5]
In the expression form, the arms MUST convert to one common type, using the [[expected type]]
(FS-STMT-0011).

```firescript invalid FS-STMT-0011
x: int32 = match n { 0 -> 1, _ -> "many" };
```

r[stmt.match.6]
The type of the scrutinee MUST be one that this chapter allows (FS-STMT-0012).

```firescript invalid FS-STMT-0012
match 1.5 { _ -> { } }
```

#### Dynamic semantics

r[stmt.match.7]
The scrutinee is evaluated once. The arms are tried in order, and the first arm whose pattern matches
and whose guard, if any, is true runs. An or-pattern matches if any of its alternatives does. With
`move`, the scrutinee is consumed.

## 5.5 return

#### Syntax

r[stmt.ret.1]
`return;` and `return expression;` end the function or lambda that contains them.

#### Legality

r[stmt.ret.2]
The expression of `return` MUST convert to the return type, a function whose return type is `void` MUST
NOT return an expression, and a function whose return type is not `void` MUST NOT use `return;`
(FS-STMT-0013).

```firescript invalid FS-STMT-0013
fn f() -> int32 {
    return;
}
```

#### Dynamic semantics

r[stmt.ret.3]
`return` evaluates its expression, leaves every scope of the function as for an early exit
([[value.drop.5]]), and gives the [[value]] to the caller. A bare local name is [[move|moved]]
([[value.move.7]]).
