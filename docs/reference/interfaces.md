# Interfaces

> Status: Interface declarations, conformance checking, generic bounds, conditional conformance,
> method-level `where` clauses and the built-in `Equatable` and `Hashable` are [IMPLEMENTED], with
> static dispatch only. Using an interface as a type is [PLANNED].

An interface is a list of method prototypes. A class says which interfaces it provides with
`implements`, and generic code asks for them with bounds. Every call made through a bound is compiled
to a direct call on the concrete type.

```firescript
import @firescript/std.io.println;

interface Named {
    fn name(&this) -> string;
}

class Dog implements Named {
    public fn Dog(&mut this) { }
    public override fn name(&this) -> string { return "Rex"; }
}

fn greet<T: Named>(&x: T) -> string {
    return "Hello, " + x.name();
}

println(greet(Dog()));   // Hello, Rex
```

## Declaring an interface [IMPLEMENTED]

```firescript
interface Shape<T> {
    fn area(&this) -> T;
    fn merge(&this, &other: Self) -> Self;
}
```

- A prototype ends in `;`. A body is the compile error `FS-DECL-0034`; there are no default methods.
- An interface has no fields, `static` methods or constructors (`FS-DECL-0035`).
- Interface methods are public without being marked.
- `Self` stands for the implementing type.
- An interface may have type parameters, and may be empty.

`interface`, `implements`, `override`, `where`, `public`, `private` and `protected` are reserved
words, and `Self` is a reserved type name. `Equatable` and `Hashable` are reserved too.

## Extending interfaces with `from` [IMPLEMENTED]

`from` lists the interfaces an interface builds on. A class that implements the new interface must
provide their methods as well, and a bound on it gives access to all of them.

```firescript
interface Named {
    fn name(&this) -> string;
}

interface Greeter from Named {
    fn greet(&this, greeting: string) -> string;
}
```

A name in a `from` list that is not an interface is `FS-DECL-0036`.

## Implementing interfaces [IMPLEMENTED]

```firescript
interface Shape<T> {
    fn area(&this) -> T;
}

interface Labelled {
    fn label(&this) -> string;
}

class Circle implements Shape<float64>, Labelled {
    public radius: float64;

    public fn Circle(&mut this, radius: float64) { this.radius = radius; }

    public override fn area(&this) -> float64 { return 3.14159 * this.radius * this.radius; }
    public override fn label(&this) -> string { return "circle"; }
}
```

The class declares every prototype of each interface, and of the interfaces they name in `from`,
each as `public override`, with exactly the same receiver (`&this` or `&mut this`), parameter types
(including `&` and `&mut`) and return type. `Self` means the class, and an interface's type
parameters are replaced by the type arguments written in `implements`. A method inherited from a
base class may satisfy a prototype. The methods are ordinary methods and are called as such.

| Mistake | Error |
|---|---|
| A prototype has no matching method | `FS-DECL-0030` |
| Receiver, parameters, return type or visibility differ | `FS-DECL-0025` |
| The implementing method is not marked `override` | `FS-DECL-0024` |
| `override` on a method that overrides nothing | `FS-DECL-0023` |
| A name in `implements` is not an interface | `FS-DECL-0008` |

`override` is not yet required on a method that only overrides a base-class method. Enums cannot
implement interfaces [PLANNED].

## Bounds on generics: `T: A + B` [IMPLEMENTED]

A bound after a type parameter, in the angle brackets, says the interfaces every type argument must
implement. It works on free functions and on generic classes.

```firescript
interface Named {
    fn name(&this) -> string;
}

interface Comparer {
    fn same(&this, &other: Self) -> bool;
}

fn describeBoth<T: Named + Comparer>(&a: T, &b: T) -> string {
    if (a.same(b)) {
        return a.name();
    }
    return a.name() + " and " + b.name();
}

class Box<T: Named> {
    item: T;

    public fn Box(&mut this, item: T) { this.item = move item; }
    public fn label(&this) -> string { return this.item.name(); }
}
```

- Inside the generic code, a method call on a value of type `T` must come from a bound (through
  `from` too). Any other method call, including one on an unbounded `T`, is `FS-TYPE-0017`.
- A type argument, written or inferred, must implement every bound, directly, through `from` or
  through a base class. Otherwise it is `FS-TYPE-0012`. For a class this applies wherever `Box<X>`
  is named: declared types, constructor and static calls, nested type arguments.
- Bounds are never inferred. An enclosing generic that passes its own parameter on must declare the
  bound: `class Wrap<U: Named> { inner: Box<U>; }`.
- A bound may give type arguments (`T: Shape<float64>`).
- A bound that is not an interface is `FS-TYPE-0013`. On a free function a built-in type,
  `Union<...>` or a constraint alias in that position is a
  [type constraint](type_system.md#type-constraints) instead, and cannot be mixed with interfaces in
  one bound. A class type parameter takes interface bounds only.
- A generic base class (`class D<T> from Base<T>`) does not parse yet [PLANNED].

## Inline bounds and `where` clauses

The two forms mean different things:

| Form | Meaning | Allowed on |
|---|---|---|
| `<T: A + B>` | *Required*: the function or class cannot be used with a `T` that lacks the bounds | free functions, classes |
| `where T: A + B` | *Conditional*: the interfaces or the method exist only when the bounds hold | `implements` lists, methods of generic classes |

A free function cannot have a `where` clause: bound its parameters inline.

## Conditional conformance [IMPLEMENTED]

An `implements` list may end in a `where` clause, and a generic class may write several `implements`
clauses, one per condition:

```firescript
class Box<T> implements Equatable where T: Equatable
    implements Hashable where T: Hashable
{
    item: T;

    public fn Box(&mut this, item: T) { this.item = move item; }
    public override fn equals(&this, &other: Self) -> bool { return this.item == other.item; }
    public override fn hash(&this) -> int64 { return this.item.hash(); }
}
```

- An instantiation implements a clause's interfaces only if its type arguments meet the clause.
  `Box<float64>` is `Equatable`, so `==` works, but not `Hashable`, so it cannot be a `Set` element.
  Any other instantiation is still an ordinary class.
- The class declares every prototype, whatever the clause. A method that only conditional
  interfaces require exists only where the condition holds, and inside it the type parameters have
  the clause's bounds. Calling it elsewhere is `FS-TYPE-0012`.
- A method that several clauses require (`equals`, through `Equatable` and through
  `Hashable from Equatable`) takes the clause that all the others imply, so `Box.equals` needs only
  `T: Equatable`. If no clause is implied by all the others, it is a compile error.
- A class-level `where` without an `implements` list is an error.

## Method-level `where` [IMPLEMENTED]

A method of a generic class may carry its own `where` clause between its return type and its body:

```firescript
class Holder<T> {
    item: T;

    public fn Holder(&mut this, item: T) { this.item = move item; }

    public fn matches(&this, &other: T) -> bool where T: Equatable {
        return this.item == other;
    }
}
```

- `Holder<X>` itself is valid for any `X`. The method exists only where the clause holds, and inside
  it the type parameters have the clause's bounds in addition to the class's own.
- Calling it where the clause does not hold (on a value, or as `Holder<X>.name(...)` for a static
  method) is `FS-TYPE-0012`. That includes a call from generic code whose type parameter does not
  declare the bound.
- On a method that implements a prototype, the clause must follow from that `implements` list, so
  the method exists wherever the class implements the interface.
- Only the class's type parameters can be bounded. Constructors and the `copy` / `drop` hooks
  cannot have a `where` clause.

## `Equatable` [IMPLEMENTED]

`Equatable` is built into the compiler: it needs no import. It is declared as:

```firescript
interface Equatable {
    fn equals(&this, &other: Self) -> bool;
}
```

```firescript
class Point implements Equatable {
    public x: int32;
    public y: int32;
    public fn Point(&mut this, x: int32, y: int32) { this.x = x; this.y = y; }
    public override fn equals(&this, &other: Self) -> bool {
        return this.x == other.x && this.y == other.y;
    }
}

fn same<T: Equatable>(&a: T, &b: T) -> bool {
    return a == b;   // or a.equals(b)
}
```

- `a == b` on an `Equatable` class calls `a.equals(b)`, and `a != b` is its negation (it cannot be
  overridden separately). Both operands are borrowed and must have the same class.
- `==` and `!=` on a class that does not implement `Equatable` is `FS-SEM-0014`: there is no
  comparison by identity.
- On a value of a type parameter, `==` and `!=` need `T: Equatable` (`FS-TYPE-0017` otherwise).
- Two enum values are equal when they are the same variant with equal payload fields.
- On a primitive, `string` or enum, `a.equals(b)` is `a == b`, called directly or through a
  bounded `T`. It works on a variable, parameter, borrow, field, array element or call result and
  borrows both operands. The argument must have the receiver's type. A receiver that is not
  `Equatable` (an array, an enum with a non-`Equatable` payload) is `FS-TYPE-0012`. On a literal or
  variant expression (`"a".equals(s)`, `Color.Red.equals(c)`) it does not parse yet [PLANNED].
- A primitive or enum has no other methods than `equals`, `hash` (when `Hashable`), `copy` and, for
  `string`, the string methods.

## `Hashable` [IMPLEMENTED]

`Hashable` is built in as well. It extends `Equatable`, so a class that implements it provides both
`equals` and `hash`:

```firescript
interface Hashable from Equatable {
    fn hash(&this) -> int64;
}
```

```firescript
import @firescript/std.math.wrapping.{wrapping_add, wrapping_mul};

class Point implements Hashable {
    public x: int32;
    public y: int32;
    public fn Point(&mut this, x: int32, y: int32) { this.x = x; this.y = y; }
    public override fn equals(&this, &other: Self) -> bool {
        return this.x == other.x && this.y == other.y;
    }
    public override fn hash(&this) -> int64 {
        return wrapping_add(wrapping_mul(this.x.hash(), 31i64), this.y.hash());
    }
}
```

- Equal values must have equal hashes, and a hash must depend on the value alone: no per-run seeds.
  The compiler does not check this; a `hash` that breaks it makes `HashMap` and `Set` miss entries.
  A hash may be any `int64`, negative ones included.
- Integer arithmetic traps on overflow, so combine field hashes with `wrapping_add` and
  `wrapping_mul` from `@firescript/std.math.wrapping`.
- `x.hash()` works on a value of a built-in `Hashable` type or a `Hashable` enum held in a variable,
  parameter, field or call result, and through a `T: Hashable` bound. On a literal or variant
  expression (`"a".hash()`, `Color.Red.hash()`) it does not parse yet [PLANNED].

## Which types implement them

| Type | `Equatable` | `Hashable` |
|---|---|---|
| Integers, `bool`, `char`, `string` | yes | yes |
| `float32`, `float64`, `float128` | yes | no |
| Enum without payloads | yes | yes |
| Enum with payloads | if every payload type is | if every payload type is |
| Class | if it `implements Equatable` or `Hashable` | if it `implements Hashable` |
| `Pair<T, U>` | if `T` and `U` are | if `T` and `U` are |
| `ArrayList<T>` | if `T` is | no |
| `Set<T>` | yes (`T` is always `Hashable`) | no |
| Arrays, `HashMap<K, V>`, `Option<T>`, `Result<T, E>` | no | no |

Using a type that does not implement one where it is required is `FS-TYPE-0012`.

## Equality of `Pair`, `ArrayList` and `Set` [IMPLEMENTED]

- [`Pair`](std/types.md): `first`, then `second`.
- [`ArrayList`](std/collections.md): the same length and equal elements in order. `contains(value)`
  also needs `T: Equatable`.
- [`Set`](std/collections.md): the same elements, whatever order they were added in.

```firescript
import @firescript/std.collections.Set;
import @firescript/std.types.Pair;
import @firescript/std.io.println;

a: Set<Pair<int32, int32>> = Set<Pair<int32, int32>>();
b: Set<Pair<int32, int32>> = Set<Pair<int32, int32>>();
a.add(Pair<int32, int32>(1, 2));
a.add(Pair<int32, int32>(3, 4));
b.add(Pair<int32, int32>(3, 4));
b.add(Pair<int32, int32>(1, 2));
println(a == b);   // true
```

`HashMap<K, V>` and `Set<T>` require `K: Hashable` and `T: Hashable`, so your own generic code that
holds one declares the bound.

## Modules

`export interface` exports an interface, and it is imported like a class
(`import shapes.{Shape, Circle};`). Conformance and bounds are checked across modules. An exported
class that names an interface its module does not export is an error.

## Not yet available [PLANNED]

- An interface as the type of a variable, parameter, field or return value (`&Interface` dynamic
  dispatch). Today it is a compile error; for an interface that uses `Self` in a parameter or return
  type it is `FS-DECL-0037` and stays one.
- `Comparable` and the numeric interfaces. Constrain numeric types with
  [type unions](type_system.md#type-constraints) instead.
- Enums implementing interfaces, and implementing interfaces for built-in types.
- `Intersection<A, B>` constraints.
