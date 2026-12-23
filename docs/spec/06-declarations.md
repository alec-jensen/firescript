# 6. Declarations and visibility

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §4 and
> §5.4–§5.8. Every open point is marked TBD; nothing here is verified until it is recorded in
> [review.json](review.json).

A declaration introduces a name. This chapter covers the declarations of functions, classes,
interfaces, enums, and variables, and the visibility of class [[member|members]]. Chapter 7 defines
what values do; chapter 9 defines modules, imports, and exports.

## 6.1 Modifiers and visibility

### Modifiers

#### Syntax

r[decl.mod.1]
A declaration may carry modifiers before its keyword or name. The modifiers are `private`,
`protected`, `internal`, `public`, `static`, `final`, `const`, `abstract`, `unique`, and `override`.
They may appear in any order.

#### Legality

r[decl.mod.2]
A modifier MUST NOT be repeated on one declaration (FS-DECL-0001).

```firescript invalid FS-DECL-0001
class Doc {
    public public title: string;
}
```

r[decl.mod.3]
A declaration MUST NOT carry more than one of `private`, `protected`, `internal`, and `public`
(FS-DECL-0002).

```firescript invalid FS-DECL-0002
class Doc {
    private public title: string;
}
```

r[decl.mod.4]
A modifier MUST NOT be applied to a kind of declaration it does not apply to (FS-DECL-0003). The
visibility modifiers apply only to [[member|members]] of a class. `static` applies to fields and
methods. `abstract` applies to classes and methods. `unique` applies to classes. `override` applies
to methods. `final` applies to classes, methods, fields, and variables. `const` applies to fields
and variables.

```firescript invalid FS-DECL-0003
public fn helper() -> void { }
```

```firescript invalid FS-DECL-0003
unique enum Color { Red, Green }
```

### Visibility

#### Syntax

r[decl.vis.1]
The visibility of a [[member]] is `private`, `protected`, `internal`, or `public`, written as a
modifier on the [[member]].

#### Static semantics

r[decl.vis.2]
A [[member]] declared without a visibility modifier is private.

r[decl.vis.3]
A private [[member]] is accessible only from the body of its own class, on any instance of that
class.

r[decl.vis.4]
A protected [[member]] is accessible from the body of its own class, and from the body of a class
derived from it, but in the derived class only through an expression whose type is that derived class
or a subclass of it.

r[decl.vis.5]
An internal [[member]] is accessible from code in the same [[module]], whether or not that code is in
a class related to the [[member]]'s class.

r[decl.vis.6]
A public [[member]] is accessible from any code that can name its class.

r[decl.vis.7]
Inheritance does not change the visibility of a [[member]]: a private [[member]] of a base class
stays private to that class and is inaccessible in a derived class, a protected one stays protected,
and a public one stays public.

r[decl.vis.8]
The `copy` and `drop` hooks carry no visibility modifier. The `copy` hook is public; the `drop` hook
cannot be called by user code ([[value.drop.13]]).

r[decl.vis.9]
Copying, moving, and dropping a class instance operate on all of its fields, whatever their
visibility.

#### Legality

r[decl.vis.10]
An access to a [[member]] MUST be permitted by the visibility of that [[member]] (FS-DECL-0004).

```firescript invalid FS-DECL-0004
class Doc {
    title: string;                       // private
    public fn Doc(&mut this, t: string) { this.title = move t; }
}
d: Doc = Doc("a");
println(d.title);
```

r[decl.vis.11]
A `copy` or `drop` hook MUST NOT carry a visibility modifier (FS-DECL-0005).

```firescript invalid FS-DECL-0005
class Doc {
    public fn drop(&mut this) { }
}
```

#### Notes

There is no `friend`. Code that needs access to the internals of a class in the same [[module]] uses
`internal`. There is no combined `protected internal`.

## 6.2 Classes

### Class declarations

#### Syntax

r[decl.class.1]
A class is declared with `class`, a name, optional type parameters, an optional `from` clause naming
one base class, any number of `implements` clauses naming interfaces, each with an optional `where`
clause ([[decl.iface.9]]), and a body of [[member|members]] in any order.

```firescript valid
class Student from Person implements Printable {
    school: string;
}
```

#### Static semantics

r[decl.class.2]
A class that names no base class derives from `Object` (chapter 11).

r[decl.class.3]
A class may be a base class unless it is declared `final`.

#### Legality

r[decl.class.4]
A class MUST NOT be its own base class, directly or through other classes (FS-DECL-0006).

```firescript invalid FS-DECL-0006
class A from B { }
class B from A { }
```

r[decl.class.5]
The class named in a `from` clause MUST be a class that is not `final` (FS-DECL-0007).

```firescript invalid FS-DECL-0007
final class Token { }
class Special from Token { }
```

r[decl.class.6]
Each type named in an `implements` clause MUST be an interface (FS-DECL-0008).

```firescript invalid FS-DECL-0008
class Doc implements Person { }
```

r[decl.class.7]
A class or an enum MUST NOT contain a [[value]] of its own type: in a field, in its base class, in the payload of
a variant, or in anything that one of these contains (FS-DECL-0053). What an `ArrayList` or a `Box` holds, and
what a [[reference]] refers to, is not contained.

```firescript invalid FS-DECL-0053
class Node {
    value: int32;
    next: Option<Node>;
}
```

```firescript valid
class Node {
    value: int32;
    next: Option<Box<Node>>;
}
```

### Fields

#### Syntax

r[decl.field.1]
A field is declared as `name: Type`, optionally followed by `= initializer`, with optional modifiers.

#### Legality

r[decl.field.2]
A field MUST NOT share its name with another field or with a method of the same class (FS-DECL-0009).

```firescript invalid FS-DECL-0009
class Doc {
    title: string;
    title: int32;
}
```

r[decl.field.3]
A field initializer MUST NOT use `this` (FS-DECL-0010).

```firescript invalid FS-DECL-0010
class Doc {
    title: string = this.defaultTitle();
}
```

r[decl.field.4]
A static [[member]] of a generic class MUST NOT use the type parameters of the class (FS-DECL-0011).

```firescript invalid FS-DECL-0011
class Cache<T> {
    static shared: T;
}
```

#### Dynamic semantics

r[decl.field.5]
A static field exists once for the whole class, shared by every [[instantiation]] of a generic class.

### Constructors

#### Syntax

r[decl.ctor.1]
A [[constructor]] is declared with `fn`, the name of its class, the receiver `&mut this`, and its
parameters, with no return type.

```firescript valid
class Person {
    name: string;
    public fn Person(&mut this, name: string) { this.name = move name; }
}
```

r[decl.ctor.2]
A derived class's [[constructor]] calls the base class [[constructor]] as `this.super(arguments)`.

#### Static semantics

r[decl.ctor.3]
A class may declare several [[constructor|constructors]]; they form an [[overload set]]
([[decl.ovl.1]]).

r[decl.ctor.4]
A class that declares no [[constructor]] has an implicit public [[constructor]] with no parameters if
every field has an initializer and its base class, if any, has an accessible [[constructor]] with no
parameters. Otherwise the class has no [[constructor]].

#### Legality

r[decl.ctor.5]
A [[constructor]] MUST be declared with the name of its class, the receiver `&mut this`, and no
return type (FS-DECL-0012).

```firescript invalid FS-DECL-0012
class Person {
    name: string;
    public fn Person(&this, name: string) { }
}
```

r[decl.ctor.6]
A class MUST NOT be instantiated unless it has an accessible [[constructor]] that accepts the
arguments (FS-DECL-0013).

```firescript invalid FS-DECL-0013
class Counter { n: int32; }
c: Counter = Counter();
```

r[decl.ctor.7]
Every field of the class that has no initializer MUST be assigned on every path through a
[[constructor]] before it finishes (FS-DECL-0014).

```firescript invalid FS-DECL-0014
class Person {
    name: string;
    age: int32;
    public fn Person(&mut this, name: string) { this.name = move name; }
}
```

r[decl.ctor.8]
Inside a [[constructor]], a field MUST NOT be read before it is assigned, and `this` MUST NOT be used
as a whole until every field of the class has been assigned (FS-DECL-0015).

```firescript invalid FS-DECL-0015
class Person {
    name: string;
    age: int32;
    public fn Person(&mut this, name: string) {
        println(this.age);
        this.name = move name;
        this.age = 0;
    }
}
```

r[decl.ctor.9]
A [[constructor]] of a derived class MUST begin with `this.super(arguments)`, unless the base class
has an accessible [[constructor]] with no parameters, in which case the call may be omitted and that
[[constructor]] runs first (FS-DECL-0016).

```firescript invalid FS-DECL-0016
class Student from Person {
    school: string;
    public fn Student(&mut this, school: string) { this.school = move school; }
}
```

r[decl.ctor.10]
`this.super(arguments)` MUST NOT appear anywhere except as the first statement of a [[constructor]]
(FS-DECL-0017).

```firescript invalid FS-DECL-0017
class Student from Person {
    public fn Student(&mut this, n: string) {
        println(n);
        this.super(n);
    }
}
```

#### Dynamic semantics

r[decl.ctor.11]
Constructing an instance runs the base class [[constructor]], then the field initializers in
declaration order, then the body of the [[constructor]].

r[decl.ctor.12]
If a [[constructor]] ends abnormally, the fields assigned so far are [[drop|dropped]] in the reverse
of their declaration order, the base class part is [[drop|dropped]] normally, and the [[drop hook]]
of the class does not run.

### Methods

#### Syntax

r[decl.method.1]
A method is declared with `fn`, a name, optional type parameters, a receiver, its parameters, and a
return type, which is `-> void` when the method returns nothing.

#### Static semantics

r[decl.method.2]
An instance method declares the receiver `&this`, `&mut this`, or `this` as its first parameter; a
static method declares no receiver. A method whose receiver is `this` consumes its instance.

r[decl.method.3]
Within an instance method, `this` designates the instance the method was called on.

#### Dynamic semantics

r[decl.method.7]
A call of a method whose receiver is `this` moves the receiver into the call: a [[place]] is
[[move|moved]] from, and a temporary is consumed. Inside the method, `this` is a [[binding]] that owns
the instance, and it is [[drop|dropped]] at the end of the method unless it was moved or returned.

#### Legality

r[decl.method.4]
An instance method MUST declare a receiver (FS-DECL-0018).

```firescript invalid FS-DECL-0018
class Person {
    name: string;
    public fn describe() -> string { return "x"; }
}
```

r[decl.method.5]
A static method MUST NOT declare a receiver (FS-DECL-0019).

```firescript invalid FS-DECL-0019
class Person {
    public static fn species(&this) -> string { return "Homo sapiens"; }
}
```

r[decl.method.6]
`this` MUST NOT be assigned to (FS-DECL-0020).

```firescript invalid FS-DECL-0020
class Person {
    public fn reset(&mut this, other: Person) { this = other; }
}
```

### Static members

#### Syntax

r[decl.static.1]
A static field or method is declared with the `static` modifier and is accessed as `ClassName.name`. A
static field is declared `const` ([[decl.var.3]]).

#### Legality

r[decl.static.2]
A static [[member]] MUST NOT be accessed through an instance (FS-DECL-0021).

```firescript invalid FS-DECL-0021
p: Person = Person("a");
s: string = p.species();
```

r[decl.static.3]
A static method MUST NOT use `this` or any instance [[member]] of its class (FS-DECL-0022).

```firescript invalid FS-DECL-0022
class Person {
    name: string;
    public static fn peek() -> string { return this.name; }
}
```

## 6.3 Inheritance, overriding, and abstract classes

### Overriding

#### Syntax

r[decl.over.1]
A method that overrides a method of a base class, or implements an interface prototype, is declared
with the `override` modifier.

```firescript valid
class Square from Shape {
    public override fn describe(&this) -> string { return "a square"; }
}
```

r[decl.over.2]
`this.super.name(arguments)` calls the implementation of the method `name` in the base class
directly, without dispatching on the actual class of the object.

#### Static semantics

r[decl.over.3]
A private [[member]] of a base class is not overridden: a method of a derived class with the same
signature is unrelated to it. A static method is never overridden.

r[decl.over.4]
Methods are overridable unless declared `final`.

#### Legality

r[decl.over.5]
A method declared `override` MUST override a method of a base class or implement an interface
prototype (FS-DECL-0023).

```firescript invalid FS-DECL-0023
class Square from Shape {
    public override fn describ(&this) -> string { return "a square"; }
}
```

r[decl.over.6]
A method that overrides a method of a base class, or implements an interface prototype, MUST be
declared `override` (FS-DECL-0024).

```firescript invalid FS-DECL-0024
class Square from Shape {
    public fn describe(&this) -> string { return "a square"; }
}
```

r[decl.over.7]
An overriding method MUST have exactly the same parameter types, return type, receiver, and
visibility as the method it overrides (FS-DECL-0025).

```firescript invalid FS-DECL-0025
class Square from Shape {
    public override fn describe(&mut this) -> string { return "a square"; }
}
```

r[decl.over.8]
A method MUST NOT override a method declared `final` (FS-DECL-0026).

```firescript invalid FS-DECL-0026
class Shape {
    public final fn describe(&this) -> string { return "a shape"; }
}
class Square from Shape {
    public override fn describe(&this) -> string { return "a square"; }
}
```

r[decl.over.9]
`this.super.name(arguments)` MUST appear only in an instance method or [[constructor]] of a derived
class (FS-DECL-0027).

```firescript invalid FS-DECL-0027
class Shape {
    public fn describe(&this) -> string { return this.super.describe(); }
}
```

#### Dynamic semantics

r[decl.over.10]
A call to an instance method selects the implementation in the most derived class of the object the
call is made on.

r[decl.over.11]
While the [[constructor]] or the [[drop hook]] of a class is running, a call on `this` selects the
implementation as if the object were an instance of that class.

### Abstract classes

#### Syntax

r[decl.abs.1]
An abstract class is declared with the `abstract` modifier. An abstract method is declared with the
`abstract` modifier and a prototype instead of a body: `abstract fn name(&this) -> Type;`.

#### Legality

r[decl.abs.2]
An abstract class MUST NOT be instantiated (FS-DECL-0028).

```firescript invalid FS-DECL-0028
abstract class Shape { }
s: Shape = Shape();
```

r[decl.abs.3]
An abstract method MUST be declared in an abstract class (FS-DECL-0029).

```firescript invalid FS-DECL-0029
class Shape {
    public abstract fn area(&this) -> float64;
}
```

r[decl.abs.4]
A class that is not abstract MUST implement every abstract method it inherits and every prototype of
every interface it implements (FS-DECL-0030).

```firescript invalid FS-DECL-0030
abstract class Shape {
    public abstract fn area(&this) -> float64;
}
class Square from Shape { }
```

r[decl.abs.5]
`abstract` MUST NOT be combined with `final` on a class (FS-DECL-0031).

```firescript invalid FS-DECL-0031
abstract final class Shape { }
```

r[decl.abs.6]
An abstract method MUST NOT be `private` or `static` (FS-DECL-0032).

```firescript invalid FS-DECL-0032
abstract class Shape {
    private abstract fn area(&this) -> float64;
}
```

r[decl.abs.7]
A [[binding]], field, array element, or by-value parameter MUST NOT have an abstract class type or an
interface type, other than a function interface type ([[type.fn.1]], [[expr.lam.5]]) (FS-DECL-0033).

```firescript invalid FS-DECL-0033
abstract class Shape { }
fn describe(s: Shape) -> string { return "x"; }
```

## 6.4 Interfaces

#### Syntax

r[decl.iface.1]
An interface is declared with `interface`, a name, optional type parameters, an optional `from` clause
naming interfaces, and a body of method prototypes: `fn name(&this, parameters) -> Type;`.

```firescript valid
interface Comparable {
    fn compare(&this, other: &Self) -> int32;
}
```

#### Static semantics

r[decl.iface.2]
The methods of an interface are public.

r[decl.iface.3]
A class that implements an interface also implements every interface that interface names in its
`from` clause.

r[decl.iface.4]
In an interface, `Self` denotes the type that implements it; in a class, `Self` denotes that class.

r[decl.iface.9]
A `where` clause after an `implements` clause bounds type parameters of the class:
`where T: A + B, U: C`. It applies to the interfaces of that `implements` clause. An
[[instantiation]] of the class implements them only if every type argument meets its bounds; any other
[[instantiation]] is a type that does not implement them.

```firescript valid
class Box<T> implements Equatable where T: Equatable implements Hashable where T: Hashable {
    item: T;
    public fn Box(&mut this, item: T) { this.item = move item; }
    public override fn equals(&this, other: &Self) -> bool { return this.item == other.item; }
    public override fn hash(&this) -> int64 { return this.item.hash(); }
}
```

r[decl.iface.10]
A method that implements prototypes only of interfaces under `where` clauses exists only in the
instantiations that meet the clause, and in its body the type parameters have the bounds of that
clause. Where several clauses require one method, the method takes the clause that all the others
imply.

r[decl.iface.13]
A method of a generic class may have a `where` clause between its return type and its body, bounding
type parameters of the class. The method exists only in the [[instantiation|instantiations]] that meet the
clause, in its body the type parameters have the bounds of the clause, and an [[instantiation]] that does not meet it
is otherwise unaffected.

```firescript valid
class Box<T> {
    item: T;
    public fn Box(&mut this, item: T) { this.item = move item; }
    public fn matches(&this, other: &T) -> bool where T: Equatable { return this.item == other; }
}
```

#### Legality

r[decl.iface.5]
A method of an interface MUST NOT have a body (FS-DECL-0034).

```firescript invalid FS-DECL-0034
interface Printable {
    fn describe(&this) -> string { return "x"; }
}
```

r[decl.iface.6]
An interface MUST NOT declare fields, static [[member|members]], or [[constructor|constructors]]
(FS-DECL-0035).

```firescript invalid FS-DECL-0035
interface Printable {
    name: string;
}
```

r[decl.iface.7]
Each type named in the `from` clause of an interface MUST be an interface (FS-DECL-0036).

```firescript invalid FS-DECL-0036
interface Printable from Person { }
```

r[decl.iface.8]
An interface that uses `Self` in a parameter type or a return type MUST NOT be used as a [[reference]]
type (FS-DECL-0037).

```firescript invalid FS-DECL-0037
fn compareTo(a: &Comparable, b: &Comparable) -> int32 { return 0; }
```

r[decl.iface.11]
A method that exists only under a `where` clause MUST NOT be called on an [[instantiation]] that does not
meet the clause (FS-DECL-0057).

```firescript invalid FS-DECL-0057
class Box<T> implements Hashable where T: Hashable {
    item: T;
    public fn Box(&mut this, item: T) { this.item = move item; }
    public override fn equals(&this, other: &Self) -> bool { return this.item == other.item; }
    public override fn hash(&this) -> int64 { return this.item.hash(); }
}
h: int64 = Box<float64>(1.0).hash();
```

r[decl.iface.12]
If several `where` clauses require one method, one of them MUST be implied by all the others
(FS-DECL-0058).

```firescript invalid FS-DECL-0058
interface Left { fn pick(&this) -> int32; }
interface Right { fn pick(&this) -> int32; }
class Both<T, U> implements Left where T: Equatable implements Right where U: Equatable {
    public override fn pick(&this) -> int32 { return 1; }
}
```

r[decl.iface.14]
A method that has a `where` clause MUST NOT be called on an [[instantiation]] that does not meet the
clause (FS-DECL-0059).

```firescript invalid FS-DECL-0059
class Plain { public fn Plain(&mut this) { } }
class Box<T> {
    item: T;
    public fn Box(&mut this, item: T) { this.item = move item; }
    public fn matches(&this, other: &T) -> bool where T: Equatable { return this.item == other; }
}
found: bool = Box<Plain>(Plain()).matches(Plain());
```

r[decl.iface.15]
The `where` clause of a method that implements a prototype MUST be implied by every `implements`
clause that requires the method, together with the bounds of the class's type parameters (FS-DECL-0060).

```firescript invalid FS-DECL-0060
interface Sized { fn size(&this) -> int64; }
class Box<T> implements Sized {
    item: T;
    public fn Box(&mut this, item: T) { this.item = move item; }
    public override fn size(&this) -> int64 where T: Hashable { return this.item.hash(); }
}
```

r[decl.iface.16]
A [[constructor]], a [[copy hook]], a [[drop hook]], and a function that is not a method MUST NOT have
a `where` clause (FS-DECL-0061).

```firescript invalid FS-DECL-0061
fn same<T>(a: &T, b: &T) -> bool where T: Equatable { return a == b; }
```

## 6.5 Enums

#### Syntax

r[decl.enum.1]
An enum is declared with `enum`, a name, optional type parameters, an optional `implements` clause,
and a body of variants separated by commas. A variant is a name, optionally followed by payload
fields in parentheses, each written `name: Type`. A `;` after the last variant introduces
[[member|members]], and is needed only if [[member|members]] follow.

```firescript valid
enum Shape {
    Circle(radius: float64),
    Rectangle(width: float64, height: float64),
    Point;
    public fn name(&this) -> string { return "shape"; }
}
```

#### Static semantics

r[decl.enum.2]
An enum is implicitly final. Its variants and their payload fields are public.

r[decl.enum.3]
The [[member|members]] of an enum may be methods, static methods, and static fields.

#### Legality

r[decl.enum.4]
The variants of an enum MUST have distinct names, and the payload fields of one variant MUST have
distinct names (FS-DECL-0038).

```firescript invalid FS-DECL-0038
enum Color { Red, Red }
```

r[decl.enum.5]
An enum MUST NOT declare instance fields or [[constructor|constructors]] (FS-DECL-0039).

```firescript invalid FS-DECL-0039
enum Color {
    Red;
    name: string;
}
```

r[decl.enum.6]
A variant MUST be constructed with exactly one argument for each of its payload fields, in
declaration order (FS-DECL-0040).

```firescript invalid FS-DECL-0040
enum Shape { Circle(radius: float64), Point }
s: Shape = Shape.Circle(1.0, 2.0);
```

#### Dynamic semantics

r[decl.enum.7]
A [[value]] of an enum is exactly one of its variants at a time, together with the payload of that
variant.

#### Notes

An ordinal or `values()` list for tag-only variants, and conversion of a variant to an integer, are
outside this draft. A payload is read only with `match` (chapter 5).

## 6.6 Functions

### Function declarations

#### Syntax

r[decl.fn.1]
A function is declared with `fn`, a name, optional type parameters, a parameter list, and a return
type, which is `-> void` when the function returns nothing. A parameter is `name: Type`,
`name: &Type`, or `name: &mut Type`.

```firescript valid
fn add(a: int32, b: int32) -> int32 {
    return a + b;
}
```

#### Static semantics

r[decl.fn.2]
Functions, classes, interfaces, and enums declared at the top level of a [[module]] are visible
throughout that [[module]], in any order.

#### Legality

r[decl.fn.3]
A function whose return type is neither `void` nor `never` MUST return a [[value]] on every path through its
body (FS-DECL-0041). A path that reaches a call of a function whose return type is `never` ends there.

```firescript invalid FS-DECL-0041
fn sign(n: int32) -> int32 {
    if (n > 0) {
        return 1;
    }
}
```

r[decl.fn.5]
A function whose return type is `never` MUST NOT contain a `return` statement, and the end of its body MUST
NOT be reachable: every path calls a function that returns `never`, throws, or loops for ever (FS-DECL-0056).

```firescript invalid FS-DECL-0056
fn fail(message: &string) -> never {
    println(message);
}
```

r[decl.fn.4]
The parameters of a function MUST have distinct names (FS-DECL-0042).

```firescript invalid FS-DECL-0042
fn add(a: int32, a: int32) -> int32 { return a; }
```

### Generators

#### Syntax

r[decl.gen.1]
A function whose return type is `generator<T>` is a generator function. `yield` followed by an
expression produces the next element of the sequence.

```firescript valid
fn countdown(n: int32) -> generator<int32> {
    while (n > 0) {
        yield n;
        n = n - 1;
    }
}
```

#### Legality

r[decl.gen.2]
`yield` MUST appear only in a generator function (FS-DECL-0043).

```firescript invalid FS-DECL-0043
fn f() -> int32 {
    yield 1;
    return 0;
}
```

r[decl.gen.3]
A generator function MUST NOT return a [[value]] (FS-DECL-0044).

```firescript invalid FS-DECL-0044
fn f() -> generator<int32> {
    return 1;
}
```

r[decl.gen.5]
A generator function MUST NOT have a parameter whose type is [[reference-carrying]] (FS-DECL-0052).

```firescript invalid FS-DECL-0052
fn evens(nums: &int32[]) -> generator<int32> { }
```

#### Dynamic semantics

r[decl.gen.4]
Calling a generator function does not run its body; the body runs as the generator is consumed.

### Overloading

#### Static semantics

r[decl.ovl.1]
Functions, methods, and [[constructor|constructors]] that have the same name in the same scope form an
[[overload set]].

r[decl.ovl.2]
A call to an [[overload set]] selects the one candidate that accepts the arguments. An unsuffixed
numeric literal accepts any type it fits, and an argument written `&mut x` accepts only a `&mut`
parameter.

#### Legality

r[decl.ovl.3]
Two declarations in an [[overload set]] MUST NOT have the same parameter types (FS-DECL-0045).

```firescript invalid FS-DECL-0045
fn f(x: int32) -> int32 { return x; }
fn f(x: int32) -> string { return "x"; }
```

r[decl.ovl.4]
A call MUST NOT be accepted by more than one declaration of an [[overload set]]; the diagnostic SHOULD
tell the user to suffix the literal or to use a typed variable (FS-DECL-0046).

```firescript invalid FS-DECL-0046
fn fun(x: int8) -> void { }
fn fun(x: int64) -> void { }
fun(1);
```

r[decl.ovl.5]
A call MUST be accepted by at least one declaration of the [[overload set]] it names (FS-DECL-0047).

```firescript invalid FS-DECL-0047
fn fun(x: int8) -> void { }
fun("text");
```

### Function interfaces and lambdas

#### Syntax

r[decl.fi.1]
A function interface is declared as `interface fn Name(parameters) -> Type;`.

```firescript valid
interface fn Callback(a: int32, b: float64) -> void;
```

r[decl.fi.3]
A function interface is an interface with exactly one prototype. A function or lambda whose signature
matches it converts to it; matching is structural, with no `implements`.

#### Notes

The syntax of a lambda and what it may capture are in chapter 4 ([[expr.lam.1]], [[expr.lam.4]]).

## 6.7 Module-level variables and the entry point

### Module-level variables

#### Syntax

r[decl.var.1]
A module-level variable is declared as `const name: Type = initializer;`.

```firescript valid
const TIMEOUT_MS: int32 = 30 * 1000;
const HOST: string = "localhost";
const PRIMES: int32[] = [2, 3, 5, 7];
```

#### Static semantics

r[decl.var.2]
A module-level variable is private to its [[module]] unless it is exported (chapter 9).

#### Legality

r[decl.var.3]
A module-level variable and a static field MUST be `const` and MUST be initialized with a constant
expression ([[expr.const.1]]) (FS-DECL-0054).

```firescript invalid FS-DECL-0054
counter: int32 = 0;
```

```firescript invalid FS-DECL-0054
const START: int64 = currentTime();
```

r[decl.var.4]
The initializer of a module-level variable or static field MUST NOT depend on the variable itself, directly
or through other constants (FS-DECL-0055). Otherwise the order of declarations, and of modules, does not matter.

```firescript invalid FS-DECL-0055
const A: int32 = B + 1;
const B: int32 = A + 1;
```

#### Notes

A program has no global state that can change: what several functions share is created in `main`, or
below it, and passed to them. So no call can change something behind a [[reference]], no code runs before
`main`, and nothing is left to clean up after it.

### The entry point

#### Syntax

r[decl.main.1]
The entry point of a program is the function `main` of the entry [[module]], declared
`fn main() -> void` with no parameters.

```firescript valid
fn main() -> void {
    println("hello");
}
```

#### Legality

r[decl.main.2]
The entry [[module]] of a program MUST declare `main` as `fn main() -> void` (FS-DECL-0050).

```firescript invalid FS-DECL-0050
fn main(n: int32) -> void { }
```

r[decl.main.3]
Only declarations MAY appear at the top level of a [[module]]; a statement
MUST NOT (FS-DECL-0051).

```firescript invalid FS-DECL-0051
println("hello");
fn main() -> void { }
```

#### Dynamic semantics

r[decl.main.4]
A program runs by calling `main`. Nothing runs before it. When `main` returns, the program ends with
status zero.

#### Notes

The exact nonzero status is documented by the implementation. Exiting with a chosen status is a
library function ([[lib.exit.1]]), not part of the language. Command-line arguments are a library concern.
