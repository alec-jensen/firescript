# Classes & Inheritance

> Status: Classes are [IMPLEMENTED] — fields, methods, constructors, static methods, single inheritance, and generic classes all work in the current compiler. Sections describing planned semantics are marked as such. Interfaces have [their own page](interfaces.md). See [Memory Management](./memory_management.md) and the [Glossary](../glossary.md#memory-management-terms) for authoritative lifetime terminology.

## Object-Oriented Programming in firescript

firescript's class system is designed to provide a clean, intuitive approach to object-oriented programming with features like single inheritance, constructors, and both instance and static methods.

## Ownership & Lifetime

Every class can be copied unless it is `unique` or holds a move-only value; how it is copied and stored is derived from its fields, never declared (see [Memory Management](memory_management.md#1-value-kinds)). Instances participate in the deterministic ownership model:

- Construction produces a new owned instance. Binding the result to a variable creates that variable as the initial owner.
- Passing a named instance to a by-value parameter copies it (`move x` hands it over instead).
- Borrow syntax (`&Person`, `&mut Person`) gives access to an instance without copying or moving it.
- Fields that are owned types are dropped in reverse order of their construction when the containing object is dropped.
- A `drop(&mut this)` hook acts as a destructor [IMPLEMENTED]. It runs exactly once, at the inserted drop point (see [hooks](#unique-classes-and-the-copy-drop-hooks-implemented)).
- `person.copy()` returns an independent deep copy of any class that is not move-only (see "Explicit copy" below).
- Inheritance does not change ownership: moving a `Student` moves its base `Person` subobject as part of the same operation.
- Borrowed references cannot escape beyond the lifetime of the owning instance; the compiler enforces non-escaping borrows.

Receiver convention: every instance method must declare its receiver explicitly, and every constructor must declare `&mut this`. Omitting the receiver is a compile error. firescript distinguishes three receiver forms:

- **`&this`** — read-only borrow. The method may read fields but cannot assign to them. Use this for query/observer methods.
- **`&mut this`** — mutable borrow. The method may read and write fields without consuming the instance. Use this for constructors and any method that modifies state.
- **`this`** (owning) [PLANNED] — the method takes ownership of the instance and consumes it. Use this only when the instance will be destroyed or irreversibly transferred. Consuming receivers are not supported yet: `owned this` or a plain `this` receiver on an ordinary method is a compile error.

The compiler enforces this: assigning to `this.field` inside a `&this` method is a compile error, and `this` itself can never be assigned (`this = ...` is an error; assign to its fields instead).

Any type can be borrowed, including primitives (`&mut x: int32`) and classes made only of primitives [IMPLEMENTED].

### Example: Deterministic Drop Ordering

```firescript
import @firescript/std.io.println;

unique class Guard {
    public name: string;
    fn drop(&mut this) { println("drop " + this.name); }
}

fn work() -> void {
    a: Guard = Guard("a");
    b: Guard = Guard("b");
    println("working");
}

work();   // prints "working", then "drop b", then "drop a"
```

### Takeaways

- Instances behave like other values: assignment copies, `move` invalidates the source, borrows do neither.
- Destruction is deterministic: at the end of the scope, in reverse declaration order.
- Inheritance does not introduce implicit sharing or reference counting.

## Naming Rules for Classes

Class names follow the same lexer rule as all other identifiers (see [Variables — Naming Rules](variables.md#naming-rules)): they must start with a letter or underscore and may contain letters, digits, and underscores.

By convention, class names use **PascalCase** (e.g., `Person`, `HttpClient`, `Vec2`). This is a convention only — the compiler does not enforce it.

Class field and method names follow the exact same rules as variable names.

## Defining a Class

A class in firescript is defined using the `class` keyword, followed by the class name and a block containing fields and methods:

```firescript
import @firescript/std.io.println;

class Person {
    // Fields (instance variables). Members are private unless marked, so this
    // example marks everything it uses from outside the class `public`.
    public name: string;
    public age: int32;
    public isEmployed: bool;

    // Constructor: 'this' refers to the instance being created.
    // Constructors mutate fields, so they take '&mut this'.
    public fn Person(&mut this, name: string, age: int32, isEmployed: bool) {
        this.name = name;
        this.age = age;
        this.isEmployed = isEmployed;
    }

    // Instance method
    // Non-mutating: read-only borrow receiver
    public fn describe(&this) -> string {
        return this.name + " is " + (this.age as string);
    }

    // Mutating via mutable borrow (does not consume the instance)
    public fn celebrate(&mut this) -> void {
        this.age = this.age + 1;
        println(this.name + " is now " + (this.age as string) + " years old!");
    }

    // Static method (belongs to the class, not instances)
    public static fn species() -> string {
        return "Homo sapiens";
    }
}
```

### Fields

Fields declare the data that each instance of a class will contain. Each field must have a type:

```firescript
class Rectangle {
    public width: float32;
    public height: float32;
    public color: string;
}
```

Fields can be nullable or const (`const` class fields are [PLANNED]; they do not parse yet):

```firescript
class Configuration {
    const APP_NAME: string;   // Constant field
    public lastUser: string?; // Can be null
}
```

### Member Visibility [IMPLEMENTED]

A class member (field, method, static method or constructor) is **private unless you mark it**. Write
one of `public`, `private` or `protected` before the member; a member takes at most one of them
(`FS-DECL-0002`). `internal` is [PLANNED].

```firescript
class Account {
    private balance: int32;       // same as writing nothing
    protected owner: string;      // this class and classes derived from it
    public id: int32;             // everywhere the class is visible

    public fn Account(&mut this, id: int32, owner: string) {
        this.balance = 0;
        this.owner = owner;
        this.id = id;
    }

    private fn audit(&this) -> int32 {   // only inside Account
        return this.balance;
    }

    public fn deposit(&mut this, amount: int32) -> void {
        this.balance = this.balance + amount;
        this.audit();
    }
}
```

- **private**: usable only in the body of the declaring class, on any instance of it.
- **protected**: usable in the declaring class and in the bodies of classes derived from it. In a
  derived class an instance member is reachable only through an expression whose type is that
  derived class (or a subclass of it): `this.owner` and a parameter of the derived type work, a
  parameter of the base type does not. A protected static method is callable in any derived class.
- **public**: usable wherever the class can be named.
- Inheritance does not change visibility: a private member of a base class stays private to it and is
  unusable in a derived class (use `protected` for that).
- A use that the visibility does not permit (a field read or write, a method call, a static call or a
  constructor call) is a compile error, `FS-DECL-0004`. This holds for classes in the same file and
  for imported ones, generic or not.
- Interface method prototypes are implicitly public. A class with no constructor still gets the
  implicit constructor over all its fields, which is callable from anywhere.

### Constructors

Constructors are special methods that initialize a new instance of a class. They take a receiver as their first parameter, which refers to the instance being created. Because constructors assign fields, the receiver is `&mut this`.

```firescript
class Point {
    public x: float32;
    public y: float32;

    // Basic constructor
    public fn Point(&mut this, x: float32, y: float32) {
        this.x = x;
        this.y = y;
    }
}
```

#### Implicit constructors [IMPLEMENTED]

A class that declares no constructor gets an implicit one that takes every field in declaration order. It is called without `new`:

```firescript
class Pt {
    public x: int32;
    public y: int32;
}

p: Pt = Pt(1, 2);   // p.x == 1, p.y == 2
```

`new Pt(...)` requires a declared constructor; on a class without one it is an error (`No constructor defined for type 'Pt'`).

Default parameter values (e.g., `x: float32 = 0.0`) are [PLANNED] and not yet supported.

### Instance Methods

Instance methods are functions that belong to an instance of a class. They always take a receiver (`&this` or `&mut this`) as their first parameter:

```firescript
class Circle {
    public radius: float32;

    public fn Circle(&mut this, radius: float32) {
        this.radius = radius;
    }

    // Instance methods
    // Non-mutating
    public fn getArea(&this) -> float32 {
        return 3.14159f32 * this.radius * this.radius;
    }

    public fn getCircumference(&this) -> float32 {
        return 2.0f32 * 3.14159f32 * this.radius;
    }

    // Mutating via mutable borrow
    public fn scale(&mut this, factor: float32) -> void {
        this.radius = this.radius * factor;
    }
}
```

### Static Methods

Static methods belong to the class itself rather than any instance. They don't take a `this` parameter:

```firescript
class MathUtils {
    // Static methods
    public static fn max(a: int8, b: int8) -> int8 {
        if (a > b) {
            return a;
        } else {
            return b;
        }
    }

    public static fn average(a: float32, b: float32) -> float32 {
        return (a + b) / 2.0;
    }
}
```

## Creating and Using Objects

Once a class is defined, you can create instances (objects) of that class:

```firescript
// Creating objects ('new' is optional)
alice: Person = Person("Alice", 30, true);
bob: Person = new Person("Bob", 25, false);

// Using instance methods
println(alice.describe());
alice.celebrate();

// Using static methods
speciesName: string = Person.species();
```

## Inheritance

Inheritance allows a class to inherit fields and methods from another class. firescript supports single inheritance using the `from` keyword:

### `super` Attribute

The `super` attribute is an alias for the parent class and functions like super in other languages. It allows you to call the parent class's constructor from the child class (`this.super(...)`).
The main difference of `super` in firescript is that it is an attribute of the instance (`this.super`). Calling a parent's *method* implementation through `this.super.method(...)` is [PLANNED] and not yet supported.

```firescript
class Student from Person {
    public school: string;

    public fn Student(&mut this, name: string, age: int32, school: string) {
        this.super(name, age, false);  // Call parent constructor
        this.school = school;
    }

    // Override parent method
    public fn describe(&this) -> string {
        return this.name + " is " + (this.age as string) + " at " + this.school;
    }
}

s: Student = new Student("Jane", 18, "State University");
println(s.describe());  // Uses Student's describe
println(s.name);        // Inherited field
```

### Method Overriding

Child classes can override methods from the parent class by redefining them:

```firescript
class Shape {
    public color: string;

    public fn Shape(&mut this, color: string) {
        this.color = color;
    }

    public fn describe(&this) -> string {
        return "A " + this.color + " shape";
    }
}

class Square from Shape {
    public side: float32;

    public fn Square(&mut this, side: float32, color: string) {
        this.super(color);
        this.side = side;
    }

    // Override the parent's describe method
    public fn describe(&this) -> string {
        return "A " + this.color + " square with side " + (this.side as string);
    }
}
```

Calling the overridden parent implementation (`this.super.describe()`) is [PLANNED] and not yet supported.

## Polymorphism [PLANNED]

Polymorphism will allow objects of different classes in the same inheritance hierarchy to be treated as objects of a common superclass. This is not yet implemented:

```firescript
// Future syntax
people: Person[] = [
    Person("Alice", 25, false),
    Student("Bob", 20, "State University")
];

i: uint8 = 0;
while (i < people.length()) {
    println(people[i].describe());
    i = i + 1;
}
```

## Generic Classes

Classes support one or more type parameters declared with angle-bracket syntax. The compiler monomorphizes each unique instantiation automatically.

```firescript
class Pair<T, U> {
    public first: T;
    public second: U;

    public fn Pair(&mut this, first: T, second: U) {
        this.first = first;
        this.second = second;
    }
}

// Usage
p: Pair<int32, string> = Pair<int32, string>(42, "hello");
println(p.first);   // 42
println(p.second);  // hello
```

Each instantiation is judged on its own: `Pair<int32, int32>` holds only primitives and is plain data, `Pair<int32, string>` is not (as a local, parameter or return value it is still stored inline; see [Storage](#class-storage-implemented)). `@firescript/std.types` provides ready-made `Pair<T, U>` and `Option<T>` types (see [Standard Library — Types](std/types.md)).

## Plain-data classes [IMPLEMENTED]

A class whose fields (inherited ones included) are all primitives or plain-data classes, that
defines no `copy` or `drop` hook and is not `unique`, is *plain data*: it is stored inline and
copied bitwise, and nothing is dropped. No annotation is needed (the former `copyable class`
modifier was removed and is now an error). A class used as a nullable type (`Point?`, or
`Option<Point>`) is not plain data, whatever its fields.

```firescript
class Point {
    public x: float32;
    public y: float32;

    public fn Point(&mut this, x: float32, y: float32) {
        this.x = x;
        this.y = y;
    }
}
```

`Point` values copy bitwise; methods with `&mut this` and `&mut` parameters change the original.

## Class storage [IMPLEMENTED]

A class value used as a local variable, a by-value parameter or a return value is stored inline, in a
stack slot, whatever its fields: passing it by value hands the callee the caller's slot, returning it
writes it straight into the caller's slot, and a copy, a move and a drop work in place, so none of
these allocates the object on the heap. A nullable local, parameter or return value (`Doc?`) keeps a
presence flag next to the inline value.

A class-typed field is embedded in its parent: the parent's memory holds the field's value
itself (nested classes, a generic class's `T` field holding a class, and fields inherited from a base
class alike), so constructing, copying and dropping such an object allocates nothing per field.
Reading a field names the value in place: `o.inner.bump()` (a `&mut this` method) and
`o.a.b.x = 1` change `o`, while `v: Inner = o.inner;` copies. Assigning a class-typed field drops
its old value first; copying the parent copies each embedded value through its own copy (or its
`copy` hook), and dropping the parent runs its `drop` hook and then drops each embedded value. An
embedded field has a presence flag, which is how a `C?` field holds `null`.

Array and `ArrayList` elements are stored inline as well: an array of `Doc` (and the buffer of an
`ArrayList<Doc>`, `HashMap<K, Doc>` or `Set`) holds the values one after another in one allocation,
each with a presence flag. `docs[i].bump()` changes the element in place, `d: Doc = docs[i];` copies
it, assigning `docs[i]` drops the element it replaces, copying the array copies each element, and
dropping it drops each element once, in index order; a growing list moves its elements without
running their `copy` or `drop` hooks. A generator holds a by-value class argument and its class
locals in its frame and yields class values without allocating.

A module-level class variable is stored in place too, in the program's global data: initialising,
assigning and dropping it allocates nothing for the object, and `g.bump()` changes it in place.

A class value held in an enum payload is still a pointer to a heap object of its own; storing it
inline there is [PLANNED].

A class cannot contain itself, directly or through other classes, a nullable field (`next: Node?`,
`Option<Node>`) or its base class: that is the compile error `FS-DECL-0053`. A class may hold an
array or an `ArrayList` of itself (`children: Node[]`); `Box<T>` is [PLANNED].

```firescript
class Node {
    value: int32;
    next: Node?;   // error FS-DECL-0053: Node contains itself
}
```

## `unique` Classes and the `copy` / `drop` Hooks [IMPLEMENTED]

A `unique` class is move-only: it is never copied, and using it where a copy would be made is
`FS-VAL-0001` (write `move`). A `copy` hook is used by both `x.copy()` and the implicit copies made
by `a = b`, by-value arguments and by-value reads of fields, elements and payloads (see
[memory management](memory_management.md#5c-assignment-copies-implemented)). A `drop` hook runs when
a value is dropped.

```firescript
unique class File {          // move-only; inherited by subclasses
    public handle: int64;
    fn drop(&mut this) { }   // run by the language when a File is dropped
}

class Doc {
    public title: string;
    fn copy(&this) -> Doc { return Doc(this.title); }   // replaces the derived field-wise copy
}
```

- `fn copy(&this) -> Self` (the return type is the class itself) is what `x.copy()` calls. It
  replaces the derived field-wise copy entirely, also when the class is a field of another class
  that is copied. It belongs to the class that declares it (a subclass does not inherit it, and a
  base class's hook is not used for the base part of a subclass value).
  `fn drop(&mut this)` returns nothing, is written without `->`, and is called only by the
  language: `x.drop()` is `FS-VAL-0014`. A method named `copy` or `drop` with any other receiver,
  parameters or return type is `FS-VAL-0016` / `FS-VAL-0015`.
- A `drop` hook runs exactly once per owned value, at the existing drop points, before the class's
  own fields are dropped (so it can still read them); then the base class part is dropped the same
  way (derived hook, derived fields, base hook, base fields). A class with a `drop` hook is
  never plain data, so its values are always dropped.
- A hook takes no visibility modifier (`FS-DECL-0005`) and is not subject to the private-by-default
  rule.
- A class that defines a `drop` hook must be declared `unique` or define a `copy` hook (`FS-VAL-0011`);
  a `unique` class, declared or inherited from a `unique` base, cannot define a `copy` hook
  (`FS-VAL-0012`). `unique` applies to classes only (`FS-DECL-0003`), and `unique` is a reserved word.
- The compiler derives three internal facts per type (plain data, needs a destructor, move-only)
  in `firescript/ownership_kind.py`; copies, drops, borrow checks and the storage of a class use them.
  See `docs/internal/language_model_redesign.md` section 1.

### Explicit copy: `x.copy()` [IMPLEMENTED]

`x.copy()` is built in for every type that is not move-only (primitives, `string`, arrays, classes, enums and
generic instances such as `ArrayList<T>`) and returns an independent deep copy: the copy and the
original share no storage, so changing one never shows through the other.

```firescript
a: string = "hi";
b: string = a.copy();
xs: int32[] = [1, 2, 3];
ys: int32[] = xs.copy();
ys[0] = 99;              // xs[0] is still 1
```

- A class without a `copy` hook is copied field by field, each field (and the base class part)
  through its own copy; a class with a hook gets the hook's result.
- An enum copy copies the active variant's payload fields; an array copy copies each element.
- `x.copy()` on a move-only type (a `unique` class, a class with a move-only field, an array of
  one, an enum with a move-only payload) is `FS-VAL-0001`: `'T' cannot be copied; use move`.
- Arrays do not record their length at run time, so the length of the copy must be known: the
  receiver array's own length, or an `@owns_elements` buffer's length field (`ArrayList`). `x.copy()`
  on a class with a plain array field is a compile error (`FS-SEM-0001`, "no recorded length").
  `HashMap` and `Set` cannot be copied for the same reason.
- `x.copy()` on a value of a type parameter `T` is still `FS-TYPE-0017` (it needs a bound); copying in
  generic code comes with implicit copies.
- The method `.clone()` never existed (it was reserved and never implemented); the explicit copy is
  `.copy()`.

## Interfaces [IMPLEMENTED]

A class lists the interfaces it provides with `implements`, marking each implementing method
`public override`. Generic code asks for them with bounds (`T: A + B`), `implements` lists and
methods can be conditional (`where`), and `Equatable` and `Hashable` are built in. All of this is on
the [Interfaces](interfaces.md) page. Using an interface as a type is [PLANNED].

`override` on a method that overrides a base-class method is not required by the compiler yet.

## Planned Class Features (Not Yet Implemented)

The following features are planned for future versions of firescript:

### Abstract Classes and Methods

```firescript
// Future syntax
abstract class Animal {
    public species: string;

    public fn Animal(&this, &species: string) {
        this.species = species;
    }

    // Abstract method - no implementation
    abstract fn makeSound(&this) -> string;

    // Regular method with implementation
    public fn getSpecies(&this) -> string { // non-mutating borrow
        return this.species;
    }
}

class Cat from Animal {
    // Must implement abstract methods
    public fn makeSound(&this) -> string { // non-mutating
        return "Meow";
    }
}
```

## Best Practices for Class Design

1. **Single Responsibility Principle**: Each class should have only one reason to change.\
2. **Favor Composition Over Inheritance**: Use object composition rather than complex inheritance hierarchies.
3. **Keep Inheritance Hierarchies Shallow**: Deep inheritance can lead to complexity.
4. **Use Descriptive Names**: Class names should be nouns, method names should be verbs.

## Implementation Status

Classes in firescript in the current compiler:

- [IMPLEMENTED] Class definitions
- [IMPLEMENTED] Instance fields and methods (`&this` / `&mut this` receivers)
- [IMPLEMENTED] Constructors (with `this.super(...)` chaining)
- [IMPLEMENTED] Static methods
- [IMPLEMENTED] Single inheritance (including multi-level)
- [IMPLEMENTED] Method overriding
- [IMPLEMENTED] Generic classes
- [IMPLEMENTED] Plain-data classes stored inline (derived from the fields, no modifier)
- [IMPLEMENTED] Every class value stored inline as a local, by-value parameter, return value or class field, array or buffer element, generator frame value and module-level variable (enum payloads [PLANNED])
- [IMPLEMENTED] A class containing itself is `FS-DECL-0053`
- [PLANNED] Calling parent methods via `this.super.method(...)`
- [PLANNED] Polymorphism
- [IMPLEMENTED] [Interfaces](interfaces.md) with static dispatch, including the built-in `Equatable` and `Hashable`
- [PLANNED] Interfaces used as types
- [IMPLEMENTED] Member visibility (`public` / `private` / `protected`)
- [PLANNED] `internal` (module-level) member visibility
- [PLANNED] Abstract classes
- [IMPLEMENTED] `unique` classes and `copy` / `drop` hooks
- [PLANNED] Default parameter values
