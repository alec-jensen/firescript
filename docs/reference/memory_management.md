# Memory Management

> Status: This is the authoritative specification of firescript's ownership-based memory model. The core model is [IMPLEMENTED]: copies and moves, borrows (`&T`, `&mut T`, `&mut this`) of every type, use-after-move diagnostics, borrow-escape detection, and deterministic compiler-inserted drops are all enforced by the current compiler. Features still [PLANNED] are marked inline (closures, consuming receivers, borrow returns, inline storage of classes held in enum payloads). Explicit copying is `x.copy()` and drop hooks (`fn drop(&mut this)`) are [IMPLEMENTED]. If another document conflicts with this page, this page takes precedence.

## Overview

firescript uses a deterministic ownership model rather than a tracing garbage collector. Every value can be copied unless its type is *move-only* (a `unique` class, a generator, or a type holding one). Assigning or passing a named value copies it; `move x` hands it over. Borrowing (`&T`, `&mut T`) gives a temporary view of a value of any type without copying it. The compiler inserts destruction ("drop") for values that need it along all control-flow exits. Ordinary values incur no runtime reference counting.

A program never declares how a class is copied or stored [IMPLEMENTED]: what a type can do is derived from what it holds (see [Value kinds](#1-value-kinds)).

This page is layered: first core concepts, then detailed rules. Other documentation pages should link here instead of redefining terminology.

## Core Concepts (Concept Map)

1. A type is plain data (primitives, and classes made only of plain data), needs cleanup (strings, arrays, enums, classes holding one), or is move-only (`unique` classes, generators, and anything holding one); this is derived, never declared
2. `a = b` and by-value arguments copy; `move x` transfers ownership and the previous binding becomes invalid
3. Borrowing (`&T` read-only, `&mut T` mutable) works for every type; it does not transfer ownership
4. Plain data is copied bitwise and never dropped
5. A value that needs cleanup is dropped at the end of the scope that declares it (in reverse declaration order, and on every early exit), not after its last use
6. Module-level variables are dropped at normal program end, in reverse declaration order
7. Explicit duplication: `x.copy()` makes an independent deep copy of any value that is not move-only ([IMPLEMENTED]; see [Classes](./classes.md))

## Terminology

Core terms (Move, Borrow, Copy, Drop) are defined centrally in the glossary. This document applies those definitions normatively.

## How This Interacts With Other Features

- Scoping: Scope exit triggers drops of any values still held (see [Scoping](./scoping.md)).
- Functions: by-value parameters receive a copy (or a moved value); borrowed parameters (`&T`, `&mut T`) do not transfer ownership (see [Functions](./functions.md)).
- Future Closures: Captures default to move; borrow captures are allowed only if the closure cannot escape.

## Detailed Rules

### 1. Value kinds

Each concrete type has three derived properties [IMPLEMENTED]:

- *Plain data*: a copy is a bitwise copy and nothing needs cleaning up. Primitives (`intN`, `uintN`, `floatN`, `bool`, `char`) are plain data, and so is a class all of whose fields (including inherited ones) are plain data, that defines no `copy` or `drop` hook and is not `unique`. A generic class is judged per instantiation: `Pair<int32, bool>` is plain data, `Pair<string, int32>` is not.
- *Needs cleanup*: strings, arrays, enums, and any class holding one (or defining a `drop` hook). Copying duplicates what the value holds (a string's characters, an array's elements, a class's fields or its `copy` hook); the value is dropped exactly once.
- *Move-only*: a `unique` class (and its subclasses), a generator, and any array, class or enum holding a move-only value (unless a class defines a `copy` hook). It cannot be copied (`FS-VAL-0001`, "cannot be copied; use move").

Storage today [IMPLEMENTED]: a plain-data class is stored inline everywhere (a local, field or array element holds the value itself). Every other class value used as a local variable, a by-value parameter or a return value is stored inline too: it lives in the function's own stack slot, a by-value argument is handed to the callee in the caller's slot and a by-value result is written straight into the caller's slot, so making, copying, passing, returning, borrowing and dropping such values allocates nothing for the object itself. A nullable class local, parameter or return value (`Doc?`) holds the value inline with a presence flag; `null` is the flag being clear. A class-typed field is embedded in the object that holds it (nested classes are one block of memory, with no allocation per field): reading `o.inner` names the value inside `o`, so `o.inner.bump()` and `o.a.b.x = 1` change `o` in place, a by-value read copies it, and copying or dropping `o` copies or drops each embedded value with it. Each embedded class field keeps a presence flag, which is how a `C?` field holds `null`. Array elements are stored inline too: an array literal, a fixed-size array and the buffer of an `ArrayList`, `HashMap` or `Set` hold their class elements one after another in a single allocation, each with a presence flag. Reading `a[i]` names the element in place, so `a[i].bump()` changes it and a by-value read copies it; storing an element drops the value it replaces; copying an array copies each element; dropping an array (whose length is known) drops each element exactly once, in index order; and a list that grows moves its elements byte for byte, running no `copy` or `drop` hook. A generator keeps a by-value class argument and its class locals inline in its frame, and hands each yielded class value to the loop without an allocation. A module-level class variable is stored inline in the program's global data, with a presence flag: reading it names the variable in place, assigning it drops the value it held, and it is dropped once, at program end. Inline storage of a class held in an enum payload is [PLANNED]: a payload still holds a pointer to a heap object of its own (storing a value there moves it into one). Enums, strings and the buffers of arrays stay heap-allocated. A class that is used as a nullable type anywhere in the program (`Point?`, or `Option<Point>`) is never treated as plain data, even if it only holds primitives.

A class cannot contain itself [IMPLEMENTED]: a class whose fields (directly, through a nullable field such as `next: Node?` or `Option<Node>`, through other classes, or through its base class) include the class itself is the compile error `FS-DECL-0053`, because an inline value cannot hold a copy of itself. Hold such values in an array or an `ArrayList` instead (`children: Node[]`); a `Box<T>` for single indirection is [PLANNED].

Duplicating a value explicitly is `x.copy()` [IMPLEMENTED]: it returns an independent deep copy (a string, array, class, enum or generic instance such as `ArrayList<T>`). A class can define its own copy with a `copy` hook, and a `drop` hook runs when a value is dropped; see [Classes](./classes.md).

### 2. Regions and Lifetimes

- Each lexical scope defines a region. An owned value lives in the region of its current owner.
- On scope exit, all owned values remaining in the region are dropped (reverse declaration order). See [Drop timing](#drop-timing).
- Plain-data values have no lifetime actions; they are ignored by drop logic.

Moving a value transfers it to the destination region:
- Passing `move x` to a function that takes `T` moves into the callee's region (a named value without `move` is copied).
- Returning `T` moves into the caller’s region.
- Assigning `move x` to a variable moves into that variable’s region.

### 3. Function Parameters and Returns

Parameters may be:

- `T`: by value; the callee receives its own value (a copy of a named argument, or the moved value with `move x`).
- `&T`: borrowed, read-only; the callee cannot change it, retain it or return it in a longer-lived form. **Borrowing must be explicit.**
- `&mut T`: borrowed, mutable; the callee's changes are made to the caller's value.

Any type can be borrowed [IMPLEMENTED]: a primitive (`fn addTo(&mut x: int32, d: int32)`), an array, a class (plain data or not) or a generic instance. A `&mut` borrow of a plain-data value (a primitive or an inline class) passes its address, so assignments in the callee reach the caller's variable, field or array element.

Returns:
- Returning `T` transfers ownership to the caller.
- Returning `&T` [PLANNED] will only be allowed if the referenced value is owned by the caller (non-escaping).

Notes:
- A by-value parameter `T` receives a **copy** of a value named at the call site [IMPLEMENTED]: `f(x)` copies `x` (the caller keeps and drops its own); `f(move x)` hands `x` over. A value that is not named (a call result, a constructor call) is passed on directly. A move-only type (a `unique` class, or one holding one) cannot be copied, so `f(x)` is `FS-VAL-0001` ("cannot be copied; use move"). If you want to borrow, you **must** use `&T`.
- There is no implicit borrowing - borrowing must be explicitly requested with the `&` marker.

### 4. Borrowing Rules

- A borrowed `&T` is a non-owning, read-only view; `&mut T` may change the value but not take it over.
- A borrow cannot be stored in any field or global location that outlives the borrow expression/call (a field or element read from a borrow is copied).
- Mutation through a method uses a `&mut this` receiver (mutable borrow); a consuming `this` receiver is [PLANNED].
- If a function must retain or store a value, it must take it by value or copy it (`x.copy()`) inside the borrow’s scope.

### 5. Closures and Coroutines [PLANNED]

- Capturing by move transfers ownership into the closure’s region.
- Capturing by borrow is only allowed for non-escaping closures.
- Plain-data values captured are copied.
- Escaping closures cannot have borrowed captures.

### 5b. Explicit move: `move x` [IMPLEMENTED]

`move x` hands a value over explicitly: `k: Handle = move h;`, `take(move h)`, `return move h;`,
`holder.g = move h;`, `Msg.Text(move s)`. The operand is the name of a local variable or a by-value
parameter (a `const` binding may be moved from); a field, array element, call result, module-level
variable inside a function, borrowed parameter or any other expression is `FS-VAL-0004`. After
`move x`, `x` is unusable (the existing use-after-move error, including a move inside a loop body that
would repeat); use after `move` is `FS-VAL-0003`. A moved variable can be assigned a new value and is
usable again afterwards. The source is not dropped; the new owner drops the value once. `move` of a value
that is not owned (an integer, a `bool`) is allowed and only reads it. Passing `move x` to a borrowed (`&`)
parameter is an error. `move` is a reserved word. See [07-values](../spec/07-values.md) (`value.move.*`).

### 5c. Assignment copies [IMPLEMENTED]

`b = a`, `T b = a;`, a field or element assignment `o.f = a;`, a by-value argument (function, method,
constructor, `this.super(...)`, enum variant payload), an array literal element (`[a]`) and `yield a` **copy** a value named by a bare
local or parameter: the copy is independent of `a` (a `string` is duplicated, an array element by element,
a class field by field or through its `copy` hook, an enum by its active variant), `a` stays usable and each
of the two is dropped once. A value that is not named (a call or constructor result) becomes the new value
directly. `return x;` with `x` exactly a local or by-value parameter is an implicit move.

Reading a **field, an array element or an enum payload (a `match` binding) by value copies it too**:
`T t = o.f;`, `t = a[i];`, `take(o.f)`, `o.g = p.f;`, `return this.f;` and `yield a[i]` each hand the
destination its own independent value, and the object, array or enum keeps its own, so both are dropped
exactly once. A read that only looks (`o.f.length()`, `&o.f`, `o.f == x`, a method receiver `o.f.m()`,
`&this`) does not copy. A `match` arm binding and the element variable of a `for-in` over an array are
read-only views of the container's storage: they are not dropped, and using one by value (`t = item;`)
copies it. Because a read copies, changing a value read out of a container (`list.get(0).add(1)`) changes
only the copy; write it back with `set`. A move-only value read this way is `FS-VAL-0001` (the same error as
a bare identifier); a generic class or function that reads a field, element or payload of its type parameter
by value cannot be instantiated with a move-only type (`FS-VAL-0002`); copying a borrowed parameter or a
field or element of one is allowed (the copy is owned). A temporary produced by a read, such as the copy
`list.get(0)` hands to `.size()`, is not dropped until a later task (it leaks, it does not double free).

### 6. Destruction and `Drop`

- A class may define a `drop(&mut this)` hook; see [classes](classes.md). User code never calls a drop: the language does, and the standard library's internal `__drop` (not callable from user code) is the compiler-inserted form.
- Drops occur deterministically at the end of the value's scope; see [Drop timing](#drop-timing).
- Moves prevent duplicate drops (previous binding invalidated).
- Plain-data values never have drops.

#### Drop timing [IMPLEMENTED]

A value is dropped at the **end of the scope that declares it**, not after its last use, so a guard-style
type (a class whose `drop` hook is the point, never used again after it is created) works:

- Bindings declared in the same block are dropped at the end of that block in **reverse declaration order**.
  By-value parameters are dropped after all of the function's locals, in reverse order.
- Leaving scopes early drops every binding of every scope being left, innermost scope first: `return`
  (after the return value has been evaluated; a returned local, `return x;` or `return move x;`, is moved out
  and not dropped), `break` and `continue` (the loop body's bindings, each iteration). Each loop iteration
  drops that iteration's bindings at the end of the body.
- A moved-out binding (`move x`) is not dropped. A binding moved out on only some branches of an `if` is
  dropped exactly once on the others, at the end of the branch that keeps it (not yet at the end of its own
  scope: that needs drop flags, [PLANNED]).
- Assigning a new value to a binding drops the old value at the assignment, after the right-hand side is
  evaluated. Assigning a class-typed field (`o.f = v;`, also `o.f = null;` on a `C?` field) drops the field's
  old value the same way; assigning a field of another type (a string, an array, an enum) does not drop its
  old value yet (a leak, [PLANNED]).
- An object drops its fields after its own `drop` hook (if any), each embedded class value exactly once.
- Module-level variables are dropped at normal program end (the end of the top-level code, or the return
  from `main()`), in reverse declaration order. Ending through `exit()` or a trap runs no drops.
- Locals of a generator body follow the same rules while it runs, and a by-value argument to a generator is
  copied into the generator like any by-value argument; a generator abandoned at a `yield` (a `for-in` left
  with `break`) does not drop the locals and parameters still live there [PLANNED].
- Temporaries (an unnamed call result used only as a receiver or operand) are dropped at the end of the full
  statement [PLANNED]; today some of them leak.

```firescript
unique class Guard {
    public name: string;
    fn drop(&mut this) { println("drop " + this.name); }
}

fn work() -> void {
    a: Guard = Guard("a");
    b: Guard = Guard("b");
    println("working");
}   // prints "working", then "drop b", then "drop a"
```

### 7. Method Receivers

Every instance method must declare its receiver explicitly (`&this` or `&mut this`); constructors declare `&mut this`. Omitting it is a compile error, and `this` cannot be assigned. Receivers work the same for every class, plain data or not:

- **Read-only borrow** `&this` — non-consuming, non-mutating. The method may read fields but the compiler rejects any assignment to `this.field`.
- **Mutable borrow** `&mut this` — non-consuming, mutating. The method may read and write fields. Use for constructors and state-modifying methods.
- **Consuming receiver** `this` [PLANNED] — takes ownership; caller's binding is invalid unless the method returns it.

Consuming example ([PLANNED] — consuming receivers are not yet supported):

```firescript
// Future syntax
fn upgrade(this) -> Account {
  // ... mutate internal state
  return this;
}

acct = acct.upgrade(); // rebind because ownership moved and was returned
```

### 8. Control Flow

- Drops follow scopes, not uses: see [Drop timing](#drop-timing).
- Loops: a binding declared in the loop body is dropped at the end of each iteration (and on `break` / `continue`); one declared before the loop is dropped at the end of its own scope.
- Plain-data values are never dropped.

### 9. Conversions and Sharing

- To create multiple independent owners of a value: `a = b` or `.copy()`.
- Opt-in reference-counted or shared abstractions may be provided (e.g., `Rc<T>`, `Arc<T>`, arenas). These layer explicit runtime or bulk management semantics on top of the ownership core.
- Plain-data values never require sharing constructs.

### 10. Interop and Backends

- Native: Drops become direct destructor calls.

### 11. Diagnostics

- Use-after-move is an error: primary note at move, secondary at invalid use.
- Writing the removed `copyable` class modifier is an error that says every class can be copied unless it is `unique` or holds a move-only value.
- Borrow escape detection flags returning or storing a borrow beyond its allowed lifetime.
- Deterministic destruction order may be visualized (tooling).

### Plain-data classes

A class is plain data without any annotation when its fields are plain data [IMPLEMENTED]:

```firescript
class Vec2 {
    public x: float32;
    public y: float32;
}
```

`Vec2` values are stored inline and copied bitwise; assigning one copies it and the source stays valid.

## Examples

The following examples carry their own status markers.

### Example: Copy vs Move [IMPLEMENTED]

```firescript
o1: Object = Object();
o2: Object = o1;        // copy; o1 still valid
o3: Object = move o1;   // move; o1 invalid afterward
// print(o1);           // error: moved value

x: int8 = 42;
y: int8 = x;            // copy (plain data); x still valid
print(x);               // OK
```

### Example: Explicit copy [IMPLEMENTED]

```firescript
s1: string = "fire";
s2: string = s1.copy(); // independent
print(s1);
print(s2);
```

### Example: Borrowed Parameter [IMPLEMENTED]

```firescript
fn length(&s: string) -> int32 {
    return s.length();
}

name: string = "firescript";
n: int32 = length(name); // borrow; name still valid
```

### Example: Borrowing a primitive [IMPLEMENTED]

```firescript
fn addTo(&mut x: int32, d: int32) -> void {
    x = x + d;
}

n: int32 = 5;
addTo(n, 10);   // n is now 15
```

### Example: Parameter Consumed (Move) [IMPLEMENTED]

```firescript
fn addUser(username: string) -> void { /* ... */ }

u: string = "alice";
addUser(u);        // copy; u still valid
addUser(move u);   // move; u invalid afterward
// print(u);       // ERROR: use after move
```

### Example: Returning Borrow (Owned Only, Non-Escaping) [PLANNED]

```firescript
// Future syntax — borrow return types are not yet supported
fn head(&xs: string[]) -> &string {
    return xs[0];   // OK: element owned by caller's array
}
```

### Example: Consuming Method [PLANNED]

```firescript
// Future syntax — consuming receivers are not yet supported
fn activate(owned this) -> Account {
    // mutate state
    return this;
}

acct = acct.activate(); // rebind with returned owned value
```

---

## Summary

| Kind | Plain data | Needs cleanup | Move-only |
|------|------------|---------------|-----------|
| Borrow (`&T`, `&mut T`) | Allowed | Allowed | Allowed |
| `a = b`, by-value argument | Bitwise copy | Deep copy | Error (`FS-VAL-0001`); use `move` |
| `move x` | Allowed | Transfers ownership; source invalid | Transfers ownership; source invalid |
| Copy (`x.copy()`) | Allowed | Explicit deep copy | Error |
| Drop | Nothing to do | Destructor runs deterministically | Destructor runs deterministically |
