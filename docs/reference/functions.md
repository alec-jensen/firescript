# Functions & Methods

## Built-in Functions

For the purposes of most code, firescript does not provide any built-in functions. Things like io and math are provided by the standard library.

## The `main` Function [IMPLEMENTED]

A program may define `fn main() -> void { ... }` as its entry point. When `main` exists, top-level statements outside functions are ignored and the compiler prints a warning (`Top-level statements outside main() are ignored when main() is defined`). Module-level variable initializers still run before `main` starts, so globals are initialized as usual.

```firescript
count: int32 = 5 + 1;      // initializer still runs
println("never printed");  // ignored, with a warning

fn main() -> void {
    println(count as string);  // 6
}
```

## User-defined Functions

```firescript
// Basic function definition
fn functionName(param1: paramType1, param2: paramType2) -> returnType {
    // function body
    return returnValue;
}

// Examples:
fn add(a: int32, b: int32) -> int32 {
    return a + b;
}

fn greet(name: string) -> void {
    print("Hello, " + name);
}

fn calculateAverage(&numbers: int32[]) -> float32 {
    sum: int32 = 0;
    i: int32 = 0;
    while (i < numbers.length()) {
        sum = sum + numbers[i];
        i = i + 1;
    }
    return (sum as float32) / (numbers.length() as float32);
}
```

Functions support parameters, return values, and recursion.

### Returning on Every Path [IMPLEMENTED]

A function or method with a non-`void` return type must return a value on every control-flow path; otherwise the compiler reports `FS-SEM-0017` at the function. The analysis is conservative. These count as returning: a trailing `return`; an `if`/`else if`/`else` chain in which every branch returns; `while (true)` or `for (;;)` with no `break`; and a `match` whose arms all return. Constructors and generators are exempt.

```firescript
fn sign(n: int32) -> int32 {
    if (n > 0) {
        return 1;
    } else if (n < 0) {
        return -1;
    }
    // error: falls off the end when n == 0
}
```

### Ownership Notes

- A by-value parameter receives a copy of a named argument (`f(move x)` hands it over instead; a move-only value must be moved).
- Borrow syntax (`&T`, `&mut T`) works for every type, primitives included, and passes a view without copying or moving; with `&mut`, the function's changes reach the caller's value. Borrowed arguments remain valid after the call.
- String concatenation produces new `string` values.

See [Memory Management](memory_management.md) for the full rules.

## Generic Functions

Functions can declare type parameters in angle brackets after the function name. The compiler monomorphizes each unique instantiation at compile time. Type parameters can be constrained with type unions or named constraint aliases (see [Type System — Generics](type_system.md#generics)):

```firescript
fn max<T: Union<int32, int64>>(a: T, b: T) -> T {
    if (a > b) {
        return a;
    }
    return b;
}

larger: int32 = max(10, 20);  // T inferred as int32
```

## Generator Functions

A generator function produces a lazy sequence of values with `yield`. Generators are declared with the `generator<T>` return type and are consumed with `for-in` loops:

```firescript
import @firescript/std.io.println;

fn countdown(n: int32) -> generator<int32> {
    i: int32 = n;
    while (i > 0) {
        yield i;
        i -= 1;
    }
}

for (v: int32 in countdown(3)) {
    println(v);  // 3, 2, 1
}
```

The standard library's `@firescript/std.ranges` module provides ready-made `range`, `rangeFrom`, and `rangeStep` generators.

[IMPLEMENTED] Generator parameters follow the same rules as function parameters: a by-value argument is copied, so the generator works on its own copy and the caller's value is unchanged and still usable; `move x` hands the value over instead (a move-only value must be passed with `move`, `FS-VAL-0001`); a borrowed parameter (`&b: Box`) is not copied. The generator's copy is dropped when the generator finishes.

## Methods

Methods are functions that belong to class instances. Methods must declare a receiver: `&this` for read-only access, `&mut this` for mutable access (constructors use `&mut this`); omitting it is a compile error. Consuming receivers (`this`) are [PLANNED]. Static methods belong to the class itself and take no receiver:

```firescript
class Person {
    public name: string;
    public age: int32;

    // Constructor
    public fn Person(&mut this, name: string, age: int32) {
        this.name = name;
        this.age = age;
    }

    // Instance method (read-only receiver)
    public fn introduce(&this) -> string {
        return "My name is " + this.name + " and I'm " + (this.age as string) + " years old";
    }

    // Static method
    public static fn getSpecies() -> string {
        return "Human";
    }
}
```

See [Classes & Inheritance](classes.md) for full details on methods, constructors, and receivers.

## Best Practices for Functions

1. **Single responsibility**: Each function should perform a single, well-defined task.

2. **Descriptive names**: Use verb-based names that clearly describe what the function does.

3. **Input validation**: Check function arguments for validity when appropriate.

4. **Error handling**: Consider how your function will handle error conditions.

5. **Pure functions**: When possible, write pure functions (functions without side-effects that return the same output for the same input).

## Future Function Features

The following function-related features are planned but not yet implemented:

- Optional parameters with default values:

```firescript
// Future syntax
fn greet(name: string, greeting: string = "Hello") -> void {
    print(greeting + ", " + name);
}
```

- Named arguments in calls:

```firescript
// Future syntax
calculateRectangle(width: 10, height: 20);
```

- Variadic parameters (variable number of arguments):

```firescript
// Future syntax
fn sum(numbers: int32...) -> int32 {
    total: int32 = 0;
    for (num: int32 in numbers) {
        total = total + num;
    }
    return total;
}
```

- Function overloading:

```firescript
// Future syntax
fn add(a: int32, b: int32) -> int32 {
    return a + b;
}

fn add(a: float32, b: float32) -> float32 {
    return a + b;
}
```

## Implementation Status

- [IMPLEMENTED] User-defined function definitions (parameters, return values, recursion)
- [IMPLEMENTED] Generic functions with constraints
- [IMPLEMENTED] Generator functions (`generator<T>`, `yield`)
- [IMPLEMENTED] Methods on classes (including static methods)
- [PLANNED] Optional, named, or variadic parameters
- [PLANNED] Function overloading
