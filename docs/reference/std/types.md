# Generic Types (`std.types`)

The `std.types` module provides generic container and utility types.

> Status: `Pair`, `Option` and `Result` are [IMPLEMENTED] and tested. Each is copied like any other class: an instantiation that holds only primitives (`Pair<int32, int32>`, `Option<bool>`) is plain data, stored inline and copied bitwise; one that holds a `string` or another value needing cleanup is copied deeply. (They replace the removed variants that were limited to primitive types.)

## `Pair<T, U>`

A pair of values of potentially different types.

```firescript
class Pair<T, U> implements Equatable where T: Equatable, U: Equatable
    implements Hashable where T: Hashable, U: Hashable
{
    public first: T;
    public second: U;

    public fn Pair(&mut this, first: T, second: U);
}
```

**Example:**

```firescript
import @firescript/std.types.Pair;
import @firescript/std.io.println;

pair: Pair<int32, string> = Pair<int32, string>(42, "answer");
println(pair.first);   // 42
println(pair.second);  // answer
```

**Note:** `a = b` copies a `Pair`; the copy is independent of the original.

**Equality and hashing** [IMPLEMENTED]: `Pair<T, U>` is `Equatable` when `T` and `U` are (`==` and `!=`
compare `first`, then `second`) and `Hashable` when both are, so a pair can be a `Set` element or a
`HashMap` key. `Pair<float64, float64>` can be compared but not hashed; a pair holding a class that is
not `Equatable` can do neither.

## `Option<T>` [IMPLEMENTED]

An optional value of type `T`. Use this to represent potentially missing values without explicit nullability.

```firescript
class Option<T?> {
    public value: T?;

    public fn Option(&mut this, value: T?);

    public fn isSome(&this) -> bool;
    public fn isNone(&this) -> bool;

    public static fn Some(value: T) -> Option<T>;
    public static fn None() -> Option<T>;

    public fn unwrapOr(&this, default: T) -> T;
}
```

**Methods:**

- `isSome()`: Returns `true` if a value is present
- `isNone()`: Returns `true` if no value is present
- `Some(value)`: Static factory for a present value. Infers `T` from `value`, so it works bare (`Option.Some(5)`).
- `None()`: Static factory for an absent value. Takes no argument to infer `T` from — use the explicit form, `Option<int32>.None()`.
- `unwrapOr(default)`: Returns a copy of the value if present, else `default`. The Option is left unchanged (`isSome()` still reads `true` afterward), for any `T` (the value read out is a copy, as for `ArrayList<T>.get()` — see [Collections](collections.md)).

**Example:**

```firescript
import @firescript/std.types.Option;
import @firescript/std.io.println;

maybe_name: Option<string> = Option.Some("Alice");
if (maybe_name.isSome()) {
    println(maybe_name.unwrapOr("unknown"));
}

nothing: Option<string> = Option<string>.None();
println(nothing.unwrapOr("fallback"));  // fallback
```

## `Result<T,E>` [IMPLEMENTED]

A value that is either a success (`T`) or a failure (`E`). Use this to represent operations that can fail without relying on exceptions or sentinel values.

```firescript
class Result<T?, E?> {
    public value: T?;
    public error: E?;

    public fn Result(&mut this, value: T?, error: E?);

    public fn isOk(&this) -> bool;
    public fn isErr(&this) -> bool;

    public static fn Ok(value: T) -> Result<T, E>;
    public static fn Err(error: E) -> Result<T, E>;

    public fn unwrapOr(&this, default: T) -> T;
}
```

**Methods:**

- `isOk()`: Returns `true` if the result holds a success value
- `isErr()`: Returns `true` if the result holds an error value
- `Ok(value)` / `Err(error)`: Static factories. Neither infers *both* type parameters from its own argument (`Ok` never mentions `E`; `Err` never mentions `T`) — always use the explicit form, `Result<T,E>.Ok(x)` / `Result<T,E>.Err(e)`.
- `unwrapOr(default)`: Returns a copy of the success value if present, else `default`; the `Result` is left unchanged, as for `Option<T>.unwrapOr()`.

```firescript
import @firescript/std.types.Result;
import @firescript/std.io.println;

fn tryDivide(a: int32, b: int32) -> Result<int32, string> {
    if (b == 0) {
        return Result<int32, string>.Err("division by zero");
    }
    return Result<int32, string>.Ok(a / b);
}

outcome: Result<int32, string> = tryDivide(10, 0);
println(outcome.unwrapOr(-1));  // -1
```

## Usage Notes

- Each instantiation is compiled on its own (monomorphization); an instantiation of primitives is stored inline with no heap allocation.
- Hand a value over without copying it with `move x`.

## Example

```firescript
import @firescript/std.types.Pair;
import @firescript/std.io.println;

// Pair usage
user: Pair<int32, string> = Pair<int32, string>(1, "alice");
println("User ID: " + (user.first as string));
println(user.second);
```
