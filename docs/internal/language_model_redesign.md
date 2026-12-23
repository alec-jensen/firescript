# language model redesign (toward 1.0)

> Status: **[PLANNED]** — design document. Nothing described here is implemented unless it
> says so explicitly. All syntax is provisional. The roadmap that schedules this work is
> [version_planning.md](version_planning.md). Until each part ships, the user-facing docs under
> `/docs/reference` remain the source of truth for what the compiler does today.

## Why

firescript's memory model grew from a Python-shaped intuition: two categories of type
(Copyable and Owned) where the category decides what `a = b` means. Experience with C++ and Rust
suggests a better foundation: **every type is a value, cheap values copy, and copying anything else, moving and
borrowing are explicit.** The same pass covers const-correctness, member visibility, and an OOP
model that reads like Java but compiles to flat, statically dispatched code.

Where this document says "today", it describes the compiler as audited in November 2026.

## 1. Values, copy, and move [PLANNED]

### 1.1 Every type is a value

There is no Owned/Copyable split visible to users. Every type is a value; classes are stored
inline (like C++ objects), not behind an implicit heap pointer.

- `a = b` and passing an argument by value **copy** the value only when its type is *simple*:
  plain data (numbers, `bool`, `char`, shared references, and classes and enums made only of
  those, without hooks) and `string`. For any other type the program writes `b.copy()` or `move b`; the
  bare name is an error (`FS-VAL-0025`). A copy is always a **deep copy**: the copy and the original
  share no storage, so a change to one is never visible through the other.
  **Decided 2026-12-23** (Level FS-60), replacing the 2026-11-19 decision that every copy is implicit:
  that made an expensive copy look free, against the "Explicitness" and "Performance" principles, and
  `x.copy()` and `move x` exist now. `string` stays implicit because it cannot be changed in place, so a
  copy is unobservable and may share storage later. In generic code a `T` is never simple.
  The compiler still copies everything implicitly; the work is the "Explicit copy slice" in
  [version_planning.md](version_planning.md).
- A copy of a trivially copyable type (primitives, classes whose fields are all trivially
  copyable) is a bitwise copy and has no cleanup.
- A class's copy copies each field using that field's own copy. Types that manage a buffer
  (`string`, `Vec<T>`, fixed arrays of such) define their copy as a deep copy.
- A class may define its own deep-copy hook (first-party, like a C++ copy constructor). The hook is a method
  `copy(&this) -> T` (T is the class); it may also be called explicitly. A method named `copy` with
  any other signature is an error. The drop hook is `drop(&mut this)`, called only by the language.
  (Decided 2026-11-19.)
- A class with a move-only field or base class is **move-only** unless it defines a copy hook.
  Example: a class holding a `File`.
- What makes a leaf type (such as `File`) move-only: a class that defines a drop hook MUST either be
  declared `unique` or define a copy hook (otherwise a deep copy of, say, an integer handle would
  release the resource twice). `unique class X { ... }` declares a class move-only explicitly; it is
  inherited by subclasses, cannot be combined with a copy hook, and is not allowed on interfaces
  or enums. An enum is move-only if any variant payload is; an array is move-only if its element
  type is; `generator<T>` is move-only (its type does not name its state). Decided 2026-11-19.

```firescript
class Point { x: int32; y: int32; }          // trivially copyable (derived)
class Doc    { title: string; tags: Vec<string>; } // copyable, copy is deep (derived from fields)
class Handle { file: File; }                 // move-only (File has no copy)

p: Point = Point(1, 2);
q: Point = p;            // copy
d: Doc = Doc(...);
e: Doc = d.copy();       // copy (deep, via string/Vec copy); a bare `d` is an error
h: Handle = open(...);
k: Handle = h;           // error: Handle cannot be copied; use move
k: Handle = move h;      // ok
```

### 1.2 Move is explicit

`move x` transfers the value out of `x`; `x` is unusable afterward (use-after-move is still a
compile error, via the existing move-state analysis). The spelling is the prefix keyword `move x`
(no parentheses). The operand must be a whole local binding or by-value parameter (not a global,
field, array element, or anything reached through a reference), so there are no partial moves in
1.0. A `const` binding may be moved from. The only implicit move is `return x;` where `x` is
exactly a local or by-value parameter; `yield x`, ternaries, and other expressions follow the rule of
`a = b` (§1.1). Decided 2026-11-19. Parameters are by value, by `&T`, or by `&mut T`; there is no
sink (`move T`) parameter mode in 1.0, so callers always choose copy or `move` (candidate for later,
non-breaking).

### 1.3 Drops

Deterministic, compiler-inserted destruction is unchanged in spirit. A type needs a destructor
if it, or any field, manages a resource; the compiler derives this. The `@owns_elements` class
decorator used by `Vec` today becomes derivable from field types.

Decided 2026-11-19: a value is dropped at the **end of its scope** (reverse declaration order, on
every early exit), not after its last use, so guard-style types (lock guards, timers) work. The
compiler may still release the memory of hook-less values earlier as an unobservable optimization.
Temporaries drop at the end of the full statement; module-level variables are constants and are not
dropped (§5.8); a trap terminates without running drops until exceptions exist (with
exceptions, unwinding runs them).

### 1.4 Internal predicates

The compiler keeps three internal predicates (never user keywords): *trivially copyable*, *needs
destructor*, *copyable*. Diagnostics speak in terms of "cannot be copied; use move".

### 1.5 Consequences

- `copyable class` is removed.
- `CopyableOption` / `CopyableResult` / `CopyableTuple` collapse into `Option` / `Result` /
  `Tuple`.
- The "cannot borrow a Copyable type" rule is removed.
- The planned `Owned` / `Copyable` generic constraints are dropped, for good: a `T: Copyable` bound was raised
  again and rejected by the owner on 2026-12-23, together with every other trace of the two categories. The
  accepted cost is that a library which starts to copy a `T` in a generic body breaks users of that function
  with a move-only type. Generics stay monomorphized;
  generic code that copies a `T` writes `x.copy()`, which is checked at instantiation.
- Convention: take `&T` for read-only parameters. A large value passed by value is copied or moved
  explicitly (§1.1).
- Class layout in FLIR lowering changes from heap-pointer to inline.

## 2. References [PLANNED]

### 2.1 Syntax and kinds

- `&T` — shared, read-only reference (transitively const; see §4).
- `&mut T` — mutable reference, **exclusive**.
- Receivers keep `&this` and `&mut this`. A parameter is `name: &T` or `name: &mut T` (decided
  2026-12-23, Level FS-67): `&T` is a type, written the same way for parameters, variables, fields and
  return values. fsc still parses `&name: T`; about 120 `.fire` files need the mechanical change.

### 2.2 Exclusivity

While a `&mut` to a value is live, no other reference to it (shared or mutable) is live. Checked
over lexical scope (no full non-lexical-lifetime analysis initially). Today there is no
exclusivity check at all.

Decided 2026-12-23 (Level FS-59):

- **Fields are separate.** A `&mut this.items` does not conflict with reading `this.count`. Elements of
  an array or collection are not told apart (`i == j` is not known), and a method call uses its whole
  receiver, because only the signature is considered.
- **Arguments may read what the call changes.** `list.add(list.length())` is valid: the mutable borrow
  of a receiver or argument starts when the body does; until then it is a shared borrow. So
  `list.add(list.removeAt(0))` is an error.

### 2.3 Where references may appear

- Allowed as parameters and locals.
- A reference may be **returned** only if it is derived from a reference parameter or `this`
  (elision: with one reference input the output borrows from it; `&this` methods may return
  borrows of their fields). No lifetime annotations.
- A type that contains a reference (a field or variant payload, directly or through type
  arguments, e.g. `Option<&T>`, a generator over `&T`, an iterator holding `&List<T>`) is
  **reference-carrying** and is second-class: it follows the same escape rules as a plain reference
  (parameter or local; returnable only when derived from reference parameters; never a module-level
  variable; never outliving what it refers to; a held `&mut` is exclusive while the value is live).
  Decided 2026-11-19; replaces the earlier blanket "no reference fields". Copying a `&T` copies the
  reference, and `&mut T` cannot be copied. Never returning or storing a reference to a
  local is what makes dangling references impossible.
- **References may be stored in classes and collections** (`tokens: &ArrayList<Token>` as a field,
  `ArrayList<&string>`), confirmed by the owner 2026-12-23 over the alternative of allowing them only in
  a few built-in types. No lifetime annotations: after a call that gets a `&mut` to something that can
  hold references, it is assumed to hold every fitting reference among the other arguments
  (`names.add(s)` ties `names` to `s`), whatever the body does. This is conservative but depends only on
  signatures.
- A reference-carrying class may not be hidden behind a base class or interface that does not carry
  references (`Box<Task>` holding a `&string`), since the type would no longer show the borrow.
- **`held`** (decided 2026-12-23): `fn current(&this) -> held &Token` says that the result refers to what
  the object's stored references point at, not into the object, so a parser can hand out a `&Token` and
  still `advance()`. The default stays "tied to `this`". The body is checked against the promise, and only
  shared references qualify. This is the one common use of Rust's lifetimes without the names: with
  several stored references the result is tied to all of them. Inferring it from the body was rejected,
  because editing a body could then break callers; named lifetimes can be added later, compatibly.
  A reference that comes out as the class's own type argument (`ArrayList<&string>`) is held without the
  marker.

Returning a value by value is always fine and is a move: the caller receives ownership.

### 2.4 Deferred pointer-like types

`Box<T>` (unique heap ownership, needed for recursive types and owned polymorphism) and
`Shared<T>` (reference counted, the explicit opt-in to dynamic lifetime) are
stdlib types. `Box<T>` is in the 1.0 draft and the core library contract (exceptions, recursive types,
owned polymorphism and escaping closures need it); `Shared<T>` is out of the draft. `Box<T>` is
always move-only: a pointer-like unique owner that is moved or borrowed, never implicitly copied (any
number of references may point at it; a class that contains one is move-only unless it defines a
copy hook that builds new boxes). Decided 2026-11-20; supersedes "move-only when `T` is
polymorphic". There are no raw pointers. Until `Box` exists,
recursive types (lists, trees) and owned polymorphic values are not expressible.

### 2.5 Transparency, globals, and iteration (decided 2026-11-20)

- **References are transparent** (as in C++): there is no dereference operator; a reference used
  where a value is expected designates the referent, and assigning through a `&mut` assigns the
  referent.
- **No mutable module-level state** (decided 2026-12-23, Level FS-61; replaces the 2026-11-20 rule that
  traced which functions "may access" a global). A mutable global can change under a live reference, and
  tracing calls made legality depend on function bodies. Module-level variables are constants (§5.8), so
  nothing can change behind a reference that a function received. A function may return a reference to a
  constant.
- **`&x`** creates a shared reference explicitly; it is optional where a shared borrow is implicit
  and required to make an inferred generic type argument a reference (`g(&d)`). `&mut x` remains
  required for mutable borrows.
- **`for-in` and `match` follow one rule** (chapter 5): a plain place gives a shared reference to
  each element or payload, `&mut place` gives a mutable reference, and `move place` consumes.
- Copy hooks belong to their class: not inherited, not overriding, not virtual. Dropping a
  `Box<T>` that holds a subclass instance drops that instance (virtual drop, like a C++ virtual
  destructor).
- Modifiers (`unique`, `final`, `abstract`, visibility) may appear in any order, no repeats;
  contradictory combinations are defined in the declarations chapter.

## 3. Const [PLANNED]

Today `const` on a local or class field is parsed but **not enforced**, and `const` class fields
do not parse. (Top-level literal constants work.) The redesign:

- **Binding const:** `const x: T = e;` forbids reassigning `x`.
- **Object const:** access through `&T` is read-only and **transitive**: no field assignment, no
  calling a method that takes `&mut this`, through any depth of owned fields. Through `Box` it
  stays deep; through `Shared` mutation requires an explicit opt-in.
- **Const methods:** `&this` methods are the const methods. A `&T` can call them; it cannot call
  `&mut this` methods.
- **Const fields** are assignable only in the constructor.
- References are not reseatable, so no "const pointer vs pointer to const" distinction exists.
- A `mutable` field escape hatch (C++ style, for caches) is out of scope for now.

Const and exclusivity are one mechanism (shared vs mutable access) and are implemented together.

Decided 2026-11-20 (supersedes the "Binding const" bullet above): two binding modifiers. `final` means
no reassignment (Java's meaning; on a class it means no subclassing, later on a method no override).
`const` implies `final` and makes the value deeply immutable: no field assignment, no `&mut` borrow,
no `&mut this` call. Both may be moved from. A `final` field is assigned only in the constructor; a
`const` field is the same plus immutable. A `const` binding of reference type does not make the
referent const (that is `&` vs `&mut`). A call site writes `&mut x` for a `&mut` parameter
(explicit, to be revisited); shared borrows are implicit. A parameter is `name: &T`. A returned
reference borrows from `this` in a method (the body must derive it from `this`) and from all
reference parameters in a free function. A reference is live from creation to its last use in its
block (the whole loop if used inside one); a reference-carrying value whose type has a drop hook is
live until dropped.

## 4. Visibility [IN DEVELOPMENT]

> `public`, `private` and `protected` are enforced (T-IF-02b, FS-DECL-0004); `internal` is still [PLANNED].

Class members get `private`, `protected`, and `public`, modeled on C++. Module-level `export` is
unchanged. Today there is no member visibility; this is a semantic-analyzer check with no backend
impact. Decided 2026-11-20:

- **Syntax and default.** A per-member modifier (Rust/Java style); every member (fields, methods,
  constructors, static members) is **private by default**. No C++-style `public:` sections.
- **No implicit all-fields constructor** (supersedes today's one); the only implicit constructor is a
  parameterless one (§5.4). Migration: many std and test classes rely on the old behavior.
- **`private`**: the methods of that class, on any instance of it; not subclasses, not other classes
  in the same file or module. **`protected`**: also the methods of derived classes, but only through
  an expression of the derived type (or a subclass of it), never through a base-typed reference.
  **`public`**: wherever the class is visible.
- **Inheritance is public only** (`from`): it never changes a member's visibility (private stays
  private and is inaccessible in the derived class, protected stays protected, public stays public).
- **Hooks (`copy`, `drop`) take no visibility specifier**; writing one is an error. The language
  invokes them regardless of visibility; `drop` cannot be called by user code, and `copy` may be
  called explicitly as an implicitly public method.
- **No `friend`.** Tight coupling (a collection and its iterator) is handled by a **fourth,
  module-level visibility** (`internal`): accessible from code in the same module, and
  independent of inheritance (no combined `protected internal`). Name and scope confirmed 2026-11-20.
- **An override must have exactly the same visibility** as what it overrides (never wider, never
  narrower). A private method is never overridden; a same-named method in a subclass is unrelated.

## 5. Classes, abstract classes, interfaces, Object [PLANNED]

Java-style, not C++-style.

- **class** — concrete; single inheritance. Classes are **open by default** (they may be
  subclassed); a `final` modifier closes one (decided 2026-11-20).
- **abstract class** — may have fields, concrete methods, and abstract methods; not
  instantiable.
- **interface** — method prototypes only: no bodies (no default methods; shared behavior goes in an
  abstract class), no fields, no static members; a class implements many and an interface may
  extend several (decided 2026-11-20).
- **`Object`** — every class derives from `Object`; it supplies the common methods (working set:
  `toString`, `equals`, `hashCode`).

### 5.1 Making it cheap

- Classes are inline flat structs; methods are plain functions taking a receiver; calls are
  static by default.
- A vtable pointer exists only in classes whose hierarchy has a method that is overridden **and**
  reached through dynamic dispatch. Because firescript is a whole-program compiler, it can see
  every subclass and devirtualize any method nothing overrides. `Object` as a root is therefore
  mostly a type-system relationship, not a per-object tax.
- Interfaces default to **static dispatch**: `fn f<T: Comparable>(x: T)` is monomorphized.
  Dynamic dispatch goes through `&Interface` (a fat reference: data pointer plus vtable pointer).
- Polymorphism is through references (and later `Box`), never by value, so a variable never holds a subclass instance. Slicing exists only on copy or
  assignment through a reference to an open class: it copies (or overwrites) exactly the static
  type's part, which is well-defined and safe because anything that owns a resource must be
  `unique` or have a copy hook. A copy through a reference to a class that is not `final` must be
  written `x.copy()`, even for plain data (`FS-VAL-0026`, decided 2026-12-23), so a lost subclass part
  is never silent.
  Consequence: a bare `Shape s = Circle(...)` for an abstract `Shape` is an error; use `&Shape`. The spec says nothing about how values are laid out in memory:
  inline storage is an implementation choice, and the only language-level fact is that a variable
  of a class type holds exactly that class (owned polymorphism is `Box<T>`). Allowing implicit
  indirection later would be a backward-compatible addition (decided 2026-11-19).
- Single inheritance with the base laid out as a prefix.

### 5.2 Today

Inheritance (`class D from B`) is a parse-time copy-down of base fields and methods with static
overriding; there are no vtables, no subtyping, no abstract classes, no interfaces. Interface
names in generic constraints are parsed as type names only. `docs/reference/classes.md`
documents overriding as working; without dispatch it works only statically.

### 5.3 Primitives and Object

A bare `int32` has no header, so it cannot be viewed as `&Object` without boxing (as in Java).
Until `Box` exists, primitives get `Object`'s methods **statically** through bindings (§6) but
are not dynamically `Object`s.

### 5.4 Constructors and members (decided 2026-11-20)

- **Everything overloads the same way**: constructors, methods, and functions may share a name when
  their parameter lists differ. A call resolves to the unique candidate that accepts its arguments
  (an unsuffixed literal accepts any type it fits; `&mut x` only matches a `&mut` parameter). If
  several candidates accept, the call is an ambiguity error that tells the user to suffix the
  literal (for example `fun(1i8)` or `fun(1i64)`) or use a typed variable; there is no "prefer the
  default type" tie-breaker. Overload sets and `override` apply per signature.
- **`new` is removed**: construction is always `Person(...)` (classes are inline values; `new`
  suggested a heap allocation).
- **Definite assignment.** Every field is assigned on every path before a constructor finishes;
  reading an unassigned field is an error; `this` cannot be used as a whole (method call, passed,
  moved, copied) until every field is assigned. A derived constructor starts with `this.super(...)`,
  unless the base class has a parameterless constructor, in which case the call may be omitted.
- **Field initializers** (`name: string = "x";`) are allowed: evaluated in declaration order after
  the base is built and before the constructor body, without using `this`.
- **Implicit empty constructor.** A class that declares no constructor gets an implicit public
  parameterless one, but only if every field has an initializer (or there are no fields) and the base
  class has an accessible parameterless constructor; otherwise the class has no constructor and
  cannot be instantiated (it can still be a base class of constructors that call `this.super`).
- **Partial construction.** If a constructor exits abnormally, the fields assigned so far are dropped
  in reverse order and the class's own drop hook does not run.
- **Static methods and static fields** are both supported (`static fn`, `static` fields), with the
  usual visibility modifiers and `const`/`final`. Static fields are variables with class scope: they
  are constants, like module-level variables (§5.8). A static
  field exists once for the whole class, shared by every instantiation of a generic class, so static
  members cannot use the class's type parameters.

### 5.5 Inheritance, abstract classes, interfaces (decided 2026-11-20)

- Syntax: `class D from B implements I, J`, `interface A from B, C`, `abstract class`, `abstract fn`.
- **`override` is required** on a method that overrides, and is an error if nothing is overridden.
  An override matches parameter types, return type, receiver mode, and visibility exactly (no
  covariant returns). Static methods are never overridden.
- Methods are **overridable by default** (classes are open by default), unless `final fn`. A call
  through a base reference dispatches on the object's actual class.
- **`this.super.method(...)`** calls the base implementation (a direct call). `this.super(...)`
  remains the base constructor call.
- **Abstract classes** cannot be instantiated; they may have fields, constructors (called via
  `super`), concrete methods, and `abstract fn` prototypes. A concrete subclass must implement every
  abstract method. `abstract` with `final` is an error; an abstract method cannot be `private` or
  `static`. Interface methods are public, and an implementing method must be written `public`.
- **No by-value abstract or interface types**: a binding, field, element, or by-value parameter
  cannot have an abstract class or interface type; only references (or `Box`) can.
- **During a constructor or drop hook**, calls on `this` resolve as if the object were of the class
  whose constructor or hook is running (so a base constructor never runs a subclass override on
  uninitialized fields; drop order is derived part first, then base).
- **`Self`** is the type of the implementing class (in a class body, simply that class: a fixed name,
  not a dynamic type). An interface that mentions `Self` in a parameter or return type can be used
  only as a generic bound (`T: Number`), never as a reference type (`&Number`). Interface methods
  like `fn compare(&this, other: &Self) -> int32` are then checked at compile time, and the
  primitive-binding interfaces (`Number`, `Integer`) rely on it.
- Every class implicitly derives from `Object`; its contents are specified with the core library
  contract (chapter 11).

### 5.6 Enums (decided 2026-11-20)

An enum is a sum type: a value is exactly one of a fixed set of variants, each with its own named
payload fields. It differs from a class in the shape of its data (a class holds all its fields at
once), not in what it can do.

- Enums have **methods**: variants first, then `;`, then members (methods, static methods and
  fields). No custom constructors: the variants are the constructors.
- **Generic enums** (`enum Option<T>`) are in the 1.0 draft (needed for `Option` and `Result`).
- Enums may `implements` interfaces, cannot be subclassed (implicitly final), and cannot be
  `unique`. They are move-only if any payload is (§1).
- Variants and payload fields are public; the only way to read a payload is `match`.
- Out of the draft: an ordinal or `values()` list for tag-only variants, and enum-to-integer
  conversion.

### 5.7 Functions (decided 2026-11-20)

- **No default parameter values** in 1.0 (overloading covers the need and defaults would interact
  with the overload ambiguity rule).
- **Declaration order does not matter** for module-level functions, classes, and enums: all are
  visible throughout their module. Only variable initializers are order-sensitive.
- **`-> void` stays required** on a function that returns nothing.
- **Generator functions** (`generator<T>`, `yield`) are in the draft; `generator<T>` is move-only.
- **Function interfaces and lambdas (§7) are in the 1.0 draft**, starting with non-capturing
  lambdas and non-escaping closures; escaping closures need `Box`.

### 5.8 Module-level variables and the program entry point (decided 2026-11-20)

- **A module-level variable is a constant**: `const name: T = init;`, where `init` is a constant
  expression evaluated at compile time; private to its module unless exported. Static fields follow the
  same rule. Decided 2026-12-23 (Level FS-61), replacing mutable module-level variables and their
  initialization order. The owner's reason: mutable globals are bad practice, and configuration constants
  are the one real use. Shared state is created in `main` and passed down.
- Consequences: no code runs before `main`, nothing is dropped after it, declaration order does not matter,
  and **import cycles are allowed** without any initialization rule. A constant may not depend on itself.
  Cyclic package dependencies (kiln) are a separate matter, expected to be forbidden.
- Given up for now, addable later: constants of a class type (needs constructors run at compile time) and
  collections built at startup.
- **There is no script mode.** The entry point is always `fn main() -> void` in the entry module, with
  no arguments (command-line arguments are a library concern, `std.cli.args`). Top-level statements
  are never allowed in any module: only declarations and variable initializers. Supersedes today's
  behavior (top-level statements run when there is no `main`; ignored with a warning when there is).
  Migration: 591 of 617 test and example programs are script-style, and the README and getting-started
  examples too.
- A normal return from `main` exits with status 0; an uncaught exception exits with a nonzero status
  (fsc documents the number, 101 today). Exiting with a chosen code is a library function.

### 5.9 Modules and imports (decided 2026-12-23)

- **Importing a module names it.** `import @firescript/std.io;` gives `io.println(...)`, and
  `import @firescript/std;` gives `std.io.println(...)`. `as` renames. Importing one item
  (`import @firescript/std.io.println;`) stays. Only the submodules a program names become part of it, which
  is unobservable because no module runs code before `main`.
- **No wildcard import** (`import path.*;`): a new export in a library could clash with a name of the
  program, and importing the module covers the need.
- **One meaning per path.** A module may not export a name that is also one of its submodules, and
  `name.fire` may not sit next to a module directory `name`. The clash is an error where it is declared.
- `exit` is imported (`@firescript/std.process.exit`), not part of the prelude, and returns **`never`**, a
  return-type marker for functions that do not come back. User functions may use it too.
- Importing `exit` works in fsc today; the rest does not yet (Level FS-87). Rules: chapter 9 of the specification.

## 6. Primitive bindings [PLANNED]

Binding a library class to a primitive type lets `a.abs()` work on an `int32`.

```firescript
@bind(int32)
class Integer32 : Integer {
    fn abs(this: int32) -> int32 { ... }
}
```

- The binding directive is enabled only for the standard library. (Today, directives are **not**
  actually restricted to std: any user file can write `directive enable_lowlevel_runtime;`.
  Gating needs to be enforced as part of this work. Only `@builtin_method` is path-restricted
  today.)
- `a.abs()` lowers to a static call `Integer32.abs(a)`: zero runtime cost.
- The compiler keeps a binding table (type to class). A method call on a primitive resolves
  through it and **implicitly loads** the defining module; no import is required. Module load
  order must be deterministic (source order, never table iteration order).
- `Integer` is an **interface** implemented by each binding (`Integer8` … `Integer64`, unsigned
  variants), not a base class, so no boxing is needed. Code that accepts any precision is generic:
  `fn f<T: Integer>(x: T)`.
- Today `@builtin_method` covers only the string and array families; there is no int or float
  family. The bindings replace and generalize it.

## 7. Function interfaces and lambdas [PLANNED]

```firescript
interface fn Callback(a: int32, b: float64) -> void;
```

- An `interface fn` is an interface with exactly one abstract method. A function or lambda with
  a matching signature converts to it. Matching is **structural** (no `implements` on a lambda),
  unlike classes, which are nominal.
- An inline anonymous form (`fn(int32, float64) -> void`) is sugar; the named form is an alias.
- Generic function interfaces use existing monomorphization (`interface fn Mapper<T, R>(x: T) -> R;`).
- Dispatch follows §5.1: a by-value `Callback` parameter is generic over the concrete closure
  type (monomorphized, inlinable); `&Callback` is a fat reference.
- **Captures:** non-capturing lambdas and plain functions are a bare function pointer. Capturing
  lambdas are an anonymous struct holding the captures (borrowed, or copied/moved in).
  Mutability falls out of the receiver rules: calling through `&Callback` needs a closure that
  does not mutate its captures; a mutating closure needs `&mut Callback`; a closure that
  consumes a moved-in value is taken by value and callable once.
- **Escaping closures** (returned or stored) need heap storage and therefore `Box`; the first
  version allows only non-escaping closures that borrow from the enclosing scope. This extends
  the existing sketch in `docs/reference/memory_management.md` §5.
- Today there are no lambdas, function values, or function types (`type_system.md` marks function
  types `[PLANNED]`).
- Python-style function and class wrappers (decorators) are a later goal. They are intended to
  expand at compile time so they stay zero-cost and do not require escaping closures.

## 8. Conversions and type tests [PLANNED]

### 8.1 Replacing `as`

Once primitive bindings (§6) exist, the `as` cast keyword is removed. Today `as` handles numeric
conversions, built-ins to string, and string to numeric (`"42" as int32`).

- To string: `x.toString()` (from `Object`, or the primitive's binding).
- Numeric conversions are methods on the bound class with the target in the name, e.g.
  `a.toInt64()`, `f.toInt32()`. Each states its semantics (a truncating conversion and a
  rounding one are different methods), and generic code can use an interface bound such as
  `T: Number` and call `x.toFloat64()`.
- String to number is a parse method that returns a `Result`, so failure is expressible.
- Open: whether lossless widening (e.g. `int32` to `int64`) is implicit. Lossy or fallible
  conversions are always explicit.
- `as` stays until bindings ship and is then deprecated.

### 8.2 Membership

There is no `in` operator beyond `for x in y`. Membership is a library call (`contains`),
e.g. a method on an `Iterable`/`Container` interface. This keeps the cost visible and avoids a
grammar ambiguity with `for-in`.

### 8.3 Runtime type tests

Library methods on `Object`, not keywords:

- `x.isInstance<T>()` — true if `x` is a `T` or any subclass; for an interface `T`, true if the
  class implements it.
- `x.isExactly<T>()` — true only if the concrete type is exactly `T`; rejected at compile time
  for an interface or abstract class `T`. Needed for symmetric `equals()` implementations.
- `x.downcast<T>()` — returns `Option<&T>` using the `isInstance` rule (there is no nullable
  reference; see §12). `Option<&T>` is legal because of reference-carrying types (§2.3).

Cost: exact check compares a type ID; the class is-a check is an O(1) range test over a
depth-first numbering of the single-inheritance hierarchy (the whole program is known);
interface is-a checks consult a per-class interface table. A class used with these methods
counts as dynamically used and gets a vtable pointer (§5.1).

An `is` keyword with a flow-narrowing binding (`if (s is Circle c) { ... }`) is deferred. It is
the one thing a function cannot do; it is added later only if `downcast` plus a null check proves
too clumsy in real code. The instanceof-style check is deliberately not a getClass/`Class`
object: that would add a reflection concept.

## 9. Errors and exceptions [PLANNED]

Today there is no catchable error mechanism. `std.fs` returns `FileResult` objects, `Result<T,E>`
and `Option<T>` exist as library types, and runtime traps (integer overflow, division by zero,
out-of-range indexing, invalid float-to-int conversions) print a message and terminate the
program (`docs/reference/error_handling.md`). The design below is for 0.9.0, after the object
model (§5) it depends on.

### 9.1 The rule: operations throw, function calls return a `Result`

There is exactly one way to signal each kind of failure:

- **Operations throw.** A language operation that can fail raises an exception: integer
  overflow (`+ - * / % **`, unary minus, `++`/`--`), division and modulo by zero, array indexing
  out of bounds, a float-to-int cast of NaN/infinity/out-of-range, and so on. These are the
  runtime traps of `docs/reference/error_handling.md`, made catchable.
- **Function calls return a `Result`.** A function that can fail returns `Result<T, E>` (or
  `Option<T>` when there is no error to report). A function that cannot fail returns a plain
  value. Fallibility is visible in the signature and never raised behind the caller's back.
- Exceptions are rooted at `Exception extends Object`, with a message and an optional cause, in a
  Python-style hierarchy: `Exception` -> `ArithmeticException` -> `OverflowException`,
  `DivisionByZeroException`; `IndexOutOfBoundsException`; `InvalidConversionException`; and so on.
  `try { } catch (T e) { } finally { }` matches by runtime type (the `isInstance` rule of §8.3), so
  `catch (ArithmeticException e)` catches the whole subtree. Syntax is provisional.
- An exception raised inside a callee propagates through its callers until caught (an overflow
  deep in a call chain is still an exception), so callers do not need to be `Result`-aware of
  operations inside callees.
- Catching a trap is the programmer acknowledging they will handle it; not catching it terminates
  the program with a stack trace (§9.3). A blanket `catch (Exception e)` is legal but discouraged,
  and a lint warns on it.
- The same hierarchy classifies errors carried in a `Result`: `Result<File, FileOpenException>`
  (`FileOpenException` -> `IOException` -> `Exception`) is an ordinary error value, not something
  that is thrown. `std.fs` opening a file returns such a `Result`.
- The runtime-trap work that precedes exceptions routes every trap through one runtime entry point
  so that it can later throw instead of exiting.

### 9.2 Consequences and open questions

- **Ergonomics of `Result` everywhere.** If every fallible call returns a `Result`, propagating an
  error through several calls needs a short form. A propagation operator (a postfix `?` or a
  `try`-expression that returns early with the error) is strongly recommended; without it,
  every call site needs an explicit match. **Decided 2026-12-23** (Level FS-62): a postfix `?` on `Result`
  and `Option`. It yields the value or returns the error from the enclosing function; an error is boxed
  when the function returns `Result<T, Box<B>>`, and is otherwise passed on unchanged.
- **Traps stay catchable** (confirmed by the owner 2026-12-23, Level FS-62, over making them end the
  program). `try` is never required and signatures do not list exceptions; most code is expected to use
  `Result` and `Option`, and to catch only where a failure must be survived. The cost question of §9.4
  is about the implementation, not the language.
- **`unwrap()` and friends.** `Result.unwrap()` cannot return a value when the result is an error.
  Proposal: it raises an exception (`UnwrapException` carrying the error), as the one explicit,
  named bridge from a `Result` to an exception. Open.
- **Collections.** `list.get(i)` is a function, so under the rule it returns an `Option`/`Result`.
  Indexing with `list[i]` would be an operation and would throw. That points at an indexing
  interface (`Indexable`) so collections support `[]`; open for 0.9.0.
- **A `throw` statement exists** (decided 2026-11-20, reversing the earlier "no user-written throw"):
  user code that implements an operation-like contract (a user `Indexable`) or checks a precondition
  must be able to throw. `throw expr;` throws an `Exception`-derived instance; `throw;` inside a
  `catch` rethrows. `try { } catch (e: &T) { } finally { }`: the catch variable is a shared
  reference to the in-flight exception (a variable holds exactly its class, so it cannot hold an
  arbitrary subclass by value); clauses are tried in order and match by class or base class; a
  later clause shadowed by an earlier base-type clause is an error; `finally` runs on every exit,
  must not be left by `return`/`break`/`continue`, and a throw from `finally` replaces the
  propagating exception. No checked exceptions. The operations that throw are a minimum list, not a
  limit (overflow, division by zero, bounds, invalid float-to-int conversion; more may be added).
  Stack exhaustion and allocation failure are fatal: immediate termination, no unwinding, not
  catchable. The spec is the ideal design and is never bent to the current compiler.
- **Naming.** Explicit arithmetic functions follow the same rule: `wrapping_*`/`saturating_*`
  cannot fail and return plain values, and `checked_*` can fail and returns a `Result`. Whether
  method names are camelCase (the standard library's majority) or snake_case is open.

Decided 2026-11-20: an exception that is never caught unwinds out of the program's entry point,
running every drop on the way (so a buffered writer flushes), and then the program prints its
traceback and exits non-zero (101). An exception thrown by a drop hook while another exception is
propagating terminates the program immediately.

### 9.3 Stack traces

Debug builds produce Python-quality tracebacks (`Traceback (most recent call last):`, file, line,
function, then `ExceptionType: message`, plus chained causes). Mechanism: frame pointers in debug
builds, a deterministic address-to-(function, file, line) table embedded in the binary (sorted by
address, so builds stay byte-identical), and the chain of return addresses captured when an
exception is thrown and formatted lazily when printed. Release builds omit the tables and the
capture. An uncaught exception prints its traceback to stderr and exits with a nonzero status.

### 9.4 Implementation sketch

- No stack unwinder is required initially. The compiler infers, over the whole program, which
  functions can throw. A throwing function (one containing an operation that can raise, or calling one that can) returns
  an extra error value, and each call site checks it and branches. A throw is then an early return, and the compiler already inserts drops on every
  early exit, so owned values are released correctly and `finally` is a cleanup block.
- Callers of functions that cannot throw pay nothing. Because every integer operation can trap,
  almost every function will be inferred as throwing; the per-call check is the cost. A table-based
  unwinder (zero happy-path cost, more runtime machinery) is a later optimization. The semantics
  above do not depend on which implementation is used.
- A raised exception is a heap-allocated object owned by the in-flight exception and moved into the
  catch variable, so it depends on `Box`/owned polymorphism (§2.4) arriving with the object model.

## 10. Migration notes

Work implied by this design, from the November 2026 audit:

- **Consolidate move/drop logic.** Move checking lives in `semantic_analyzer.py`, again in
  `preprocessor.py` (own signature tables, drop insertion), and again in the FIR ownership
  verifier. Rework this into one source of truth before changing the rules.
- **Fix documentation drift** found in the audit: `owned this` / `owned` parameters are accepted
  by the parser although the docs mark the consuming receiver `[PLANNED]`; `fn m(this)` on an
  owned class is silently a read-only borrow; `const` is documented as enforced but is not; docs
  write `&T` in types while the parser takes `&` before the parameter name; `.clone()` is
  `[PLANNED]` yet FIR has a `CloneInst`; `docs/internal/development/builtin_methods.md` is
  referenced but does not exist.
- **Docs to rewrite** once the model ships: `docs/reference/memory_management.md` (declared
  authoritative), `docs/glossary.md`, and the Owned/Copyable mentions in `classes.md`,
  `functions.md`, `scoping.md`, `arrays.md`, `variables.md`, `operators.md`, `type_system.md`,
  `overview.md`, `std/types.md`, `std/collections.md`, `std/text.md`, the FIR/FLIR internal
  specs, `CLAUDE.md`'s feature table, and the changelog.
- **Tests:** the existing memory tests encode the old model and need an intentional, documented
  update (per the project's rules on editing tests), plus new coverage for each rule above.

## 11. Open questions

- Default member visibility and the exact meaning of `protected`.
- How `Object`'s common methods are declared and overridden.
- Exact `std.fs` split between `Result` and thrown `IOException`s; whether a lint should warn on blanket `catch (Exception e)` by default.
- Whether and when `Box` / `Shared` land relative to capturing closures.

## 12. Absence: `Option<T>`, no `null` [PLANNED]

Decided 2026-11-19.

- **One mechanism.** A value that may be absent is an `Option<T>`. The `null` literal and the
  nullable type marker `T?` are removed from the language. Keeping both would give users two ways
  to say the same thing.
- **Why `Option`.** It fits the class and library model, composes (it nests, and it can be a
  generic argument such as `ArrayList<Option<T>>`), and is unwrapped with `match`.
- **Explicit, no implicit wrapping.** A function declared `-> Option<int32>` does not accept
  `return 5;` or `return null;`. It returns `Some(5)` or `None()`. An implicit wrap would
  allocate invisibly, make `null` mean `None` only in some contexts, and be ambiguous for
  `Option<Option<T>>`.
- **Terse through inference.** `Some(x)` and `None()` infer their type arguments from the
  expected type (declared return type, typed variable, parameter). Today `None()` needs the
  explicit `Option<int32>.None()` form because a type parameter absent from the arguments cannot
  be recovered; expected-type inference removes that need without any implicit conversion.
- **Representation.** `Option<T>` becomes a real `enum { Some(T), None }`, which needs generic
  enums and `match` first. Small enums need inline storage (or another compact form) so a
  maybe-`int32` does not allocate.
- **Ordering.** Until generic enums land, `T?`, `null` and the null-flow rule stay as shipped in
  0.6.0. Removal is scheduled with the object model in 0.9.0.
- **Not decided here.** An optional-chaining operator is deferred; it is tied to operator overloading.
  Propagation with `?` is decided in §9.2.

## 13. Numeric literals [PLANNED]

Decided 2026-11-20 (owner proposal; the three details below were recommendations the owner did not
object to).

Today an unsuffixed literal takes the expected type in a few leaf positions (initializer, argument,
return, array element) but not as an operand of an operator, so `n <= 1` with `n: int8` is an error
(the literal defaults to `int32`) and the README example needs `1i8`.

- **Rule.** An unsuffixed numeric literal has no type of its own; context gives it one: (1) the
  expected type where one exists; (2) as an operand of an arithmetic, comparison, or bitwise
  operator whose other operand has a type, it takes that type; (3) the expected type flows through
  operators into literal operands (`b: int64 = 1 + 2`); (4) with no context, `int32` / `float64`.
  A literal that does not fit its type is a compile error (so `n <= 1000` with an `int8` `n` is an
  error). Suffixes still work and must match.
- **Not a conversion.** No typed value ever changes type; `int8 + int32` is still an error. The
  change only accepts programs that were errors, so it is backward compatible.
- **Literal-only subexpressions** are typed by context and each operation is checked in that type
  (`(100 + 100) - 100` in `int8` is a compile-time overflow), matching run-time trap behavior.
- **Integer literal in a float context** stays an error (`f * 2` needs `2.0`); this can be relaxed
  later without breaking anything.
- **Generics.** A literal in generic code is checked for each instantiation.
- Open for chapter 4: shift counts and `**` exponents.

## 14. Numeric types and conversions [PLANNED]

Decided 2026-11-20 (spec chapter 3, batch 1). The spec is the ideal design, not bent to fsc.

- **Types**: `int8`..`int64`, `uint8`..`uint64`, `float32`, `float64`, `float128`. Overflow throws (§9).
- **Implicit lossless widening.** A value converts implicitly to a type that can represent every
  value of its own: within the integer family (`int8` to `int16/32/64`; `uint8` to `uint16..64` or
  `int16..64`, and so on) and within the float family (`float32` to `float64` to `float128`). Never
  narrowing, never signed/unsigned of the same width, never integer to float. A binary operator
  whose operands differ converts the narrower operand to the other's type; the result and overflow
  check use that type (`int8 + int8` stays `int8`; no promotion to `int`). In overload resolution a
  candidate that needs no widening beats one that does; several needing widening is an ambiguity
  error.
- **There is no `as`.** Conversions beyond widening are methods of the primitive bindings in the core
  library (`x.toInt32()`, throwing if not representable, with explicit truncating and wrapping
  variants); `toString()` and a parse returning a `Result` are library functions. Supersedes the
  "`as` stays until bindings ship" line of §8.1.
- **`length()` returns `int64`**, and any integer type is a valid index (bounds-checked over its full
  range).
- **Floating point** follows IEEE 754 (binary32/64/128) fully: `+ - * /` correctly rounded (round to
  nearest, ties to even), no extended precision or implicit fused multiply-add, NaN and infinity and
  comparisons per IEEE.
- **Division.** `/` and `%` keep the operand type. Integer `/` truncates toward zero and `%` takes the
  sign of the dividend, so `(a / b) * b + a % b == a`. True (float) division is an explicit
  conversion (`a.toFloat64() / b.toFloat64()`); floor variants (`floorDiv`, `floorMod`) live in the
  primitive bindings. There is no `//` operator (it is the comment delimiter, and a float-returning
  `/` would break "result type follows operand type"). Float `/` is IEEE division; float `%` is the
  exact truncated remainder with the sign of the dividend.
- **`**` is integer-only** (exact, overflow throws). Float `pow`, `exp`, `log` and the like are library
  functions with a stated accuracy, so the core operators stay exactly specified.

## 15. `bool`, `char`, `string` [PLANNED]

Decided 2026-11-20 (spec chapter 3, batch 2).

- **`char`** is a Unicode scalar value (U+0000..U+10FFFF without the surrogates), not an integer type
  (no arithmetic); conversion to and from a code point is a library method (`fromCodePoint` returns
  a `Result`). Ordering by code point.
- **`string`** is its own type: an immutable sequence of `char`s, handled like an array. `length()`
  (number of chars, `int64`) is O(1) and `s[i]` (a `char`, read-only) is O(1); an out-of-range index
  throws. The spec says nothing about storage (an implementation may use fixed or flexible width);
  UTF-8 is an encoding at the I/O boundary (library `toUtf8`/`fromUtf8` returning a `Result`), and a
  string can never hold invalid data. Negative indexing follows whatever arrays get (chapter 3
  batch 3).
- `==` compares the char sequences; `<` and the other orderings are lexicographic by code point
  (no locale, no normalization; locale-aware collation is a library concern).
- No operation modifies a string in place. `+` concatenates two strings only (no implicit
  conversion; `toString()`). Strings have only the methods the core library gives them (chapter 11).
- **`bool`**: only `true` and `false`; conditions must be `bool`; no conversion to or from integers;
  `&&` and `||` short-circuit; `==` and `!=` only.
- **Python-style f-strings are in the draft** (`f"...{expr}..."`, opt-in prefix so ordinary literals
  are unchanged). **Multi-line literals** are `"""..."""`; a raw newline inside a plain `"..."` is
  an error.
- **Slicing**, Python-like, on strings and arrays: `x[a:b]` and `x[a:b:step]`, with omitted bounds
  (`x[2:]`, `x[:-1]`, `x[::-1]`) and negative bounds counted from the end (negative indexing exists:
  `x[-1]`). A slice is a **view**: `&string` or `&T[]` (possibly strided or reversed), not a copy.
  Used where a value is expected a string slice is copied, so `t: string = s[1:3]` is independent of
  `s`, and an array slice needs `.copy()` (§1.1); passed to a reference parameter it copies nothing. `&mut a[1:3]` is a mutable
  view. While a view is live the original cannot be changed (the usual exclusivity rules). Bounds
  outside the sequence **throw** (no silent clamping; use `s[2:]` for "the rest"); a zero step
  throws. Slice assignment (`a[1:3] = b`) is out of the draft. Strings are immutable, so their views
  are read-only.

## 16. Arrays [PLANNED]

Decided 2026-11-20 (spec chapter 3, batch 3).

- `T[N]` is a fixed-size inline value (`N` a constant expression). `T[]` appears only as a reference
  target (`&T[]`, `&mut T[]`, which is also what a slice is) and as shorthand when an initializer
  fixes the size (`xs: int32[] = [1, 2, 3]` is `int32[3]`). There are **no by-value unsized array
  parameters** (use `&int32[]`); a growable sequence is the library `ArrayList<T>`.
- **Creation is always explicit**: `[1, 2, 3]`, the repeat form `[value; N]` (copies of one value; the
  element type must not be move-only), and `[]` for the empty array `T[0]`. The implicit zero fill
  (`int32[10] = []`) is removed.
- `length()` (`int64`) is the only core method (`size()` is removed; `index`, `count`, and the like are
  library). Indexing takes any integer type, negative counts from the end, out of range throws; the
  result is assignable.
- **Nested arrays** are in the draft: `T[N][M]` is N arrays of M `T`, so `a[i][j]` reads left to right
  (`i < N`, `j < M`), as in C. Any depth.
- `==` and `!=` compare element by element (the element type must have them); no ordering.
- No array covariance. An array is move-only if its element type is.
- **f-strings**: `f"...{expr}..."` replaces `{expr}` with `expr.toString()`; `{expr:spec}` calls
  `expr.format("spec")` (a core-library method each type defines); `{{` and `}}` are literal braces;
  any expression, including nested string literals; `f"""..."""` works. **Triple-quoted** literals are
  verbatim (newlines and indentation kept, escapes still work); a newline directly after the opening
  `"""` is dropped; no automatic dedent (a library method trims indentation).

## 17. Generics, absence, and implicit conversions [PLANNED]

Decided 2026-11-20 (spec chapter 3, batch 4).

- **Checking.** Operators and method calls on a value of type `T` must be justified by `T`'s bounds,
  checked once at the definition. Operations whose validity depends on the concrete type (copy, drop,
  move-only-ness, literal fit) are checked per instantiation.
- **Bounds are interfaces only**, several written `T: A + B` (`+`, not `&`, which means reference).
  `Union<...>` constraints and `constraint` aliases are removed; a combined requirement is an
  interface that extends others, or the `+` form.
- **Instantiation.** Type parameters on functions, classes, interfaces, and enums, inferred from
  arguments and the expected type, or explicit (`max<float32>(a, b)`). Each instantiation is a
  distinct type with no variance; a program needing unboundedly many instantiations is an error.
  Type parameters only (no constant parameters) in 1.0.
- **No `null` and no `T?`**: absence is `Option<T>` (§12).
- **Implicit conversions** are exactly: numeric widening (§14); reference upcasts (`&Derived` to
  `&Base`, `&T` to `&Interface` when `T` implements it, `&mut T` to `&T`); `&T[N]` to `&T[]` (and
  `&mut`), including slices; a function or lambda to a matching function interface. Nothing else:
  no `T` to `Option<T>`, no integer to float, no `bool` to integer, nothing to `string`.
- **Inline function types**: `fn(int32, float64) -> void` is sugar for a named function interface.
- **`void` and `Void`.** `void` is only a return-type marker (not the type of a binding, field,
  parameter, element, or type argument). A generic type that needs "nothing" (`Result<Void, E>`,
  `Option<Void>`) uses the core-library class **`Void`**: no fields, constructed `Void()` (the implicit
  empty constructor). Chosen over `Unit` (jargon) and `None` (the `Option` variant), after Java's
  `Void`.

## 18. Expressions [PLANNED]

Decided 2026-11-20 (spec chapter 4, batch 1).

- **Assignment is a statement, not an expression** (no `if (x = 5)`, no `a = b = c`). Compound
  assignment: `x += e` means `x = x + e` with the place of `x` evaluated once.
- **Evaluation order is strictly left to right**: operands, arguments, and in `place = value` the place's
  subexpressions before the value. `&&` and `||` short-circuit. No order is left unspecified.
- **Conditional expression**: Python's `a if c else b` (replaces the reserved `ternary ... then ...
  else`; `?` is the propagation operator, §9.2). The condition is `bool`; both
  branches convert to a common type, using the expected type.
- **Chained comparison** for the ordering operators only: `0 <= i < n` means `0 <= i && i < n` with `i`
  evaluated once. Not for `==` or `!=`.
- **Constant expressions**: literals; array literals and enum variants made of constant expressions; operators and parentheses on constant expressions; `const`
  variables whose initializers are constant expressions; `.length()` of a fixed-size array. They are
  evaluated at compile time with the usual semantics (overflow or division by zero is a compile
  error). Needed for array sizes, constant indices, and constant overflow checks.
- **`++` and `--` are expressions**, prefix and postfix: `x++` yields the old value then increments,
  `++x` increments then yields the new value; the operand is an integer place; overflow throws.
- **A literal with no context** defaults to `int32` (integer) or `float64` (float), with the usual fit
  check (`println(3000000000)` is an error; add a suffix). An implementation may warn.
- **List comprehensions** `[e for x in xs (for y in ys | if c)*]` (clauses nest left to right) produce an
  `ArrayList<T>`; the element expression follows the rule of `a = b` (§1.1); the variable is scoped to the comprehension. The loop
  variable of a comprehension or a `for-in` has an **optional annotation**: unannotated, it is a
  shared reference to each element (the uniform rule: plain place borrows); `x: T` is a binding of
  type `T` initialized by the implicit conversions (so `s: string` copies, `s: &string` borrows,
  `n: int64` widens).
- **Generator expressions** `(e for x in xs)` are out of the 1.0 draft (addable later, compatibly).

- **Operators (batch 2).** Arithmetic `+ - * / %` as in §14; integer `**` with a negative exponent
  throws; `0 ** 0` is 1. Unary `-` works on signed integers and floats (the minimum value throws) and is
  an error on unsigned types; `+` is a no-op; `!` is for `bool`; `~` for integers. **Bitwise operators**
  `& | ^ ~ << >>` are in the draft, on integers only; a shift count is any integer type and must be
  from 0 to just under the width or the shift throws; `>>` is arithmetic for signed and logical for
  unsigned; `<<` discards the bits shifted out. `&`, `|`, `^` are not defined for `bool`.
- **Precedence, highest to lowest**: postfix (call, index and slice, `.`, `x++`, `x--`); `**`
  (right-associative; binds tighter than a unary minus on its left, so `-2 ** 2` is `-4`, and the
  exponent may be unary); prefix (`+ - ! ~ ++ -- move &mut`); `* / %`; `+ -`; `<< >>`; `&`; `^`; `|`;
  ordering comparisons (chained); `== !=`; `&&`; `||`; `a if c else b` (right-associative).
- **Operators map to core interfaces** (`Equatable` for `==`, `Comparable` for ordering, `Number` and
  friends for arithmetic), implemented by the primitive types and by user classes, so generic code can
  use operators through bounds and a user class can define them. In 1.0 only same-type operations
  (`Self op Self -> Self`); operators between different types come later.
- `+` joins two strings only. `==` is defined for numeric types (after widening), `bool`, `char`,
  `string`, arrays of such, and `Equatable` types; ordering for numeric types, `char`, `string`, and
  `Comparable` types. Classes and enums have no automatic equality.

- **Lambdas and closures (batch 3).** A lambda is the named-function form without a name: `fn(x) -> T
  { body }`, with parameter types and `-> T` optional when the expected function type provides
  them; `move fn(x) { ... }` owns its captures. Capture model: a non-capturing lambda is a plain
  function value; a borrowing lambda (the default) captures by reference (shared if only read,
  exclusive if it mutates), is reference-carrying, and cannot escape its scope; a `move` lambda
  copies what it captures if its type is simple, moves it otherwise, and may escape inside a `Box<fn(...)>`.
  `fn(A) -> R` as a *parameter* type is implicitly generic over the concrete closure; as a variable,
  field, or element type it holds only a non-capturing function; `&fn`, `&mut fn`, and `Box<fn>`
  hold any closure. A closure that only reads is callable through `&`; one that mutates needs
  `&mut`; one that moves a captured value out is callable once. `&mut` may be applied to a
  temporary. Calling a function value uses `f(x)`.
- Open: whether a generator function may hold references. Proposed: no, in 1.0 (a generator function
  takes only by-value parameters), because `generator<T>` does not name its state and the escape
  rules could not see a held reference; allowing it later is compatible.

## 19. Statements and control flow [PLANNED]

Decided 2026-11-20 (spec chapter 5).

- **Conditions keep their parentheses** (`if (c) { }`, `while (c) { }`, `for (...) { }`) and braces are
  mandatory; `else if` is the only form after `else` without its own brace. The `for-in` form is
  consistent with them: `for (s in names)` and `for (s: string in names)` (annotation optional,
  §18).
- **Loops**: `while (c) { }`, **`do { } while (c);`** (the body runs at least once; names declared in
  the body are not visible in the condition), the C-style `for (init; cond; step)`, and `for-in`.
  No labeled `break`/`continue` in 1.0 (a label would resemble a declaration; addable later).
- **Shadowing is not allowed**: a declaration may not reuse a name already visible from an
  enclosing scope (a local, a parameter, or a module-level name), so one rule covers it.
- **Results must be handled**: an expression statement whose type is `Result` is an error unless it
  is explicitly discarded with `_ = f();`. Only `Result` is special-cased.
- Unreachable code after `return`, `break`, `continue`, or `throw` is not an error (an implementation
  may warn). A source being iterated cannot be changed in the loop body while it is borrowed (§2).
- **`match` is the only multi-way branch; `switch` is dropped.** Patterns: variant patterns with field
  bindings (by declared field name; `Variant(field: name)` renames), literal patterns (integers,
  chars, bools, strings), **or-patterns** `p1 | p2` (every alternative binds the same names with the
  same types), a catch-all binding `name`, the wildcard `_`, and **guards** `pattern if condition ->`
  (a guarded arm does not count toward exhaustiveness). No nested patterns and no range patterns in
  1.0 (addable later; ranges are written with a guard). A statement `match` has block arms; an
  expression `match` has expression arms of one common type. The scrutinee follows the uniform rule
  (plain place borrows, `&mut place` mutable, `move place` consumes); a pattern may not be
  unreachable.

## 20. The core library contract [PLANNED]

Decided 2026-12-01 (spec chapter 11, batch 1).

- **Scope.** The core contract is only what the language itself names: `Object`, the exception classes
  that operations throw, `Option`, `Result`, `Void`, `Box`, `ArrayList` (comprehensions produce one),
  the interfaces used by operators, `for-in` and f-strings, and the primitive bindings (numeric
  conversions, since `as` is gone). Everything else (`HashMap`, `StringBuilder`, `fs`, `io`, `regex`,
  `math`, `ranges`, `cli`) is std, versioned separately. Every core name is in scope without an
  import (the prelude), including the bare `Some`, `None`, `Ok`, and `Err`.
- **Consuming receivers are in the language**: a method may take `this` by value
  (`fn unwrap(this) -> T`). Calling it moves the receiver in (a place is moved from, a temporary is
  consumed); inside, `this` is an owned binding dropped at the end unless moved or returned. Needed to
  extract an owned value from `Option<File>` without partial moves. Supersedes the §2 note that
  consuming receivers were out of scope.
- **Exceptions**: `Exception` (message, optional cause), `ArithmeticException` with
  `OverflowException` and `DivisionByZeroException`, `IndexOutOfBoundsException`,
  `InvalidConversionException`, `InvalidArgumentException`, `UnwrapException`; open by default.
  `IOException` belongs to std.
- **Operator interfaces**: `Comparable { compare(&this, other: &Self) -> int32 }` for the ordering
  operators (a float's `compare` uses IEEE total order, so inside generic code NaN sorts last, while
  the built-in `<` on a concrete float stays IEEE); `Number` (`add sub mul div rem`), `Signed from
  Number` (`neg abs`; unsigned types lack it), `Integer from Number` (`pow`, bitwise operators and
  shifts). Same-type operations only.
- **`Object`** carries: `toString(&this) -> string` (default: the class name for a class; for an enum,
  `Enum.Variant`, with its public payload), `format(&this, spec: string) -> string` (the f-string hook;
  the default accepts only the empty spec), `typeName(&this) -> string`, and the type tests
  `isInstance<T>()`, `isExactly<T>()`, `downcast<T>()`. There is no identity, so **no default equality or
  hashing**: the typed interfaces **`Equatable { equals(&this, other: &Self) -> bool }`** (for `==` and
  `!=`) and **`Hashable { hash(&this) -> int64 }`** (equal values have equal hashes) are opt-in, like
  `Comparable`; a later `derive` could generate them. Java's `clone` is the copy hook and `finalize` the
  drop hook.
- **Iteration is by interfaces**: `Iterator<T> { next(&mut this) -> Option<T> }`;
  `Iterable<T, I: Iterator<T>> { iter(&this) -> I }` (borrowed elements, `for (x in c)`);
  `IterableMut<T, I>` (`iterMut(&mut this) -> I`, for `&mut c`); `IntoIterable<T, I>`
  (`intoIter(this) -> I`, for `move c`). Arrays, strings, slices, and generators are built in.
- **Library principle (batch 2).** A violated precondition throws (`IndexOutOfBoundsException`,
  `InvalidArgumentException`), like `list[i]`; an expected outcome returns `Option` or `Result` (an empty
  list on `removeLast`, a missing key, a parse failure).
- **`Option<T>`** (`Some(value: T) | None`): `isSome`, `isNone`, `unwrap(this) -> T` (throws
  `UnwrapException`), `unwrapOr(this, default: T) -> T`, `take(&mut this) -> Option<T>`,
  `asRef(&this) -> Option<&T>`, `asMut(&mut this) -> Option<&mut T>`, `map<U>(this, f: fn(T) -> U)`,
  `andThen`. **`Result<T, E>`** (`Ok(value: T) | Err(error: E)`): `isOk`, `isErr`,
  `unwrap(this) -> T` (throws `UnwrapException` whose message includes the error's `toString()`),
  `unwrapOr`, `map`, `mapErr`, `andThen`, `ok(this) -> Option<T>`, `err(this) -> Option<E>`. There are no
  extension methods, so these sets are closed; additions are later fls minor versions.
- **`Void`**: a class with no fields, `Void()`, equal to itself, `toString()` is `"void"`.
- **`Box<T>`**: the constructor accepts any `V` for which `&V` converts to `&T` (subclasses, interface
  implementers, closures); member access and calls auto-dereference; a new implicit conversion
  `&Box<T>` to `&T` (and `&mut`), one step possibly followed by an upcast; `unbox(this) -> T` throws
  `InvalidConversionException` if the contents are a strict subclass of `T`; always move-only; a drop
  runs the contents' own drop.
- **`ArrayList<T>`**: constructor, `length() -> int64`, `add`, `removeLast() -> Option<T>`,
  `get(i) -> Option<&T>`, `insert(i, value)` and `removeAt(i) -> T` (both throw on a bad index), `clear`,
  `asArray() -> &T[]`; `list[i]` and `list[a:b:s]` work through the core interfaces
  **`Indexable<T>`** (`length`, `at`, `atMut`) and **`Sliceable<T>`** (`asArray`, `asArrayMut`), which
  user types may implement. `Hashable` is core; `HashMap` is std.
- **Referring to library items (documentation convention).** An import line uses the full path
  (`import @firescript/std.collections.HashMap;`). Prose, headings, and tutorials use `std.` plus the
  module (`std.collections.HashMap`, `std.io.println`), a member is `Type.member` (`ArrayList.add`), a
  core item is the bare name noted as core (`Hashable`, `Option`), and a local module or other package
  uses the same dotted path as its import. The path in the docs is the path in the `import`. There is no
  `::`.
- **Core has its own path, `@firescript/core`** (`@firescript/core.Option`), and **a module's own
  declarations take precedence over prelude names**: prelude names are not "visible" for the
  no-shadowing rule, so a module may declare its own `Result`; the core one is then reached by its path.
- **Primitive bindings (batch 3, partly decided).** `checked*` operations return a `Result`, not an
  `Option`. Numeric extras in the core: floats get `sqrt`, `fusedMulAdd`, `floor`, `ceil`, `round`,
  `trunc`, `isNaN`, `isInfinite`, `isFinite`, `abs`; integers get `abs`, `floorDiv`, `floorMod`, and
  `min`/`max`/`clamp`; trigonometry, `exp`, `log`, float `pow`, and bit-counting helpers are
  `std.math`. `Char` has `toCodePoint() -> uint32` and `Char.fromCodePoint(cp) -> Result<char,
  InvalidConversionException>`; `String` has `isEmpty()`, `toUtf8()`, and `String.fromUtf8(bytes) ->
  Result<string, InvalidConversionException>`; every other string method is std, attached to `string`
  by std's own bindings. `toString` of integers is decimal, of `bool` `true`/`false`, of `char` and
  `string` the value itself, and of floats the shortest decimal that round-trips (`3.14`, `1.0`,
  `1.5e-7`, `NaN`, `inf`, `-inf`; positional for decimal exponents -5 to 15, scientific otherwise).
- **Bindings** are ordinary classes marked by the std-only directive `@bind(int8)`, named `Int8`..`Int64`,
  `UInt8`..`UInt64`, `Float32`/`Float64`/`Float128`, `Char`, `Bool`, `String`; the class name only supplies
  the namespace for static members (`Int8.MAX`, `Float64.NAN`, `Int32.parse(text) ->
  Result<int32, ParseException>`). A user class that happens to be called `Int8` is unrelated. The spec
  describes the result (the primitives have these members); `@bind` is an implementation matter.
- **Conversions are generic methods**, the target usually inferred from the declared type:
  `to<T>()` (checked: throws `InvalidConversionException` if the value does not fit; float to integer
  truncates toward zero and throws on NaN, infinity, or out of range; integer to float is correctly
  rounded), `wrappingTo<T>()` (integer to integer, keeping the low bits), and `saturatingTo<T>()`
  (clamps; NaN becomes 0). There is no cast syntax, Java-style or otherwise.
- **`checked*`** (`Add`, `Sub`, `Mul`, `Neg`, `Pow`, `Shl`, `Shr`) return `Result<Self,
  OverflowException>`; `checkedDiv` and `checkedRem` return `Result<Self, DivisionError>`, where
  `DivisionError` is a core enum `DivisionByZero | Overflow`. `wrapping*` and `saturating*` return plain
  values.
- **Naming convention** (recommended style, checked by an fsc lint that is on by default, not a compile
  error): types and enum variants `PascalCase`; variables, fields, and parameters `snake_case`;
  functions and methods `camelCase` (so a variable and a function of one name cannot clash in the single
  namespace); constants `UPPER_SNAKE_CASE`; modules and files `snake_case`.
- **Format specs** are Python's mini-language: `[[fill]align][sign][0][width][.precision][type]`, with
  `type` `d x X o b` for integers, `f e g` for floats, and `s` for strings; no thousands separator in 1.0.

## 21. Unpacking [PLANNED]

Decided 2026-12-08 (spec chapters 5 and 11).

- **A list of variables unpacks a value**, in a declaration (`a: int32, b: int32 = pair;`) and in a `for`
  clause (`for (i, name in source)`, annotations optional as for one variable). No parentheses, tuple
  literals, or tuple types.
- **`Pair` is the only unpackable type for now**, and joins the core contract because the language names
  it. `CopyablePair` gets no support: it is being dropped (§1.5).
- **Built to grow**: unpacking is defined over a type's ordered list of parts, never over "two fields".
  Adding a type means stating its parts. How user classes would opt in is not designed yet.
- One level only; a list declares new names and never assigns to existing ones.
