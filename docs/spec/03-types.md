# 3. Types

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §14–§17, with
> the type-related parts of §2, §5, and §12. Every open point is marked TBD; nothing here is
> verified until it is recorded in [review.json](review.json).

This chapter defines the types of firescript, the values they hold, and the conversions between
them. The operators that act on these types are in chapter 4. Classes, interfaces, and enums are
declared in chapter 6, and the library types are in chapter 11.

## 3.1 Types and type identity

#### Static semantics

r[type.id.1]
Every expression has exactly one type, which is known at compile time.

r[type.id.2]
The types are the numeric types, `bool`, `char`, `string`, array types, class types, interface types,
enum types, [[reference]] types, function interface types, and the types obtained by giving type
arguments to a generic type. `void` is not the type of any [[value]] (section 3.11).

r[type.id.3]
A class, interface, or enum is identified by its declaration: two declarations are two different
types even if their [[member|members]] are the same.

r[type.id.4]
Two array types are the same type if they have the same element type and the same size. Two
[[reference]] types are the same type if they are of the same kind (`&` or `&mut`) and refer to the
same type. Two function types are the same type if they have the same parameter types, in order, and
the same return type. Two [[instantiation|instantiations]] are the same type if they are of the same
generic type with the same type arguments.

#### Legality

r[type.id.5]
A type name MUST name a type that is visible at that point (FS-TYPE-0001).

```firescript invalid FS-TYPE-0001
x: Strng = "a";
```

## 3.2 Integer types

#### Static semantics

r[type.int.1]
The signed integer types are `int8`, `int16`, `int32`, and `int64`. The type `intN` holds the integers
from -2^(N-1) to 2^(N-1) - 1.

r[type.int.2]
The unsigned integer types are `uint8`, `uint16`, `uint32`, and `uint64`. The type `uintN` holds the
integers from 0 to 2^N - 1.

#### Notes

Integer operations never wrap: a result that is not representable throws ([[err.op.4]]). Explicit
wrapping, saturating, and checked operations are library functions (chapter 11).

## 3.3 Floating-point types

#### Static semantics

r[type.float.1]
The floating-point types are `float32`, `float64`, and `float128`. They have the values of the IEEE 754
binary32, binary64, and binary128 formats, including signed zeros, subnormal numbers, infinities, and
NaN.

#### Dynamic semantics

r[type.float.2]
The operations `+`, `-`, `*`, and `/`, and conversions between floating-point types, are correctly
rounded, rounding to nearest with ties to even, as IEEE 754 specifies.

r[type.float.3]
No operation uses extended precision, and no two operations are fused into one (such as a fused
multiply-add) unless the program asks for it with an explicit library function.

r[type.float.4]
A NaN is unordered: `==`, `<`, `<=`, `>`, and `>=` are false when an operand is a NaN, and `!=` is true,
including when both operands are the same NaN.

r[type.float.5]
Operations that overflow produce an infinity, underflow produces a subnormal number or a zero, and
operations with no defined result produce a NaN. Floating-point operations do not throw.

## 3.4 Widening conversions

#### Static semantics

r[type.widen.1]
The widening conversions are exactly these: from a signed integer type to every wider signed integer
type; from an unsigned integer type to every wider unsigned integer type; from an unsigned integer
type to every strictly wider signed integer type; and from `float32` to `float64` and `float128`, and
from `float64` to `float128`. A type [[widening conversion|widens to]] the types that these
conversions reach.

r[type.widen.2]
No other conversion between numeric types is a [[widening conversion]]: there is none from an integer
type to a floating-point type, from a signed type to an unsigned type,
from a wider type to a narrower one, or between two types of the same width and different signedness.

#### Dynamic semantics

r[type.widen.3]
A [[widening conversion]] preserves the mathematical [[value]] exactly.

#### Notes

There is no cast operator. Every other conversion between numeric types is a method of the primitive
bindings in the core library, which states whether it throws, truncates, or wraps (chapter 11).

## 3.5 `bool` and `char`

#### Static semantics

r[type.bool.1]
The type `bool` has the values `true` and `false`. It has no conversion to or from any other type.

r[type.char.1]
The type `char` holds one Unicode scalar: a code point from U+0000 to U+10FFFF other than the
surrogates U+D800 to U+DFFF.

r[type.char.2]
Chars are ordered by code point. A `char` is not an integer type; its code point is obtained, and a
`char` is made from a code point, by library methods (chapter 11).

#### Legality

r[type.char.3]
Arithmetic MUST NOT be applied to a `char` (FS-TYPE-0002).

```firescript invalid FS-TYPE-0002
c: char = 'a';
d: char = c + 1;
```

## 3.6 `string`

#### Static semantics

r[type.str.1]
A `string` is an immutable, finite sequence of chars, which may be empty.

r[type.str.2]
`s.length()` is the number of chars of `s`, as an `int64`. `length()` and indexing run in constant time.

r[type.str.3]
`s[i]` is the `char` at position `i` of `s`, where `i` is an integer of any type. A negative `i` counts
from the end: it designates position `i + s.length()`.

#### Legality

r[type.str.4]
An element of a `string` MUST NOT be assigned to (FS-TYPE-0003).

```firescript invalid FS-TYPE-0003
s: string = "hello";
s[0] = 'j';
```

#### Dynamic semantics

r[type.str.5]
Indexing a `string` outside its bounds throws ([[err.op.6]]).

r[type.str.6]
Two strings are equal if they have the same length and every pair of chars at the same position is
equal. No normalization and no locale is applied.

r[type.str.7]
A string `a` is less than a string `b` if, at the first position where they differ, the char of `a` is
less than the char of `b`, or if `a` is a proper prefix of `b`. The other orderings follow.

```firescript valid
println("app" < "apple");   // true
println("Z" < "a");         // true: ordered by code point
```

#### Notes

How a string is stored is not specified. Encoding a string as bytes, for example as UTF-8, and
decoding bytes into a string, are library functions, and decoding returns a `Result` because arbitrary
bytes may not be valid. Locale-aware ordering is a library concern.

## 3.7 Arrays

### Array types and creation

#### Syntax

r[type.arr.1]
`T[N]` is the type of an array of exactly `N` elements of type `T`, where `N` is a constant
expression (chapter 4). `T[N][M]` is an array of `N` elements, each of type `T[M]`, and the nesting may
go to any depth.

r[type.arr.2]
An array is created with `[e1, e2, ...]`, with `[value; N]`, or with `[]`.

#### Static semantics

r[type.arr.3]
`[e1, ..., en]` has type `T[n]`, where `T` is the type that every `ei` converts to. `[]` is the empty
array `T[0]`, with `T` taken from the [[expected type]].

r[type.arr.4]
`T[]` as the type of a declaration with an initializer is shorthand for `T[N]`, where `N` is the size
of the initializer.

#### Legality

r[type.arr.5]
The size `N` of an array type MUST be a constant expression that is not negative
(FS-TYPE-0004).

```firescript invalid FS-TYPE-0004
a: int32[-1] = [];
```

r[type.arr.6]
The elements of an array literal MUST convert to one common type (FS-TYPE-0005).

```firescript invalid FS-TYPE-0005
a: int32[] = [1, "two"];
```

r[type.arr.7]
`T[]` MUST NOT be the type of a by-[[value]] parameter, a field, an array element, or a declaration
without an initializer (FS-TYPE-0006). It is valid only as the target of a [[reference]], as in
`&T[]`.

```firescript invalid FS-TYPE-0006
fn sum(numbers: int32[]) -> int32 { return 0; }
```

#### Dynamic semantics

r[type.arr.8]
`[value; N]` is an array of `N` elements, each of which is a [[copy]] of `value`. The element type
MUST NOT be [[move-only]].

```firescript valid
zeros: int32[4] = [0; 4];
```

### Array operations

#### Static semantics

r[type.arr.9]
`a.length()` is the number of elements of `a`, as an `int64`. `a[i]` designates the element at
position `i`, where `i` is an integer of any type; a negative `i` designates position `i + a.length()`.
The element is a [[place]] that may be assigned to.

r[type.arr.10]
An array type is never related to another array type by subtyping: a `Dog[]` is never usable as an
`Animal[]`.

#### Legality

r[type.arr.11]
`==` and `!=` MUST NOT be applied to arrays whose element type has no `==` (FS-TYPE-0007).

```firescript invalid FS-TYPE-0007
a: Handle[1] = [open("a")];
b: Handle[1] = [open("b")];
x: bool = a == b;
```

r[type.arr.12]
`<`, `<=`, `>`, and `>=` MUST NOT be applied to arrays (FS-TYPE-0008).

```firescript invalid FS-TYPE-0008
x: bool = [1, 2] < [1, 3];
```

#### Dynamic semantics

r[type.arr.13]
Indexing an array outside its bounds throws ([[err.op.6]]).

r[type.arr.14]
Two arrays of the same size are equal if their elements are equal pairwise; arrays of different sizes
are never equal.

## 3.8 Slices

#### Syntax

r[type.slice.1]
`x[start:stop:step]` is a slice of a `string` or an array `x`, or of a [[reference]] to one. Each of
`start`, `stop`, and `step` may be omitted, and `:step` may be omitted with its colon.

```firescript valid
s: string = "hello";
a: string = s[1:3];     // "el"
b: string = s[2:];      // "llo"
c: string = s[:-1];     // "hell"
d: string = s[::-1];    // "olleh"
e: string = s[::2];     // "hlo"
```

#### Static semantics

r[type.slice.2]
A slice of a `string` has type `&string`. A slice of an array of `T` has type `&T[]`, and
`&mut x[start:stop:step]` has type `&mut T[]`. A slice is a view of the elements it selects, not a [[copy]],
and it is [[reference-carrying]].

r[type.slice.3]
A slice of a `string` used where a [[value]] is expected is [[copy|copied]], so the result does not share
storage with `x`. A slice of an array is copied with `copy()` ([[value.copy.19]]).

```firescript valid
xs: int32[] = [1, 2, 3, 4];
middle: int32[] = xs[1:3].copy();
```

#### Dynamic semantics

r[type.slice.4]
Let `n` be the length of `x`. An omitted `step` is 1. A negative `start` or `stop` designates the
position `start + n` or `stop + n`.

r[type.slice.5]
If `step` is positive, an omitted `start` is 0 and an omitted `stop` is `n`; an explicit `start` and
`stop` must each be from 0 to `n`. The slice selects the positions `start`, `start + step`, `start +
2*step`, and so on, while they are less than `stop`.

r[type.slice.6]
If `step` is negative, an omitted `start` is `n - 1` and an omitted `stop` is the position before 0; an
explicit `start` and `stop` must each be from 0 to `n - 1`. The slice selects the positions `start`,
`start + step`, and so on, while they are greater than `stop`.

r[type.slice.7]
A `start` or `stop` that violates [[type.slice.5]] or [[type.slice.6]] throws ([[err.op.6]]), and a
`step` of zero throws ([[err.op.9]]).

#### Legality

r[type.slice.8]
A constant `step` of zero MUST be rejected at compile time (FS-TYPE-0009).

```firescript invalid FS-TYPE-0009
s: string = "hello";
t: string = s[::0];
```

r[type.slice.9]
A slice MUST NOT be assigned to (FS-TYPE-0010).

```firescript invalid FS-TYPE-0010
a: int32[4] = [1, 2, 3, 4];
a[1:3] = [9, 9];
```

#### Notes

With a negative `step`, a negative `stop` of `-1` designates the last position, not "before the first",
as in Python: `s[::-1]` reverses a string, and `s[n-1:-1:-1]` is empty. A view of a `string` is
read-only. Two disjoint mutable views of one array cannot be live together, because the array is one
[[value]] for [[value.excl.1]].

## 3.9 References and unsized arrays

#### Static semantics

r[type.ref.1]
`&T` is the type of a [[shared reference]] to a [[value]] of type `T`, and `&mut T` is the type of a
[[mutable reference]] to one. `&T[]` and `&mut T[]` refer to the elements of an array of any size, or
to a slice.

#### Legality

r[type.ref.2]
The target of a [[reference]] type MUST NOT itself be a [[reference]] type (FS-TYPE-0011).

```firescript invalid FS-TYPE-0011
fn f(x: &&int32) -> void { }
```

## 3.10 Generics

#### Syntax

r[type.gen.1]
A function, class, interface, or enum may declare type parameters in angle brackets after its name. A
type parameter may have bounds: `T: A + B`, where each [[bound]] is an interface.

```firescript valid
fn largest<T: Comparable>(a: &T, b: &T) -> T {
    if (a > b) {
        return a;
    }
    return b;
}
```

#### Static semantics

r[type.gen.2]
Giving type arguments to a generic function or type produces an
[[instantiation]]. Each [[instantiation]] is a distinct type, and there is no subtyping between
[[instantiation|instantiations]]: an `ArrayList<Dog>` is unrelated to an `ArrayList<Animal>`.

r[type.gen.3]
Type arguments are written explicitly (`largest<float32>(a, b)`) or inferred from the arguments and from
the [[expected type]]. In this draft the type parameters are types only; there are no constant parameters.

r[type.gen.5]
Whether a type argument may be [[copy|copied]], is [[move-only]], needs a [[drop hook]] to run, or
fits a literal is checked for each [[instantiation]], not once at the definition.

#### Legality

r[type.gen.6]
A type argument MUST satisfy every [[bound]] of its parameter, that is, it MUST implement each
interface (FS-TYPE-0012).

```firescript invalid FS-TYPE-0012
class Doc { }
x: Doc = largest(Doc(), Doc());
```

r[type.gen.7]
A [[bound]] MUST be an interface (FS-TYPE-0013).

```firescript invalid FS-TYPE-0013
fn f<T: string>(x: T) -> void { }
```

r[type.gen.8]
A generic MUST be given the number of type arguments it declares (FS-TYPE-0014).

```firescript invalid FS-TYPE-0014
x: ArrayList<int32, int32> = ArrayList();
```

r[type.gen.9]
A type argument that cannot be inferred MUST be written explicitly (FS-TYPE-0015).

```firescript invalid FS-TYPE-0015
fn make<T>() -> T { ... }
x: int32 = make();
```

r[type.gen.10]
A program MUST NOT require an unbounded number of [[instantiation|instantiations]] (FS-TYPE-0016).

```firescript invalid FS-TYPE-0016
fn f<T>(x: T) -> void { f<ArrayList<T>>(ArrayList()); }
```

r[type.gen.11]
An operator or method call on a [[value]] of a type parameter MUST be provided by a [[bound]]
(FS-TYPE-0017).

```firescript invalid FS-TYPE-0017
fn add<T>(a: T, b: T) -> T { return a + b; }
```

## 3.11 Function types, `void`, `never`, and absence

#### Syntax

r[type.fn.1]
`fn(T1, T2) -> R` is a function type. It denotes the function interface with those parameter types and
that return type, without declaring a name for it.

```firescript valid
fn apply(f: fn(int32) -> int32, x: int32) -> int32 { return f(x); }
```

#### Static semantics

r[type.void.1]
`void` is a return-type marker. A function interface or function type may return `void`, and a function
whose return type is `void` returns no [[value]].

r[type.never.1]
`never` is a return-type marker for a function that does not return to its caller: it ends the program,
throws, or runs for ever. A call of it produces no [[value]].

```firescript valid
fn fail(message: &string) -> never {
    println(message);
    exit(1);
}
```

r[type.never.2]
A branch of `a if c else b`, or an arm of a `match`, that is a call of a function whose return type is
`never` does not take part in determining the type of the whole expression.

```firescript valid
port: int32 = given if given > 0 else fail("no port");
```

r[type.void.2]
`Void` is a class of the core library with no fields, made with `Void()`. A generic type that needs
"nothing" uses it, as in `Result<Void, E>`.

r[type.null.1]
There is no `null` and no nullable type. A [[value]] that may be absent has type `Option<T>`
(chapter 11).

#### Legality

r[type.void.3]
`void` and `never` MUST NOT be the type of a [[binding]], a field, a parameter, or an array element, or a
type argument (FS-TYPE-0018).

```firescript invalid FS-TYPE-0018
x: void = 1;
```

## 3.12 Implicit conversions

#### Static semantics

r[type.conv.1]
The implicit conversions are exactly the following, and no others: the widening conversions of
[[type.widen.1]]; a [[reference]] to a class to a [[reference]] to a base class of it; a [[reference]]
to a type to a [[reference]] to an interface that the type implements; a [[mutable reference]] to a
[[shared reference]]; a [[reference]] to `T[N]` to a [[reference]] to `T[]`; and a function or lambda
to a function interface whose signature it matches ([[decl.fi.3]]).

r[type.conv.2]
An implicit conversion is applied wherever a [[value]] of type `S` is used where a type `T` is expected
and `S` converts to `T`: in an initializer, an assignment, an argument, a `return`, an array element,
and an operand ([[type.widen.1]]).

#### Dynamic semantics

r[type.conv.3]
A [[reference]] conversion refers to the same object, and a [[widening conversion]] preserves the
mathematical [[value]] ([[type.widen.3]]).

#### Legality

r[type.conv.4]
A [[value]] MUST NOT be converted implicitly to a type it does not convert to under [[type.conv.1]]
(FS-TYPE-0019).

```firescript invalid FS-TYPE-0019
n: int32 = 5;
f: float64 = n;
```

```firescript invalid FS-TYPE-0019
big: int64 = 5;
small: int32 = big;
```
