# Classes & Inheritance

> Status: Classes are [IMPLEMENTED] — fields, methods, constructors, static methods, single inheritance, and generic classes all work in the current compiler. Sections describing planned semantics (e.g., custom `drop` destructors, interfaces) are marked as such. See [Memory Management](./memory_management.md) and the [Glossary](../glossary.md#memory-management-terms) for authoritative lifetime terminology.

## Object-Oriented Programming in firescript

firescript's class system is designed to provide a clean, intuitive approach to object-oriented programming with features like single inheritance, constructors, and both instance and static methods.

## Ownership & Lifetime

Classes are Owned (Non-Trivially Copyable) types unless specified otherwise. Their instances participate in the deterministic ownership model:

- Construction produces a new owned instance. Binding the result to a variable creates that variable as the initial owner.
- Passing an instance to a function parameter of owned type moves it; the caller's binding becomes invalid after the call unless the value is returned.
- Borrow syntax (`&Person`) allows read-only access to an instance without moving ownership.
- Fields that are owned types are dropped in reverse order of their construction when the containing object is dropped.
- A `drop(this)` method (planned) acts as a destructor. It runs exactly once at the inserted drop point. Compiler-inserted drops for owned values are implemented; user-defined `drop` methods are not yet.
- Cloning an instance will be explicit (`person.clone()`) if the type supports it (planned; semantics: deep vs copy-on-write TBD per type design).
- Inheritance does not change ownership: moving a `Student` moves its base `Person` subobject as part of the same operation.
- Borrowed references cannot escape beyond the lifetime of the owning instance; the compiler enforces non-escaping borrows.

Receiver convention: every instance method must declare its receiver explicitly, and every constructor must declare `&mut this`. Omitting the receiver is a compile error. firescript distinguishes three receiver forms:

- **`&this`** — read-only borrow. The method may read fields but cannot assign to them. Use this for query/observer methods.
- **`&mut this`** — mutable borrow. The method may read and write fields without consuming the instance. Use this for constructors and any method that modifies state.
- **`this`** (owning) [PLANNED] — the method takes ownership of the instance and consumes it. Use this only when the instance will be destroyed or irreversibly transferred (e.g., a `drop(this)` destructor). Consuming receivers are not supported yet: `owned this` or a plain `this` receiver on an ordinary method is a compile error.

The compiler enforces this: assigning to `this.field` inside a `&this` method is a compile error, and `this` itself can never be assigned (`this = ...` is an error; assign to its fields instead).

Borrowing applies only to Owned (Non-Trivially Copyable) types. Copyable types (`intN`, `floatN`, `bool`, `char`) are always passed and returned by value with implicit bitwise copy; using a borrow marker on copyable values is unnecessary and omitted below. Owned types include `string`, arrays, and user-defined classes. When you see `&Type` it implies the type is Owned.

### Example: Deterministic Drop Ordering

```firescript
class HandleBundle {
    log: File;
    conn: Socket;

    fn HandleBundle(&mut this, &log: File, &conn: Socket) {
        this.log = log;     // constructed first
        this.conn = conn;   // constructed second
    }

    fn drop(this) {          // planned destructor
        // Custom cleanup (optional). Fields are then dropped automatically
        // in reverse: conn then log.
    }
}

hb: HandleBundle = makeHandles(); // this would be invalid since you need to provide owned File and Socket
process(hb);  // borrows, if process declares `&hb: HandleBundle` (borrows are declared on the parameter; the call site has no `&`)
// last use of hb here -> compiler may drop immediately after
```

### Takeaways

- Instances behave like other owned values: moves invalidate the source; borrows do not.
- Destruction is deterministic; order is reverse of field construction unless overridden by explicit semantics.
- No implicit deep copies: cloning is explicit.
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
    // Fields (instance variables)
    name: string;
    age: int32;
    isEmployed: bool;

    // Constructor: 'this' refers to the instance being created.
    // Constructors mutate fields, so they take '&mut this'.
    fn Person(&mut this, name: string, age: int32, isEmployed: bool) {
        this.name = name;
        this.age = age;
        this.isEmployed = isEmployed;
    }

    // Instance method
    // Non-mutating: read-only borrow receiver
    fn describe(&this) -> string {
        return this.name + " is " + (this.age as string);
    }

    // Mutating via mutable borrow (does not consume the instance)
    fn celebrate(&mut this) -> void {
        this.age = this.age + 1;
        println(this.name + " is now " + (this.age as string) + " years old!");
    }

    // Static method (belongs to the class, not instances)
    static fn species() -> string {
        return "Homo sapiens";
    }
}
```

### Fields

Fields declare the data that each instance of a class will contain. Each field must have a type:

```firescript
class Rectangle {
    width: float32;
    height: float32;
    color: string;
}
```

Fields can be nullable or const (`const` class fields are [PLANNED]; they do not parse yet):

```firescript
class Configuration {
    const APP_NAME: string;   // Constant field
    lastUser: string?;        // Can be null
}
```

### Constructors

Constructors are special methods that initialize a new instance of a class. They take a receiver as their first parameter, which refers to the instance being created. Because constructors assign fields, the receiver is `&mut this`.

```firescript
class Point {
    x: float32;
    y: float32;

    // Basic constructor
    fn Point(&mut this, x: float32, y: float32) {
        this.x = x;
        this.y = y;
    }
}
```

#### Implicit constructors [IMPLEMENTED]

A class that declares no constructor gets an implicit one that takes every field in declaration order. It is called without `new`:

```firescript
class Pt {
    x: int32;
    y: int32;
}

p: Pt = Pt(1, 2);   // p.x == 1, p.y == 2
```

`new Pt(...)` requires a declared constructor; on a class without one it is an error (`No constructor defined for type 'Pt'`).

Default parameter values (e.g., `x: float32 = 0.0`) are [PLANNED] and not yet supported.

### Instance Methods

Instance methods are functions that belong to an instance of a class. They always take a receiver (`&this` or `&mut this`) as their first parameter:

```firescript
class Circle {
    radius: float32;

    fn Circle(&mut this, radius: float32) {
        this.radius = radius;
    }

    // Instance methods
    // Non-mutating
    fn getArea(&this) -> float32 {
        return 3.14159f32 * this.radius * this.radius;
    }

    fn getCircumference(&this) -> float32 {
        return 2.0f32 * 3.14159f32 * this.radius;
    }

    // Mutating via mutable borrow
    fn scale(&mut this, factor: float32) -> void {
        this.radius = this.radius * factor;
    }
}
```

### Static Methods

Static methods belong to the class itself rather than any instance. They don't take a `this` parameter:

```firescript
class MathUtils {
    // Static methods
    static fn max(a: int8, b: int8) -> int8 {
        if (a > b) {
            return a;
        } else {
            return b;
        }
    }

    static fn average(a: float32, b: float32) -> float32 {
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
    school: string;

    fn Student(&mut this, name: string, age: int32, school: string) {
        this.super(name, age, false);  // Call parent constructor
        this.school = school;
    }

    // Override parent method
    fn describe(&this) -> string {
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
    color: string;

    fn Shape(&mut this, color: string) {
        this.color = color;
    }

    fn describe(&this) -> string {
        return "A " + this.color + " shape";
    }
}

class Square from Shape {
    side: float32;

    fn Square(&mut this, side: float32, color: string) {
        this.super(color);
        this.side = side;
    }

    // Override the parent's describe method
    fn describe(&this) -> string {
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
copyable class Pair<T, U> {
    first: T;
    second: U;

    fn Pair(&mut this, first: T, second: U) {
        this.first = first;
        this.second = second;
    }
}

// Usage
p: Pair<int32, string> = Pair<int32, string>(42, "hello");
println(p.first);   // 42
println(p.second);  // hello
```

Both `copyable` and owned (heap-allocated) generic classes are supported. `@firescript/std.types` provides ready-made `Pair<T, U>` and `Option<T>` types (see [Standard Library — Types](std/types.md)).

## Copyable Classes

A class may be annotated `copyable` to become Copyable. The intended requirements are listed below; they are not all enforced by the compiler yet (for example, the all-fields-Copyable check is [PLANNED], and the generic `copyable class Pair<T, U>` above is accepted with arbitrary type arguments):
1. All fields are Copyable.
2. No `drop` defined.
3. Fixed-size representation.
4. No disallowed interior references.

```firescript
copyable class Point {
    x: float32;
    y: float32;

    fn Point(&mut this, x: float32, y: float32) {
        this.x = x;
        this.y = y;
    }
}
```

Copyable class values copy bitwise; moves do not invalidate the source.

## Planned Class Features (Not Yet Implemented)

The following features are planned for future versions of firescript:

### Interfaces [IN DEVELOPMENT]

Interface **declarations** are parsed and accepted, but nothing uses them yet: a class's `implements`
list and `where` clause are not checked, an interface cannot be used as a type, and `public` /
`override` are parsed but not enforced. Conformance checking, interface bounds on generics and
`Equatable`/`Hashable` are [PLANNED] (see the Interfaces slice in `docs/internal/version_planning.md`).

```firescript
interface Drawable {
    fn draw(&this) -> void;      // prototypes end in ';'; interface methods are implicitly public
    fn isVisible(&this) -> bool;
}

interface Movable<T> from Drawable {
    fn move(&mut this, dx: T, dy: T) -> void;
    fn merge(&this, &other: Self) -> Self;   // `Self` is the implementing type
}

class Circle implements Drawable {
    radius: float32;

    fn Circle(&mut this, radius: float32) {
        this.radius = radius;
    }

    public override fn draw(&this) -> void { }
    public override fn isVisible(&this) -> bool { return true; }
}

// Conditional conformance: the interface applies only when the bounds hold
class Pair<T, U> implements Hashable where T: Hashable, U: Hashable {
    // ...
}

// A method may carry its own bound
// fn contains(&this, &value: T) -> bool where T: Equatable { ... }
```

An interface body holds only method prototypes: a method body is `FS-DECL-0034`, and a field, a
`static` method or a constructor is `FS-DECL-0035`. `export interface` works like exporting a class.
`interface`, `implements`, `override`, `where` and `public` are reserved words, and `Self` is a reserved
type name.

### Abstract Classes and Methods

```firescript
// Future syntax
abstract class Animal {
    species: string;

    fn Animal(&this, &species: string) {
        this.species = species;
    }

    // Abstract method - no implementation
    abstract fn makeSound(&this) -> string;

    // Regular method with implementation
    fn getSpecies(&this) -> string { // non-mutating borrow
        return this.species;
    }
}

class Cat from Animal {
    // Must implement abstract methods
    fn makeSound(&this) -> string { // non-mutating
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
- [IMPLEMENTED] Copyable classes (`copyable class`)
- [PLANNED] Calling parent methods via `this.super.method(...)`
- [PLANNED] Polymorphism
- [IN DEVELOPMENT] Interfaces (declarations parse; conformance checking and use are [PLANNED])
- [PLANNED] Access modifiers
- [PLANNED] Abstract classes
- [PLANNED] Custom `drop(this)` destructors
- [PLANNED] Default parameter values
