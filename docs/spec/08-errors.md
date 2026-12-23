# 8. Errors

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §9 and §12.
> Every open point is marked TBD; nothing here is verified until it is recorded in
> [review.json](review.json).

firescript has one mechanism for each kind of failure. A language **operation** that can fail throws
an [[exception]]. A **function call** that can fail returns a `Result` or an `Option`, so fallibility
is visible in the signature. A few failures are [[fatal error|fatal]] and end the program.

## 8.1 Exceptions

### Exceptions

#### Static semantics

r[err.exc.1]
An [[exception]] is an instance of the class `Exception` or of a class derived from it. The classes
of the core library are specified in chapter 11.

r[err.exc.2]
A program may derive its own classes from `Exception`, or from any non-final class derived from it.

r[err.exc.3]
Function signatures do not list the [[exception|exceptions]] a function may throw; there are no
checked exceptions.

#### Dynamic semantics

r[err.exc.4]
Throwing an [[exception]] moves it into storage owned by the language, where it stays while it
propagates. At most one [[exception]] is propagating at a time.

### throw

#### Syntax

r[err.throw.1]
`throw expression;` throws the [[exception]] that the expression produces.

r[err.throw.2]
`throw;` rethrows the [[exception]] handled by the enclosing `catch` clause.

```firescript valid
fn at(&this, i: int32) -> &string {
    if (i < 0 || i >= this.count) {
        throw IndexOutOfBoundsException("index out of range");
    }
    return this.items[i];
}
```

#### Legality

r[err.throw.3]
The operand of `throw` MUST be an instance of `Exception` or of a class derived from it
(FS-ERR-0001).

```firescript invalid FS-ERR-0001
throw "something went wrong";
```

r[err.throw.4]
`throw;` MUST appear only inside a `catch` clause (FS-ERR-0002).

```firescript invalid FS-ERR-0002
fn f() -> void {
    throw;
}
```

#### Dynamic semantics

r[err.throw.5]
`throw expression;` evaluates the expression and then starts propagating the [[exception]].

r[err.throw.6]
When an [[exception]] propagates, each scope it leaves is left as for an early exit: its bindings are
[[drop|dropped]] ([[value.drop.11]]).

r[err.throw.7]
`throw;` resumes the propagation of the [[exception]] being handled; that [[exception]] is not
[[drop|dropped]] when the `catch` clause ends.

## 8.2 try, catch, and finally

#### Syntax

r[err.try.1]
A `try` statement is a block followed by one or more `catch (name: &T)` clauses, a `finally` block,
or both.

```firescript valid
try {
    n: int32 = parse(text);
    use(n);
} catch (e: &InvalidConversionException) {
    println(e.message());
} finally {
    cleanup();
}
```

#### Static semantics

r[err.try.2]
In a `catch (name: &T)` clause, `name` is a [[shared reference]] to the [[exception]] being handled,
[[live]] to the end of the clause.

r[err.try.3]
A `catch` clause handles an [[exception]] whose class is `T` or a class derived from `T`.

#### Legality

r[err.try.4]
The type `T` of a `catch` clause MUST be `Exception` or a class derived from it (FS-ERR-0003).

```firescript invalid FS-ERR-0003
try {
    f();
} catch (e: &string) {
}
```

r[err.try.5]
A `catch` clause MUST NOT follow a clause of the same `try` that handles every [[exception]] it
could handle, that is, one whose type is the same class or a base class of its type (FS-ERR-0004).

```firescript invalid FS-ERR-0004
try {
    f();
} catch (e: &Exception) {
} catch (e: &OverflowException) {
}
```

r[err.try.6]
A `finally` block MUST NOT be left by `return`, `break`, or `continue` (FS-ERR-0005).

```firescript invalid FS-ERR-0005
fn f() -> int32 {
    try {
        g();
    } finally {
        return 1;
    }
}
```

#### Dynamic semantics

r[err.try.7]
If the `try` block completes normally, the `catch` clauses do not run.

r[err.try.8]
When an [[exception]] propagates out of the `try` block, the `catch` clauses are tried in order, and
the first one that handles it runs. If none handles it, it continues to propagate.

r[err.try.9]
When a `catch` clause ends without rethrowing, the [[exception]] is [[drop|dropped]] and execution
continues after the `try` statement.

r[err.try.10]
A `finally` block runs on every way out of the `try` statement: normal completion, `return`, `break`,
`continue`, and a propagating [[exception]]. It runs after the `catch` clauses, if any.

r[err.try.11]
If a `finally` block throws while another [[exception]] is propagating, the new [[exception]]
replaces it, and the replaced [[exception]] is [[drop|dropped]].

#### Notes

A `catch` clause for `Exception` itself catches every [[exception]] and is legal; implementations may
warn about it, because it can hide failures the program did not expect.

## 8.3 Operations that throw

#### Static semantics

r[err.op.1]
The operations listed in this section throw. The list is a minimum: another operation may be
specified to throw wherever it is defined, and it throws a class derived from `Exception`.

#### Legality

r[err.op.2]
A constant expression whose evaluation would throw MUST be rejected at compile time (FS-ERR-0006).

```firescript invalid FS-ERR-0006
x: int8 = 100 + 100;
```

r[err.op.3]
A constant index into a fixed-size array MUST be within the bounds of the array (FS-ERR-0007).

```firescript invalid FS-ERR-0007
a: int32[3] = [1, 2, 3];
x: int32 = a[5];
```

#### Dynamic semantics

r[err.op.4]
An integer operation whose result is not representable throws `OverflowException`. The operations
are `+`, `-`, `*`, `/`, `%`, `**`, unary `-`, `++`, and `--`, including division of the minimum
[[value]] of a type by `-1`.

r[err.op.5]
Division or remainder by zero throws `DivisionByZeroException`.

r[err.op.6]
Indexing outside the bounds of an array or a string, or a slice whose `start` or `stop` is outside them
(chapter 3), throws `IndexOutOfBoundsException`.

r[err.op.7]
Converting `NaN`, an infinity, or an out-of-range floating-point number to an integer throws
`InvalidConversionException`.

r[err.op.8]
An operation that throws does not modify its destination.

r[err.op.9]
A slice with a `step` of zero throws `InvalidArgumentException`.

## 8.4 Failure as a result

#### Static semantics

r[err.res.1]
`Result` and `Option` are ordinary generic enums of the core library (chapter 11). The only special
syntax for them is the propagation operator `?`.

### Propagation

#### Syntax

r[err.prop.1]
`expression?` is the propagation operator. It is a postfix operator ([[expr.prec.1]]).

```firescript valid
fn loadPort(path: &string) -> Result<int32, ParseException> {
    text: string = readConfig(path)?;
    return Int32.parse(text);
}
```

#### Static semantics

r[err.prop.2]
`e?`, where `e` has type `Result<T, E>` or `Option<T>`, has type `T`.

r[err.prop.3]
An error of type `E` is passed on unchanged to a function whose error type is `E`. If the error type of the
function is `Box<B>` and a `Box<B>` can be made from an `E` ([[lib.box.1]]), the error is boxed.

```firescript valid
fn load(path: &string) -> Result<int32, Box<Exception>> {
    return Ok(Int32.parse(readConfig(path)?)?);   // the two errors may be of different classes
}
```

#### Legality

r[err.prop.4]
The operand of `?` MUST be a `Result` or an `Option` (FS-ERR-0008).

```firescript invalid FS-ERR-0008
n: int32 = 5;
m: int32 = n?;
```

r[err.prop.5]
`?` on a `Result` MUST be used in a function or lambda that returns a `Result` whose error type accepts the
error ([[err.prop.3]]), and `?` on an `Option` in one that returns an `Option` (FS-ERR-0009).

```firescript invalid FS-ERR-0009
fn main() -> void {
    n: int32 = Int32.parse("42")?;
}
```

r[err.prop.6]
`?` MUST NOT be used in a `finally` block (FS-ERR-0010).

```firescript invalid FS-ERR-0010
fn f() -> Result<int32, ParseException> {
    try {
        g();
    } finally {
        n: int32 = Int32.parse("1")?;
    }
    return Ok(0);
}
```

#### Dynamic semantics

r[err.prop.7]
`e?` evaluates `e`. If the result is `Ok(value)` or `Some(value)`, the [[value]] of `e?` is `value`.
Otherwise the enclosing function or lambda returns at once, with `Err(error)` or `None`, as a `return`
statement would: scopes are left as for an early exit, and `finally` blocks run.

r[err.prop.8]
The rest of the expression that contains `e?` is not evaluated when `e?` returns. Temporaries it has already
made are [[drop|dropped]].

r[err.prop.9]
`?` throws nothing, and a `catch` clause does not handle what it returns.

#### Notes

Neither a `try` statement nor `?` is ever required. Most code signals failure with a `Result` or an
`Option`; `catch` is for the places that must survive a failed operation, such as a server that drops one
request and serves the next.

By convention, a function that can fail returns `Result<T, E>`, or `Option<T>` when there is no error
to report, and a function that cannot fail returns a plain value. The error type `E` of a `Result`
is an ordinary type; the exception hierarchy may be used to classify errors carried in a `Result`,
but such an error is a value that is returned, not something that is thrown. An optional-chaining
operator is not part of this draft. `Option` replaces `null` and `T?`
(chapter 3).

## 8.5 Fatal errors and uncaught exceptions

#### Dynamic semantics

r[err.fatal.1]
Exhausting the stack, or failing to allocate memory, is a [[fatal error]]. It ends the program
immediately, without unwinding: no `finally` block runs and nothing is [[drop|dropped]]. It cannot be
caught.

r[err.fatal.2]
A [[fatal error]] ends the program with a nonzero status after reporting it. The report and the
status are IMPL-DEFINED.

r[err.unc.1]
An [[exception]] that no `catch` clause handles propagates out of `main`, dropping everything on the
way ([[value.drop.11]]), and the program then reports it and ends with a nonzero status.

r[err.unc.2]
The report of an uncaught [[exception]] names its class and its message. Its format and the exact
status are IMPL-DEFINED.
