# Changelog

firescript follows [Semantic Versioning](https://semver.org/). This makes it easier to understand the impact of changes in each release.

## Currently in Development

### New Language Features
- `move x` hands a value over explicitly: `k: Handle = move h;`, `take(move h)`, `return move h;`, `holder.g = move h;`. The operand is the name of a local variable or a by-value parameter (a `const` may be moved from); a field, array element, call result, module-level variable inside a function, borrowed parameter or other expression is `FS-VAL-0004`, and passing `move x` to a borrowed (`&`) parameter is an error. After `move x`, using `x` is the use-after-move error, and moving a variable declared outside a loop from inside the loop body is an error (it would be used again on the next iteration). It works for any value; moving an integer or other value that is not owned just reads it and makes the source unusable. `move` is how a value is handed over now that assignment copies (see Breaking Changes), and a moved variable can be assigned a new value and used again. See `docs/reference/memory_management.md` and `docs/spec/07-values.md`.
- Added `Set<T>` to `@firescript/std.collections`: a hash set that holds each element at most once, with `add` (returns whether it was new), `has`, `remove`, `size` and `items()` (an `ArrayList` copy for looping). Elements may be integer types, `bool`, `char` or `string`. See `docs/reference/std/collections.md`.
- Strings can be indexed: `s[i]` is the `char` at position `i`, with negative indices counting from the end. An out-of-range index traps with `IndexOutOfBounds`, and assigning to an element is a compile error. See `docs/reference/type_system.md`.
- Added `@firescript/std.process` with `exit(status: int32)`, which ends the program immediately with the given exit status from any depth of calls. Like a runtime trap it does not unwind: no destructors run and nothing is dropped. Output already printed is kept. See `docs/reference/std/process.md`.
- Added `keys()` and `values()` to `HashMap<K,V>`, each returning a new `ArrayList` (in the table's internal slot order, not insertion order; `values()[i]` matches `keys()[i]`). `keys()` copies every key, so it is safe for any `K` including `string`; `values()` has the same Copyable-only caveat as `get()`. `HashMap`'s internal `keys`/`values` storage fields were renamed `_keys`/`_values` to free the names. See `docs/reference/std/collections.md`.
- Interfaces can be declared. `interface Shape<T> from Named, Printable { fn area(&this) -> float64; fn merge(&this, &other: Self) -> Self; }` declares prototypes ending in `;` (methods are implicitly public; `Self` is the implementing type); a class lists interfaces with `class Circle implements Shape<float64>, Hashable`, optionally with a conditional-conformance clause (`class Pair<T, U> implements Hashable where T: Hashable, U: Hashable`, `T: A + B` joins bounds), and a method may carry its own `where` before its body (`fn contains(&this, &value: T) -> bool where T: Equatable { ... }`). Class members accept `public` and methods `override` (`public override fn area(&this) -> float64`); An interface method with a body is `FS-DECL-0034`, and an interface field, `static` method or constructor is `FS-DECL-0035`. `export interface` works like exporting a class. An interface cannot yet be used as a type. See `docs/spec/06-declarations.md`.
- Interface conformance is checked. A class that `implements` an interface must declare every prototype of it and of the interfaces it names in `from` (once each), each as `public override` with exactly the same receiver (`&this` vs `&mut this`), parameter types and return type; `Self` means the implementing class and a generic interface's type parameters are replaced by the type arguments (`implements Shape<float64>`). The methods are ordinary methods, called as usual. New compile errors: `FS-DECL-0030` (prototype not implemented), `FS-DECL-0025` (signature or visibility differs), `FS-DECL-0024` (implementing method not marked `override`), `FS-DECL-0023` (`override` on a method that overrides nothing), `FS-DECL-0008` (a name in `implements` is not an interface), `FS-DECL-0036` (a name in an interface's `from` list is not an interface), and `FS-DECL-0037` (an interface that uses `Self` in a parameter or return type used as a type). An exported class that names an interface its module does not export is also an error. Interfaces still cannot be used as types otherwise, and a `where` clause on `implements` is not yet conditional (the class must declare every prototype). See `docs/reference/classes.md`.
- Class members have visibility: `public`, `private` and `protected` go before a field, method, `static` method or constructor (`public fn area(&this) -> float64`, `protected name: string;`). A member is private unless marked; private means usable only inside the declaring class, `protected` also inside classes derived from it (in a derived class only through an expression of the derived class, so `this.name` works but `base.name` on a base-class parameter does not), and a private member of a base class is unusable in a derived class. Using a member from where its visibility does not allow (a field read or write, a method call, a static call or a constructor call, on a class in the same file or an imported one, generic or not) is the new compile error `FS-DECL-0004`, and giving one member two visibility modifiers is `FS-DECL-0002`. `internal` is not implemented yet. See `docs/reference/classes.md` and `docs/spec/06-declarations.md`.
- Generic functions can bound a type parameter by interfaces: `fn show<T: Named + Printable>(&a: T) -> string { return a.name(); }`, where each bound is an interface, optionally with type arguments (`T: Shape<float64>`). A type argument, explicit or inferred, must implement every bound (directly, through an interface's `from` chain, or through a base class), otherwise `FS-TYPE-0012`; inside the function a method call on a `T` resolves through the bounds, with `Self` meaning `T`, and compiles to a direct call on each concrete type. A bound that is not an interface (an unknown name, a class declared after the function) is `FS-TYPE-0013`, as is mixing an interface list with `Union<...>`, a built-in type or a constraint alias in one bound. Works for functions imported from another module. Operators on a `T` are unchanged. See `docs/reference/type_system.md`.
- Generic classes can bound a type parameter by interfaces too: `class Box<T: Named> { item: T; ... fn label(&this) -> string { return this.item.name(); } }`. Every type argument of `Box<X>` must implement every bound (`FS-TYPE-0012`) wherever the instance is named (declared types, constructor and static calls, nested generics, inferred type arguments), an enclosing type parameter passed on must be declared with the bound (`class Wrap<U: Named> { inner: Box<U>; }`; bounds are never inferred), and inside the class a method call on `T` resolves through the bounds. A class type parameter accepts interface bounds only: a class, built-in type, `Union<...>` or constraint alias there is `FS-TYPE-0013`. A method call on a `T` of an unbounded generic class used to say "Methods not supported for type T" and is now `FS-TYPE-0017`. Works for classes imported from another module.
- `Equatable` is a built-in interface (no import): `interface Equatable { fn equals(&this, &other: Self) -> bool; }`. A class implements it with `class Point implements Equatable { ... public override fn equals(&this, &other: Self) -> bool { ... } }`, and then `a == b` calls `a.equals(b)` and `a != b` is its negation (not separately overridable); both operands are only borrowed, so they stay usable. Inside a class `Self` now names the class (`&other: Self`). Primitives, `string`, `bool`, `char`, floats and enums (tag-only and data enums; a data enum needs Equatable payload types) are `Equatable` through the compiler, so `T: Equatable` accepts them and `==`, `!=` and `a.equals(b)` work on a bounded `T` (`fn same<T: Equatable>(&a: T, &b: T) -> bool { return a == b; }`, also on a `class Holder<T: Equatable>`), compiling to the native comparison or a direct `equals` call for each type argument. Concrete enum values can be compared with `==` and `!=` too. Arrays are not `Equatable`. `==` or `!=` on a class that does not implement it is the new compile error `FS-SEM-0014` (there is no identity comparison). A copyable class can now be borrowed (`&other: Self`, `&p: Pixel`); it was rejected for any copyable class whose name was longer than one letter. `HashMap<K, V>` and `Set<T>` now require `K: Equatable` / `T: Equatable`. See `docs/reference/classes.md` and `docs/reference/type_system.md`.
- `unique class` declares a move-only class (inherited by subclasses; not allowed on an interface or enum, `FS-DECL-0003`), and a class can declare the value hooks `fn copy(&this) -> Self` and `fn drop(&mut this)` (a hook takes no visibility modifier, `FS-DECL-0005`, and `drop` is written without `->`). A method named `copy` or `drop` with any other signature is `FS-VAL-0016` / `FS-VAL-0015`; a class with a `drop` hook must be `unique` or define a `copy` hook (`FS-VAL-0011`); a `unique` class, declared or inherited, cannot define a `copy` hook (`FS-VAL-0012`); user code cannot call a `drop` hook (`FS-VAL-0014`). A `drop` hook now runs when a value is dropped (see the entry below); `unique` does not yet make a class move-only in the existing ownership checks. See `docs/reference/classes.md` and `docs/spec/07-values.md`.
- `x.copy()` makes an independent deep copy of any copyable value: a primitive, `string`, array, class, enum (the active variant's payload) or generic instance such as `ArrayList<T>`; changing the copy never shows through the original. A class without a `copy` hook is copied field by field, each field through its own copy (a `string` field is duplicated, which also fixes `copyable class` values sharing one string when copied); a class with a `copy` hook gets the hook's result, in place of the derived copy and also when the class is a field of a class that is copied. `x.copy()` on a move-only type (a `unique` class, a class holding one, an array of one) is the compile error `FS-VAL-0001` ("cannot be copied; use move"), and on a class with a plain array field, whose length the compiler does not record, a compile error (`FS-SEM-0001`). The method `.clone()` never worked and does not exist; the explicit copy is `.copy()`. See `docs/reference/classes.md`.
- A class's `drop(&mut this)` hook now runs exactly once when an owned value of the class is dropped, before the class's own fields are dropped, then the base class's hook and fields (derived hook, derived fields, base hook, base fields). A `drop` hook on a `copyable class` does not run. See `docs/reference/classes.md`.

### Breaking Changes
- **`a = b` and by-value arguments now copy instead of move; use after a move needs `move`.** A declaration initializer (`b: T = a;`), an assignment (`b = a;`, `o.f = a;`), a by-value function, method or constructor argument, an enum variant payload argument and `yield a` copy a value named by a local or parameter: the copy is independent and `a` stays usable (and is dropped on its own). Programs that relied on the old move (using a value after passing it on being an error) now compile and copy; write `move a` to hand the value over without a copy. Use after `move` is the new error `FS-VAL-0003` (it was `FS-SEM-0001`), and assigning to a moved variable is allowed again. A move-only value (a `unique` class, or one holding one; an array of one; a generator) used where a copy would be made is `FS-VAL-0001` ("cannot be copied; use move"), so `this.h = h;` for such a value becomes `this.h = move h;`; a generic class or function that copies its type parameter rejects a move-only type argument (`FS-VAL-0002`). A borrowed parameter can now be copied (`copy: string = s;`, `Wrapper(s)`), where it was an error. `return x;` of a local or by-value parameter still moves. Reading a field, element or payload still aliases the container's value (not changed yet).
- **`move` is a reserved word.** It can no longer be used as a variable, function, field, class or type-parameter name; rename any identifier that uses it. It is the new prefix operator `move x` (see New Language Features).
- **The built-in `drop(x)` function is gone.** It was an internal function that user code could call by accident; it is now the standard-library-only `__drop`, and the language inserts every drop. Calling `drop(x)` is now the undefined-function error and calling `__drop(x)` from user code is `FS-VAL-0014` ("drop is called only by the language"). A class's `drop(&mut this)` hook is unchanged.
- **`unique` is a reserved word.** It can no longer be used as a variable, function, field, class or type-parameter name; rename any identifier that uses it. A method named `copy` or `drop` must now be the value hook of that name (`copy(&this) -> Self`, `drop(&mut this)`); any other signature is a compile error.
- **`==` and `!=` on a value of a type parameter need the bound `T: Equatable`.** In `fn same<T>(&a: T, &b: T) -> bool { return a == b; }` and in a method of `class Holder<T>` comparing two `T` values, the comparison is now the compile error `FS-TYPE-0017`; declare `<T: Equatable>`. Using `HashMap<K, V>` or `Set<T>` in your own generic code likewise needs the enclosing parameter declared `K: Equatable` / `T: Equatable` (bounds are never inferred). Other operators on a `T` are unchanged. `==` on a class that does not implement `Equatable` is `FS-SEM-0014`. `Equatable` is a reserved name: a class, interface or type parameter cannot be called `Equatable`.
- **Names must be imported.** Importing one name from a module no longer makes the rest of that module usable. Using a top-level name that only another module defines (a class, function or variable) without importing it, such as `HashMap` after `import @firescript/std.collections.ArrayList;` or `FileResult` after only `import @firescript/std.fs.File;`, is now the compile error `FS-IMP-0006` (`'HashMap' is defined in module '...' but not imported; add 'import @firescript/std.collections.HashMap;'`). It was previously accepted silently. Add the missing import, or import several names at once with `import @firescript/std.fs.{File, FileResult};`. Only the file you compile is checked.
- **Class members are private by default.** A field, method, static method or constructor that code outside its class uses (including a class's own constructor, called from another file or from a function) must now be marked `public`, or it is a compile error (`FS-DECL-0004`). Add `public` to every member you use from outside its class, or `protected` for a member only derived classes use. The standard library's classes already mark their API `public`.
- **A method call on a value of a generic function's type parameter must come from a bound.** In `fn f<T>(&a: T) { a.name(); }` the call is now the compile error `FS-TYPE-0017` (it previously produced an internal compiler error or a misleading diagnostic); bound the parameter with an interface (`fn f<T: Named>`).
- **New reserved words.** `interface`, `implements`, `override`, `where`, `public`, `private` and `protected` are now keywords, so none of them can be used as a variable, function, field, class or type-parameter name; `Self` is a reserved type name and cannot name a class, interface or type parameter. Rename any identifier that uses one of these words.

### Tooling
- The VS Code grammar and the language server's keyword completion know the new `move` keyword.
- The VS Code extension now auto-closes single quotes, and auto-closes quotes (and brackets) even when a character follows the cursor. Rebuild and reinstall the extension to pick it up.
- Completing a function or method in the editor now inserts the call parentheses: `read` becomes `read()`, and a function with parameters becomes `readBytes(bytes)` with the cursor on the first parameter and Tab moving to the next. Nothing is added if the name is already followed by `(`.
- Fixed the language server computing diagnostics, hover and completion from only the character you just typed instead of the whole file (it advertised incremental sync but read each edit as the full document). Symbol names, `.` member completion, hover and error squiggles now follow your real edits.
- The language server now completes members after `.`: typing `read_result.` lists that value's fields and methods (with types and signatures), `this.` lists the enclosing class's members, `Counter.` lists a class's static methods, `Color.` lists an enum's variants, and `.` after a call or field (`file.read().`, `read_result.data.`) follows the result type. Generic classes show their concrete types (`ArrayList<int32>.get` returns `int32`), classes from imported modules are included, and `string` and array values list their built-in methods. Restart the language server (or reinstall the extension) to pick it up. The VS Code extension also now runs the server from the firescript checkout, so it works when another folder (such as a separate project) is open; set `firescript.serverPath` or the `FIRESCRIPT_HOME` environment variable to point at the checkout.
- The VS Code grammar and the language server's keyword completion know the new `interface`, `implements`, `override`, `where`, `public`, `private` and `protected` keywords (and highlight `Self`).

### Bug Fixes
- A generic function or method can now return a generic class over its type parameters (`fn build<T>(v: T) -> Cell<T>`, `-> ArrayList<Cell<T>>`, a `Maker<T>` method returning `Cell<T>`); using the result failed with `Expected Cell<int32>, got Cell<T>`, and in a file with no imports the declaration was rejected with `Return type 'Cell' is not a declared type parameter`.
- A generic function imported from another module can be called with explicit type arguments (`build<int32>(7)`); it failed with `Expected Cell<int32>, got build<int32>`.
- A variable declared from a call into another module (`x: string = num();`, `w: Cell<string> = maker.wrap();`) is now checked against the declared type and reports `Type mismatch for variable 'x'. Expected string, got int32`. A mismatched function call crashed the compiler with an internal "FLIR verification failed" error, and a mismatched method call compiled without any error.
- A list of lists (`ArrayList<ArrayList<bool>>`) and other generic containers of generic objects now compile; they failed with `unknown class ArrayList<bool>[]`.
- Using a type you never imported (`ArrayList` with nothing imported from `std.collections`) is now reported, in the editor too, as `FS-IMP-0006` with the import line to add (`Unknown type 'X'` for a name nothing defines). It was previously accepted silently when the file had other imports, and compiling it crashed.
- `char` can now be used as a type in a file with no imports (`c: char = 'a';`, `-> char`); it was rejected with `Expected type` because it had no type keyword.
- Two `char` values can now be compared with `==`, `!=`, `<`, `<=`, `>` and `>=` (`if (ch == letter)`, `ch >= 'a' && ch <= 'z'`); this was rejected with `Cannot compare types char and char`. Chars are ordered by their code.
- `for (ch: char in someString)` now compiles; iterating a string with a `char` loop variable failed with an internal "FLIR verification failed" error (iterating with a `string` variable was unaffected).
- Using a value of an imported generic class (`ArrayList<int32>`, `HashMap<K,V>`, ...) after passing it to a function by value now reports the normal use-after-move error; it was not tracked as moved and crashed the compiler with an internal "FIR verification failed (FIRV-O1)" error. (Take it as `&list` to borrow instead.)
- A generic function whose parameter is a generic class over the function's own type parameter (`fn printList<T>(&list: ArrayList<T>)`) can now be called with explicit type arguments (`printList<int32>(keys)`); it failed with `expected type ArrayList<T>, got ArrayList<int32>`.
- Calling a method that an imported class does not have (`keys.length()` on an `ArrayList`, which has `size()`) no longer crashes the compiler with an internal "FIR verification failed" error; it is the normal `Type 'ArrayList<int32>' has no method 'length'` error.
- Postfix `++`/`--` applied to something other than a variable (`m.get(k)++`, `a[0]++`) now reports `'++' can only be applied to a variable, not to this expression; use an assignment such as 'x = x + 1'` instead of the misleading `Variable 'get' not defined`. (It was never supported; use `m.set(k, m.get(k) + 1)`.)
- `Type<Args>()` on a generic class in the same file, whose declared constructor takes no arguments but which has fields (`class Cell<T> { value: T; count: int32; fn Cell(&mut this) {...} }`), no longer fails with `Constructor 'Cell<int32>' expected 2 args, got 0`.
- Calling an instance method through its type name (`FileResult.result_status()`) on a class from another module, and using an operand with mismatched type in a binary operator when that operand is a method call on an imported class (`"status: " + result.result_status()`), no longer crash the compiler with an internal "FIR verification failed" error. Both are now ordinary compile errors that point at the offending expression: `'result_status' is an instance method of 'FileResult'; call it on an instance ...` and `Cannot implicitly convert 'int32' to 'string'; use '(value as string)' for explicit conversion` (or `Operator '...' not supported between types ...`).

## 0.6.0 - Griffin

### New Language Features
- Added `@firescript/std.collections` with `ArrayList<T>`, a dynamically-growable array (`add`, `removeLast`, `get`, `set`, `size`, `enumerate<T>`, capacity-doubling growth). `removeLast()`/`add()`/`set()` are safe for any element type, including Owned types (`string`, classes) — `ArrayList<T>`'s destructor drops each live element before freeing its own backing buffer. `get()` (and `enumerate<T>`, which calls it internally) reads an element out by value without shrinking the tracked length, which is only safe for Copyable-ish `T` (numeric types, `bool`, `char`) until `Owned`/`Copyable` generic constraints exist to enforce it — see `docs/reference/std/collections.md`.
- Added `HashMap<K,V>` to `@firescript/std.collections`: an open-addressing hash table (`set`, `get`, `has`, `remove`, `size`, capacity-doubling growth at a 70% load factor). `set()`/`has()`/`remove()` are safe for any `K`/`V`; `get()` has the same Copyable-`V` caveat as `ArrayList<T>.get()`, and `get()`/`remove()` are only well-defined after checking `has()` (no bounds/presence check, matching core array indexing). `K` is restricted to a fixed hashable set (integer types, `bool`, `char`, `string`) since firescript has no `Hashable` trait yet — see `docs/reference/std/collections.md`.
- Class fields may now be declared as an unsized array type (`data: int32[];`); fixed-size array fields (`data: int32[10];`) remain unsupported.
- Added `.upper()` and `.lower()` methods on `string`, alongside the existing `.length()` — ASCII case folding (`'a'..'z'` / `'A'..'Z'`); non-letter bytes pass through unchanged. No import needed.
- Added `enum` declarations, e.g. `enum Shape { Circle(radius: float64), Rectangle(width: float64, height: float64), Point }`. Enums are owned types (heap-allocated, like classes without an explicit `copyable` annotation), lowered to a tagged-union layout where variants share the same payload storage. Variants are constructed with `EnumName.Variant` / `EnumName.Variant(args...)` syntax (e.g. `Color.Red`, `Shape.Circle(3.0)`); construction is positional, in declaration order. Payload fields may be any type, including owned types (`string`, classes, other enums) — owned payload data is correctly dropped when the active variant goes out of scope, and only the active variant's fields are ever freed. Generic enums (`enum Foo<T>`) are not yet supported and produce a clear compile error rather than miscompiling.
- Added `match` as a reserved keyword and `match <expr> { <pattern> -> <body>, ... }` expressions, for destructuring `enum` values. Patterns match a bare `EnumName.Variant`, a payload-carrying `EnumName.Variant(bindings...)`, or a wildcard `_`. Payload bindings resolve by the variant's declared field name (`Circle(radius) -> ...`), not position, and can be renamed with `field: local` (`Circle(radius: r) -> ...`); a field can be left out of the pattern entirely if the arm doesn't need it. Match is exhaustiveness-checked at compile time: every variant must be covered by an arm, or a trailing `_` wildcard arm must be present; duplicate arms for the same variant, a wildcard arm followed by more arms, and patterns naming a field the variant doesn't declare (or binding the same field twice) are all compile errors. Payload bindings are read-only borrows scoped to their arm. `match` works both as a statement (an arm body is a `{ }` block or a single expression such as a call) and, when every arm body is a plain expression, as a value-producing expression usable in a `return` or a variable initializer.
- Nullable *scalar* types (`int32?`, `bool?`, `char?`, `float64?`, etc. — any fixed-width numeric type, `bool`, or `char`) now carry a real, separate "has a value" tag, so `null` and a legitimate stored `0`/`false` are always correctly distinguishable. This covers local variables, class fields, function/method/constructor parameters, and (for plain functions) return types (`fn tryDivide(a: int32, b: int32) -> int32?`, previously a hard parse error). `Option<T>`/`CopyableOption<T>` benefit automatically for any scalar `T` — `Option<int32>(0).isSome()` now correctly returns `true` — with no changes to `Option`'s own source. String/class/array nullables are unaffected; they were already unambiguous via the pointer value `0`.
- Added `Result<T,E>`/`CopyableResult<T,E>` to `@firescript/std.types`, representing a success (`T`) or failure (`E`) value with `isOk()`/`isErr()`.
- Added `Some(value)`/`None()` static factories to `Option<T>`/`CopyableOption<T>`, and `Ok(value)`/`Err(error)` static factories to `Result<T,E>`/`CopyableResult<T,E>`. `None()`/`Err()` (and any factory whose own arguments don't mention every type parameter) require the explicit type-argument form (`Option<int32>.None()`, `Result<int32, string>.Err("...")`) since inference can't recover a type parameter absent from the call's arguments. Added `unwrapOr(default)` to all four classes, returning the held value if present/`Ok` else `default`; on the Owned classes (`Option`, `Result`) this drains the container (the value is extracted, not just read), matching the safety argument `ArrayList<T>.removeLast()` already relies on. See `docs/reference/std/types.md`.
- Added `.indexOf()`, `.substring()`, `.startsWith()`, `.endsWith()`, `.trim()`, and `.replace()` methods on `string`, alongside the existing `.length()`/`.upper()`/`.lower()`. No import needed. `.replace()` replaces every occurrence (not just the first); an empty `old` argument is a no-op. `.trim()` strips leading/trailing space, tab, `\n`, and `\r`.
- Added `@firescript/std.text` with `StringBuilder` (efficient accumulation of many string fragments via `append`/`length`/`build`) and `split` (dividing a string on a delimiter, returning `ArrayList<string>`) — see `docs/reference/std/text.md`.
- `@firescript/std.regex` now supports shorthand classes `\d \D \w \W \s \S` (outside and inside `[...]`), counted quantifiers `{n}`, `{n,}` and `{n,m}` on any atom or group (malformed, reversed, oversized, or target-less counts are reported through `last_error`), and non-capturing groups `(?:...)`.
- Added capture groups and search helpers to `@firescript/std.regex`: a `Match` class (`found`, `start`, `end`, `group`, `group_start`, `group_end`, `group_count`), `find_first(pattern, text, start_pos)`, `find_all(pattern, text) -> ArrayList<Match>`, and `replace(pattern, text, replacement)` (with `$0`..`$9` group references and `$$`), plus the matching `RegexPattern` methods (`find_first`, `find_all`, `replace`, `group_count`). Matching is leftmost with greedy quantifiers and full backtracking. See `docs/reference/std/regex.md`.
- `@firescript/std.regex` character-class ranges now work over any byte range (`[!-/]`), not only ASCII letters and digits. A reversed range (`[z-a]`) is now a `last_error` (`invalid range in character class`), as is a repeated quantifier such as `a**` or `a+?` (`nested or non-greedy quantifiers are not supported`) and an unsupported group form such as `(?=...)` (`unsupported group syntax`). `{` now always starts a counted quantifier; write `\{` for a literal brace.

### Breaking Changes
- `Tuple<T, U>` and `CopyableTuple<T, U>` (shipped in 0.5.0 in `@firescript/std.types`) have been renamed `Pair<T, U>` and `CopyablePair<T, U>`; update imports and uses (`import @firescript/std.types.Tuple;` → `...Pair;`). Behavior is unchanged.
- **Integer overflow now traps.** `+`, `-`, `*`, unary `-`, `++`, `--`, compound assignment and `**` on any integer type (`int8`..`int64`, `uint8`..`uint64`) whose exact result does not fit the type no longer wraps silently: the program prints `firescript runtime error: IntegerOverflow: <operation> on <type>` to standard error and exits with status 101. Integer division or remainder by zero traps with `DivisionByZero` instead of faulting, signed `MIN / -1` and `MIN % -1` trap with `IntegerOverflow`, and a negative exponent in integer `**` traps with `InvalidArgument`. All runtime traps go through one runtime entry point; in a later release they become catchable exceptions. Narrowing `as` casts between integer types (`300 as int8`) are unchanged: explicit truncation. See `docs/reference/error_handling.md`. Code that relied on wraparound must use the new `wrapping_add`, `wrapping_sub`, `wrapping_mul` and `wrapping_neg` from `@firescript/std.math.wrapping`; saturating and checked variants are [PLANNED]. The `types_int8`, `types_uint8` and `edge_cases_overflow_underflow` tests, which pinned wraparound, now use the explicit wrapping functions.
- **Float-to-integer casts now trap** when the value is NaN, infinite, or outside the target type's range (`firescript runtime error: InvalidConversion: float64 to int8: ...`, exit status 101), for float32, float64 and float128 sources and every integer target, including `int(x)`/`toInt(x)`. In-range values still truncate toward zero. Previously they produced an unspecified value (e.g. `200.9 as int8` was `-56`); `int_float_cast_matrix` was adjusted accordingly.
- **Array indexing is bounds-checked at runtime.** Reading or writing `arr[i]` with `i` outside `[-length, length)` now traps (`firescript runtime error: IndexOutOfBounds: index N, length L`, exit status 101) instead of touching memory outside the array; negative indices down to `-length` remain valid. Applies to fixed-size arrays, array parameters (via their hidden length) and the `ArrayList<T>` (`get`/`set`/`removeLast`, against the live size, not the capacity) and `HashMap<K,V>` internal buffers. The check is elided when index and length are compile-time constants and in range.
- Added `//@ stderr-contains:` to the test harness (internal) and `directive enable_wrapping_arithmetic;` (standard library only).
- A statement that begins with a token that cannot start one (a stray `,`, `=`, `:` or operator) is now a compile error (`Unexpected token ...`); it used to be dropped silently. Parser fixes: an explicit nested generic constructor call (`Pair<Pair<int32, int32>, int32>(Pair<int32, int32>(1, 2), 3)`) now parses, and `TITLE.length()` on an uppercase `const` string is no longer parsed as a call on a type named `TITLE` when the file has imports.
- **Generic constraints are now written `Union<A, B, ...>`** instead of `A | B`, both inline (`fn max<T: Union<int32, float64>>`) and in constraint aliases (`constraint Numeric = Union<int32, int64>;`). `|` and `&` in a constraint are now compile errors pointing at `Union<...>`, `Intersection<A, B>` is reserved and reports "not supported yet", and an unknown constraint name is an error. The standard library (`std.math`, `std.constraints`) was migrated.
- **Explicit receivers are now required.** An instance method without `&this` or `&mut this` (and not `static`) and a constructor without a receiver are compile errors; the old implicit receiver is gone. `owned this` and a plain `this` receiver on an ordinary method are rejected (consuming receivers are [PLANNED]), and `this = ...` is rejected (assign to its fields instead). The standard library and examples are migrated separately.
- Reassigning a `const` binding is now a compile error (`PI = 3.2;`, `PI += 1;`, `PI++;`, `PI--;`), for both module-level and local constants. Previously these compiled silently.
- firescript now uses **postfix type declarations** everywhere, Rust/TypeScript-style, instead of the previous C-style prefix syntax. This is a whole-language syntax change:
  - Variables and constants: `int32 a = 5;` → `a: int32 = 5;`; `const float64 PI = 3.14;` → `const PI: float64 = 3.14;`.
  - Nullable markers move to the type: `nullable int32 a = null;` → `a: int32? = null;`.
  - Ownership/borrow modifiers move to the *name*, matching how method receivers already write `&this`/`&mut this`/`owned this`: `owned Type name` → `owned name: Type`; `&Type name` → `&name: Type`; `&mut Type name` → `&mut name: Type`. This only affects parameters — modifiers were never valid on variables, fields, or return types.
  - Arrays stay attached to the type as a unit: `int32[N] name;` → `name: int32[N];`.
  - Class fields: `int32 age;` → `age: int32;`. Enum variant payloads: `Circle(float64 radius)` → `Circle(radius: float64)`.
  - `for`-loops: `for (int32 i = 0; ...)` → `for (i: int32 = 0; ...)`; `for (int32 x in xs)` → `for (x: int32 in xs)`.
  - A new `fn` keyword now introduces every callable — top-level functions, instance methods, static methods, and constructors — with a Rust-style `-> ReturnType` arrow: `int32 add(int32 a, int32 b) { }` → `fn add(a: int32, b: int32) -> int32 { }`. Constructors take `fn` too but never a return type: `ClassName(int32 x) { }` → `fn ClassName(x: int32) { }`.
  - Generators are no longer a distinct declaration form — `generator<int32> countdown(int32 n) { }` is now an ordinary function whose return type happens to be `generator<T>`: `fn countdown(n: int32) -> generator<int32> { }`.
  - Casts (`expr as Type`), match-arm bindings (`field: local`), and generic constraints (`T: int32 | float64`) were already postfix and are unchanged.
- `match` is now a reserved keyword. `@firescript/std.regex`'s `match(pattern, text)` function (added in 0.5.0) has been renamed to `find_match(pattern, text)` to avoid the collision; `is_match` is unaffected.
- The `-t`/`--target` flag (`native`/`web`) has been removed. It is replaced by two separate flags, `--platform` (`windows`, `linux`, `macos`, `bare-metal`) and `--arch` (`x86_64`, `i686`, `aarch64`, `armv7`, `riscv64`, `riscv32`), which can be combined for cross-compilation; either or both may be omitted to default to the host platform/architecture. Only `--platform windows --arch x86_64` is currently implemented — any other combination fails with a clear "unsupported target" error rather than compiling.
- Bare assignment to a name that was never declared (e.g. `w = Widget(7);` with no preceding `w: Widget = ...`) is no longer accepted as an implicit declaration. Every variable must now be explicitly declared with `name: Type = ...` before its first assignment or use; assigning to an undeclared name is a compile error (`FS-PARSE-0003`, undefined identifier).

- Programs that the compiler used to accept (or that crashed it with an internal compiler error) are now rejected with a proper diagnostic, because the front end checks more:
  - **Calls and returns:** a call to a free function is checked for argument count and argument types (including explicit generic calls such as `identity<string>(42)`); `return` is checked against the declared return type (a bare `return;` in a non-void function, a value returned from a `-> void` function, a wrong type, `null` for a non-nullable type); `yield` outside a `generator<T>` function or of the wrong type; calling a variable as a function; calling a function that is not defined anywhere, also inside an expression and also in a file that has imports; passing the `null` literal to a non-nullable parameter; `for (x in v)` over something that is not an array, string or generator; a wrongly typed argument to a method of an imported generic class (e.g. `ArrayList<int32>.add("x")`).
  - **Arrays and assignments:** an array literal with elements of different types; an array element, field (`p.x = "s"`) or generic-class field assigned a value of the wrong type; an array initializer whose element count differs from the declared size (`a: int32[5] = [1, 2, 3];`); assigning an array of one fixed size to an array of another; an assignment whose left side is not a variable, field or array element (`5 = 10;`).
  - **Match:** a value-producing `match` whose arms produce different types; a pattern naming a different enum than the scrutinee; a scrutinee that is not an enum.
  - **Declarations:** a class or function defined twice; a duplicate field; a variable named like a class or enum; an unknown base class; cyclic inheritance; `Box<int32, int32>` with the wrong number of type arguments; using a top-level variable before its declaration (also in files with imports); redeclaring a name in the same scope (now reported as such instead of as shadowing an outer scope); literal overflow (`128i8`, `3000000000` for `int32`, `200` for `int8`, `-1` for `uint8`); `%` on a type parameter constrained to floating-point types.
  - **Ownership and borrowing:** moving a variable declared outside a loop from inside the loop body (it would be moved again on the next iteration); storing a `&` parameter in a field; assigning to a `&` parameter or writing through it (`w.text = "z"`); calling a `&mut this` method through a read-only borrow (a `&` parameter, or `this` inside a `&this` method).
- `typeof` is no longer treated as a built-in function name (it is a planned feature): a call to `typeof` with no user function of that name is an undefined-function error, and a user function named `typeof` is an ordinary function (previously it was rejected unless it took exactly one argument).
- **Braces are now required** on the bodies of `if`, `else`, `while`, `for` and `for-in`. A braceless body (`if (x) doIt();`) is a compile error (`FS-PARSE-0015`); write `if (x) { doIt(); }`. `else if` chains are unchanged.
- **A non-void function or method must now return on every control-flow path** (`FS-SEM-0017`). Previously, falling off the end silently returned zero for scalar types (and crashed the compiler for `string`/class returns). The analysis is conservative: a trailing `return`, an `if`/`else if`/`else` chain whose branches all return, `while (true)` or `for (;;)` with no `break`, and a `match` whose arms all return count as returning; anything else (an `if` without `else`, a `while (cond)` loop, ...) is an error reported at the function. Constructors and generators are exempt.
- **Unknown escape sequences in string and char literals are now compile errors** (`FS-PARSE-0016`). `"\q"` and `'\d'` used to be kept as literal text; the valid escapes are `\n \t \r \0 \\ \' \"`.
- **A nullable value can no longer flow into a non-nullable position** (`FS-SEM-0018`). Assigning, passing as an argument, returning, or initializing a variable or field of type `T` from a `T?` value (a nullable variable, parameter, field, or the result of a function returning `T?`) is now a compile error unless the value is proven non-null. Null checks narrow: `if (x != null) { ... }`, `if (x == null) { return ...; }` followed by code using `x`, the right side of `x != null && ...`, and `while (x != null)` all make `x` usable as `T` (see `docs/reference/type_system.md`). `Option`/`Result` `unwrapOr` were adjusted to use the check directly.
- **Constant-expression errors are caught at compile time.** An integer expression made only of literals whose exact result does not fit its type is an error (`FS-SEM-0019`): `127i8 + 1i8`, `3i8 * 100i8`, `-(-128i8)`, `2147483647 + 1`, `0u8 - 1u8`, `2 ** 40` as `int32`. A constant array index outside `-length..length-1` on an array with a declared size is an error (`FS-SEM-0020`): `arr[10]` on `arr: int32[5]`. Dividing or taking the modulo by a constant integer zero is an error (`FS-SEM-0021`).
- The undocumented legacy conversion built-ins have been removed: `toInt`, `toFloat`, `toDouble`, `toBool`, `toChar`, `toString`, `int`, `i32_to_f64`, `i32_to_f32`, `f64_to_i32`, `f32_to_i32`, `i32_to_str`, `i64_to_str`, `f64_to_str` and `f32_to_str`. Calling one is now a normal "Function is not defined" error. Use `as` casts instead (`x as int32`, `n as string`, `"42" as int32`).

### Bug Fixes
- An array returned from a function call (`x: int32[] = mk();`) now keeps its length, so `.length()`, negative indexing (with bounds checking) and `for-in` over it work instead of failing in lowering with "array_length on array of unknown size".
- Compiler conversion failures (moving an owned module-level variable, a `directive` inside a function) now print a normal diagnostic with code `FS-CGEN-0002` and a source location instead of a raw Python traceback (the traceback is shown only with `-d`). Calling a method on a nullable `string?` value is now rejected with `FS-SEM-0018` instead of crashing during lowering.
- Methods of a `copyable class` may declare the `&this` / `&mut this` receiver; it was wrongly rejected with "Cannot borrow Copyable type".
- Cyclic imports are now actually detected: an `A` -> `B` -> `A` cycle reports `FS-IMP-0002` ("Cyclic import detected: a -> b -> a") at the import statement in the entry file, instead of a misleading "Variable ... not defined" error.
- A missing import module is now a coded `FS-IMP-0001` diagnostic anchored at the import statement. Importing a name a module does not define is `FS-IMP-0003`; importing a name the module defines but does not `export` is `FS-IMP-0004` (previously both were an uncoded "Variable ... not defined", reported twice).
- Conflicting top-level symbols across imports are now an error (`FS-IMP-0005`) instead of silently keeping the first definition: two imported modules exporting the same name, or the entry file defining a name it also explicitly imports (previously the entry definition silently replaced the import).
- `--dir` now exits 1 when any file in the directory fails to compile (it used to exit 0 even if every file failed).
- The language server / `lint_text` now reports import-resolution failures (unresolved or cyclic imports, parse errors in imported modules, preprocessing/semantic-analysis failures) instead of showing no diagnostics.
- A comment after the last variant of an `enum` (`B // note` before the closing `}`) is no longer rejected with "Expected ',' or '}' after enum variant", and a comment between an operator and its operand, or at end-of-file after `=`, is no longer parsed as an operand ("Unexpected token //...").
- A stray `]` or `)` where a statement is expected (inside a function body or at the top level) is now reported as `Unexpected token` instead of being silently skipped.
- An unsuffixed numeric literal now takes the type it initializes, as `docs/reference/type_system.md` specifies: `b: int64 = 6;`, `small: int8 = 42;`, `u: uint16 = 7;`, `f: float32 = 3.14;` and likewise for assignments, function arguments, return values, `match` arms and array elements (`numbers: int8[5] = [10, 20, 30, 40, 50];`). They used to fail with "Expected int64, got int32". The literal must fit the target type (`x: int8 = 200;` is a compile error).
- `new Box<int32>(5)` is now accepted exactly like `Box<int32>(5)`; it was rejected with "No constructor defined for type 'Box<int32>'".
- A call to a generic function whose type arguments cannot be inferred no longer also reports a derived type-mismatch error for the same call.
- Parser diagnostics that occur at end-of-file (no current token to anchor to, e.g. an incomplete trailing declaration) now report a real line/column — the last real token's position — instead of always reporting line 0, column 0. This anchor position is now also stable regardless of trailing comments in the source, and no longer depends on a stray comment token the parser hadn't yet skipped.
- Nullable variables, fields, and parameters are now declared with a trailing `?` after the name instead of a leading `nullable` keyword: `nullable int32 a = null;` is now written `a: int32? = null;` (see the postfix type declaration entry under Breaking Changes). The `nullable` keyword has been removed. This also applies to the generic-parameter constraint form (`class Option<T?>` instead of `class Option<nullable T>`).
- `export` followed only by a trailing comment (nothing else before end-of-file) no longer silently drops the "expected declaration after 'export'" diagnostic.
- `Option<T>`/`CopyableOption<T>` (and any other generic class imported from a different module) now correctly resolve method calls against the concrete instantiated type: `isSome()`/`isNone()` returned wrong results, and calling a generic class's method inline (e.g. as an `if` condition or directly as another call's argument) crashed the compiler. Both were the same root cause — method calls on an imported generic class resolved against the bare class name instead of its instantiation.
- Passing a generic function call directly as another call's argument (e.g. `println(max(3, 7))`, where `max<T>` is generic) no longer crashes with `LoweringError: cannot convert T to string` — the inner call's return type is now resolved to its concrete substituted type instead of the raw unsubstituted type parameter.
- On Windows, compiling or importing a file whose path is on a different drive letter than the current working directory (e.g. source under `C:\...\Temp\...` while running from a `D:\` checkout) no longer crashes with `ValueError: path is on mount 'X', start on mount 'Y'`. The relative path shown in diagnostics now falls back to the absolute path when a true relative path can't be computed.
- Passing an owned identifier as an enum variant's payload argument (e.g. `Slot.Holds(b)`) now correctly moves it, matching function/constructor/method calls. Previously the identifier was left live, so it was both dropped at its own scope exit *and* still reachable through the enum payload — a double-free/use-after-free that could silently read freed memory (observed as the payload's data going missing) depending on heap allocator behavior. Reusing the identifier after such a move is now also caught at compile time as a use-after-move error.
- A constructor declared with an `owned this` receiver (e.g. `fn Box(owned this, v: int32) { ... }`) no longer crashes with an internal "FIR verification failed (FIRV-O1): use of 'this', which is moved" error. The receiver's `this` was being auto-dropped at the end of the constructor body like an ordinary owned parameter, but a constructor always implicitly returns its own freshly-allocated `this` — the drop ran before that read.
- Calling through an aliased symbol import (`import module.symbol as alias;` ... `alias(...)`) no longer fails to compile with `LoweringError: call to unknown function <alias>`. The alias is now resolved back to the imported symbol's real name in every importing module, including the entry file.
- An owned local moved into an outer variable on only one arm of an `if`/`else` (e.g. a run-length-encoding accumulator: `if (c == last) { count++; } else { last = c; }`) no longer crashes the compiler with an internal FIR verifier error (`FIRV-O2`, "possibly moved on some paths") or silently leaks the variable on the other arm. This affected both ordinary owned locals and a `for (x: string in s)` loop variable moved out of the loop body this way, including when the conditional move isn't the last statement in the loop body (more code follows it) or isn't the last statement of its own branch. A single drop inserted after the whole `if`/`else` can't be correct when only one branch consumes the variable; the compiler now tracks each arm's ownership state independently (duplicating whatever code follows a conditionally-moving `if` into each of its branches, for the `for`-in-`string` loop-variable case, since a runtime flag can't be checked by the compiler's static ownership verifier) and drops (or doesn't) accordingly.
- A method call on a monomorphized generic class instance imported from another module (e.g. `list.get(i)` on an imported `ArrayList<int32>`), whose method's declared return type is itself a bare type parameter (e.g. `T`), no longer produces a wrongly-typed value (previously stayed the unsubstituted `T`, later crashing FLIR lowering with `cannot convert T to string` if the result was ever passed to something needing a concrete type). The return type is now substituted using the receiver's concrete type arguments, matching the substitution already done for generic *fields* and (separately) generic *function* calls.
- A class method declared with no receiver parameter at all (neither `&this`, `&mut this`, nor plain `this`) on a class whose destructor does real work (has an owned field, or one decorated `@owns_elements`) no longer destroys the receiver on every call — the implicit receiver was being treated as an ordinary owned parameter and auto-dropped at the end of the method body. An omitted receiver on an Owned class now defaults to borrowed (read-only), matching every explicit form except `owned this`; a method that mutates a field without declaring `&mut this` is now correctly rejected at compile time instead of silently destroying the object it just mutated. (Copyable-class receivers are unaffected — they have no destructor to worry about.) `Option<T>.isSome()`/`isNone()` and other stdlib accessor methods that relied on the implicit-receiver form were affected by this bug and are fixed by this change.
- A generic class's own explicit `&this`/`&mut this` receivers (inside its own method bodies) no longer fail with "Cannot borrow Copyable type" — the bare template name's Owned/Copyable category (fixed at declaration, independent of eventual type arguments) is now registered immediately rather than only its concrete instantiations.
- `for`-in over a generator whose yield type is Owned (e.g. a generator yielding `Pair<int32, T>`) no longer crashes the compiler with an internal FIR verifier error (`FIRV-O3`, "not consumed on every path") on the loop's normal fallthrough path — the per-iteration loop variable is now dropped at the end of each iteration, matching how owned locals are already dropped elsewhere. (`break`/`continue` out of such a loop remains an unhandled case; no existing code exercises it.)
- A generic generator function whose yield type is (or contains) a bare type parameter (e.g. `enumerate<T>`'s `generator<Pair<int32, T>>`) no longer silently yields wrong values — every generic-class-shaped type string with an unresolved nested type argument (e.g. `Pair<int32, T>`) was resolving the *outer* type correctly but never substituting the type parameters *inside* it, so the yielded struct's field layout used the wrong (generic-parameter-sized) offsets and read back adjacent zeroed memory. Also fixed: calling (or `for`-in-iterating) a generic generator function now correctly infers and monomorphizes its type arguments from the call's arguments, including when the parameter type is itself a generic class (`&v: ArrayList<T>` unifying against a `ArrayList<int32>` argument) — generators previously had no type-argument inference at all ("generators are concrete today").
- Comparing two values of the same generic type parameter with `==`/`!=` inside a *class* method body (e.g. `this.val == x` where both are the class's own `T`) no longer fails with "Cannot compare types T and T with '=='". A separate, later type-checking pass tracks which names are currently in scope as type parameters, but only ever pushed a *function's* own type parameters (empty for an ordinary, non-generic method) onto that scope, clobbering the *enclosing class's* type parameters for the duration of every method body — previously invisible because no existing generic class ever compared two values of its own type parameter.
- A generic class method calling *another method on the same instance* (e.g. `this._probe(key)` from within `HashMap<K,V>.set()`) now correctly monomorphizes the callee for the current instantiation, instead of silently calling the generic template's unspecialized (and differently-typed) version. A receiver parameter's declared type is always just the bare class name (`ArrayList`, `HashMap`), never `ClassName<Args>` — method-call lowering assumed the opposite, deriving the callee's type arguments from the receiver's own static type string, which only happened to work when the receiver was a local variable declared with a fully-written-out type (`v: ArrayList<int32>`). No existing generic class previously called one of its own methods from another.
- `drop(x)` (and the ownership-analysis-inserted implicit drops it models) no longer corrupts the heap when `x`'s concrete type turns out to be a primitive scalar (`int32`, `bool`, ...) rather than an Owned type — it silently tried to `HeapFree()` the raw bit pattern of the value as if it were a pointer. This was only reachable from generic code that calls `drop()` on a bare generic-type-parameter value regardless of whether the concrete instantiation is Owned or Copyable (e.g. `HashMap<K,V>.set()`'s `drop(key)` on an overwrite, needed only when `K` is Owned) — no existing code did this before `HashMap<K,V>`. `drop()` on a primitive is now a correct no-op, same as it already was for a `copyable class`.
- A `null` literal typed as a nullable *scalar* (e.g. `int32?`, reachable via a generic `Option<T>`/`HashMap<K,V>` instantiated with a primitive type argument) no longer fails to compile with a pointer/integer type mismatch — it's now lowered to that scalar type's zero value. Every previous use of `null` only ever involved a pointer-shaped nullable type (`string?`, a class, an array), where `null` is unambiguously the pointer value zero. This was the first step toward full nullable-scalar support, completed above ("Nullable *scalar* types...").
- A `null` argument passed to a nullable-scalar constructor, method, or function parameter is no longer wrongly rejected by the type checker with a spurious "expected `int32`, got `null`"-shaped error — the parameter-signature type strings the checker compares against never carried a nullable `?` marker (a pre-existing, previously-unobserved gap, since nothing produced a nullable-scalar parameter with real semantics before this release).
- Passing a definitely-present scalar value (e.g. a literal) to a nullable-scalar parameter (e.g. `int32` to an `int32?` parameter) no longer fails FIR-level verification with a type-mismatch internal compiler error.
- A generic class with no explicit constructor being allocated with substituted (non-generic-placeholder) field values — the internal mechanism `Option<T>`'s and other nullable-scalar-returning functions' machinery relies on — is no longer incorrectly rejected by the FIR verifier; it now substitutes the class's own generic parameters the same way field load/store already did.
- An identifier starting with `true`, `false`, or `null` as a prefix (e.g. `false_flag`, `nullable_count`) no longer fails to parse. The lexer's `BOOLEAN_LITERAL`/`NULL_LITERAL`/`VOID_LITERAL` token patterns were missing the trailing word-boundary every other keyword pattern has, so the literal keyword matched greedily as a prefix of the identifier, leaving the remainder to tokenize separately and break the surrounding statement.
- An owned parameter or local moved via a method call whose *receiver* is a field access (e.g. `this.parts.add(s)`) — rather than a bare identifier (`parts.add(s)`) — is now correctly recognized as moved, so it's no longer also auto-dropped at scope exit (previously an internal FIR verifier crash, `FIRV-O2`, "use of 's', which is moved"). Two compounding gaps: `semantic_analyzer.py`'s method-call handling and `preprocessor.py`'s drop-insertion pass each only resolved a receiver's type for a bare-identifier receiver, leaving a field-access receiver's type unresolved and its consumed arguments never marked moved; and once that was fixed, a *generic*-typed field (e.g. `ArrayList<string>`) needed the same "strip generic type arguments before the signature lookup" normalization already applied elsewhere in the compiler, since the field's resolved type string carries the full instantiation (`ArrayList<string>`) but signatures are keyed by the bare class name (`ArrayList`).
- A same-file class's bare `ClassName(args)` constructor call now always resolves against the class's real declared constructor (matching `new ClassName(args)`) instead of sometimes being misresolved as an *implicit* field-order constructor whenever the declared constructor's parameters don't exactly match the class's fields (in count or type) — previously producing a wrong, sometimes wildly misleading arg-count or arg-type error (e.g. a zero-parameter constructor on a one-field class reporting "expected 1 args, got 0").
- Reading a field on an instance constructed via bare `ClassName(args)`, where `ClassName` is a class imported from another module, no longer fails with a spurious "Field access on non-class type" error — the class's type wasn't yet registered at the point this file's own (pre-merge) parse ran, a gap previously worked around only for composite generic types (`Pair<int32, string>`), not a plain imported class name. Calling a *method* on the same instance was unaffected by this bug.
- A `static fn` on a generic class can now be called, with either inferred (`Box.make(5)`) or explicit (`Box<int32>.make(5)`) type arguments — previously the inferred form crashed AST->FIR conversion (`FIRV-L1`, the bare class name lowering as a variable load instead of a static-call target) and the explicit form was a parse error ("Expected '(' after generic class type arguments"). A generic class's bare template name is deliberately absent from the parser's concrete-class registries (tracked as a separate template entry instead), which the `Type.method(...)`/`Identifier<TypeArgs>.method(...)` parsing special cases, `TYPE_METHOD_CALL` type-checking, and FIR monomorphization all needed a fallback for; the inferred form additionally needed its type arguments inferred from the call's own arguments, since there's no receiver instance to read them from.
- Assigning `null` to a nullable-scalar field or local from within a class method (e.g. `this.value = null;` where the field's type is a generic `T` instantiated as a scalar like `int32`) no longer crashes FIR->FLIR verification with a store type mismatch — the assignment paths never propagated the target's expected type before converting the `null` right-hand side, so it lowered to a pointer-shaped null instead of the scalar's zero value, and separately the FLIR verifier's store check was the one place not using the codebase's established pointer-leniency comparison already applied to slot/call/binop checks.
- A generic class referencing itself inside its own body — a static factory returning `Box<T>` from within `class Box<T?>`, or one method calling another on `this` — no longer fails to parse or type-check when the file has no `import` statements at all (as in `@firescript/std.types`'s own source). The enclosing class isn't registered in the parser's normal class registries until its whole body finishes parsing, and a pre-existing fallback for this only activated in files that happened to have an unrelated import; the fix tracks the currently-parsing/type-checking generic class name directly, in both the parser's parse-time and separate type-check-time traversals.
- A bare (no explicit type arguments), type-qualified static method call on a class imported from another module (e.g. `Counter.fromDouble(5)`) no longer crashes AST->FIR conversion (`FIRV-L1`, "no dominating parameter, DeclareLocal, or global constant") — there was previously no deferred-import parsing fallback for the bare form at all (only the `Identifier<TypeArgs>.method(...)` form had one), so it silently fell through to being parsed as an ordinary instance method call on a plain identifier. This affected static calls on any imported class, generic or not.
- `@firescript/std.regex.is_match` (and `find_at` with a trailing `$`) now backtrack fully: previously the matcher committed to the first successful sub-match, so `is_match("a*a", "aaa")` and `is_match("a|ab", "ab")` wrongly returned `false`.
- A trailing escaped dollar in a `@firescript/std.regex` pattern (`a\$`) is now a literal `$` instead of being mistaken for the end anchor (which left a dangling `\` and made the pattern invalid).
- An imported class used as a generic type argument (`ArrayList<Match>` with `Match` imported, in a type annotation or a constructor call) no longer fails to parse with "Expected type argument in generic instantiation".
- A call chained off an instance method call's result (`obj.method().other()`) no longer fails to parse with "Expected ')' after argument list".
- A string or array builtin method called on the result of a method call on an imported class (`sb.build().length() as string`) no longer fails FIR->FLIR lowering with "cannot convert void to string".
- `firescript --check -o <file>` no longer exits 1 with "rename: src should be string, bytes or os.PathLike, not bool"; it now exits 0 and writes no output.
- Source files are now always read as UTF-8. Previously the platform default encoding was used, so on Windows (cp1252) a non-ASCII source file was decoded differently from Linux, and an invalid-UTF-8 file produced parse errors instead of a clear "Error reading file" message.
- `uint64 as float32` and `uint64 as float64` casts no longer fail to compile with "Assembly failed: unsupported mnemonic: js".
- `**=` (power compound assignment) is no longer rejected by the parser.
- Compound assignment with mismatched operand types, a non-numeric target, or an undefined variable now reports a normal type error (`FS-SEM-0010`; `FS-PARSE-0003` for an undefined target) instead of an internal compiler error.
- Floating-point comparisons involving NaN now follow IEEE 754 for `float32` and `float64`: `==`, `<`, `<=`, `>` and `>=` with a NaN operand are `false` and `!=` is `true` (previously `n == n` was `true` and `n < x` / `n <= x` could be `true`).
- Floating-point `**` now honours fractional exponents with IEEE 754 `pow` semantics (`2.0 ** 0.5` is `1.414214`, `10.0 ** 2.5` is `316.227766`; previously the exponent was truncated to an integer, giving `1.0` and `100.0`). Negative bases with non-integer exponents yield NaN, and zero/infinity/NaN operands follow the IEEE special-value table. Integer exponents use repeated squaring, so large exponents are fast and exact results stay exact. Results with a fractional exponent are accurate to about 1 ulp, not always correctly rounded.
- A `float128` literal in the subnormal range whose rounded significand reaches 2^112 now becomes the smallest normal number instead of being clamped to the largest subnormal (one ulp too small).
- `float128 ** float128` no longer crashes the compiler with an uncaught `LoweringError` traceback. Integer exponents (|n| < 2^63) are evaluated with binary128 repeated squaring (exact when the result is exactly representable); fractional and out-of-range exponents, and bases outside the binary64 range, are evaluated at binary64 precision and widened back. Zero/infinity/NaN operands follow IEEE 754 `pow`.
- A `string?` / `Class?` (pointer-shaped nullable) function, method, or constructor parameter now accepts `null`, a `string?` variable, and a plain `string` instead of failing with an internal FIR verifier error (`FIRV-T5`/`FIRV-T6`). A function declared `-> string?` can now `return` a plain string literal, and a function declared `-> int32[]` can now `return` an array literal (previously `FIRV-T4`). Note: the length of an array that came back from a function call is not tracked, so `.length()`, negative indexing and `for`-in over such a result are still unsupported.
- Functions, methods and generators can now read and write top-level variables (`counter: int32 = 0; fn bump() -> void { counter = counter + 1; }`), as `docs/reference/scoping.md` always described; previously this failed with an internal compiler error (`FIRV-L1`). Top-level variables that a function refers to are now real module-level variables: static storage that lives for the whole program, initialized in declaration order by the top-level code. When a program defines its own `main()`, top-level variable declarations are now initialized (in declaration order, before `main`'s body) and visible to `main` and every other function; other top-level statements are still ignored. An owned global (string/array/class) is never implicitly dropped, assigning to it frees its previous value, and — because it stays alive — it can't be moved out of, passed to an `owned` parameter, returned, or `drop`ped (compile error; borrow it instead).
- `const` declarations of type `bool`, `char` and `string` no longer crash the compiler (a backend `ValueError` for `bool`/`char`, `FLIRV-A3` for `string`). A `const string` is initialized before any other top-level code and is never dropped. Reading a `const float128` back no longer loses its high 8 bytes (it printed `0.000000` for `1.5f128`).
- A constructor with a borrowed regular parameter next to an owned one (e.g. `fn Outer(&mut this, &a: Inner, owned b: Inner)`) no longer fails with an internal ownership error (`FIRV-O1`/`FIRV-O2`: "use of 'x', which is moved"). The caller now passes each constructor argument in its parameter's own mode, so a `&a`/`&mut a` argument stays valid after the call.
- A generic class instantiated with another generic-class instance as a type argument (`nested: Pair<Pair<int32, int32>, int32> = Pair(Pair(1, 2), 3);`) now compiles and runs correctly, for owned and `copyable` classes, instead of failing with an internal FLIR verifier error (`FLIRV-T4`). The nested constructor call now inherits its type arguments from the enclosing parameter type, and generic type-argument lists are no longer split at the commas of nested arguments.
- A generator whose body loops over another generator (`fn outer() -> generator<int32> { for (x: int32 in inner()) { yield x * 10; } }`) now compiles and runs correctly, including several levels of nesting, an inner generator re-created on every outer iteration, and string yields; previously it failed with an internal FLIR verifier error (`FLIRV-T5`). `return` out of a `for`-in loop over a generator no longer fails with `FIRV-O3` (the loop's hidden generator is now dropped on that path).
- A bare array read used as a statement (`arr[0];`, also a bare field read or identifier) no longer crashes the compiler with "Unsupported statement node" — it is evaluated and discarded. A `directive` statement inside a function or block is now rejected with a message saying directives are only allowed at the top level of a file, instead of a generic internal error.
- `println(array)` / `print(array)` now print the array's elements (`[1, 2, 3]`, `[Alice, Bob]`), matching `array as string`, instead of the placeholder `[...]`. A generic function instantiated with an array type now receives the array's length like any array parameter.

## 0.5.0 - Kirin
*July 2, 2026*

### New Language Features
- Added generator functions with `generator<T>` syntax: lazy iterables that produce values on demand via `yield`. Generators compile to state-machine structs with resumable next-functions. User-defined generators and `for-in` loops over generators are both supported.
- Added `@firescript/std.ranges` standard library module with `range(end)`, `rangeFrom(start, end)`, and `rangeStep(start, end, step)` generators, enabling `for (i: int32 in range(5))` style loops.
- Added `char` type — a copyable, stack-allocated scalar representing a single character. Initialized with single-character string literals (`c: char = "A"`).
- Added character literal syntax with single quotes (`'A'`, `'\n'`).
- Added `&mut this` receiver syntax for mutable borrowing in methods. Methods can now declare `&this` for read-only access or `&mut this` for mutable access, with compiler enforcement preventing field mutation through read-only receivers.
- Added `string.length()` method, returning an `int32` count of characters.
- String concatenation now requires both operands to be strings (`string + string`). Implicit type conversion is no longer allowed; use explicit `as` casting instead (e.g., `"value: " + (42 as string)`).
- Added explicit module exports with top-level `export` declarations. Module symbols are private by default and imports can only access exported symbols.
- Added generic classes with multiple type parameters (e.g., `class Tuple<T, U> { ... }`). Monomorphization is performed automatically at each use site.
- `Tuple<T, U>`, `CopyableTuple<T, U>`, `Option<T>`, and `CopyableOption<T>` are now provided by the standard library (`@firescript/std.types`).
- Added `@firescript/std.fs` with class-based file I/O centered on `File` objects and `FileResult` values, including `File` methods (`read`, `readBytes`, `writeAll`, `appendAll`, `exists`, `remove`, `renameTo`, `moveTo`) and result helpers (`ok`, `err_code`, `result_status`, `result_data`).
- Added `@firescript/std.regex` for regular-expression matching with `is_match(pattern, text)`, `match(pattern, text)`, `find_at(pattern, text, start_pos)`, and `last_error(pattern)`. The module also exports the `RegexPattern` class for constructing a pattern once and matching it repeatedly. Current syntax supports literals, escapes, `.`, anchors (`^`, `$`), grouping `(...)`, alternation `|`, quantifiers `* + ?`, and character classes (`[...]`, `[^...]`, basic ranges like `[a-z]`). `find_at` performs position-aware matching, returning the length of the match starting at `start_pos`, or `-1` if there is no match.
- Added `syscall_*` intrinsics (`syscall_open`, `syscall_read`, `syscall_write`, `syscall_close`, `syscall_remove`, `syscall_rename`, `syscall_move`) behind `directive enable_syscalls`. For standard library use only.
- Expanded `@firescript/std.cli.args` parsing helpers to support grouped short flags (for example `-abc`), `--name=value` / `-n=value` option forms, `--` terminator handling, and parsed positional value lookup.
- Added support for logical operators `&&`, `||`, and unary `!` in expressions and conditions.
- Added support for exponentiation operator `**`.
- Added sized array declarations with optional initializers (e.g., `int32[10]` or `int32[10] = [1, 2, 3]`). Arrays without explicit initializers are zero-initialized.
- Added string iteration in `for-in` loops (e.g., `for (ch: string in "hello")`), iterating over individual characters.
- Added string-to-numeric type casting via `as` operator (e.g., `("42" as int32)`, `("3.14" as float64)`).
- Added `@firescript/std.fcl` standard library module with FCL (FireScript Configuration Language) lexer for parsing configuration data.

### Breaking Changes
- **firescript now compiles with zero external dependencies — Python only.** The compiler lowers source through its own intermediate representations (FIR and FLIR), then assembles x86-64 machine code and writes the PE32+ executable itself: no C compiler, no assembler, no linker, no external programs are invoked at any stage. GCC/Clang and MinGW binutils (`as`/`ld`) are no longer used or required; the `--cc` flag and the `CC` environment variable have been removed, and `--emit c` is replaced by `--emit asm`.
- Native compilation currently targets **Windows x86_64 only**. Compiled binaries are freestanding, position-independent, ASLR-compatible (DYNAMICBASE/NXCOMPAT) PE32+ executables that import only `kernel32.dll`. Linux and macOS native targets are planned for a future release.
- The language runtime (strings, arrays, numeric formatting and parsing, process arguments, file syscalls) is now implemented in firescript itself (`std/internal/runtime.fire`) and compiled into every program.
- `float128` is now a true 16-byte IEEE 754 binary128 (quad-precision) type, implemented as a self-hosted soft-float runtime over pairs of 64-bit integers (no external libraries). Arithmetic (`+`, `-`, `*`, `/`, unary `-`), comparisons, and conversions to/from `float64`, integers, and decimal strings are correctly rounded (round-to-nearest-even), with full support for subnormals, signed zero, infinity, and NaN. Converting a `float128` to a string uses printf `%f` formatting with 6 fraction digits (e.g. `4.000000`).
- Removed built-in `input()` function.
- Modules now need to explicitly export symbols to be imported by other modules. Top-level declarations are private by default.
- String concatenation no longer performs implicit type conversion. Both operands must be strings; use explicit `as` casting for non-string values.

### Compiler improvements
- Added `--emit-fir` and `--emit-flir` flags to dump the compiler's intermediate representations (FIR and FLIR) for debugging.
- firescript binaries no longer link against GMP and MPFR; the libraries are no longer build dependencies.
- Standard library modules can now import sibling modules using short relative paths (e.g., `import tuple.Tuple;`).
- Golden runner now supports per-test command-line argument sidecars placed next to each source file (`tests/sources/<name>.args`).
- Compiler diagnostics are now unified under structured compile-time error objects across parser, semantic analysis, code generation, and `lint_text(...)`; this improves consistency of reported locations and diagnostics integrations (for example LSP).
- Added negative array indexing support for fixed-size arrays (currently for array literals and explicit array parameters) so `arr[-1]` resolves to the last element.
- Added fixed-size array utility methods `index(value)` and `count(value)`.
- Added class static methods via `static` declarations and `Type.method(...)` calls.
- Added `lint_text(source_text, file_path)` API for in-memory diagnostics without code generation.
- Added LSP implementation (`firescript/lsp_server.py`) via `pygls`.
- Added VS Code extension with syntax highlighting, bracket matching, comment toggling, and LSP diagnostics.

### Bug Fixes
- Fixed float-to-string conversion silently truncating at 31 characters for large magnitudes (e.g. `1e100 as string` now produces the full fixed-notation digits instead of a truncated prefix).
- Fixed `for-in` loops and `length()` calls on array function parameters.
- Fixed error caret positions for indented code.
- Semantic analysis errors now report exact source location with a caret.
- Semantic analysis now enforces ownership moves when passing Owned identifiers to class method parameters that are not borrowed.
- Semantic analysis now reports post-branch uses of Owned values that may have moved on another control-flow path.
- Semantic analysis now reports post-loop uses of Owned values that may have moved in `while`/`for`/`for-in` loop bodies.
- Semantic flow analysis now treats definitely terminating branches (`return`, `break`, `continue`) as non-continuing paths to reduce false-positive move diagnostics after `if` statements.
- Semantic analysis now rejects attempts to move borrowed values into owned variables or owned parameters.
- Semantic analysis now rejects returning direct borrowed projections (for example borrowed identifiers, field projections, and array projections) when they would escape callable scope as Owned values.
- Semantic analysis now enforces ownership moves for class constructor arguments in both `Type(args)` and `new Type(args)` forms.

## 0.4.0 - Phoenix
*February 2, 2026*

Starting with 0.4.0, releases will now be named.

### Breaking Changes

- Removed legacy numeric aliases: `int`, `float`, and `double`.
    - Use explicit-width types instead: `int8|16|32|64`, `uint8|16|32|64`, and `float32|64|128`.
    - Integer literals default to `int32` when unsuffixed.
    - No implicit numeric promotions. Arithmetic and comparisons require operands of the exact same type.
    - Modulo (`%`) is defined only for integer types.
- Beginning memory management implementation
- Remove type conversion functions in favor of future Java-style casting.
- Removed built-in `print()` function in favor of `std.io.print()` and `std.io.println()`.
- Arrays are now fixed-size. Future dynamic arrays will be in the standard library.
- Beginning of memory management implementation. See [Memory Management](docs/memory_management.md) for details.

### New Language Features

- Fixed-width numeric types across the board:
    - Integers: `int8`, `int16`, `int32`, `int64`, `uint8`, `uint16`, `uint32`, `uint64`.
    - Floats: `float32`, `float64`, `float128`.
- Literal suffixes for precise typing:
    - Integers: `i8/i16/i32/i64` and `u8/u16/u32/u64` (e.g., `42i8`, `7u32`).
    - Floats: `f32`, `f64`, `f128` (e.g., `3.14f32`, `2.0f64`, `1.0f128`).
- String concatenation remains supported via `+` between two strings.
- Initial support for classes
    - Class definitions with fields, methods, and constructors.
    - Object instantiation using `new` keyword.
    - Method calls on class instances.
    - Inheritance
- Imports
- Casting (rust-like syntax `(87 as int8)`)
    - Currently only supported for numeric->numeric casts, and built-in types to string.
- Generic functions
- `std.math` library with basic math functions like `abs`, `min`, `max`, etc.
- `std.io` library with `print` and `println` functions.
- C-style for loops and for-in loops.
- Added `--version` flag to the compiler for displaying version information.

### Compiler/Backend Improvements

- Name mangling in generated C code to prevent name collisions between multiple source files and built-in C functions.

## 0.3.0
*September 12, 2025*

### Breaking Changes

- **`int` type is a native int again.**
    * The `int` type is now a native `int64_t` type in the generated C code.
    * This change improves performance and reduces complexity in the generated code.
    * Arbitrary precision integer / decimal support has been removed from the core. Future optional library packages may re‑introduce them without impacting the core compiler.

### New Features

- **Function Definitions and Calls:**
    * Added support for defining functions.
    * Functions can be called by their name followed by parentheses.
    * Functions can accept parameters and return values.
    * Example:

```firescript
int add(int a, int b) {
    return a + b;
}
```

### Changes

- **Improved Variable Declaration Parsing:**
    * Enhanced the parser to better handle nullable and const variable declarations.
- **Improved Error Handling:**
    * Enhanced error messages for syntax and type errors.
    * More context provided in error messages to help identify issues.
- **Refactored if-else parsing:**
    * Improved the parsing logic for `if`, `else if`, and `else` statements.
    * Better support for nested conditional statements.
- **Enhanced print function:**
    * The `print` function correctly prints all primitive types.

## 0.2.0
*May 8, 2025*

### New Features

- **Improved Syntax Handling and Error Reporting:**
    * Refactored the lexer and parser for enhanced syntax handling
    * The lexer now correctly handles greater than (`>`) and less than (`<`) operators
    * The parser includes stricter checks for Abstract Syntax Tree (AST) node children to prevent unexpected errors from `None` values
    * Introduced new logic for parsing `if` and `while` statements to properly support nested structures
    * Improved error messages with more context for syntax errors

- **Memory Model Progress:**
    * Introduced an interim reference-counting mechanism for certain heap values (e.g., strings, arrays)
    * This is a stepping stone toward the planned ownership + deterministic drop model (see Memory Management documentation)
    * Improves leak resilience while compiler-based last-use drop insertion is under development
    * Dynamic array resource reclamation aligned with deterministic drop goals

- **Arbitrary Precision Integers:**
    * The `int` type is now represented using `mpz_t` in the generated code
    * Enables arbitrary precision integers for handling large numbers
    * Provides improved accuracy and reliability for complex calculations
    * No practical limit to integer size (constrained only by available memory)

- **Organized Build Outputs:**
    * Build outputs and temporary files are now stored in a dedicated `build` directory
    * Temporary files are specifically located under `build/temp`
    * Cleaner project structure with separate directories for source, documentation, and build artifacts

- **Expanded Array Operations:**
    * Added new array methods: `clear()` and improved `pop()` functionality
    * Enhanced array bounds checking for safer indexing operations
    * Optimized memory allocation for arrays to improve performance

- **More Operators:**
    * Added support for compound assignment operators: `+=`, `-=`, `*=`, `/=`, and `%=`
    * Added support for increment (`++`) and decrement (`--`) operators

### Bug Fixes

- Fixed parser issue causing incorrect handling of complex nested expressions
- Addressed memory leak in string operations when concatenating multiple strings
- Corrected type checking for nullable values in conditional statements
- Fixed compilation errors in C code generation for complex boolean expressions
- Resolved issue with array element access in while loop conditions

### Code Quality Improvements

- Comprehensive refactoring of the C code generator for improved maintainability
- Added more detailed debug logging throughout the compilation process
- Improved documentation with examples for all supported language features
- Enhanced test coverage with new test cases for core functionality

## 0.1.1
*January 2025*

*There is not a version 0.1.0 because of a versioning mishap during initial release.*

### New Features

- **Enhanced Variable Scoping:**
    * Strict enforcement of variable scoping rules
    * Prevention of variable shadowing to avoid common programming errors
    * Clear error messages for scope-related issues

- **Improved Type System:**
    * Comprehensive type checking for variable assignments
    * Type compatibility verification for expressions
    * Function and method call parameter validation
    * Support for nullable types with explicit declaration

- **Control Flow Structures:**
    * Basic implementation of `if`, `else if`, and `else` statements
    * Support for `while` loops with condition checking
    * `break` and `continue` statements in loops

- **Basic Standard Library:**
    * Implementation of essential built-in functions:
      * `print()` for output (note: later moved to standard library)
      * Type conversion functions (`toInt()`, `toFloat()`, `toString()`, etc.)
      * `typeof()` function for runtime type introspection

### Bug Fixes

- Resolved parsing issues for nested expressions
- Fixed incorrect operator precedence in complex expressions
- Addressed memory management issues in the runtime library

## 0.0.1
*November 2024*

### Initial Release

- **First Public Alpha:**
  * Basic language structure and syntax
  * Simple variable declarations with primitive types
  * Arithmetic and logical operations
  * First iteration of the compilation pipeline

- **Array Support:**
  * Initial implementation of arrays with literal initialization
  * Basic array operations: indexing, assignment
  * Simple array methods: `append()` and `insert()`

- **Compiler Infrastructure:**
  * Lexer for tokenizing source code
  * Parser for building the abstract syntax tree
  * Simple C code generator for compilation
  * Runtime library with basic functions