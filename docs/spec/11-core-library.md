# 11. The core library contract

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §20, with the
> bindings of §6 and the numeric decisions of §14. Every open point is marked TBD; nothing here is
> verified until it is recorded in [review.json](review.json).

The core library contract is the part of the standard library that the language itself names: the
types, interfaces, and methods that the rules of the other chapters refer to. It is part of the fls.
The rest of the standard library is not, and is versioned separately.

## 11.1 Scope and the prelude

#### Static semantics

r[lib.scope.1]
The core contract consists of the items this chapter lists. Every other library item, including
`HashMap`, `StringBuilder`, the file system, input and output, regular expressions, `std.math`, and the
standard ranges, is outside this specification.

r[lib.scope.2]
Every name of the core contract is in scope in every [[module]] without an import. This includes the
variants of `Option` and `Result`, which are in scope unqualified as `Some`, `None`, `Ok`, and `Err`.

r[lib.scope.3]
The core contract has the path `@firescript/core`, so that a core item may be named explicitly, as in
`@firescript/core.Option`.

r[lib.scope.4]
A [[module]]'s own declaration of a name that the core contract provides takes precedence over the core
item in that [[module]]. A name provided by the core contract is not visible for [[stmt.scope.4]].

## 11.2 Object

### The members of Object

#### Static semantics

r[lib.obj.1]
Every class derives from the class `Object`, and every enum has the members of `Object` as if it
derived from it. `Object` declares `toString`, `format`, `typeName`, `isInstance`, `isExactly`, and
`downcast`.

r[lib.obj.2]
`toString(&this) -> string` returns a textual form of the instance. The default returns the name of
the class of the instance. For an enum the default returns `EnumName.Variant`, followed by the payload
in parentheses, as `field=text` pairs separated by `, ` and written with each field's `toString()`,
when the variant has a payload.

r[lib.obj.3]
`format(&this, spec: string) -> string` is the hook that f-strings use for `{expression:spec}`
([[expr.fstr.4]]). The default returns `toString()` when `spec` is empty.

r[lib.obj.4]
`typeName(&this) -> string` returns the name of the class of the instance, or the name of its enum.

r[lib.obj.5]
`isInstance<T>(&this) -> bool` is true if the instance is of class `T` or of a class derived from `T`,
or if its class implements the interface `T`.

r[lib.obj.6]
`isExactly<T>(&this) -> bool` is true only if the class of the instance is exactly `T`.

r[lib.obj.7]
`downcast<T>(&this) -> Option<&T>` is `Some` of a [[reference]] to the instance if `isInstance<T>()` is
true, and `None` otherwise.

r[lib.obj.8]
`Object` has no identity and declares no equality and no hashing. A type is compared for equality and
hashed only if it implements `Equatable` and `Hashable`.

#### Legality

r[lib.obj.9]
The type argument of `isExactly` MUST NOT be an interface or an abstract class (FS-LIB-0001).

```firescript invalid FS-LIB-0001
b: bool = shape.isExactly<Drawable>();
```

#### Dynamic semantics

r[lib.obj.10]
`format` with a `spec` that is not empty, on a type that does not define it, throws
`InvalidArgumentException`.

```firescript valid
shape: Shape = Shape.Circle(2.0);
println(shape.toString());   // Shape.Circle(radius=2.0)
```

## 11.3 Core interfaces

### Equality, hashing, and ordering

#### Static semantics

r[lib.eq.1]
`Equatable` declares `fn equals(&this, &other: Self) -> bool`. It provides `==`, and `a != b` is `!a.equals(b)`.
Equality is symmetric and transitive, and reflexive except for a floating-point NaN.

r[lib.eq.2]
`Hashable from Equatable` declares `fn hash(&this) -> int64`. Equal [[value|values]] have equal hashes. A
hash is a function of the [[value]] alone: it does not differ between runs or between programs.

r[lib.eq.3]
`Comparable from Equatable` declares `fn compare(&this, &other: Self) -> int32`, which is negative,
zero, or positive as `this` is less than, equal to, or greater than `other`. It provides `<`, `<=`, `>`, and
`>=`, and its order is total. The floating-point types order by the IEEE 754 total order, so that inside
generic code a NaN sorts after every other number, while `<` on a concrete floating-point type follows
[[type.float.4]].

### Numbers

#### Static semantics

r[lib.num.1]
`Number` declares `add`, `sub`, `mul`, `div`, and `rem`, each `fn name(&this, &other: Self) -> Self`, and the
conversions of section 11.7. `Signed from Number` declares `neg(&this) -> Self` and `abs(&this) -> Self`.
`Integer from Number` declares `pow`, `bitAnd`, `bitOr`, `bitXor`, `bitNot`, `shl`, and `shr`, and the
integer operations of section 11.7. `Float from Signed` declares the floating-point operations of
section 11.7.

r[lib.num.2]
The operators map to methods: `a + b` is `a.add(b)`; `-`, `*`, `/`, and `%` are `sub`, `mul`, `div`, and
`rem`; unary `-` is `neg`; `**` is `pow`; `&`, `|`, `^`, and `~` are `bitAnd`, `bitOr`, `bitXor`, and `bitNot`;
`<<` and `>>` are `shl` and `shr`; and `==` and `<` are `equals` and `compare`.

r[lib.num.3]
Each signed integer type implements `Signed`, `Integer`, `Comparable`, and `Hashable`; each unsigned
integer type implements `Integer`, `Comparable`, and `Hashable`; each floating-point type implements
`Float`, `Comparable`, and `Hashable`. `bool` implements `Equatable` and `Hashable`, and `char` and
`string` implement `Comparable` and `Hashable`.

### Indexing and iteration

#### Static semantics

r[lib.idx.1]
`Indexable<T>` declares `length(&this) -> int64`, `at(&this, index: int64) -> &T`, and
`atMut(&mut this, index: int64) -> &mut T`. For a type that implements it, `x[i]` resolves a negative `i`
by adding `length()`, throws `IndexOutOfBoundsException` if the result is outside the bounds, and
otherwise designates `x.at(i)`, or `x.atMut(i)` where the element is assigned or borrowed mutably.

r[lib.idx.2]
`Sliceable<T>` declares `asArray(&this) -> &T[]` and `asArrayMut(&mut this) -> &mut T[]`. For a type that
implements it, `x[start:stop:step]` is `x.asArray()[start:stop:step]`, and `&mut x[start:stop:step]` uses
`asArrayMut`.

r[lib.iter.1]
`Iterator<T>` declares `next(&mut this) -> Option<T>`, which gives the next element and then `None`
for ever.

r[lib.iter.2]
`Iterable<T, I: Iterator<T>>` declares `iter(&this) -> I`. `IterableMut<T, I: Iterator<T>>` declares
`iterMut(&mut this) -> I`. `IntoIterable<T, I: Iterator<T>>` declares `intoIter(this) -> I`.

r[lib.iter.3]
A `for` clause over a plain [[place]] uses `iter`, over `&mut` and a [[place]] uses `iterMut`, and over `move`
and a [[place]], or a temporary, uses `intoIter` ([[expr.iter.2]]). Arrays, strings, slices, and
generators are iterable without these interfaces.

## 11.4 Exceptions

#### Static semantics

r[lib.exc.1]
`Exception` derives from `Object`. It is constructed as `Exception(message: string)` or
`Exception(message: string, cause: Box<Exception>)`, and has `message(&this) -> string` and
`cause(&this) -> Option<&Exception>`. Its default `toString()` is `typeName()`, a colon and a space, and
the message.

r[lib.exc.2]
The classes derived from `Exception` are: `ArithmeticException`, with the derived classes
`OverflowException` and `DivisionByZeroException`; `IndexOutOfBoundsException`;
`InvalidConversionException`; `InvalidArgumentException`; `UnwrapException`; and `ParseException`.
Each has the constructors of `Exception`.

r[lib.exc.3]
The exceptions that the language and the core throw are: `OverflowException` for [[err.op.4]];
`DivisionByZeroException` for [[err.op.5]]; `IndexOutOfBoundsException` for [[err.op.6]];
`InvalidConversionException` for [[err.op.7]]; `InvalidArgumentException` for [[err.op.9]], a negative
exponent, and a shift count out of range; and `UnwrapException` for `unwrap`. The messages are
IMPL-DEFINED.

r[lib.exc.4]
`ParseException` and `DivisionError` are used as the error of a `Result`, and are not thrown.
`DivisionError` is the enum `DivisionByZero | Overflow`.

## 11.5 Option, Result, Void, and Box

### Option and Result

#### Static semantics

r[lib.opt.1]
`Option<T>` is the enum `Some(value: T) | None`. Its methods are `isSome(&this) -> bool`,
`isNone(&this) -> bool`, `unwrap(this) -> T`, `unwrapOr(this, default: T) -> T`,
`take(&mut this) -> Option<T>`, `asRef(&this) -> Option<&T>`, `asMut(&mut this) -> Option<&mut T>`,
`map<U>(this, f: fn(T) -> U) -> Option<U>`, and `andThen<U>(this, f: fn(T) -> Option<U>) -> Option<U>`.

r[lib.res.1]
`Result<T, E>` is the enum `Ok(value: T) | Err(error: E)`. Its methods are `isOk(&this) -> bool`,
`isErr(&this) -> bool`, `unwrap(this) -> T`, `unwrapOr(this, default: T) -> T`,
`map<U>(this, f: fn(T) -> U) -> Result<U, E>`, `mapErr<F>(this, f: fn(E) -> F) -> Result<T, F>`,
`andThen<U>(this, f: fn(T) -> Result<U, E>) -> Result<U, E>`, `ok(this) -> Option<T>`, and
`err(this) -> Option<E>`.

r[lib.opt.2]
Some and None, and Ok and Err, are constructed without a type argument: the type arguments are inferred
from the [[expected type]] ([[type.gen.3]]).

```firescript valid
name: Option<string> = Some("ann");
none: Option<int32> = None();
parsed: Result<int32, ParseException> = Int32.parse("42");
```

r[lib.opt.3]
`Option<T>` and `Result<T, E>` implement `Equatable` when their type arguments do.

#### Dynamic semantics

r[lib.opt.4]
`Option.unwrap` throws `UnwrapException` on `None`. `Result.unwrap` throws `UnwrapException` on `Err`, with a
message that includes the `toString()` of the error. The other methods do not throw.

r[lib.opt.5]
`take` moves the [[value]] out of the `Option`, leaving `None`, and returns it as a `Some`; on `None` it returns
`None`. `map` and `andThen` call `f` only on `Some` or `Ok`, and `mapErr` only on `Err`.

### Void and Box

#### Static semantics

r[lib.void.1]
`Void` is a class with no fields. `Void()` makes a [[value]] of it, any two of which are equal, and its
`toString()` is `"void"`.

r[lib.box.1]
`Box<T>` owns one [[value]] of type `T`, or of a class derived from `T`, or of a type that implements the
interface `T`, and stores it indirectly. Its [[constructor]] accepts a [[value]] of any type `V` for which `&V`
converts to `&T`.

r[lib.box.2]
Member access and calls on a `Box<T>` reach the contents. `get(&this) -> &T` and
`getMut(&mut this) -> &mut T` give a [[reference]] to them, and `unbox(this) -> T` takes them out.

r[lib.box.3]
A [[shared reference]] to a `Box<T>` converts to a [[shared reference]] to `T`, and a [[mutable reference]] to a
`Box<T>` converts to a [[mutable reference]] to `T`. Such a conversion may be followed by one [[reference]]
conversion of [[type.conv.1]].

r[lib.box.4]
`Box<T>` is [[move-only]] ([[value.builtin.4]]). It implements `Equatable` when `T` does, comparing
the contents.

#### Dynamic semantics

r[lib.box.5]
`unbox` throws `InvalidConversionException` if the contents are an instance of a class derived from `T`
and not of `T` itself.

r[lib.box.6]
Dropping a `Box<T>` [[drop|drops]] the contents as an instance of their own class, including its
[[drop hook]].

## 11.6 ArrayList

#### Static semantics

r[lib.list.1]
`ArrayList<T>` is a growable sequence of elements of type `T`. It is made with `ArrayList<T>()`. Its
methods are `length(&this) -> int64`, `add(&mut this, value: T) -> void`,
`removeLast(&mut this) -> Option<T>`, `get(&this, index: int64) -> Option<&T>`,
`insert(&mut this, index: int64, value: T) -> void`, `removeAt(&mut this, index: int64) -> T`,
`clear(&mut this) -> void`,
`contains(&this, value: &T) -> bool where T: Equatable`, and the `Sliceable` methods. `contains`
returns whether some element is equal to `value`, comparing the elements where they are.

r[lib.list.2]
`ArrayList<T>` implements `Indexable<T>`, `Sliceable<T>`, `Iterable<&T, I>`, `IterableMut<&mut T, I>`,
and `IntoIterable<T, I>` for iterators `I` of its own, and implements `Equatable` when `T` does,
comparing element by element.

r[lib.list.3]
`ArrayList<T>` defines a [[copy hook]] that copies each element, so that it can be copied when `T` is not
[[move-only]], and a [[drop hook]] that [[drop|drops]] the elements, last first.

#### Dynamic semantics

r[lib.list.4]
`removeLast` returns `None` on an empty list. `get` returns `None` for an `index` outside the bounds after
a negative `index` is resolved as for indexing. `insert` accepts an `index` from 0 to `length()`, and
`removeAt` an `index` from 0 to `length() - 1`; any other `index` throws `IndexOutOfBoundsException`.

## 11.7 Primitive bindings

### Bindings and constants

#### Static semantics

r[lib.bind.1]
Each primitive type has the members this section lists, as if declared in a class attached to the type. The
classes are named `Int8`, `Int16`, `Int32`, `Int64`, `UInt8`, `UInt16`, `UInt32`, `UInt64`, `Float32`,
`Float64`, `Float128`, `Char`, `Bool`, and `String`, and their names give access to the static members. A
call of a method on a [[value]] of a primitive type has no run-time cost beyond the method itself.

r[lib.bind.2]
Each integer type has the constants `MIN`, `MAX`, and `BITS`. Each floating-point type has the
constants `NAN`, `INFINITY`, `NEG_INFINITY`, `EPSILON`, `MAX`, and `MIN_POSITIVE`. Each numeric type has
`parse(text: &string) -> Result<T, ParseException>`, where `T` is its type.

```firescript valid
largest: int32 = Int32.MAX;
parsed: Result<int32, ParseException> = Int32.parse("42");
```

### Conversions

#### Static semantics

r[lib.conv.1]
Every numeric type has `to<T: Number>(&this) -> T`, `saturatingTo<T: Number>(&this) -> T`, and, for the
integer types, `wrappingTo<T: Integer>(&this) -> T`. The target `T` is written explicitly or inferred from
the [[expected type]].

```firescript valid
a: int8 = big.to();
b: int8 = big.wrappingTo();
c: int8 = big.saturatingTo();
d: int32 = (3.9).to();
```

#### Dynamic semantics

r[lib.conv.2]
`to` converts an integer to an integer, or a floating-point number to a floating-point number, or an integer
to a floating-point number, or a floating-point number to an integer. Between integers it throws
`InvalidConversionException` if the [[value]] is not representable. Between floating-point types, and from an
integer to a floating-point type, the result is correctly rounded and `to` does not throw. From a
floating-point number to an integer it truncates toward zero and throws `InvalidConversionException` for a NaN,
an infinity, or a truncated [[value]] that is out of range.

r[lib.conv.3]
`wrappingTo` keeps the low bits of the [[value]] in the target type. `saturatingTo` gives the nearest
[[value]] of the target type, and gives 0 for a NaN.

### Integer operations

#### Static semantics

r[lib.int.1]
Each integer type has the methods `wrappingAdd`, `wrappingSub`, `wrappingMul`, `wrappingNeg`, and
`wrappingPow`, which return a plain [[value]] and keep the low bits of the exact result; `wrappingShl` and
`wrappingShr`, which mask the shift count to the width; `saturatingAdd`, `saturatingSub`, `saturatingMul`,
and `saturatingPow`, which return the nearest representable [[value]]; and `checkedAdd`, `checkedSub`,
`checkedMul`, `checkedNeg`, `checkedPow`, `checkedShl`, and `checkedShr`, which return
`Result<Self, OverflowException>`, and `checkedDiv` and `checkedRem`, which return
`Result<Self, DivisionError>`.

r[lib.int.2]
Each integer type has `floorDiv(&this, &other: Self) -> Self` and `floorMod(&this, &other: Self) -> Self`,
which round the quotient toward negative infinity, and `abs`, `min`, `max`, and `clamp`.

r[lib.int.3]
`abs` of the minimum [[value]] of a signed type throws `OverflowException`, and `floorDiv` and `floorMod`
throw as `/` and `%` do ([[err.op.5]]).

### Floating-point operations

#### Static semantics

r[lib.float.1]
Each floating-point type has `sqrt`, which is correctly rounded; `fusedMulAdd(&this, &b: Self, &c: Self) ->
Self`, which computes `this * b + c` with one rounding; `floor`, `ceil`, `round` (ties away from zero),
and `trunc`; `isNaN`, `isInfinite`, and `isFinite`; and `abs`, `min`, `max`, and `clamp`. The remaining
mathematical functions are outside the core.

### char, bool, and string

#### Static semantics

r[lib.char.1]
`Char` has `toCodePoint(&this) -> uint32` and
`Char.fromCodePoint(code_point: uint32) -> Result<char, InvalidConversionException>`, which is an error
for a surrogate or a number above U+10FFFF.

r[lib.str.1]
`String` has `isEmpty(&this) -> bool`, `toUtf8(&this) -> ArrayList<uint8>`, and
`String.fromUtf8(bytes: &uint8[]) -> Result<string, InvalidConversionException>`, which is an error for
bytes that are not valid UTF-8. Every other method of `string` is outside the core.

## 11.8 Formatting

### toString of the primitives

#### Static semantics

r[lib.fmt.1]
`toString` of an integer is its decimal form, with a leading `-` if it is negative. `toString` of a `bool` is
`true` or `false`. `toString` of a `char` or a `string` is the [[value]] itself.

r[lib.fmt.2]
`toString` of a floating-point number is `NaN`, `inf`, or `-inf` for those [[value|values]], and otherwise the
shortest decimal that reads back as the same [[value]], with `.0` added if it has no fractional part. It is
written in positional notation when its decimal exponent is from -5 to 15, and in scientific notation
`d.ddde-x` or `d.ddde+x` otherwise.

```firescript valid
println((3.14).toString());   // 3.14
println((1.0).toString());    // 1.0
println((0.00000015).toString());  // 1.5e-7
```

### Format specifications

#### Static semantics

r[lib.fmt.3]
A format specification is `[[fill]align][sign][0][width][.precision][type]`. `align` is `<`, `>`, or `^`,
and `fill` is one char that may precede it. `sign` is `+`, `-`, or a space. `0` pads a number with zeros
after its sign. `width` is a number of chars, and `precision` is the number of digits after the point for a
floating-point type and the maximum number of chars for a `string`.

r[lib.fmt.4]
`type` is one of `d`, `x`, `X`, `o`, and `b` for an integer (decimal, hexadecimal in lower and upper case,
octal, and binary); `f`, `e`, and `g` for a floating-point number (fixed, scientific, and general); and `s`
for a `string`. Numbers align right by default and strings left.

#### Dynamic semantics

r[lib.fmt.5]
`format` on a primitive type applies its specification as above. An empty specification gives
`toString()`. A specification that is not valid for the type throws `InvalidArgumentException`.

```firescript valid
println(f"{n:05}");        // 00042
println(f"{pi:.2f}");      // 3.14
println(f"{name:>8}");     // "     ann"
println(f"{255:x}");       // ff
```

## 11.9 Ending the program

#### Static semantics

r[lib.exit.1]
The function `exit(status: int32) -> void` ends the program ([[lib.exit.2]]). Its result type is
`void`; a call to it is an ordinary call statement.

**TBD:** whether `exit` is a core item, in scope in every [[module]] without an import
([[lib.scope.2]]), or a function of a standard-library module outside this specification. fsc provides
it as `@firescript/std.process.exit`.

#### Dynamic semantics

r[lib.exit.2]
A call to `exit` ends the program immediately and does not return to its caller, from any depth of
calls and loops. As for a [[fatal error]] ([[err.fatal.1]]), nothing is unwound: no `finally` block
runs, nothing is [[drop|dropped]] (the module-level variables included, unlike the end of `main`
in [[decl.main.4]]), and the call cannot be caught.

r[lib.exit.3]
The program ends with `status` as its exit status; zero means success, as when `main` returns
([[decl.main.4]]). The statuses a platform can represent, and how a `status` it cannot represent
(a negative number, or one above its range) is reduced, are IMPL-DEFINED.

```firescript valid
fn findAnswer(values: int32[]) -> void {
    for (v: int32 in values) {
        if (v == 42) {
            println("found");
            exit(0);
        }
    }
}
```

#### Notes

Because `exit` returns `void`, the compiler does not know that the code after a call is unreachable.
**TBD:** whether a call to `exit` ends control flow for the missing-return check
([[decl.fn.3]]), which needs a type for a function that never returns.

## 11.10 Pair

#### Static semantics

r[lib.pair.1]
`Pair<T, U>` is a class with the fields `first: T` and `second: U`. It is made with
`Pair<T, U>(first, second)`, and has no [[copy hook]] and no [[drop hook]].

r[lib.pair.2]
`Pair<T, U>` is [[unpackable]]. Its parts are `first` and `second`, in that order.

r[lib.pair.3]
`Pair<T, U>` implements `Equatable` when `T` and `U` do, comparing `first` and then `second`. It
implements `Hashable` when `T` and `U` do.

#### Notes

`Pair` is the only unpackable type in this draft. A type added later states its parts in its own rule, and
the rules of unpacking ([[stmt.unpack.3]]) apply to it unchanged. An unpackable type has no [[drop hook]],
so that its parts can be moved out one by one.
