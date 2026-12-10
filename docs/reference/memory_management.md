# Memory Management

> Status: This is the authoritative specification of firescript's ownership-based memory model. The core model is [IMPLEMENTED]: moves, borrows (`&T`, `&mut this`), use-after-move diagnostics, borrow-escape detection, and deterministic compiler-inserted drops are all enforced by the current compiler. Features still [PLANNED] are marked inline (implicit copies, `move`, closures). Explicit copying is `x.copy()` and drop hooks (`fn drop(&mut this)`) are [IMPLEMENTED]. If another document conflicts with this page, this page takes precedence.

## Overview

firescript uses a deterministic ownership model rather than a tracing garbage collector. Values are categorized as either copyable or owned. Owned values move by default; borrowing (`&T`) provides a temporary, read‑only view *only for Owned types*. Copyable types are always passed and assigned by value (bitwise copy); they cannot be borrowed. The compiler inserts destruction (“drop”) at scope end and along all control-flow exits. Ordinary owned values incur no runtime reference counting.

This page is layered: first core concepts, then detailed rules. Other documentation pages should link here instead of redefining terminology.

## Core Concepts (Concept Map)

1. Categorize each value: copyable or owned
2. Moving an Owned value transfers ownership; the previous binding becomes invalid
3. Borrowing (`&T`) is only allowed for Owned types; it grants a read-only, non-owning view tied to the original owner’s lifetime
4. Copyable types are simply copied; “move” is indistinguishable from copy; borrowing does not exist for Copyable types
5. The compiler performs last-use analysis to place deterministic drop points (Owned types only)
6. Scope exit drops any remaining owned values
7. Duplication is explicit: `x.copy()` makes an independent deep copy of a copyable value, owned or not ([IMPLEMENTED]; see [Classes](./classes.md))

## Terminology

Core terms (Copyable, Owned, Move, Borrow, Clone, Drop) are defined centrally in the glossary. This document applies those definitions normatively and adds the constraint:

- Borrow (`&T`) is only defined for Owned types. Attempting to borrow a Copyable type (e.g., `&int`) is a compile error.

## How This Interacts With Other Features

- Scoping: Scope exit triggers drops of any still-owned values (see [Scoping](./scoping.md)).
- Functions: Owned parameters move; borrowed parameters (`&T`) (Owned types only) do not transfer ownership (see [Functions](./functions.md)).
- Future Closures: Captures of Owned variables default to move; borrow captures are allowed only if the closure cannot escape.

## Detailed Rules

### 1. Value Categories

- Copyable: Fixed-size scalars with no destructor (e.g., `intN`, `floatN`, `bool`, `char`). These values are stored on the stack. Copy is bitwise; there is no drop. Borrowing a Copyable type is disallowed (`&int` is invalid).
- Owned: Heap-backed or resource-managing values (e.g., user-defined objects, closures, arrays, strings). These values are stored on the heap with pointers on the stack. Ownership is unique; assignment/pass/return *moves* ownership. Destruction runs at drop points.

Duplicating a value is explicit via `x.copy()` [IMPLEMENTED]: it returns an independent deep copy (a string, array, class, enum or generic instance such as `ArrayList<T>`). A class can define its own copy with a `copy` hook, and a `drop` hook runs when a value is dropped; see [Classes](./classes.md). `a = b` still moves an Owned value.

### 2. Regions and Lifetimes

- Each lexical scope defines a region. An owned value lives in the region of its current owner.
- On scope exit, all owned values remaining in the region are dropped (reverse creation order).
- The compiler performs last-use analysis and inserts earlier drops when safe.
- Copyable values have no lifetime actions; they are ignored by drop logic.

Moving a value transfers it to the destination region:
- Passing to a function that takes `T` moves into the callee's region.
- Returning `T` moves into the caller’s region.
- Assigning to a variable moves into that variable’s region.

### 3. Function Parameters and Returns

Parameters may be:

- `T`: (T is Owned) callee receives ownership; caller loses it unless returned. All parameters default to move semantics.
- `&T`: (T is Owned) borrowed, read-only; callee cannot retain or return it in a longer-lived form. **Borrowing must be explicit.**

For Copyable types:
- There is only pass-by-value (copy). No borrow syntax is permitted. `intN`, `bool`, etc. are always copied; moves do not invalidate the source.

Returns:
- Returning `T` (Owned) transfers ownership to the caller.
- Returning `&T` (Owned) only allowed if the referenced value is owned by the caller (non-escaping). Borrow returns of Copyable types are invalid (they cannot be borrowed).

Notes:
- A by-value parameter `T` receives a **copy** of a value named at the call site [IMPLEMENTED]: `f(x)` copies `x` (the caller keeps and drops its own); `f(move x)` hands `x` over. A value that is not named (a call result, a constructor call) is passed on directly. A move-only type (a `unique` class, or one holding one) cannot be copied, so `f(x)` is `FS-VAL-0001` ("cannot be copied; use move"). If you want to borrow, you **must** use `&T`.
- There is no implicit borrowing - borrowing must be explicitly requested with the `&` marker.
- At call sites, passing a named owned value to a function expecting `T` copies it (write `move x` to hand it over); passing to `&T` borrows.
- Attempting to pass a Copyable value where `&T` is required is a type error (cannot borrow Copyable).
- **Generic Parameters Exception**: For generic type parameters (e.g., `&T` in a generic function), Copyable values are implicitly copied rather than borrowed. This allows generic functions to accept both Copyable and Owned types. For concrete (non-generic) Owned types, the borrow restriction still applies.

### 4. Borrowing Rules (Owned Types Only)

- Borrowing is only defined for Owned types.
- A borrowed `&OwnedType` is a non-owning, read-only view.
- A borrow cannot be stored in any owned field or global location that outlives the borrow expression/call.
- Mutability of Owned values occurs via methods with a `&mut this` receiver (mutable borrow) or a consuming `this` receiver ([PLANNED]).
- If a function must retain or store a value, it must take ownership (`owned T`) or copy (`x.copy()`) inside the borrow’s scope.

TL;DR: Borrowing passes a read-only pointer.

### 5. Closures and Coroutines [PLANNED]

- Capturing by move transfers ownership into the closure’s region (Owned types only).
- Capturing by borrow is only allowed for non-escaping closures and only for Owned types.
- Copyable values captured are copied; no borrow form exists. (Copyable capture has no ownership effect.)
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
constructor, `this.super(...)`, enum variant payload) and `yield a` **copy** a value named by a bare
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

- Owned types may define a `drop(&mut this)` hook; see [classes](classes.md). User code never calls a drop: the language does, and the standard library's internal `__drop` (not callable from user code) is the compiler-inserted form.
- Drops occur deterministically:
  - At last use (if provable).
  - At scope exit.
  - Along all control-flow exits (return, break, exception).
- Moves prevent duplicate drops (previous binding invalidated).
- Copyable values never have drops.

Example (illustrative — user-defined `drop` is planned):

```firescript
f: File = File("log.txt");
f.writeAll("hello");
// f dropped here even on early return; a future File.drop could close a held descriptor.
```

### 7. Method Receivers

Every instance method must declare its receiver explicitly (`&this` or `&mut this`); constructors declare `&mut this`. Omitting it is a compile error, and `this` cannot be assigned. Method receiver kinds apply only to Owned types (Copyable methods implicitly copy the receiver):

- **Read-only borrow** `&this` — non-consuming, non-mutating. The method may read fields but the compiler rejects any assignment to `this.field`.
- **Mutable borrow** `&mut this` — non-consuming, mutating. The method may read and write fields. Use for constructors and state-modifying methods.
- **Consuming receiver** `this` [PLANNED] — takes ownership; caller's binding is invalid unless the method returns it.

For Copyable types:
- Methods always receive the value by copy; “consuming” semantics do not apply.

Consuming example ([PLANNED] — consuming receivers are not yet supported):

```firescript
// Future syntax
fn upgrade(this) -> Account {
  // ... mutate internal state
  return this;
}

acct = acct.upgrade(); // rebind because ownership moved and was returned
```

### 8. Control Flow and Last Use (Owned Types)

- Conditional joins: if both branches use a value, drop inserted after merge; otherwise at last branch that uses it.
- Loops: Values used across iterations drop after loop. Iteration-temporary owned values drop at iteration end.
- Copyable values ignored by last-use logic (always trivially copyable).

### 9. Conversions and Sharing

- To create multiple independent owners of an Owned value: `.copy()`.
- Opt-in reference-counted or shared abstractions may be provided (e.g., `Rc<T>`, `Arc<T>`, arenas). These layer explicit runtime or bulk management semantics on top of the ownership core.
- Copyable values never require sharing constructs.

### 10. Interop and Backends

- Native: Drops become direct destructor calls.

### 11. Diagnostics

- Use-after-move (Owned) is an error: primary note at move, secondary at invalid use.
- Illegal borrow of a Copyable type (e.g., `&int`) is an error: “Cannot borrow trivially copyable type ‘int’; pass by value.”
- Borrow escape detection flags returning or storing a borrow beyond its allowed lifetime.
- Deterministic destruction order may be visualized (tooling).

### Declaring a Copyable Class

A class may be annotated `copyable` to become Copyable if it satisfies:
1. All fields are Copyable.
2. No `drop` defined.
3. Fixed-size representation.
4. No disallowed interior references.

Example:

```firescript
copyable class Vec2 {
    public x: float32; // float32 is Copyable
    public y: float32;
}
```

`Vec2` values copy bitwise; moves do not invalidate the source.

## Examples

The following examples illustrate planned semantics. Some features (e.g., full last-use optimization) may not yet be implemented.

### Example: Move vs Copy (Takeaway: Owned moves; Copyable copies)

```firescript
o1: Object = Object(); // owned
o2: Object = o1;      // move; o1 invalid afterward
// print(o1);        // error: moved value

x: int8 = 42;
y: int8 = x;          // copy (Copyable); x still valid
print(x);           // OK
```

### Example: Copy (Takeaway: explicit duplication for Owned) [IMPLEMENTED]

```firescript
s1: string = "fire";
s2: string = s1.copy(); // independent
print(s1);
print(s2);
```

### Example: Borrowed Parameter (Owned only)

```firescript
fn length(&s: string) -> int32 {
    return s.length();
}

name: string = "firescript";
n: int32 = length(name); // borrow; name still valid
```

### Example: Invalid Borrow of Copyable (Compile Error)

```firescript
// ERROR: Cannot borrow Copyable type 'int8'; pass by value instead.
fn printIdBad(&v: int8) -> void {
    print(v);
}

// Correct version:
id: int8 = 10;
fn printId(v: int8) -> void {
    print(v);
}
printId(id);    // copies 'id'
print(id);      // still valid
```

### Example: Owned Parameter Consumed (Move)

```firescript
fn addUser(username: string) -> void;  // Plain 'string' means owned/move

u: string = "alice";
addUser(u);   // move; u invalid afterward
// print(u);  // ERROR: use after move
```

Or equivalently with explicit `owned`:

```firescript
fn addUser(owned username: string) -> void;  // Explicit owned

u: string = "alice";
addUser(u);   // move; u invalid afterward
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

## Summary of Borrowing Availability

| Kind | Copyable Types | Owned Types |
|------|----------|-------------|
| Borrow (`&T`) | Not allowed (error) | Allowed (read-only, non-owning) |
| Move | Degenerate (copy) | Transfers ownership; source invalid |
| Copy (`x.copy()`) | Not needed | Explicit, creates new owner |
| Drop | Not applicable | Invokes destructor deterministically |

Borrowing is intentionally restricted to Owned types to:
1. Preserve simplicity (no redundant alias form for scalars).
2. Keep ownership-focused diagnostics clear.
3. Avoid needless syntactic noise for trivially cheap copies.

If a future revision broadens Copyable to include large POD aggregates, this restriction may be reconsidered; until then it is normative.
