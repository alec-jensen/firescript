# Collections (`std.collections`)

The `std.collections` module provides `ArrayList<T>` (a dynamically-growable array) and
`HashMap<K,V>` (a hash table).

> Status: `ArrayList<T>` `add`/`removeLast`/`get`/`set`/`size`/`enumerate` and `HashMap<K,V>`
> `set`/`get`/`has`/`remove`/`size` are all [IMPLEMENTED] and tested, as are `ArrayList<T>.contains`
> and `ArrayList<T>` equality.

## `ArrayList<T>`

```firescript
class ArrayList<T> implements Equatable where T: Equatable {
    public fn ArrayList(&mut this);

    public fn size(&this) -> int32;

    public fn add(&mut this, value: T);
    public fn removeLast(&mut this) -> T;

    public fn get(&this, i: int32) -> T;
    public fn set(&mut this, i: int32, value: T);

    public fn contains(&this, &value: T) -> bool where T: Equatable;
    public override fn equals(&this, &other: Self) -> bool;   // when T is Equatable
}
```

**Example:**

```firescript
import @firescript/std.collections.ArrayList;
import @firescript/std.io.println;

v: ArrayList<int32> = ArrayList<int32>();
v.add(10);
v.add(20);
v.add(30);
println(v.size());   // 3
println(v.get(1));     // 20

v.set(1, 99);
println(v.get(1));     // 99

last: int32 = v.removeLast();
println(last);          // 30
println(v.size());   // 2
```

**Methods:**

- `size()`: Number of elements currently stored.
- `add(value)`: Appends `value`, growing the backing buffer (capacity doubles, starting
  at 4) if needed.
- `removeLast()`: Removes and returns the last element; safe to call on an `ArrayList<T>`
  of any `T` that can be copied. Traps (`IndexOutOfBounds: index -1, length 0`) on an
  empty list.
- `get(i)` / `set(i, value)`: Read or overwrite the element at index `i`. `i` must be in
  `[-size(), size())` (a negative index counts from the end, as for core arrays); anything
  else, including an index inside the spare capacity, traps with
  `firescript runtime error: IndexOutOfBounds: index N, length L` [IMPLEMENTED].
- `reverse()`: Reverses the elements in place, in time proportional to the size [IMPLEMENTED]. Works
  for every element type. Each swapped element is copied and its original dropped, so a class's
  `copy` and `drop` hooks run; the middle element of an odd-sized list is not touched.
- `contains(value)`: Whether some element equals `value` [IMPLEMENTED]. It exists only when `T` is
  `Equatable`: an `ArrayList<T>` of any other type is an ordinary list, and calling `contains` on it
  is `FS-TYPE-0012`. The elements are compared in place, so nothing is copied or dropped.
- `a == b` / `a != b`: An `ArrayList<T>` is `Equatable` when `T` is [IMPLEMENTED]: two lists are
  equal when they have the same length and their elements are equal in order. Spare capacity does
  not count. Comparing lists of a type that is not `Equatable` is `FS-SEM-0014`.
- `copy()`: The built-in `x.copy()` returns an independent deep copy of the list: its own
  buffer (with the same spare capacity) and its own copy of every element, so a `string`
  list's strings are duplicated too [IMPLEMENTED]. `HashMap` and `Set` do not support `copy()` yet.

### Element types and ownership

`ArrayList<T>` itself always needs cleanup. Its destructor always frees its own backing buffer,
and (via a compiler-internal `@owns_elements` mechanism) also drops each live element
first when `T` itself needs cleanup (a `string`, an array, an enum, or a class that is not plain data) [IMPLEMENTED].
Class elements are stored inside the buffer itself, not in an allocation each [IMPLEMENTED]: an
`ArrayList<Doc>` (and a `HashMap` or `Set` of class values) allocates only its buffer, and growing
it moves the elements to the bigger buffer without running their `copy` or `drop` hooks.

Reading an element by value **copies it** [IMPLEMENTED]: `get(i)` (and `enumerate<T>`, which calls
`get()`) returns an independent copy, so the list keeps its own element and drops it exactly once
(`string` elements are duplicated, class elements are copied field by field or through their `copy`
hook). `add(v)` and `set(i, v)` take their argument with `move`; `set` drops the element it replaces;
`removeLast()` copies the last element out and drops the original. Changing a value read out of a list
changes only the copy: `row: ArrayList<bool> = grid.get(0); row.set(0, false); grid.set(0, row);`.
Changing the copy without keeping it (`grid.get(0).set(0, false);`) has no effect on the list, and the
compiler warns about it (`FSC-WARN-0001`) [IMPLEMENTED].
A move-only `T` (a `unique` class) cannot be read out by value, so `ArrayList<T>` is rejected at the
instantiation with `FS-VAL-0002`. A temporary copy (`grid.get(0).size()`) is not dropped yet.

**Example (`string` elements):**

```firescript
import @firescript/std.collections.ArrayList;
import @firescript/std.io.println;

names: ArrayList<string> = ArrayList<string>();
names.add("Alice");
names.add("Bob");
names.set(1, "Robert");
last: string = names.removeLast();
println(last);            // Robert
println(names.size());  // 1
```

## `enumerate<T>`

```firescript
fn enumerate<T>(&v: ArrayList<T>) -> generator<Pair<int32, T>>;
```

Yields `(index, value)` pairs as `Pair<int32, T>` while iterating an `ArrayList<T>`. Calls
`get()` internally, so each value is a copy of the element.

```firescript
import @firescript/std.collections.ArrayList;
import @firescript/std.collections.enumerate;
import @firescript/std.types.Pair;
import @firescript/std.io.println;

v: ArrayList<int32> = ArrayList<int32>();
v.add(10);
v.add(20);
v.add(30);

for (pair: Pair<int32, int32> in enumerate(v)) {
    println(pair.first);   // index
    println(pair.second);  // value
}
```

## `HashMap<K,V>`

```firescript
class HashMap<K, V> {
    public fn HashMap(&mut this);

    public fn size(&this) -> int32;

    public fn set(&mut this, key: K, value: V);
    public fn has(&this, key: K) -> bool;
    public fn get(&mut this, key: K) -> V;
    public fn remove(&mut this, key: K) -> V;

    public fn keys(&this) -> ArrayList<K>;
    public fn values(&this) -> ArrayList<V>;
}
```

An open-addressing hash table with linear probing and tombstones, growing (capacity
doubles, starting at 8) when the load factor crosses 70%.

### Iterating: `keys()` and `values()`

`keys()` returns a new `ArrayList<K>` with a copy of every key, and `values()` a new
`ArrayList<V>` with every value. Both list entries in the table's internal slot order
(not insertion order), and `values()[i]` belongs to `keys()[i]` as long as the map is not
changed between the two calls. Loop over the result with an index loop or `enumerate`:

```firescript
import @firescript/std.collections.HashMap;
import @firescript/std.collections.ArrayList;
import @firescript/std.io.println;

counts: HashMap<string, int32> = HashMap<string, int32>();
counts.set("apple", 3);
counts.set("pear", 5);

ks: ArrayList<string> = counts.keys();
for (i: int32 = 0; i < ks.size(); i++) {
    println(ks.get(i));
}
```

- `keys()` copies each key, so the returned list and the map each own their keys, and the list
  stays valid when the map changes.
- `values()` returns a copy of each value, in the same order as `keys()` [IMPLEMENTED]; the list and
  the map each own theirs.

**Example:**

```firescript
import @firescript/std.collections.HashMap;
import @firescript/std.io.println;

ages: HashMap<string, int32> = HashMap<string, int32>();
ages.set("Alice", 30);
ages.set("Bob", 25);
println(ages.size());        // 2
println(ages.has("Alice"));    // true
println(ages.get("Alice"));    // 30

ages.set("Alice", 31);         // overwrite
println(ages.get("Alice"));    // 31

removed: int32 = ages.remove("Bob");
println(removed);              // 25
println(ages.has("Bob"));      // false
```

**Methods:**

- `size()`: Number of entries currently stored.
- `set(key, value)`: Inserts or overwrites the entry for `key`.
- `has(key)`: Returns whether `key` is present.
- `get(key)` / `remove(key)`: Only well-defined when `has(key)` is `true` first -- like
  core array indexing (and `ArrayList<T>.get()`), there's no presence check. Calling either for
  an absent key reads whatever currently occupies the slot probing would have chosen for
  an insert, which for a removed slot can be a stale pointer for a `V` that needs cleanup. Always check
  `has()` first.
  - `remove(key)` copies the stored value out, drops the original and marks the slot a tombstone in
    the same operation, so it's safe to call for any `V` that is not move-only -- matching
    `ArrayList<T>.removeLast()`.
  - `get(key)` returns a copy of the value and leaves the entry in place (like `ArrayList<T>.get()`);
    the map keeps its own value and drops it exactly once. `set` on an existing key drops the old value.

### Key type restrictions

`HashMap<K: Hashable, V>` and `Set<T: Hashable>` require a `Hashable` key or element type
[IMPLEMENTED] (see [Hashable](../interfaces.md#hashable-implemented)): an integer type, `bool`, `char`, `string`,
an enum whose payloads are all `Hashable`, or a class that `implements Hashable` with its own `equals`
and `hash`. Floating-point types and arrays are not. Any other type is the compile error `FS-TYPE-0012`,
and a generic class that uses these collections declares the bound on its own type parameter (bounds are
never inferred).

Keys and elements are copied (when the table grows, and by `keys()` / `items()`), so a move-only
(`unique`) type cannot be one: `FS-VAL-0002`. A class key follows the usual value rules: each copy the
collection makes is dropped exactly once. Changing a key after it is stored is not possible, since
`keys()` and `items()` return copies.

### Why no `Option<V>` for "not found"?

`get()`/`remove()` return `V` directly rather than `Option<V>` -- use `has()` first (or, for
`remove()`, rely on it being safe to call unconditionally; see above). This is no longer a
representation-gap workaround: nullable *scalar* types now carry a real "has a value" tag
(see `docs/changelog.md`'s 0.6.0 entry), so `Option<V>(null)` vs. `Option<V>(value)` is
correctly distinguishable for any `V`, including primitives. Switching `get()`/`remove()` to
return `Option<V>` is a viable, purely additive follow-up (it doesn't need any further compiler
work) -- it just hasn't been done in this release, to keep this change scoped to the
compiler-level fix.

## Usage Notes

- `ArrayList<T>`/`HashMap<K,V>` are built on compiler intrinsics private to `std/collections/`:
  `fs_rt_array_new<T>`/`fs_rt_array_copy<T>` allocate/copy a `T[]` buffer of a
  runtime-determined element count (ordinary fixed-size arrays can only be sized by a
  compile-time literal). These are not user-facing API.
- `Stack<T>`, `Queue<T>`, and `Deque<T>` are planned follow-ups (see
  `docs/internal/version_planning.md`'s 0.6.0 "Griffin" milestone) -- not yet implemented.

## `Set<T>`

[IMPLEMENTED]

```firescript
class Set<T: Hashable> implements Equatable {
    public fn Set(&mut this);

    public fn size(&this) -> int32;

    public fn add(&mut this, value: T) -> bool;
    public fn has(&this, &value: T) -> bool;
    public fn remove(&mut this, &value: T) -> bool;

    public fn items(&this) -> ArrayList<T>;
    public fn equals(&this, &other: Self) -> bool;
}
```

A hash set: every element appears at most once.

- `add(value)` stores `value` unless an equal one is already there, and returns whether it was added.
  The set takes ownership of the value.
- `has(value)` and `remove(value)` only borrow their argument. `remove` returns whether there was an
  element to remove.
- `items()` returns a new `ArrayList<T>` with a copy of every element, in internal order (not
  insertion order). Use it to loop over a set.
- `T` must be `Hashable`, like a `HashMap` key (see [Key type restrictions](#key-type-restrictions)).
- `a == b` (and `a != b`) compares two sets of the same type: equal when they have the same size and
  every element of one is in the other, whatever order they were added in. A `Set` is not `Hashable`.

```firescript
import @firescript/std.collections.Set;
import @firescript/std.io.println;

seen: Set<char> = Set<char>();
for (ch: char in "mississippi")
{
    seen.add(ch);
}
println(seen.size());     // 4
println(seen.has('s'));   // true
```
