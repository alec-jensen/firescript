# firescript version planning

Planning for future versions toward **1.0.0 — Titan**, the self-hosted release.

> **Terminology.** The language is defined by the firescript Language Specification (fls); the
> compiler is the firescript Compiler (fsc). They are versioned independently — see
> [spec_and_versioning.md](spec_and_versioning.md). During 0.N the roadmap below builds toward a
> preliminary fls 1.0.0; fsc 0.N tracks that draft without being a full implementation. fls 1.0.0
> and fsc 1.0.0 are released together when the compiler implements the whole specification.

## Guiding Vision

The goal of firescript 1.0 is a **self-hosted compiler**: a firescript compiler written in
firescript that can compile itself. Every version from 0.6.0 onward builds explicitly toward
this end state.

The bootstrap path has three phases:
1. **Stdlib foundation** — give firescript the data structures and string utilities a compiler
   needs (ArrayList, HashMap, StringBuilder, enums, pattern matching)
2. **Language maturity** — a value-semantics memory model, const and visibility, an interface-
   based object model, diagnostics infrastructure — so the firescript compiler code is clean and
   idiomatic. This precedes self-hosting so the compiler is not written twice. Linux support
   (Python backend) is pulled forward ahead of it.
3. **Self-hosted implementation** — write the compiler front-end, then the backend, in
   firescript, culminating in a full bootstrap

## Working in tasks

Work is done as **small, self-contained tasks**, one per session. A task block (below, under each
release) carries everything a fresh session needs, so nothing depends on chat history. A session
reads `CLAUDE.md`, this section, its one task block, and the docs the block links to, and does
nothing else.

### Session protocol

1. **Pick one task** whose dependencies are done (the owner usually names it). Set its status to
   `in-progress` with the branch name.
2. **Work in the main checkout on a branch** `task/T-xxx-nn` (or continue the named WIP branch).
   No subagent fan-out and no parallel agents: one task, one session, one line of work.
3. **Keep runs small.** Use targeted tests (`python tests/run.py <path> --no-coverage`) while
   working. Run the full CI profile only once, at the end: `python tests/run.py --profile ci`
   (about 10 minutes; it also checks determinism on every run test).
4. **Linux needs the wine environment** (the native backend targets Windows only):
   `export FIRESCRIPT_TEST_TARGET=windows/x86_64 FIRESCRIPT_TEST_RUN_PREFIX=wine WINEDEBUG=-all`
   (see "Running on Linux" in `tests/TEST_MANIFEST.md`).
5. **Follow `CLAUDE.md`**: regression test with every bug fix, changelog entry with every
   user-facing change, manifest and status-marker updates in the same commit, one logical change
   per commit, determinism, never skip a test, never change an expectation just to pass.
6. **Tests must be portable to Windows**: no assertions on OS-specific error wording, no
   characters invalid in Windows file names (`<>:"\|?*`) in test ids or paths, never rely on the
   platform default text encoding (always pass `encoding="utf-8"`). Windows CI is the real check.
7. **If a task grows, stop and split it.** Add the new smaller tasks to this file, finish only the
   first, and say so. A task that needs more than one session was defined too big.
8. **Finish**: merge to `main`, set the status to `done` with the commit, and note anything the
   next task needs. Push only when the owner says so (the project settings allow
   `git push origin main`).
9. **Record decisions here, not in chat.** An owner decision goes into the task block or the
   relevant design doc in the same commit.

Status values: `todo`, `in-progress (branch)`, `done (commit)`, `blocked (reason)`.
Sizes: **S** is a short session, **M** is one full session. There is no **L**: split it.

### Decisions that apply to every task

Confirmed by the owner. Design detail is in
[language_model_redesign.md](language_model_redesign.md); the audit evidence is in
[test_audit/README.md](test_audit/README.md).

- **Safety is the model.** Integer overflow, division by zero, `MIN / -1`, out-of-range array
  indexing, and float-to-int casts of NaN/infinity/out-of-range values **trap** (a runtime error;
  catchable exceptions come in 0.9.0). Narrowing `as` casts between integer widths stay explicit
  truncation. Explicit `wrapping`/`saturating`/`checked` operations exist for control.
- **Braces are required** on `if`, `else`, `while`, `for`. Missing `return` on a path in a non-void
  function is an error. Unknown string/char escapes are errors. A nullable value may not flow into
  a non-nullable position (the minimal null-check narrowing rule is a judgment call to review).
- **Explicit receivers are required.** Instance methods declare `&this` or `&mut this`;
  constructors declare `&mut this`; consuming receivers on ordinary methods are not supported yet.
  `this` (the binding) can never be assigned; the receiver governs mutation of the object.
- **`const` cannot be reassigned.** `const` class fields are `[PLANNED]`.
- **Constraint unions are written `Union<A, B>`** (replacing `A | B`); `Intersection<A, B>` is
  `[PLANNED]`; `&` is a syntax error; unknown constraint names are errors.
- **The legacy conversion builtins are removed** (`toInt`, `toFloat`, `toDouble`, `toBool`,
  `toChar`, `toString`, `int`, `i32_to_f64`, `i32_to_f32`, `f64_to_i32`, `f32_to_i32`, `i32_to_str`,
  `i64_to_str`, `f64_to_str`, `f32_to_str`). `as` casts stay until the 0.9.0 bindings.
- **Absence is `Option<T>`; `null` and `T?` go away (decided 2026-11-19).** One mechanism, not two.
  `Option<T>` stays explicit: no implicit wrapping of a value or `null` into an `Option` on
  return or assignment. `Some(5)` / `None()` infer their type arguments from the expected type
  (a declared return type, a typed variable, a parameter), so `Option<int32>.None()` need not be
  spelled out there. `T?`, the `null` literal and the null-flow rule are removed once generic
  enums and `match` exist (0.9.0); until then they stay as shipped in 0.6.0, and the narrowing rule
  shipped in 0.6.0 is interim. Design: [language_model_redesign.md](language_model_redesign.md) §12.
- **Errors (0.9.0):** operations throw catchable exceptions (`Exception extends Object`);
  fallible function calls return `Result`. Until then traps print a message and exit through one
  runtime entry point.
- **No real users yet**: breaking changes need only a changelog Breaking Changes entry.
- **Deferred past 0.6.0**: borrow-checker holes and diagnostic-cascade cleanup (0.8.0 memory
  rework), the fls/fsc terminology work, the formal specification, fuzzing.
- **Open owner decisions** (do not decide in a task):
  `Result.unwrap()` throwing; an `Indexable` interface for `list[i]`; naming of the explicit
  arithmetic functions (camelCase vs snake_case); whether `catch` can rethrow; the `std.fs` split
  between `Result` and exceptions.

## Interfaces slice (pulled forward from 0.9.0, ahead of 0.7.0)

**Goal:** `Set<Pair<int32, int32>> == Set<Pair<int32, int32>>` and
`list.contains(x)` on an `ArrayList` of any `Equatable` element work, built from
real interfaces. This is a strict subset of the specification with static dispatch only, not a
stopgap: nothing here should need to be torn out when the rest of 0.9.0 lands.

**In:** `interface`, `implements`, `Self`, `override`, interface bounds on generics, `Equatable`,
`Hashable`, conditional conformance, `HashMap`/`Set` on `Hashable`.
**Out (stays in 0.9.0):** `&Interface` dynamic dispatch and vtables, `Object`, abstract classes,
`Comparable` and the numeric interfaces, `@bind` primitive bindings, enums implementing interfaces,
default method bodies (the specification forbids them).

**Specification:** [06 §6.4 interfaces](../spec/06-declarations.md) (`decl.iface.*`, `decl.over.*`,
`decl.class.1`), [03 generics](../spec/03-types.md) (`type.gen.1`, `.6`, `.7`, `.11`),
[11 §11.3](../spec/11-core-library.md) (`lib.eq.1`, `lib.eq.2`).

### Slice decisions

Proposed 2026-12-08; **confirmed by the owner 2026-12-09** with these edits: decision 3 adds
`public` with enforcement (private by default), decision 7 has no restriction and waits on a
memory-model change that removes the owned/copyable split, and decision 2 stays `&other: Self`
(the specification is updated to match, not the reverse). Syntax confirmed for T-IF-02: `interface
Name<T> from A, B { fn m(&this, other: &Self) -> T; }` with the final decision-2 spelling
`&other: Self`, `class C implements I, J where T: Bound`, `public override fn`, method-level
`where` before the body, `interface`/`implements`/`override`/`where` reserved keywords, `Self` a
reserved type name, interfaces exportable like classes.

1. **Conditional conformance** (the specification states it for library types but has no syntax):
   a `where` clause after the `implements` list, applying to every interface in that list.
   ```firescript
   class Pair<T, U> implements Hashable where T: Hashable, U: Hashable
   {
   ```
   The interface methods exist only on instantiations that meet the clause, and inside them `T` and
   `U` have those bounds. Any other instantiation is still a valid class that does not implement the
   interface. `Hashable from Equatable`, so one clause covers both. T-IF-07 adds the rule to the
   specification, unverified.
2. **Parameter syntax:** use today's `&other: Self`, not the specification's `other: &Self`. The
   0.8.0 reference-type work moves every parameter at once.
3. **`public` with enforcement, pulled forward from 0.8.0:** class members are private unless
   marked `public`; interface methods are implicitly public. `override` is required on a method
   that implements an interface prototype (`decl.over.1`). Needs its own task before T-IF-02.
4. **`Equatable` and `Hashable` are built into the compiler** and need no import, matching the core
   contract (`lib.scope.2`).
5. **Primitives and `string`** implement both through a compiler table (`@bind` is 0.9.0):
   `a.equals(b)` is `a == b`; `a.hash()` returns `int64`. Floats are `Equatable` but not
   `Hashable` in this slice.
6. **Bounds:** interface bounds are written `T: A + B`. Existing `Union<...>` type constraints keep
   working and cannot be mixed with interfaces in one bound. Confirmed 2026-12-09: inline
   `<T: A>` means *required* (the function or class cannot be used without it) and `where` means
   *conditional* (the method or conformance exists only when it holds), so each construct has one
   spelling; `where` is never allowed on free functions.
7. **`Set.items()` / `HashMap.keys()`** need to copy elements and work for every element type.
   That requires a memory-model task, before T-IF-06, that removes the owned/copyable split and
   wires up copying (`.copy()`).
8. **Conditional methods:** a method may carry its own `where` clause, so a container still holds
   any type and only the methods that compare need the bound:
   ```firescript
   fn contains(&this, &value: T) -> bool where T: Equatable
   {
   ```
   Calling it on an instantiation that does not meet the clause is a compile error; an uncalled
   conditional method is never lowered for that instantiation. The specification has neither this
   syntax nor `ArrayList.contains`; T-IF-08 adds both, unverified.

### Read before any task in this slice

- **Checks are deferred for imported names.** The parser accepts anything a later import might
  supply, and several internal compiler errors came from nothing re-checking after the merge. Every
  new rule needs a test with the class or interface in the same file **and** one with it imported
  from another module. Post-merge checks live in `semantic_analyzer.py` (`check_references`) and
  `frontend_pipeline.py`.
- **Generic code has been fragile.** `utils/type_utils.py` (ownership of `Name<Args>`),
  `parser/base.py` (`_register_generic_instance`) and `flir/lowering.py` (monomorphization) are
  where past generic bugs were.
- **Borrowing a copyable class** is rejected today ("borrowing is only allowed for Owned types"),
  but `equals(&this, &other: Self)` must work on one.
- A bad program must produce a diagnostic, never a "FIR/FLIR verification failed" error.

### Tasks

#### T-IF-01: Fix generic functions returning a generic class (S) — `done (9140249)`

Depends on: nothing.
`fn build<T>(v: T) -> Cell<T>` called as `built: Cell<int32> = build<int32>(7);` fails with
"Type mismatch for variable 'built'. Expected Cell<int32>, got Cell<T>". The return type's nested
type parameter is not substituted at the call site. Cover inferred and explicit type arguments,
nesting (`ArrayList<Cell<T>>`), and a generic class method returning another generic class.
**Done:** each case runs; regression test in `tests/sources/generics/`.

#### T-IF-01b: Type-check calls into imported modules (M) — `done (b0ec151)`

Depends on: T-IF-01. Split from it: all three predate it and are wider than its return-type fix.
With `same<T>(v: T) -> T`, `num() -> int32` and a generic class `Maker<T>` whose `wrap()` returns
`Cell<T>`, all imported from another module:
- `x: int32 = same<int32>(7);` fails with "got same<int32>": the parser reads an imported generic
  function called with explicit type arguments as a generic class constructor.
- `x: string = num();` and `x: string = same(7);` are internal "FLIR verification failed" errors:
  nothing checks an imported call's return type after the merge.
- `w: Cell<string> = m.wrap();` on a `Maker<int32>` compiles without any error.

Fix the post-merge check first: today the first case is the only reason a mismatch with explicit
type arguments is reported at all.
**Done:** the first case runs; the others are compile errors; tests in `tests/sources/generics/`
and `tests/sources/invalid/generics/`.

#### T-IF-02: Parse interface declarations and `implements` (M) — `done (2b671b9)`

Depends on: slice decisions confirmed (done 2026-12-09).
Keywords `interface`, `implements`, `override`, `where`, `public`, and the type name `Self`; `public`
is parsed on class members but not enforced until T-IF-02b. AST nodes for an
interface (type parameters, `from` list, method prototypes) and for `implements`/`where` on a
class. Legality that needs no type checking: no method body (`decl.iface.5`), no fields, statics or
constructors (`decl.iface.6`). Export and import of interfaces (`imports.py` merges only classes,
functions and variables today). Add the new keywords to the VS Code grammar and LSP keyword list.
**Done:** valid declarations compile (nothing uses them yet); each legality rule has a
compile-fail test; an exported interface imports.

#### T-IF-02b: Enforce `public` member visibility (M) — `done (42456e8)`

Depends on: T-IF-02. Added 2026-12-09 (slice decision 3).
Keywords `public`, `private`, `protected` (`internal` stays later). Fields, methods, statics and
constructors are private unless marked; `protected` also allows derived classes (spec 06 visibility
rules); a private member is unusable in a derived class. Using an inaccessible member is a compile
error with a new FS-DECL code. Add `public` to every existing member used from outside its class in
the stdlib, tests and examples; keep internals private. Interface methods are implicitly public.
**Done:** same-file and imported violations are compile-fail tests; the full suite passes.

#### T-IF-03: Check conformance (M) — `done (25bee88)`

Depends on: T-IF-02b.
A class that `implements I` declares every prototype of `I` and of `I`'s `from` interfaces, with
matching receiver, parameters and return type (`Self` meaning the class), each marked `override`.
`override` on anything else is an error. `implements` and `from` must name interfaces
(`decl.class` FS-DECL-0008, `decl.iface.7`). An interface using `Self` cannot be a parameter or
variable type (`decl.iface.8`); any other interface used as a type is "not supported yet".
Confirmed 2026-12-09: an exported class naming a non-exported interface is an error; `override` on
a method that overrides nothing is an error (FS-DECL-0023, base-class overrides stay valid); a
method implementing a prototype without `override` is an error (FS-DECL-0024); signature matching
is exact (decl.over.7) and the implementing method must be `public`.
**Done:** conforming classes run their methods as ordinary calls; each violation has a
compile-fail test, same-file and imported.
**Notes for later tasks:** the check is `firescript/interface_conformance.py` (`ConformanceMixin`,
run from `SemanticAnalyzer.analyze`); a class `where` clause is checked as unconditional (T-IF-07
makes it conditional); an exported class naming a private interface of an imported module is
reported at the entry's import (that interface is not merged); inherited base methods may satisfy a
prototype without `override`.

#### T-IF-04: Interface bounds on generics (M) — `done (2db5ba6)`

Depends on: T-IF-01b, T-IF-03. Split 2026-12-09: this task is **free functions only**; generic
classes are T-IF-04b.
`fn f<T: A + B>` (inline form only; `where` stays method-only, T-IF-08). A bound may be a generic
interface with type arguments (`T: Shape<float64>`). A type argument must implement every bound
(`type.gen.6`); a bound must be an interface or an existing constraint (`type.gen.7`). Inside the
function, a method call on a `T` resolves through the bounds and is an error otherwise
(`type.gen.11`); operators (`==`, arithmetic) on a `T` are unchanged until T-IF-05. Lowering
monomorphizes to a direct call.
**Done:** `fn same<T: Equatable>(&a: T, &b: T) -> bool` works with a test interface and a user
class; compile-fail tests for an unsatisfied bound and an unprovided method, same-file and
imported.
**Notes for later tasks:** all checks live in `firescript/interface_bounds.py` (`BoundsMixin`, run
from `SemanticAnalyzer`, merged AST). The parser (`_parse_generic_type_param_list`) records interface
bounds on the function node as `interface_bounds` (type parameter -> `[(text, token)]`); a bound
name that is a built-in type, `Union`, a constraint alias or a class known at parse time stays a
type constraint (`type_constraints`), so `T: string` is still a constraint (spec `type.gen.7` says
FS-TYPE-0013; kept per the slice decision) and only an unknown or later-declared class name is
FS-TYPE-0013. Mixing the two forms is a parse-time FS-TYPE-0013. A method call on a `T` is resolved
in the semantic pass: it sets `node.bound_proto` (the prototype node, used by `ast_to_fir.py` for
argument modes) and `node.return_type`; lowering needed no change (`lower_method_call` already
substitutes `T`). Imported-module errors are located in the provider's file (`_conf_report`), so
they are tested in `tests/python/semantic/test_interface_bounds_imported.py`. For T-IF-04b: class
type parameters parse in `_parse_class_definition`, not `_parse_generic_type_param_list`; the
parser still reports "Methods not supported for type T" for a method call on a class `T`
(`type_system.py`, METHOD_CALL, guarded for free functions by `_is_free_function_type_param`);
`_bounds_fn_stack` holds only free functions, so a class needs its own context for
`_check_bound_method_call`; `_check_bounded_call` / `_type_implements` already take a class or a
generic-class instantiation as the type argument, but `_call_type_arguments` infers only bare `T` /
`T[]` parameters (not `ArrayList<T>`); `C<X>` uses need the same check at every instantiation
(`type_system.py` `_ensure_generic_instance` and the semantic merge).

#### T-IF-04b: Interface bounds on generic classes (M) — `done (f3e780b)`

Depends on: T-IF-04. Added 2026-12-09. `class C<T: A + B>`: check what class type parameters
accept today; type arguments at every use of `C<X>` must satisfy the bounds; inside the class a
method call on `T` resolves through the bounds; methods monomorphize to direct calls. Past generic
bugs live in `utils/type_utils.py`, `parser/base.py` and `flir/lowering.py`.
Confirmed 2026-12-09: class type parameters accept interface bounds only (no Union/built-in/alias
constraints; none parse today); a method call on an unbounded class `T` is FS-TYPE-0017, as for
functions; bounds are never inferred, so a bounded class used inside another generic needs the
enclosing parameter declared with the bound (`class W<U: Hashable>`); naming a bounded generic
base class is an instantiation and is checked like any other use.
**Done:** a bounded generic class works with a user type; compile-fail tests for an unsatisfied
bound and an unprovided method, same-file and imported.
**Notes for later tasks:** the class parser records `interface_bounds` on the class node
(`_parse_class_interface_bounds`; a built-in/`Union`/alias bound is a parse-time FS-TYPE-0013, a class
or unknown name is FS-TYPE-0013 from `_check_generic_bound_declarations`, which now covers classes).
`_bounds_fn_stack` holds the generic class for a method of a generic class, so
`_check_bound_method_call` and `_check_bounded_call` work unchanged inside it. Use-site checks are in
`interface_bounds.py`: `_check_bounded_class_uses` sweeps the merged AST for spelled-out `C<X>` (declared
types, call names, type arguments, base class) and `_check_inferred_class_call` covers `C(x)` and
`C.make(x)`; both end in `_bound_violations`, which T-IF-05 can reuse for bounds on std generics
(`Set<T: Hashable>`...). Reports are one per distinct message per line. A type that is unknown (not a
class, enum or built-in) is skipped, being reported where declared. Only bare `T` / `T[]` constructor or
static parameters are used for inference. **Generic base classes do not parse** (`class D<T> from
Base<T>` and `class D from Base<int32>` are syntax errors today), so the base-class bound check
(`_bcu_walk`, `base_class`) exists but is untested; see T-IF-04c.

#### T-IF-04c: Generic base classes (size to be set) — `todo` (deferred out of the interfaces slice)

Depends on: T-IF-04b. Deferred 2026-12-09: the slice goal does not need it. Added 2026-12-09 while doing T-IF-04b: `class D<T: Named> from Base<T>` and
`class D from Base<int32>` are syntax errors (`_parse_class_definition` reads only an identifier after
`from`), and `_register_generic_class_instance` registers every instance with no base class. Scope it
(parse, inherited fields/methods with type arguments substituted, lowering) and split it if larger than
M. Then add the compile-fail tests for a bound violated in base-class position, same-file and imported.

#### T-IF-05: `Equatable` and `==` (M) — `done (d9f34b7)`

Depends on: T-IF-04b.
Built-in `Equatable` (`lib.eq.1`), with primitives and `string` conforming. `==`/`!=` on an
`Equatable` class calls `equals` (`!=` is its negation). `==` on a type parameter needs the bound;
add bounds to standard library generics that compare. That tightening is a Breaking Change in the
changelog. Make `&other: Self` work on copyable classes.
Confirmed 2026-12-09: `==`/`!=` on a class that is not `Equatable` is a compile error (no identity
fallback); `!=` is the negation of `equals` and is not separately overridable; `HashMap<K, V>` and
`Set<T>` get class-level `K: Equatable` / `T: Equatable` bounds now (T-IF-06 changes them to
`Hashable`); primitives, `string`, `bool`, `char`, floats **and tag-only/data enums** count as
`Equatable` through the compiler table, while arrays do not.
**Done:** `==` on user classes, including copyable ones; compile-fail for `==`
on a class that is not `Equatable` and on an unbounded `T`.
**Notes for later tasks:** `Equatable` is declared in firescript syntax in `firescript/builtin_interfaces.py` (`BUILTIN_INTERFACE_SOURCE`, parsed once) and added to `SemanticAnalyzer.interface_defs` in `analyze`, so conformance, bounds, `from` and `implements` treat it like a user interface; `Hashable` (T-IF-06) is added the same way (name sets in that module drive the parser's reserved-name check and the "cannot be used as a type" error). Built-in conformance is a compiler table in `BoundsMixin._type_implements` (`EQUATABLE_PRIMITIVES`, enums via `_enum_is_equatable`: payload types must be Equatable). The `==`/`!=` check is `_check_equality_operands` (`interface_bounds.py`, called for `EQUALITY_EXPRESSION` in the semantic pass; FS-SEM-0014 for a non-Equatable class or enum, FS-TYPE-0017 for an unbounded `T`); the parser accepts same-type user-class/enum operands (`_is_user_value_type`, `type_system.py`) and leaves Equatable to the semantic pass. Lowering: `lower_binary` and `lower_method_call` (`flir/lowering.py`) use `_lower_eq_value`: a class calls `C.equals` (monomorphized), an enum calls a generated `<enum>__equals` (tag, then the active variant's fields), built-in types compare directly; `a.equals(b)` on a built-in type or enum is reached only through a bounded `T`. `Self` inside a class body now names the class (`_defining_class_name`, `parser/base.py`). `_validate_borrow` now accepts any user class, which fixes borrowing a copyable class (single-letter class names had been silently exempt as if type parameters). Enums had no `==` before this task (the planning text said they did): concrete enum `==`/`!=` now works through the same path. The array builtin methods `index`/`count` (`std/internal/builtin_arrays.fire`) are bounded `T: Equatable` (their call sites are generated, so the bound is not checked there: an array of a non-Equatable class would fail in lowering with a `LoweringError`, not a diagnostic). `ArrayList` compares nothing with `==`, so it is unbounded. For T-IF-06: `HashMap<K: Equatable, V>` / `Set<T: Equatable>` still hash through the fixed `_HASHABLE_TYPES` list, so `Set<UserEquatableClass>` passes the bound and then fails in lowering (`_lower_hash`) with a `LoweringError` until `Hashable` replaces it. For T-IF-05b: a temporary operand of `==` on an owned class (`mk(1) == mk(1)`) is not dropped (a leak, not a crash). The reserved name `Equatable` forced `interface_where_clauses.fire` to drop its own `interface Equatable` (it now uses the built-in).

#### T-IF-05b: Value semantics (language_model_redesign.md §1), split into the tasks below

Added 2026-12-09 (slice decision 7); scoped and confirmed by the owner the same day. The full §1
lands before T-IF-06, including end-of-scope drops and inline class layout. Order: 1, 2, 3, 4a, 4b,
5, 6, 7a, 7b, 7c; the full suite passes after each. Decisions: explicit duplication is `x.copy()`
(the name `.clone()` and `CloneInst` go); a user `copy` hook replaces the derived field-wise copy;
the built-in `drop(x)` becomes std-only `__drop` behind a directive; `a = b` and by-value arguments
copy (Breaking Change; use-after-move tests are rewritten with `move`); a method that copies a
move-only `T` fails at instantiation with a diagnostic at the user's site (`File` becomes `unique`
with a closing `drop` hook); `CopyablePair`/`CopyableOption`/`CopyableResult` are deleted outright
(Breaking Change); under inline layout recursive classes are an error until `Box` exists and a
nullable class gets a flag field (audit std and tests first). Temporaries dropped at the end of the
full statement (today `mk(1) == mk(1)` leaks) is a separate later task, not blocking. Write copy
and drop as address-based helpers (`copy_into(dst, src)`, `drop_in_place(addr)`) so the layout
tasks reuse them. Doc drift found by the scoping: drops sit after the last use today (not end of
scope); `CopyableTuple` does not exist; `Option`/`Result` are `T?`-based classes, not generic
enums; copyable classes are already inline (only owned classes and enums are heap); a copyable class
with a string field is copied bitwise today (shared string); hooks need a visibility exemption in
`member_visibility.py`; `Point(1, 2)` relies on the implicit all-fields constructor.

##### T-IF-05b-1: Derived predicates and hook declarations (M) — `done (b08384c)`

Depends on: T-IF-05. New internal module computing *trivially copyable*, *needs destructor* and
*copyable / move-only* per concrete instantiation from fields, arrays, generators, the `unique` flag
and hooks. Parse `unique class`. Validate the `copy(&this) -> Self` and `drop(&mut this)`
signatures, no visibility on hooks, a drop hook needs `unique` or a copy hook, `unique` cannot
combine with a copy hook. Diagnostics only, no codegen.
**Done:** unit tests of the predicates; compile-fail tests (same file and imported) for each rule.

##### T-IF-05b-2: Copy and drop codegen on the current layout (M) — `done (865ca5e)`

Depends on: T-IF-05b-1. Lower a renamed `CopyInst` to a generated per-type `__copy_<T>`
(`str_dup`, element-wise for arrays and `@owns_elements` buffers, field-wise or the hook for
classes, per variant for enums). Call the user `drop` hook before field drops. `fs_rt_dup<T>` and
explicit `x.copy()` work for every copyable `T`. Fix the bitwise copy of copyable classes with
string fields.
**Done:** deep-copy test (mutating the copy leaves the original unchanged) for a string, an array,
a nested class, `ArrayList`, a hook class and an enum; a drop-hook run test.
**Notes for later tasks:** `CloneInst` is now `CopyInst(value[, length])` (`FIRBuilder.copy`); the
only emitter is an explicit `x.copy()` (`_convert_method_call`, node flag `is_builtin_copy` set in
`parser/type_system.py` and `semantic_analyzer._check_builtin_copy`, `ownership_hooks.py`). FS-VAL-0001
is "cannot be copied; use move" (also the code T-IF-05b-4a should use for implicit copies; reuse
`_check_builtin_copy`'s `kinds.is_move_only`). Lowering (`flir/lowering.py`, "Copy" section) generates
address-based helpers per concrete type: `__copy_into_<S>(dst, src)` (class or enum struct memory, each
field through its own copy; the hook replaces it), `__copy_<T>(src) -> T` (owned class or enum: null
guard, allocate, copy_into, or the hook), `__copy_arr_<E>(src, len, cap)`; strings are a null-guarded
`fs_rt_str_dup`, trivially copyable types a byte copy. `_copy_value(concrete, fvalue, ctx)` is the
value-level entry (also behind `fs_rt_dup<T>`); T-IF-05b-4a emits `CopyInst` and calls it, and the
inline-layout tasks reuse `_emit_copy_at` / `ensure_copy_into`. The hooks are the *own* hook only
(`TypeDef.copy_hook` / `drop_hook`, value.copy.16): a subclass whose base has a hook is copied field by
field; `x.copy()` on a subclass is typed as the subclass. Drops: `ensure_destructor` walks `_destructor_steps`
(derived hook, derived fields, base hook, base fields; classes without a hook keep the old
field order); `class_needs_destructor` is true for a hook. Known limits: arrays carry no length, so
`.copy()` needs a length by construction (the receiver array, or an `@owns_elements` length field;
a plain array field, an array of arrays, `HashMap`, `Set` are rejected with FS-SEM-0001); the copy of an
`@owns_elements` buffer keeps the spare capacity through a sibling int32 `_cap` field (an
`ArrayList` convention); `x.copy()` on a bare `T` is still FS-TYPE-0017 (4a must check a copy of a
move-only `T` at instantiation); a hook on `ArrayList`-like generics would bypass the move-only check,
so none was added. A drop hook on a `copyable class` never runs (inline values are not dropped).
Found, not fixed: `TypeDef.decorators` is never set, so the `@owns_elements` element-dropping loop in
`ensure_destructor` never runs (an `ArrayList<string>`'s strings leak; turning it on would double free
through the aliasing `get()` until T-IF-05b-4b); an implicit constructor of a subclass takes its own fields
first in the parser but the inherited ones first in FIR (`Sub(Part("p"), 2)` is FIRV-T9); enums cannot
be exported or imported.

##### T-IF-05b-3: The `move x` keyword (S) — `done (e3c4933)`

Depends on: T-IF-05b-2. Lexer, parser, operand rules (a whole local or by-value parameter),
`MoveInst`, preprocessor and verifier. Legal but redundant while assignment still moves; rename the
built-in `drop(x)` to std-only `__drop`.
**Done:** `move` run tests; compile-fail tests for moving a field or a global and for use after `move`.
**Notes for later tasks:** `move` is the lexer token `MOVE`; `ExpressionsMixin._parse_move_expression`
returns the operand's own IDENTIFIER node flagged `is_explicit_move` (so every existing "bare identifier is
a move" path still applies), and reports FS-VAL-0004 (`InvalidMoveOperandError`) for a field, element, call
result or parenthesized operand. The semantic analyzer (`_analyze_explicit_move`) marks the binding MOVED
for every type (so use after `move`, and a `move` of an outer variable inside a loop, are the existing
FS-SEM-0001 use-after-move errors, not FS-VAL-0003), and reports FS-VAL-0004 for a borrowed parameter or a
module-level variable used inside a function (module-level script code may move its own top-level
variables); `move x` into a borrowed parameter is an FS-SEM-0001 error. `ast_to_fir` emits `MoveInst`
(load, then move) only when the type is owned and not a bare type parameter; otherwise it just loads. The
preprocessor drops the name from `scope_stack` at the node itself (`process_node`), which also makes an
explicit move into a callee of unknown signature (an intrinsic) a leak rather than a double drop. Assigning
to a moved variable is still use-after-move (reassign-after-move is not allowed by the existing analysis,
unlike the spec). The built-in `drop(x)` is now `__drop` (parser `builtin_functions`, preprocessor, `ast_to_fir`);
user code calling `__drop` is FS-VAL-0014 (`_check_std_only_call`, a `/firescript/std/` path check on the file
name), and `drop(x)` is the undefined function. A test that called a nonexistent method `move` was renamed.
For T-IF-05b-4a: an implicit copy must be skipped for an operand with `is_explicit_move` (`move x` is the only
way to move a copyable or `string` value once `a = b` copies), and the `MoveInst`/`is_explicit_move` flag is
the signal that the source is consumed; a move-only value used where a copy would be made becomes FS-VAL-0001.
The places that currently treat a bare IDENTIFIER as an implicit move and must now distinguish it: the
semantic analyzer's declaration/assignment/call-argument checks, `preprocessor._move_source_identifier` and
`_apply_move_semantics`, and the `ast_to_fir` assignment and argument sites that call `_mark_owned_identifier_moved`.

##### T-IF-05b-4a: Implicit copy for locals and arguments (M, riskiest) — `done (e9c23bf)`

Depends on: T-IF-05b-3. `a = b` and by-value arguments emit a copy for copyable types; move-only
types are "cannot be copied; use move"; `return x` stays an implicit move. Rewrite the existing
use-after-move compile-fail tests to use `move`. Changelog Breaking Change.
**Done:** the full suite passes; the `Box<Color>(g1)` internal FIRV-O2 case runs as a regression test.
**Notes for later tasks:** The copy is emitted by `ast_to_fir._implicit_copy`: a bare IDENTIFIER (not `is_explicit_move`) of an owned FIR type (or a type parameter, which lowering resolves per instantiation through `lower_copy`/`_copy_value`) in an initializer, `x = y`, `o.f = y`, a by-value function/method/constructor/`super`/enum-variant argument, `yield y` or `return g` of a module-level variable becomes `CopyInst` (arrays pass their length via `_array_length_value`, so an array whose length is unknown, such as a `fs_rt_array_new` buffer, must be handed over with `move`; std `ArrayList`/`HashMap`/`Set` grow code does). `copyable class` values stay a bitwise copy (no CopyInst); they go away in T-IF-05b-5. The preprocessor no longer treats a bare identifier as a move (`_apply_move_semantics` is gone; `move x` is handled when the identifier itself is processed): the source stays in `scope_stack` and is dropped normally, and a by-value parameter of a type-parameter type is now scope-tracked and dropped like an Owned one (`type_param_stack`, `is_dropped_type`) so a generic constructor's own copy does not leak. `return` only transfers a bare identifier or a `move x` operand (`_return_transferred_identifiers`); every other name read by the return expression is dropped after the value is built. Reassigning a moved variable is allowed: the analyzer resets the state to VALID and the preprocessor (`tracked_names`, `moved_from`, `_retrack`) emits no drop of the old value and tracks the variable again. Diagnostics: `UseAfterMoveError` FS-VAL-0003 (`_check_use_after_move`, loop-carried moves), `_check_implicit_copy` (ownership_hooks.py; FS-VAL-0001 for a move-only identifier, field or element used as an initializer, assigned value, by-value argument, yielded value or returned non-local), and the generic instantiation sweep `_check_generic_copy_uses` (FS-VAL-0002, `GenericCopyOfMoveOnlyError`): it only sees *direct* copies of a type parameter in the generic's own body (initializer, assignment, by-value argument of a known function or constructor), not copies reached through another generic or method call; those reach lowering and fail there with a `LoweringError`. Copying a borrowed parameter is now legal (the old "cannot move borrowed value" errors apply to `move` only, FS-VAL-0004); `return view;` of a borrowed identifier is still the FS-SEM-0001 escape error. Not done (4b): copies of field, element, payload and `match` binding reads still alias; `T x = this.data[i]` locals of a type parameter are still not dropped. Parameters of a function cannot be reassigned (`s = s + "x";` on a by-value parameter fails FIRV-O1; pre-existing; fixed later: the ownership verifier did not mark a re-stored own-mode parameter as owned again).

##### T-IF-05b-4b: Copy instead of alias for field, element and payload reads (M, risky) — `done (da56180)`

Depends on: T-IF-05b-4a. Remove the `_is_aliased_read` exemption; make reads from collections safe.
**Done:** regression test for the T-IF-08 double free; an `ArrayList` element read leaves the list
intact.
**Notes for later tasks:** `ast_to_fir._implicit_copy` now also copies `FIELD_ACCESS` / `ARRAY_ACCESS` sources
(`_is_place_read`: a LoadField / IndexArray result; a string index is not one), and `return this.f;` / `return a[i];`
copy. The verifier's `_is_aliased_read` is gone: a `match` arm binding and the element variable of a `for-in` over an
array are `DeclareLocalInst`s marked `metadata["borrowed_view"]` (`FIRBuilder.declare_local(borrowed_view=True)`), never
tracked or dropped, and a by-value use of them copies (they are identifiers). The preprocessor tracks and drops locals of
a type-parameter type (declaration and reassignment, `is_dropped_type`). `TypeDef.decorators` is set in
`ast_to_fir._convert_class`, so the `@owns_elements` element-drop loop runs. Semantic analysis: the "move/store/return a
borrowed projection" errors (`_is_illegal_borrow_view_move`, store-in-field) are removed (a field or element of a borrow
is copied); `return view;` of the borrowed identifier itself stays FS-SEM-0001. `_check_implicit_copy` resolves the
type of an imported class's field (`_imported_field_type`); the instantiation sweep (`_gcm_copied_params`) also sees
field/element reads, returned and yielded places, and infers imported function type arguments from an identifier's
declared type. std: `ArrayList.add/set` and `HashMap`/`Set` store with `move`, `set`/`removeLast`/`remove`/`_grow`/
`Option.unwrapOr` drop the original after copying out; `ArrayList<unique>` is now FS-VAL-0002. Existing expectations
changed: `arraylist_of_arraylists.fire` (a change to a `get()` result no longer shows in the list); the borrow
projection errors in `invalid/borrow/borrow_escape_projection_errors.fire` (field case removed) and
`borrow_alias_escape_errors.fire` (moved to `memory/borrowed_projection_copies.fire`, now a run test); snapshots
`inheritance`, `receiver_mut`, `nullable_advanced`, `std_types_test` regenerated after reading the diffs (only added
copies, the `unwrapOr` drop, and renumbering). Found, not fixed: a temporary produced by a read (`list.get(0).size()`)
is not dropped (leak); arrays of owned elements are dropped shallow (a fixed array's elements, and a by-value array
argument's deep copy, leak); assigning a field (`o.f = v`) does not drop the old value; array literal elements and
for-in element variables are still aliases (sound only because arrays drop shallow); `HashMap.get/remove` of an absent
key copies a stale slot; `Option<Tracked>.None().unwrapOr(x)` double drops `x` (also before this task). For
T-IF-05b-5: copyable-class reads are still bitwise (no CopyInst); `HashMap`/`Set` `_probe` return `CopyablePair`
(switch to `Pair`); the preprocessor's `_generic_class_copyable` and the `copyable` checks in `_implicit_copy` /
`is_owned()` are what to delete.

##### T-IF-05b-5: Remove `copyable` (M) — `done (d03a8d3)`

Depends on: T-IF-05b-4b. Delete the keyword, `CopyablePair`/`CopyableOption`/`CopyableResult` and the
"borrowing is only allowed for Owned types" rule (also for primitives and arrays). Interim layout
rule: a class instantiation is inline exactly when it is trivially copyable, derived per
instantiation. Migrate about 25 tests and the docs (`memory_management.md`, `classes.md`,
`std/types.md`), the CLAUDE.md feature table and the changelog.
**Done:** `grep copyable` finds only changelog and history text; the suite passes.
**Notes for later tasks:** `copyable` stays a lexer token (`COPYABLE`) only so the parser reports
"`copyable` was removed; ..." (FS-PARSE-0012, `_parse_class_definition`). There is no Owned/Copyable
registry any more: `utils/type_utils.is_owned` asks the installed `OwnershipKinds` (`ownership_kind.install_for_ast`,
called by the preprocessor, the semantic analyzer and `ast_to_fir._collect_program_info`): a class needs
tracking unless it is trivially copyable. Two interim rules live in `OwnershipKinds`: enums are never
trivially copyable (they are heap), and a class used as a nullable type anywhere (`C?`, or as the argument of
a generic whose parameter is nullable, e.g. `Option<C>`; `nullable_classes`, a whole-program scan) is never
trivially copyable, because an inline value cannot be null. `SyscallResult` is forced trivially copyable
(`INTERNAL_INLINE_CLASSES`; it has a string field but the intrinsics return it by value). The FIR category
strings are now `"inline"`/`"owned"` (`is_inline()`), derived per instantiation in `ast_to_fir._fir_type`
(a generic instance with type-parameter arguments is `"owned"` there). Lowering ignores `TypeDef.category`
and re-derives per concrete instantiation in `FIRToFLIRLowering._is_inline_str` (hooks, `unique`,
`@owns_elements`, `TypeDef.nullable_used`, fields; a bare generic class name takes its arguments from
`_cur_type_map`, the type map of the function being lowered). New: a `borrow_mut` parameter whose lowered
type is not a pointer (a primitive or an inline struct) is passed by address (`_borrowed_value_params`,
`_by_address_args` at `lower_call`/`lower_method_call`/`_lower_eq_value`): the caller passes the slot
address, the interior address of a `Load` (a field or element, via `_interior_addr`), or a temp (written back
to a global); the callee copies in through `<p>__ref` in a prologue block and stores back before each `Ret`.
Read-only `&` borrows stay by value. `_object_base` also addresses a struct loaded from memory in place (a
store to `o.inner.x` reaches `o`). This fixes `&mut this` on inline classes, which used to change a copy.
`Option.unwrapOr`/`Result.unwrapOr` now take `&this` and copy (the Copyable variants' behaviour; existing
`isSome()`-after-`unwrapOr` expectations changed from false to true). For T-IF-05b-6: nothing here depends on
last-use drop placement; inline values are never dropped. For T-IF-05b-7a: remove the nullable-use rule
(give nullable inline values a flag field) and the by-address `&mut` scheme can become the general hidden-
pointer convention; generator functions are excluded from by-address passing (`is_generator`), and arrays of
inline elements already store structs by value (`lower_index_array`), with `arr[i].f = v` now stored in place.

##### T-IF-05b-6: Drop at end of scope (M) — `done (f4c4d38)`

Depends on: T-IF-05b-5. Remove last-use drop placement (`_reorganize_drops`); drop in reverse
declaration order on every exit.
**Done:** a guard-style test shows the drop order.
**Notes for later tasks:** `_reorganize_drops` (and its helpers) are gone; `preprocessor.enable_and_insert_drops`
appends each `SCOPE` frame's drops at its end and every early exit drains the frames it leaves through
`_drops_for_frames` (innermost frame first, each frame reversed: value.drop.3/5). A by-value parameter sits in the
function's outer frame, so it drops after the locals (value.drop.4). `return expr;` drops nothing before the
statement: every non-transferred tracked name goes, in drop order, into `post_return_drop_names`, which
`ast_to_fir`'s RETURN_STATEMENT emits after the value is built (a bare `return;` still pre-drops). The return
expression is still not walked by the preprocessor (unchanged). Module-level variables (value.drop.10): without a
user `main()` a promoted global is tracked in the root frame like a top-level local (dropped at the end of the
top-level code and by a top-level `return`); with a user `main()` the preprocessor gives `main` an extra outermost
frame holding every owned promoted global, so main's exits drop them after its own locals. `ast_to_fir`'s `__drop`
of a global symbol just emits the `DropInst` (no `_reject_move_of_global`, no move record). Judgement call: a
binding moved on only some branches of an `if` keeps the existing per-path scheme (a drop at the tail of the branch
that still holds it), because the ownership verifier requires every path consumed before a join (MAYBE_MOVED at a
`Ret` is FIRV-O3, a drop of it FIRV-O2); true end-of-scope placement there needs drop flags (a flag local plus a
verifier-understood conditional drop), a later task. A generator abandoned at a `yield` does not drop its live
locals (a leak; with last-use placement fewer were live). Existing expectations changed (order only):
`classes/drop_hook_order.fire`, `classes/unique_and_copy_hooks.fire`, `classes/copy_imported.fire`,
`memory/move_keyword.fire`; 30 snapshot files regenerated (the drop changes only reorder instructions: drops moved
to scope ends / after the return value, parameters dropped in reverse; plus the destructor null guard below). Bug
fixed on the way (module-level drops exposed it): a class `__destroy` ran on a null pointer when a `C?` holding
`null` was dropped (crash); `ensure_destructor` now returns early for null
(`nullable/nullable_regression_null_class_drop.fire`). For T-IF-05b-7a: drops are now
`__drop(name)` statements at scope ends plus `post_return_drop_names`, so in-place (`drop_in_place(slot)`)
destruction of inline locals can hang off the same points; the per-branch moved-binding drop is still a whole-value
drop; module-level variables are now dropped (a nullable-class global that was never initialized is a null drop).

##### T-IF-05b-7a: Inline class layout: locals, parameters, returns (M, riskiest) — `done (1325566)`

Depends on: T-IF-05b-6. Start with an audit of std and tests for recursive classes and class-typed
`T?`/`null` (see decisions above). Class locals and parameters live in slots; by-value parameters
and returns go through a hidden pointer.
**Done:** the suite passes; a heap-allocation-count test shows no per-object allocation for locals.
**Notes for later tasks:** Audit (start of task): no recursive class anywhere in std, tests or docs (a
field-type scan through generic instantiations and base classes found none); class-typed `T?`/`null` uses are
std `Option<T?>`/`Result<T?, E?>` (instantiated with `string`/primitives in tests, never with a class),
`generics/generic_self_referential_static_factory.fire` (`Box<T?>`), `nullable/nullable_regression_null_class_drop.fire`
(`Box?`/`Guard?` locals and globals) and the FS-TYPE-0012 bound tests. Recursive classes are now FS-DECL-0053
(`RecursiveClassError`, `OwnershipKinds.recursive_path`, reported by `_check_recursive_classes` in
`ownership_hooks.py` at the class's own field that starts the cycle, or the class for one through an inherited field;
a cycle through a nullable field, `Option<C>`, a generic class's fields, other classes or the base class counts; an
array or `ArrayList` does not). Design (`flir/lowering.py`, "Inline class values"): a not-trivially-copyable class
keeps the lowered type `ptr<S>`, but the pointer now points at a stack slot for every local, by-value parameter
and return value: `Allocate`, `CopyInst` (`_copy_value`: `__copy_into_<S>` into a fresh slot, null stays null) and a
call's class result (`_emit_user_call`: caller slot passed as hidden first parameter `__sret`, call tagged
`metadata["sret"]`, which the heap verifier treats as not fresh) each produce a temporary slot; a class local is the
struct slot `<name>` plus `<name>__p` (its address, or null for "no value"/a null `C?` -- this is the flag;
`ctx.class_locals`, `var_load`/`var_store`/`_class_local_store`, storing moves the bytes with `fs_rt_mem_copy`); a
by-value parameter is the caller's slot, owned by the callee; a return moves into `__sret` and returns it (null for
a null `C?`). Drops of inline values call `<S>__drop_in_place` (hooks and field drops, no free); `<S>__destroy` is
now null guard + drop_in_place + free and is used only for heap objects. Boundaries (`_fir_heap_origin` decides by
the FIR operand: LoadField/IndexArray/ExtractPayloadField, a module-level variable, a generator frame variable or
parameter, a `borrowed_view` local are heap; everything else is inline): storing into a field, array element (also
array literals), enum payload, module-level variable, generator frame variable, `yield` out-slot or by-value generator
argument goes through `_to_heap` (an inline value moves into a fresh heap object; a heap value is handed over
as is, which the `super(...)` field splice relies on); `move` of a module-level or generator-frame variable and
`GenValue` of a class unbox (`_unbox`: move into a slot, shell `fs_rt_free` tagged `shallow_free`); `free_shallow` of
an inline `super(...)` temporary is skipped. Drop flags were not needed: the per-branch drop scheme of T-IF-05b-6
works unchanged with in-place drops. Kept, for T-IF-05b-7b: the whole-program nullable-use rule
(`OwnershipKinds.nullable_classes`, `TypeDef.nullable_used`) still makes a class used as `C?`/`Option<C>` not
trivially copyable, i.e. the pointer representation (no longer heap for locals/params/returns), because a plain-data
struct value has no presence flag and a `C?` field is still a nullable heap pointer; 7b should give embedded `C?`
fields a flag and can then drop the rule. Kept: `SyscallResult` stays forced inline/bitwise (`INTERNAL_INLINE_CLASSES`),
since the `syscall_*` intrinsics return the struct by value from the backend runtime, not through `__sret`. Bug fixed
on the way (needed for the nullable return test): `return null;` from a `-> C?` function and `x = null;` on a `C?`
local typed the null as `string?` and failed FIR verification (FIRV-T4/L2); `ast_to_fir` now passes the declared
type as the null's expected type (`nullable/nullable_class_inline.fire`). For 7b: field stores box (an extra
allocation per stored value) and `Allocate` boxes class-typed field arguments; embedding fields replaces `_to_heap`
for fields, `LoadField` of a class becomes an interior address (no longer "heap origin"), field drops become
drop_in_place at an offset, and `__copy_into_` must copy embedded class fields through their own copy_into rather
than `__copy_<T>`. Found, not fixed: a comment line between a class header and its `{` is a parse error
(`class A from B` / `// note` / `{`); generator arguments are not implicitly copied (a by-value class argument is
moved into the frame bitwise while the caller still owns it; pre-existing aliasing, now a bitwise duplicate).
Existing expectations changed: none (EXPECT blocks); FLIR snapshots regenerated after reading the diffs
(`classes_array_field`, `inheritance`, `memory_class_owned_fields`, `nullable_advanced`, `receiver_mut`,
`generics_class_basic`, `std_types_test`): constructors and class-returning functions take `__sret` and build in a
slot instead of `fs_rt_alloc_zeroed`, locals become `<name>`/`<name>__p` slot pairs with `fs_rt_mem_copy` moves and
null guards, `__destroy` splits into `__drop_in_place` + free, field stores box, renumbering. `tests/python/flir/test_owns_elements_destructor.py` now looks for the element loop in `<S>__drop_in_place` (the list in it is a local, so no `__destroy` is generated).

##### T-IF-05b-7b: Inline class layout: fields (M) — `done (962c134)`

Depends on: T-IF-05b-7a. Class fields are embedded in their parent; copy and drop in place.
**Done:** the suite passes; nested-class allocation-count test.
**Notes for later tasks:** Design (`flir/lowering.py`, "Embedded class fields"): `ensure_struct` lays out a class-typed
field whose class is not trivially copyable (it lowers to `ptr<S>`) as `struct S` by value followed by a `bool` presence
flag `<field>__has` (`FIRToFLIRLowering.embedded_fields[(parent struct, field)] -> child struct`); trivially copyable
children stay plain struct fields without a flag. The flag stands in for the old heap field's null pointer: clear in a
zeroed object (a constructor that has not set the field), for a `C?` field holding null, and after a move-out. Every
embedded field has one, not only `C?` fields (judgement call): explicit constructors assign into a zeroed `alloc.C()`
object, and the new drop-on-assign must not run a child's drop hook on zero bytes. `LoadField` of an embedded field
yields the interior address (`_raw_addr_at`: always a `PtrAdd`, also at offset 0, so typed-access checks never see the
parent pointer) or null while the flag is clear; every read checks the flag because a FIR field type does not record `?`
(`ast_to_fir` keeps `?` only on nullable-scalar/generic-parameter fields; `GenericInstanceType` has no nullability).
`ctx.interior` maps each such `LoadField` to (parent base, flag offset), so a `DropInst` of the field (`lower_drop`), a
move into a heap place (`_to_heap`) or into another field (`_store_embedded`, the `super(...)` splice) clears the flag.
`StoreField` and class-typed `Allocate` arguments go through `_store_embedded`: drop the old value in place when the
flag is set (`StoreField` only), move the bytes (`fs_rt_mem_copy`), set the flag; null clears it; a heap-origin source
(not reached today: field stores of places copy) has its shell freed (`shallow_free`). `Allocate` now pairs operands
with `class_fields_full` names (the FLIR struct has extra flag fields). `_fir_heap_origin` no longer counts `LoadField`.
Drop: `<S>__drop_in_place` drops each embedded field in place, flag-guarded, in `_destructor_steps` order (hook, own
fields, base hook, base fields); `class_needs_destructor` asks the child struct. Copy: `__copy_into_<S>` copies the flag
and, when set, calls the child's `__copy_into_` at the offset (its `copy` hook, through sret, if it has one). Heap
verifier A5 (`_struct_needs_destructor`) recurses into embedded class struct fields.
Nullable-use rule: KEPT (`OwnershipKinds.nullable_classes`, `TypeDef.nullable_used`, `_is_inline_str`). Fields no longer
need it, but a trivially copyable class lowers to a by-value `struct` value everywhere (locals, parameters, returns,
`sret`-less returns, array elements stored by value, enum payloads, globals, generator frames), and that representation
has no presence flag; only the pointer representation has "address or null". Removing the rule needs `C?` of a
plain-data class to get its own representation (pointer form, or flag + value) at all of those places, with
conversions at every `C` <-> `C?` boundary: do it with or after 7c (arrays, payloads, globals, frames), not in 7c's
critical path.
Field assignment drop (behaviour fix): only for embedded class fields. A string, array or enum field still does not drop
its old value on assignment (leak): std does `__drop(this.data); this.data = move new_data;` on array fields
(`ArrayList`/`HashMap`/`Set` grow), which would double free; fixing it needs those call sites changed first.
Bug fixed on the way (needed for `C?` fields): `o.s = null;` on a nullable field and `null` for a `C?` field of a class
without a declared constructor were FIRV-T7/T9 internal errors; `ast_to_fir` passes the field type as the null's expected
type (`_field_type_for_null`) and the FIR verifier's `StoreField` check uses `_type_assignable` like call arguments
(`nullable/nullable_regression_null_field_assignment.fire`).
Existing expectations changed: none (EXPECT blocks); no snapshot changed (no snapshot holds a non-plain-data class field).
`tests/python/flir/test_copy_lowering.py::test_class_nested_in_another_copies_through_its_own_helper` now expects
`__copy_into_Tag`, not the heap `__copy_Tag` (the documented design change of item 3).
Found, not fixed: a field read through a generic class's `T?` field (`r.value.t` on `Result<Doc, string>`) is typed
`int32` in FIR (FIRV-T7 internal error); `rv: Doc? = r.value; rv.t` works.
For T-IF-05b-7c: arrays, `ArrayList` buffers, enum payloads, module-level variables and generator frames still go
through `_to_heap` / `_unbox` / `__destroy` / `__copy_<T>`, and `_fir_heap_origin` still counts `IndexArray`,
`ExtractPayloadField`, globals, frame variables and `borrowed_view` locals as heap. `_store_embedded`,
`_drop_embedded` and the flag-guarded copy in `ensure_copy_into` are the pattern for inline elements; an element type
that can be null (`C?[]`, `Option<C>` payloads) needs a per-element flag; an element read should become an interior
address recorded like `ctx.interior` so drops and move-outs can clear its flag.

##### T-IF-05b-7c: Inline class layout: arrays, buffers, generators (M) — `done (d6d44eb)`

Depends on: T-IF-05b-7b. Arrays and `ArrayList` buffers of inline elements (`fs_rt_array_new`
element size) and generator frames. Enums stay heap-allocated (out of scope).
**Done:** the suite passes; allocation-count test for a list of objects.
**Notes for later tasks:** Design (`flir/lowering.py`, "Inline cells"): a not trivially copyable class value held in an
array or `fs_rt_array_new` buffer element, a generator frame variable (by-value parameter or local) or a generator's out
value sits in a *cell*: the class struct by value plus a `bool` presence flag. Elements use the cell struct
`__cell_<S>` (`ensure_cell`: fields `value`, `has`; struct kind `"cell"`), so an array's stride is the cell size
(`_elem_cell`/`_elem_stride`, used by array literals, `ArrayAlloc`, `ArrayCopy`, `IndexArray`, `StoreArray`, the copy
helper `__copy_arr_<E>` and the `@owns_elements` drop loop); a frame variable is laid out as `<name>` (struct) +
`<name>__has` in the frame (`ctx.frame_class_vars`, `var_load`/`var_store`); a generator's out storage is a cell
(`_gen_out_type`, `_out_cell`). The flag plays the null pointer's old part: clear in zeroed memory (`fs_rt_array_new`
buffers and literals are zeroed, generator `__init` clears frame flags), for a null `C?`, after `__drop(a[i])` and after a
move-out. `IndexArray` of a class element yields the cell's interior address or null (`_cell_value`) and is recorded in
`ctx.interior` like an embedded field, so `__drop(this.data[i])` drops in place and clears the flag; `StoreArray` goes
through `_store_inline_at` (the generalized `_store_embedded`) with `drop_old=True` (drop the old element in place when
present, move the bytes in, set the flag): std's `__drop(a[i]); a[i] = move v;` stays correct because the drop clears the
flag. `ArrayCopy` (list growth) moves cells byte for byte, no hooks. A by-value generator argument is the caller's slot;
`__init` moves the bytes into the frame (`_gen_init_args` unboxes only a heap-origin operand). `yield` moves into the
consumer's out cell (`_store_inline_at`); `GenValue` takes it out into a fresh slot and clears the flag (`_take_cell`).
`_fir_heap_origin` now counts only `ExtractPayloadField`, module-level variables and `borrowed_view` locals (kept
conservatively; a for-in view of an array element is an interior address, never dropped or stored without a copy);
`_moves_out_of_heap` only module-level variables. Array drop (behaviour fix): `lower_drop` of an array whose length is
known (`_array_length_value`: a sized or length-tracked local or parameter, a call result, a module-level array) drops
each present class element in place, in index order (`_drop_cells`, null-guarded), then frees the buffer; an array
reached through a field (`__drop(this.data)` after growth, a class's plain `C[]` field) stays a shallow free, which the
std grow paths rely on (their elements were moved bytewise). Arrays of strings, arrays and enums still drop shallow.
Not done, left for T-IF-05b-7d: (4) module-level class variables are still heap-boxed (`_to_heap` on `GlobalStore`,
`_unbox` on `move g`): storing them inline needs a global-address FLIR instruction (there is no `GlobalAddr`; `GlobalLoad`/
`GlobalStore` move whole values) and backend support for struct-typed data cells. (5) Enum payloads stay heap per the
plan: a class value in a payload is boxed (`lower_construct_variant` -> `_to_heap`), destroyed by `<enum>__destroy` and
copied by `__copy_<T>`. (6) The whole-program nullable-use rule (`OwnershipKinds.nullable_classes`,
`TypeDef.nullable_used`, `_is_inline_str`) is KEPT: elements, frames and fields no longer need it (every cell has a
flag), but a plain-data class lowers to a by-value struct everywhere (locals, params, returns without `__sret`, elements
stored without a cell, enum payloads, globals, frames) with no flag, so `C?` of a plain-data class still needs its own
representation at all those places plus `C` <-> `C?` conversions. `C?[]` and `ArrayList<C?>` do not parse (`Expected '='`
/ `Expected '>'`), so a nullable element is reachable only through a generic `T?` element (none in std). Existing
expectations changed: none (EXPECT blocks); `memory/element_read_copies_array.fire`'s source no longer subtracts the 2
elements its array used to leak (the `report` helper lost its `arrayOwned` argument; EXPECT unchanged). For T-IF-06:
`Set<C>`/`HashMap<C, V>` storage is already inline cells; `_probe`'s `this._items[idx] == value` compares the interior
address in place, so a `Hashable.hash(&this)` call on `this._items[i]` works on the element in place; `keys()`/`items()`
still use `fs_rt_dup<K>(this._keys[i])`, which is now redundant with the implicit copy of an element read
(`result.add(this._keys[i])` copies) and can be replaced by that. Found, not fixed: declaring a `unique class` (even an unused
one) in a program that also uses `ArrayList<int32>` reports a spurious FS-VAL-0001 "'U' cannot be copied; use move" at the
end of the class body (pre-existing at 763f753; without the `ArrayList` it compiles).

##### T-IF-05b-7d: Inline class layout: module-level variables; drop the nullable-use rule (M) — `done (2a1a496)` (nullable-use rule kept for good)

**Owner decision 2026-12-12:** removing the nullable-use rule is dropped, not deferred. `null` and `T?` go away
in 0.9.0 (replaced by `Option<T>`), which deletes the rule. The second half of this block is not to be done.

Depends on: T-IF-05b-7c. Split off 7c (items 4 and 6 of its scope; see its notes). Store a not trivially copyable
module-level class variable inline in the global data area (a global-address FLIR instruction and backend support for
struct-typed mutable globals, a presence flag; replaces `_to_heap`/`_unbox` for globals). Then give a plain-data class's
`C?` a presence flag at every place a by-value struct is stored (locals, parameters, returns, array elements, enum
payloads, globals, generator frames) and remove `OwnershipKinds.nullable_classes` / `TypeDef.nullable_used`. Enum
payloads stay heap-allocated.
**Done:** the suite passes; allocation-count test for a module-level class variable; a plain-data class used as `C?`
is stored inline and copied bitwise.
**Notes for later tasks:** Module-level variables: a not trivially copyable class global is a cell
(`__cell_<S>`, `FIRToFLIRLowering.global_cells`) in `.bss`, addressed by the new FLIR `GlobalAddr` (`gaddr`, verifier
FLIRV-T6/A3; the backend now pads `.bss` cells to their alignment). Reading it yields the interior address or null and
is recorded in `ctx.interior` (so `__drop(g)` drops in place and clears the flag), a store goes through
`_store_inline_at(drop_old=True)`, `_fir_heap_origin` no longer counts globals (only enum payloads and `borrowed_view`
locals), and a by-value generator argument read from a global is copied. A by-value struct (plain-data) global is now
borrowed and field-stored in place through `gaddr` (it was spilled to a temporary, losing the write). Array literal
elements naming a module-level class variable are copied (`ASTToFIRConverter._array_element`; move-only is
FS-VAL-0001, `_check_module_variable_elements`). Existing expectations changed: none.
NOT done: the whole-program nullable-use rule (`OwnershipKinds.nullable_classes`, `TypeDef.nullable_used`,
`_is_inline_str`) is kept. With globals inline, every storage place except enum payloads already gives such a class a
flag and inline storage (`nullable/nullable_plain_class_everywhere.fire`), so the rule costs only the plain-data
optimisation for that class. Removing it needs `C?` to be a representation of its own, which needs (a) FIR types that
record `?` everywhere (`GenericInstanceType` has no nullability; `ast_to_fir` keeps `?` on fields only for scalar and
type-parameter fields, so also check parameters, returns, elements, payloads, yields), including `T?` after
substituting a class for `T`; (b) `C` <-> `C?` conversions at every boundary (store, argument, return, field, element,
payload, yield, narrowed read); (c) a lowering and verifier for that representation. Split it as its own task.
Found, not fixed (all pre-existing at 5ec60e7): a module-level variable of an imported module used by that module's
exported function is an internal FIRV-L1 error; a local class value used as an array literal element is not copied
(`[l]` leaves `l` and the element sharing it, dropped twice); a move-only value passed to a constructor
(`Holder(g)`) is not diagnosed; `Wrap(N(..), 2)` as a module-level initializer can fail to type the nested
constructor ("expected N, got None"); `g.x += 1;` on a field does not parse.
(The array-literal and constructor-argument bugs were fixed after this task: every array literal element naming
a place is copied, and every by-value argument position is checked for move-only values.)

#### T-IF-06: `Hashable`; move `HashMap` and `Set` onto it (M) — `done (6e3cc4f)`

Confirmed 2026-12-12: enums are `Hashable` (tag-only, and data enums whose payloads are all `Hashable`; a float
payload makes the enum not `Hashable`), combining tag and payloads.

Depends on: T-IF-05b-7c.
Built-in `Hashable from Equatable` with `fn hash(&this) -> int64` (`lib.eq.2`: a function of the
value alone, so no addresses or per-run seeds). Replace the fixed type list in
`flir/lowering.py` (`_lower_hash`, `_HASHABLE_TYPES`) with the bound `K: Hashable` /
`T: Hashable` in `std/collections`. Apply slice decision 7 to `items()`/`keys()` (`fs_rt_dup`).
Check that arrays of copyable classes work in `fs_rt_array_new`.
**Done:** `Set<UserClass>` and `HashMap<UserClass, V>` with a user `hash`; existing collection
tests unchanged; determinism passes; compile-fail for a non-`Hashable` key.
**Notes for later tasks:** `Hashable from Equatable` is declared next to `Equatable` in `builtin_interfaces.py`
(`HASHABLE_PRIMITIVES` excludes floats); `_type_implements` answers for primitives and enums
(`_enum_is_hashable`, payloads must be Hashable). `x.hash()` on a built-in type or enum is marked by the semantic
analyzer (`_check_builtin_hash`, `is_builtin_hash`) and becomes the FIR intrinsic `fs_rt_hash`; through a bound it is
an ordinary method call, which `lower_method_call` routes to `_lower_hash_value` when the concrete type has no `hash`
method (a class calls `C.hash` directly, an enum a generated `<enum>__hash`; strings use `fs_rt_hash_string`, now in
`std/internal/wrapping.fire`). `std/collections` probes with `slotOf(x.hash(), cap)`, which handles negative hashes,
and `keys()`/`items()` are plain element reads (`fs_rt_dup` is gone). Integer hashes are unchanged, so slot order
for existing programs is too.
For T-IF-07 (conditional conformance): `_type_implements` walks `implements` and ignores `where_bounds`, so a
`where` clause is where it must check the type arguments; `_enum_payloads_implement` and lowering's
`_call_class_method` (used by `==`, `hash` and enum payloads) already take generic instances. Inside the conditional
`equals`/`hash` the class's `T` needs the clause's bounds (`_bound_protos` reads only `interface_bounds`).
`HashMap<Set<T>, V>` needs `Set` to be `Hashable`: an order-independent hash (a `wrapping_add` over element hashes).
Found, not fixed (pre-existing): `export enum` cannot be imported (FS "Module has no symbol"; `imports.py` leaves
`ENUM_DEFINITION` out of the export lists), so there is no imported-enum test; `this.super()` in a subclass of a
plain-data class fails FLIR verification; a mismatched assignment from an imported function (`k = name();` with `k:
int32`) is a FIRV-L2 internal error; `Set<int32[]>` does not parse; a `unique` class with `equals(&other: Self)` used
with a collection also reports a second FS-VAL-0001 inside the class.

#### T-IF-07: Conditional conformance; `Pair` and `Set` equality (M) — `done (eace1c8)`

Confirmed 2026-12-12 (extends slice decision 1): a class may write several `implements ... where` groups, one per
condition: `class Pair<T, U> implements Equatable where T: Equatable, U: Equatable implements Hashable where T:
Hashable, U: Hashable`, so a `Pair` of floats is `Equatable` but not `Hashable`.

Depends on: T-IF-06.
`where` clauses (slice decision 1), including the specification rule. `Pair`
is `Hashable` when both arguments are. `Set<T>` is `Equatable`: same size and every element of
one is in the other, whatever the insertion order.
**Done:** the goal at the top of this slice runs, including sets built in different orders and
after removals; `Set<Pair<T, U>>` with owned pairs compares correctly; compile-fail for comparing
sets of pairs whose arguments are not `Equatable`.
**Notes for later tasks:** the class parser records `implements_where` (parallel to `implements`; `{}` is
unconditional, else type parameter -> `[(interface text, token)]`). The conformance check sets
`method.conditions` on a conditional method (the weakest clause requiring it; unrelated clauses are an
error). `BoundsMixin`: `_type_implements(..., ctx)` honors clauses and the context's type parameters,
`_method_bounds_ctx` gives a conditional method's body the merged bounds (use it wherever a method's bounds
are needed), `_check_conditional_call` rejects calls, and `_gcm_copied_in_instance` (ownership_hooks.py)
counts a conditional method's copies only where it exists. Lowering needed nothing: methods of generic
classes are lowered only when called.
For T-IF-08: a method-level `where` is parsed (`method.where_bounds`) and ignored. Setting
`method.conditions` from it (merged with any condition from its interfaces, which must be implied) gives
the body bounds, call checks and the copy rule; `where_bounds` uses `{tparam: [text]}` with tokens in
`where_tokens`, not the `conditions` pair form, and `_check_generic_bound_declarations` must check it.
`ArrayList<T>` `Equatable` is `implements Equatable where T: Equatable`; `list == list` then works.
`contains` must pass `this.data[i] == value` or borrow, never copy. Set equality is not `Hashable`.
Found, not fixed (pre-existing): a move-only class named like a std type parameter (`unique class U` with
`Pair` imported) is rejected inside std bodies, located in the entry file; nested generic type arguments on a
call (`f<Box<int32>>(x)`) do not parse; a std file `return`ing an imported generic call
(`return wrapping_add<int64>(...)`) is rejected at parse time; running `main.py` from inside
`firescript/` makes std `__drop` calls look like user code.

#### T-IF-08: `ArrayList.contains` and list equality (M) — `done (48db577)`

Depends on: T-IF-07.
Method-level `where` clauses (slice decision 8). Add `contains` to `ArrayList<T>` in
`std/collections`, and make `ArrayList<T>` `Equatable` when `T` is, element by element in order
(`lib.list.2`). Compare elements by borrowing them: reading one out of the buffer by value aliases
an owned element and frees it twice. Update the specification (`lib.list.1`) and
`docs/reference/std/collections.md`.
**Done:** `contains` runs for primitives, `string`, a user `Equatable` class and
`Pair`; a list of a non-`Equatable` class still compiles and works as long as `contains`
is not called; compile-fail when it is; list equality covers different lengths and orders.
**Notes for later tasks:** `ConformanceMixin._conf_set_method_conditions` sets `method.conditions` from a
method's own `where` (`_conf_method_where`); on an interface method the `implements` condition must imply it
(FS-SEM-0010 otherwise), and the method's own clause is then its condition. `_check_conditional_static_call`
covers `C.method()` (`_inferred_class_arguments` infers `C`'s arguments). The parser rejects `where` on
constructors and the `copy`/`drop` hooks, which are called implicitly. `ArrayList.equals`/`contains` compare
`this.data[i]` in place. New spec rules `decl.iface.13`-`16` and the `contains` sentence in `lib.list.1` are
unverified. For T-IF-09: the interfaces reference page should cover method-level `where` (now in
`docs/reference/classes.md`), and `.` completion on a generic instance still offers conditional methods
whether or not the clause holds (check `lsp/lsp_members.py`). Found, not fixed: a temporary passed to `&value`
or returned by `get()` in a comparison is not dropped (T-IF-05b); a list of `Set` or `HashMap` cannot `add`
a named one without `move` (they have no `copy()`), reported as a lowering error, not a diagnostic.

#### T-IF-09: Close the slice (S) — `done (45273ba)`

Depends on: T-IF-08.
Reference page for interfaces (add it to `mkdocs.yml`), status markers, the feature table in
`CLAUDE.md`, changelog review, `.` completion showing interface methods on a bounded `T`, and an
update to the 0.9.0 tables below saying what already landed.
**Done:** `python tests/run.py --profile ci` passes.
**Notes for later tasks:** the reference is `docs/reference/interfaces.md`. `lsp_members.py` computes bounds
and `where` conditions from the parse-only AST (interface prototypes are on `node.prototypes`), so a change to
the conformance rules needs the same change there. Found, not fixed: `x.equals(x)` called directly on a
primitive compiles and prints `false`, and on an enum is an internal "FIR verification failed" error (only a
bounded `T` routes it to `==`); a generic call cannot infer `T` from an imported class's constructor call or
an enum variant expression (`f(Thing())`, `same(Color.Red, Color.Green)`), and `f<Thing>(Thing())` with an
imported `Thing` does not parse; `where` on a free function gives a generic parse error, not a targeted one.

## Unpacking slice

**Goal:** bind the parts of a value to separate names, first in `for-in`, then in declarations:

```firescript
for (i: int32, x: int32 in enumerate(list)) {
```
```firescript
q: int32, r: int32 = divmod(7, 2);
```

**In:** `Pair`; `for-in` headers; variable declarations.
**Out:** nested unpacking, `_` to discard a part, omitted types (`for (i, x in ...)`), assigning to
existing variables, unpacking in parameters or `match`, tuple literals and tuple types, `enumerate`
over arrays or strings.

Independent of the Interfaces slice. Both edit the parser and `std/types`, so do not run them at
the same time.

**Specification:** [05 unpacking](../spec/05-statements.md) (`stmt.unpack.*`),
[11 §11.10 Pair](../spec/11-core-library.md) (`lib.pair.*`); rationale in
[language_model_redesign.md](language_model_redesign.md) §21. The rules are written but unverified.

### Slice decisions

Decided by the owner 2026-12-08:

- **`Pair` only.** `CopyablePair` is being dropped and gets no unpacking support.
- **Expandable.** The compiler keeps one table from a type to its ordered part names. Parsing,
  checks and lowering loop over the parts and never assume two. A standard-library directive,
  `@unpack(first, second)` on `Pair`, fills the table, so another type is added without touching the
  checks or lowering.

Where fsc is narrower than the specification until later releases (proposed, owner may edit):

- Every variable needs a type: fsc has no unannotated `for-in` yet.
- `Pair` is still imported from `std.types`: the core prelude does not exist yet.
- Copyable parts are copied. Owned parts are read-only borrows, like `match` payload bindings, until
  the 0.8.0 value model adds copying and moving them.
- No reference-typed variables (0.8.0), and no comprehensions (not implemented).
- `export` on an unpacking declaration is rejected (the specification leaves it TBD).

### Tasks

#### T-UP-01: Fix `break`/`continue` over a generator of owned values (S) — `todo`

Depends on: nothing.
`for (p: Pair<int32, int32> in enumerate(v))` with a `break` or `continue` in the body fails with
an internal compiler error (FIRV-O3, `p` is not consumed). `_convert_for_in_generator` in
`ast_to_fir.py` drops the loop value only on normal fall-through. Cover `return` from inside the
loop as well, and the generator object itself on each exit.
**Done:** each exit runs; regression test in `tests/sources/generators/`.

#### T-UP-02: Check the `for-in` loop variable type (S) — `todo`

Depends on: nothing.
`for (p: int32 in enumerate(v))` fails with an internal compiler error (FLIRV-T5) instead of a
diagnostic. Check the declared type against the element type for generators, arrays and strings.
**Done:** compile-fail tests for each source kind, with the generator local and imported.

#### T-UP-03: Unpack in `for-in` (M) — `todo`

Depends on: T-UP-01, T-UP-02.
Parse the binding list in `parse_for_statement`, add the directive to `std/types/pair.fire`, and
lower to a hidden loop variable plus one binding per part at the top of the body. The element type
is only reliable after the import merge, so do the checks there. Look at every consumer of
`FOR_IN_STATEMENT` (preprocessor, `nullability.py`, semantic analyzer, LSP).
**Done:** works over `enumerate`, an array of `Pair` and a user generator yielding `Pair`,
including `break` and `continue`; compile-fail tests for wrong count, wrong type and a type that
does not unpack; changelog, `docs/reference/std/collections.md` and the `CLAUDE.md` feature table.

#### T-UP-04: Unpack in declarations (M) — `todo`

Depends on: T-UP-03.
`a: A, b: B = expr;` locally and at module level, with `expr` evaluated once. Reuse the checks and
lowering from T-UP-03. `const` applies to the whole list, and `export` is rejected.
**Done:** unpacking a call result and a named variable runs; the named variable stays usable; owned
parts cannot be moved or outlive the value; compile-fail tests match T-UP-03; changelog and
reference docs.

`enumerate` reads elements with `get()`, so it stays unsafe for owned element types
(`ArrayList<string>`). Unpacking does not change that.

## Consolidation slice

**Status: confirmed by the owner 2026-12-17**, decisions and order as drafted. Drafted from the
2026-12-17 direction review (Level FS-36); the tasks are Level FS-44 to FS-58 under FS-43.

**Goal:** one representation of a type, one pass that decides the type of each expression, one
place that decides moves and drops, and names that belong to their module. The language does not
change: a task changes behavior only where its block lists a bug it fixes.

**Why:** the review found the same rules implemented several times over strings, and most internal
compiler errors trace back to that:

- Types are strings from the parser to FLIR lowering, split and re-parsed by about ten separate
  helpers.
- Type checking runs inside the parser, before imports are merged, and is then partly redone after
  the merge (`semantic_analyzer.py`) and again as a best-effort guess in `ast_to_fir._expr_type`.
- Moves and drops are decided in the preprocessor (before analysis), the semantic analyzer,
  `ast_to_fir.py` and `flir/lowering.py`. The 0.8.0 section says to consolidate this before
  changing the rules; T-IF-05b changed the rules first.
- All modules are merged into one flat namespace, so private names collide across modules.

It also decides how hard the self-hosted compiler is to write: strings re-parsed everywhere,
attributes attached to nodes at run time and module-level registries do not translate to
firescript.

**In:** a `TypeRef` value and its adoption; checked types recorded on the AST; the type checker
moved out of the parser and run once after the merge; module-scoped names; one ownership pass;
internal errors told apart from diagnostics; a compilation context; a compile-time benchmark.
**Out:** a new typed tree between the AST and FIR, register allocation, structured machine
instructions in place of assembly text, caching the compiled runtime, the Linux port, reference
types, and any change to a language rule.

**Order:** before the Unpacking slice and 0.7.0. Unpacking edits the parser and the
checks this slice moves, so doing it first means moving it afterwards. Do not run this slice at
the same time as any task that edits `parser/`, `semantic_analyzer.py`, `preprocessor.py` or
`ast_to_fir.py`.

### Slice decisions

Proposed 2026-12-17; **confirmed by the owner 2026-12-17** without edits:

1. **No expectation changes.** Every task ends with `python tests/run.py --profile ci` passing
   and no test expectation edited, except: T-CS-01 (the internal-error format), and a test whose
   internal error (`FIRV-*`, `FLIRV-*`, lowering error) becomes a diagnostic or a working program.
   Each such change is named in the commit.
2. **`TypeRef` is plain immutable data**: a name, type arguments, an array flag and a nullable
   flag, with `parse` and `format` in one module. It holds no pointer to a declaration, so it
   ports to firescript as written. The AST keeps its string fields (`var_type`, `return_type`)
   until T-CS-06; everything else takes and returns `TypeRef`.
3. **Checked types live on the AST node**, in one declared field, not in a second tree. A typed
   tree is the better end state but is a rewrite of every consumer; it belongs to the self-hosted
   design.
4. **The checker runs once, on the merged program.** Checking each module alone and then
   re-checking after the merge goes away rather than being kept in step. Diagnostics keep their
   file, line and column through `origin_file` (`imports._mark_origin`).
5. **The semantic analyzer owns move state and drop points**, because it is the pass that reports
   use-after-move. It records them; `ast_to_fir.py` emits from the record; the preprocessor stops
   inserting `drop()` calls before analysis. The FIR ownership verifier stays as the independent
   check. (Alternative, not chosen: decide in FIR. It would put user diagnostics behind the IR.)
6. **A top-level definition is identified by its module and its name.** A private name is visible
   only in its module and never collides with another module's.

### Read before any task in this slice

- The sizes are estimates from reading, not from trying. T-CS-08 and T-CS-11 will need splitting;
  follow session protocol rule 7.
- Determinism and the IR snapshots are the safety net: mangled names and emitted code must stay
  byte-identical through T-CS-02 to T-CS-07.
- Level FS-37 to FS-42 (2026-12-17) hold soundness bugs and a poisoned-allocator test mode from
  the fuzzing work. If that mode has landed, run the memory tests under it at the end of T-CS-11
  and T-CS-12.

### Tasks

#### T-CS-01: Tell internal compiler errors apart from diagnostics (S) — `done (a9effb9)`

Depends on: nothing.
`_report_conversion_failure` (`main.py`) reports any exception from AST-to-FIR conversion or FLIR
lowering as `FS-CGEN-0002`, and `main.py` has 14 `except Exception` blocks, so a compiler bug and
a user error look the same. Add an internal-error report with an `FSC-` code (the prefix the
specification reserves for diagnostics that are not language rules) that says it is a compiler
bug and names the stage. Keep a coded diagnostic only where the stage raises on purpose for a
user error; go through the raise sites in `ast_to_fir.py` and `flir/lowering.py` and sort them.
**Done:** a Python test that makes each stage raise an unexpected exception and checks the
internal-error form and a non-zero exit; changelog (error format).

Notes for later tasks: any exception out of a stage is reported as `FSC-INT-0001`
(`errors.InternalCompilerError`) unless it is an `errors.RejectedProgram`. A user error found in
conversion or lowering raises `FIRRejection` or `LoweringRejection`; plain `FIRConversionError` and
`LoweringError` mean the front end let something through. T-CS-06's "no recorded type" is the
second kind. `lint_text` reports the same way.

#### T-CS-02: `TypeRef` (M) — `todo`

Depends on: nothing.
Add the value type from decision 2 under `firescript/utils/`, with `parse`, `format`, type
argument access and substitution of type parameters. Reimplement `substitute_type` and
`split_type_args` (`utils/type_utils.py`) on it. `substitute_type` is a `\w+` regular expression
today, so it replaces any identifier equal to a type parameter's name; check whether that is the
cause of Level FS-21 and add its regression test if so.
**Done:** a Python test that round-trips (`format(parse(s)) == s`) every type string in the test
sources and the standard library; CI profile unchanged.

#### T-CS-03: Front end onto `TypeRef` (M) — `todo`

Depends on: T-CS-02.
Replace the separate helpers (`semantic_analyzer.py` near line 278, `nullability.py` near 62,
`member_visibility.py` near 20, `ownership_kind.py` near 74, `lsp/lsp_members.py` near 159) and
the inline `split("<")`, `endswith("?")`, `endswith("[]")` and `[:-1]` surgery in
`parser/type_system.py`, `parser/base.py`, `interface_bounds.py` and `interface_conformance.py`.
About 170 lines are involved; split by file group if it does not fit a session.
**Done:** no type-string surgery left in those files outside `TypeRef` (state the grep used in
the commit); CI profile unchanged.

#### T-CS-04: FIR conversion and lowering onto `TypeRef` (M) — `todo`

Depends on: T-CS-02.
`ast_to_fir.py`: `_fir_type`, `_split_type_args` and the other string parsing (about 70 lines).
`flir/lowering.py`: `type_map` becomes a map to `TypeRef`, `mangle_mono` and `sanitize` take
one, and `_emit_free_value` stops splitting strings (about 65 lines).
**Done:** the FIR/FLIR snapshots and the determinism kind are byte-identical; CI profile
unchanged.

#### T-CS-05: Record the checked type on every expression (M, risky) — `todo`

Depends on: T-CS-02.
Declare one field on `ASTNode` for the checked type and set it wherever the checker computes one
(`_get_node_type` and `_type_check_node_impl` in `parser/type_system.py`, and the post-merge
re-check in `semantic_analyzer.py`). Record the resolved type arguments of a generic call on the
call node the same way. Then add a Python test that walks the merged AST of every run test and
compares the recorded type with what `ast_to_fir._expr_type` returns.
**Done:** the comparison passes, or each remaining disagreement is listed in this block with a
Level item. No behavior change.

#### T-CS-06: FIR conversion reads the checked types (M) — `todo`

Depends on: T-CS-04, T-CS-05.
Delete `_expr_type`, `_infer_type_args`, `_infer_class_method_type_args`,
`_infer_generator_type_args` and the `_expected_type_str` side channel (34 uses) from
`ast_to_fir.py`; read the recorded type and type arguments. A node with no recorded type is an
internal error (T-CS-01), never a guess of `"string"`. Check Level FS-3 and FS-17 afterwards;
both look like this code.
**Done:** the functions are gone; snapshots and determinism unchanged apart from listed fixes;
regression tests for any bug this fixes.

#### T-CS-07: Take the type checker out of the parser class (M) — `todo`

Depends on: T-CS-05.
Mechanical move only. The `TypeSystem` mixin in the parser chain becomes its own class that
takes an AST and the declaration tables. `parse()` stops calling `resolve_variable_types` and
`type_check` (end of `parse` in `parser/declarations.py`); `compiler_pipeline.py` calls the
checker as a stage, in the same per-module-then-merged order as today. Update the stage list in
`docs/internal/development/fir_flir_overview.md`.
**Done:** the parser produces an AST without checking it; CI profile unchanged.

#### T-CS-08: Check once, after the merge (M, riskiest; split before starting) — `todo`

Depends on: T-CS-07.
Run the checker only on the merged program and delete the deferral machinery:
`defer_undefined_identifiers` and `withdraw_imported_classes` (`parser/base.py`),
`_deferred_call_type`, `_resolve_deferred_expr_type` and `_recheck_binary_expression_types`
(`semantic_analyzer.py`), and the language rules inside
`frontend_pipeline.resolve_imports_and_deferred_identifiers`. Generic instances are registered in
this pass, not while parsing (`_register_generic_class_instance` and `_ensure_generic_instance`
in `parser/base.py`). Suggested split: (a) run the single pass beside the old path and compare
the diagnostics over the whole suite; (b) switch over and delete the old path; (c) move generic
instance registration. Level FS-7, FS-17, FS-30 and FS-33 are all "imported name checked late";
re-test each.
**Done:** every rule has one implementation, tested with the class or function in the same file
and imported; no diagnostic lost or moved to another line; the note "Checks are deferred for
imported names" under the Interfaces slice is removed.

#### T-CS-09: Module-scoped names (M) — `todo`

Depends on: nothing. Do not run alongside T-CS-08; both edit `imports.py`.
`build_merged_ast` (`imports.py`) concatenates every module into one scope. Two modules that each
have a private `fn helper()` fail with `FS-IMP-0005` when both are imported, and an entry-file
declaration replaces a module's private one of the same name (Level FS-34). Give each top-level
definition the identity in decision 6: rename private names per module at merge time, and bind an
import alias to the identity in place of rewriting tokens (`rename_type_aliases`) and the AST
(`_rewrite_symbol_aliases`). Diagnostics show the name the user wrote.
**Done:** run tests for two modules with the same private function, class and enum name, and for
FS-34; determinism passes; changelog.

#### T-CS-10: One copy of the duplicated helpers (S) — `todo`

Depends on: T-CS-07.
`_definitely_terminates` exists in `preprocessor.py` and `semantic_analyzer.py` (the second says
it mirrors the first). `_is_subclass_of` (`parser/type_system.py`) and `_is_subclass`
(`semantic_analyzer.py`) answer the same question from different tables, as do
`_check_local_function_call` and `_check_call_arguments`. Keep one of each. If T-CS-08 already
removed a pair, say so and skip it.
**Done:** one definition of each; CI profile unchanged.

#### T-CS-11: Decide moves and drops in one pass (M, risky; split before starting) — `todo`

Depends on: T-CS-08, T-CS-10.
Today `enable_and_insert_drops` (`preprocessor.py`, 538 lines) splices `drop()` calls into the AST
before analysis using its own scope and move tracking; the analyzer tracks moves again
(`_mark_moved`), and so does `ast_to_fir.py` (`_mark_owned_identifier_moved`,
`_loop_move_observations`). Implement decision 5: the analyzer records move state and the drop
points of each scope and each early exit, `ast_to_fir.py` emits drops from that record into the
existing `OwnershipMap`, and the preprocessor insertion is deleted. Suggested split: (a) the
analyzer computes drop points and a test compares them with the preprocessor's over the suite;
(b) `ast_to_fir.py` emits from the record; (c) delete the preprocessor pass and the second and
third move trackers. Related bugs to re-test: T-UP-01, Level FS-4, FS-15, FS-37.
**Done:** one implementation of move tracking and of drop placement; the allocation-count and
drop-order tests pass unchanged; update the first bullet under 0.8.0 "Compiler improvements".

#### T-CS-12: Lowering stops re-deriving kinds and layout (size to be set) — `todo`

Depends on: T-CS-04, T-CS-11.
`flir/lowering.py` decides again, per instantiation, whether a type is inline and what its
destructor and copy do (`_is_inline_str`, `ensure_destructor`, `ensure_drop_in_place`,
`ensure_copy_value`, `ensure_copy_into`, `ensure_copy_array`), and finds a list's capacity by the
field name `_cap` (in the array-field copy). Read first and size the task: the aim is one table,
computed once from `ownership_kind.py`, that lowering only consults, and a directive argument in
place of the field-name convention.
**Done:** to be written when sized.

#### T-CS-13: A compilation context in place of module globals (S) — `todo`

Depends on: T-CS-08.
`utils/type_utils.py` keeps `_USER_CLASSES`, `_ENUMS` and `_KINDS` at module level, with
`reset_registries` "for testing". Pass one context object through the pipeline and delete the
globals. Caches of parsed standard-library sources (`builtin_interfaces.py`, `builtin_methods.py`,
`main._RUNTIME_FIR_CACHE`) may stay if they hold nothing that depends on the user's program;
check and say which.
**Done:** a Python test compiles two unrelated programs in one process, in both orders, with the
same results; the LSP uses a fresh context per document.

#### T-CS-14: Compile-time benchmark (S) — `todo`

Depends on: nothing.
Nothing measures how long the compiler takes. A script under `scripts/` reports wall time per
stage for hello world, the largest standard-library test and a generated program of a few
thousand lines. The review measured about 2 s for hello world, most of it in FLIR lowering with
the runtime compiled in. Replace `self.worklist.pop(0)` in `flir/lowering.py` with a deque.
No caching in this task.
**Done:** the numbers are recorded in this block, with the commit they were taken at.

#### T-CS-15: Close the slice (S) — `todo`

Depends on: every task above.
Update the 0.8.0 section (which still lists landed work as future),
`docs/internal/development/fir_flir_overview.md` and `flir_spec.md` (stage ownership, the removed
`copyable class`, struct arguments), and the "Read before any task" notes under the Interfaces
slice. Re-run T-CS-14 and record the numbers beside the first set.
**Done:** `python tests/run.py --profile ci` passes; the docs name one owner for each rule.

## Explicit copy slice

**Goal:** a copy that costs something is always written in the program.

```firescript
ys: ArrayList<int32> = xs;         // error: xs.copy() or move xs
ys: ArrayList<int32> = xs.copy();
name2: string = name;              // strings still copy
```

**Decided by the owner 2026-12-23** (Level FS-60; tasks tracked under FS-85). It replaces the
2026-11-19 decision that every copy is implicit. Order: after the Consolidation slice, because T-CS-11
rewrites the same code. T-EC-01 to T-EC-03 change no rule and may run earlier.

**In:** the implicit-copy rule, generic code, `std`, tests, docs.
**Out:** returning references from `get` (FS-59), sharing string storage, `move` lambdas and slices of
arrays (not implemented; the specification already has the rule for them).

**Specification:** [07 §7.1](../spec/07-values.md) (`value.copy.1`, `.3` to `.5`, `.17` to `.20`,
`value.move.7`, `.10`); rationale in [language_model_redesign.md](language_model_redesign.md) §1.1. The
rules are written but unverified.

**Size of the change**, measured 2026-12-23 at 0345f93: 421 places in `std`, the run tests and the
owner's 2026 puzzle programs copy a value that owns something. 151 are strings and stay. 155 are of a
type-parameter type and 115 are arrays, collections, classes or enums; 25 of those 270 are in `std`.

### Slice decisions

1. **Implicit:** numbers, `bool`, `char`, `string`, and a class or enum made only of numbers, `bool`,
   `char` and other such types, with no hook and not `unique`. A class with a `string` field is not.
2. **Everything else is an error** when a place is used by value without `copy()` or `move`
   (`FS-VAL-0025`): initializer, assignment, by-value argument, array element, enum payload, returned
   or yielded place. `return x;` of a local or by-value parameter stays an implicit move.
3. **Generic code:** a `T` always needs `copy()` or `move`, checked once at the definition. Whether `T`
   can be copied at all is still checked per instantiation (`FS-VAL-0002`).
4. **Through a reference** to a class that is not `final`, even plain data needs `copy()`
   (`FS-VAL-0026`): the object may be of a subclass, whose part is not copied.

### Tasks

#### T-EC-01: `x.copy()` on a type parameter (S) — `todo`

Depends on: nothing.
`x.copy()` on a `T` with no bounds is `FS-TYPE-0017` today. Accept it in generic functions and
classes, on a variable, field and array element; reject a move-only instantiation with `FS-VAL-0002`.
`copy()` on a place must make one copy, not two (`this.data[i].copy()`).
**Done:** run tests for primitive, `string`, array and hook-class instantiations with copy counts;
compile-fail test for a `unique` one, local and imported; changelog and docs.

#### T-EC-02: `std` says what it copies (S) — `todo`

Depends on: T-EC-01.
The 25 places in `firescript/std`. Constructors (`Pair`, `Option`, `Result`, `Match`) `move` their
arguments, which saves a copy each; reads out of a buffer use `copy()`.
**Done:** no implicit copy of anything but a string left in `std`; hook-count tests updated only where
a copy disappeared, each named in the commit.

#### T-EC-03: Tests and docs say what they copy (M, split by directory) — `todo`

Depends on: T-EC-01.
About 245 places in `tests/sources`, and the examples under `docs/`. Behaviour and expected output do
not change. Leave the tests that check implicit copying itself (`memory/implicit_copy_*`,
`memory/element_read_copies_*` and similar) to T-EC-04.
**Done:** a script or temporary compiler check lists what is left, and it is only those tests.

#### T-EC-04: Make the implicit copy an error (M) — `todo`

Depends on: T-CS-11, T-EC-02, T-EC-03.
One predicate in `ownership_kind.py` decides whether a type is *simple*; the ownership pass from T-CS-11
reports `FS-VAL-0025` with a message that names both fixes. The language server gets it through
`lint_text`.
**Done:** compile-fail tests for each position in decision 2 and for generic code, local and imported;
the remaining tests from T-EC-03 rewritten; changelog (breaking change), `memory_management.md`, the
other reference pages and the `CLAUDE.md` feature table.

#### T-EC-05: Copying through a reference (S) — `todo`

Depends on: T-EC-04, and `final class`, which fsc does not parse yet (0.9.0). Until it does, every class
counts as open.
Report `FS-VAL-0026` for plain-data classes reached through a `&` parameter or `this`.
**Done:** compile-fail and run tests with a subclass instance; changelog and docs.

#### T-EC-06: Close the slice (S) — `todo`

Depends on: every task above.
`_implicit_copy` in `ast_to_fir.py` only copies strings; anything else reaching it is an internal error.
Check whether `FSC-WARN-0001` (temporary copies) needs different advice.
**Done:** `python tests/run.py --profile ci` passes; this section and the design document say it landed.

## 0.7.0 — Chimera

**Carried over from 0.6.0** (found during the 0.6.0 close-out, not yet scheduled as tasks):
- A method call on a literal (`"abc".length()`) fails to parse: the literal branch of
  `parse_primary` has no postfix member-access loop. This is a feature, not a bug fix.
- On "Unexpected token" the parser should also consume the `;`; doing so moves the reported
  column in about ten compile-fail tests, so it needs re-blessed expectations.
- A class used in a constraint before its declaration may report "unknown constraint" (user types
  register in declaration order).
- Generic enums (`enum Option<T>`) remain a follow-up.

**Theme: Linux x86_64 target (Python backend).**

Linux support moves up the timeline. It is independent of the language-model work below, it
gives the project native Linux CI early, and the audit found the target-independent portion of
the compiler is large (lexer, parser, semantic analysis, FIR/FLIR, the assembler core, most of
`flir_to_asm`). Only the self-hosted tooling (`elf_writer.fire`) stays later, in 0.12.0.

### Python backend support

- Add an ELF64 writer under `backend/linux/elf.py` (mirrors `backend/windows/pe.py`): a static
  executable with no imports and a `_start` entry point
- Add a Linux runtime-extern table under `firescript/platforms/linux.py` (mirrors
  `firescript/platforms/windows.py`), wired into `flir/lowering.py` for the Linux target
- Add a System V AMD64 calling convention to `codegen/x86_64/flir_to_asm.py` alongside the
  existing `Win64Convention`, selected per-target (rdi/rsi/rdx/rcx/r8/r9, no shadow space,
  16-byte stack alignment); update the register assumptions in the `fs_rt_mem_copy` thunk and
  the stack-argument offsets
- Replace the Windows entry sequence with a `_start` that reads argc/argv from the stack, calls
  the entry function, and exits via `exit_group`
- Add a `syscall` instruction to the assembler and an FLIR intrinsic that lowers to
  `mov rax, n; syscall`
- Runtime: a Linux layer under `std/internal` — heap via `mmap`/`brk`, I/O and file operations
  via raw syscalls (read, write, open, close, unlink, rename, lseek/fstat, exit_group), and
  process arguments from the initial stack. `main.py` currently compiles every
  `std/internal/*.fire` file into every program, with the `win_*` externs inside them, so the
  runtime sources must become per-target
- `main.py` selects the writer and output suffix per target (no `.exe` on Linux)
- Add `Target(Platform.LINUX, Arch.X86_64)` to `SUPPORTED_TARGETS` in `firescript/targets.py`
  (already selectable on the CLI via `--platform linux --arch x86_64`, since the choices mirror
  the full README support matrix — this just wires up the backend)
- firescript-on-Linux CI (GitHub Actions) runs the golden suite under a native Linux build
- Update `tests/run.py`'s `run` kind / matrix engine to support cross-target testing

### Test coverage

- ELF validity checks (readelf or a pure-Python ELF inspector) on Linux target builds
- Linux target golden suite runs on CI (native Linux)
- Cross-target tests: the same source produces equivalent output on both targets
- Fuzzing and edge-case infrastructure, phase 1 (see [testing_plan.md](testing_plan.md)): the
  `fuzz` test kind with minimization, the error-code coverage check, `PYTHONHASHSEED`
  determinism variation, numeric-boundary matrices, and the regex / collection oracles

### Gate

`--platform linux --arch x86_64` produces a working native ELF binary for all test sources, and
both targets pass their golden suites on CI.

---

## 0.8.0 — Basilisk

**Theme: Memory and safety model.**

Replaces the Owned/Copyable model with value semantics: every type is a value, plain data and
strings copy, and copying anything else, moving and borrowing are explicit (see the Explicit copy
slice). Also delivers const enforcement and member
visibility. Full design: [language_model_redesign.md](language_model_redesign.md) §1–§4.

This release deliberately precedes self-hosting. The Python compiler is the only implementation
right now; reworking the model before the self-hosted front-end and backend are written avoids
writing them twice.

### Language features

| Feature | Rationale |
|---|---|
| Implicit copy of plain data and `string` only; explicit `x.copy()` and `move x` for the rest; first-party deep-copy hook | Every expensive copy is visible; the Owned/Copyable categories disappear from user code. `x.copy()`, `move` and the hooks have landed; the rest is the Explicit copy slice. |
| Inline class layout (classes are values, not implicit heap pointers) | Required by value semantics and by the performance goal. |
| `&T` / `&mut T` as real reference types with exclusive `&mut`, returnable (`held` for a reference the object only holds) and storable in classes and collections | Memory safety without runtime checks or lifetime annotations (decided 2026-12-23, Level FS-59; design document §2.2, §2.3). `ArrayList.get` and `list[i]` then give the element itself, not a copy. |
| `const` enforcement: binding const, transitive const through `&T`, const fields | `const` is currently parsed but not enforced. |
| Constant expressions evaluated at compile time, for module-level constants, static fields and array sizes | Decided 2026-12-23 (Level FS-61, work in FS-86). Today a module-level `const` takes only a literal (a `string` one runs at startup), and `int32[N]` does not parse. |
| Module-level variables and static fields must be `const` | No mutable global state, no initialization order (design document §5.8). Comes after `main` becomes mandatory: nearly every test and example is a script whose variables are module-level today. |
| `private` / `protected` / `public` on class members | Encapsulation; no member visibility exists today. |
| Removal of `owned` parameters and of every other trace of the Owned / Copyable categories (Level FS-91) | A bad idea the language should not carry. |
| Removal of `copyable class`, `CopyableOption`/`CopyableResult`/`CopyablePair`, and the planned `Owned`/`Copyable` generic constraints | One kind of value; no duplicated stdlib types. |

### Compiler improvements

- Consolidate move/drop logic (currently duplicated in `semantic_analyzer.py`, `preprocessor.py`
  and the FIR ownership verifier) into one source of truth before changing the rules
- Change class lowering from heap-pointer to inline layout in FIR/FLIR
- Derive *trivially copyable* / *needs destructor* / *copyable* internally; derive the
  destructor for `ArrayList`-style types from field types instead of `@owns_elements`
- Implement `&T` as a type, exclusivity checking over lexical scope, and the elided-return rules
- Enforce const and read-only access through `&T`
- Enforce that compiler directives are usable only from the standard library
- Rewrite `docs/reference/memory_management.md`, `docs/glossary.md` and the other docs that use
  the Owned/Copyable terms (see the migration notes in the design document); resolve the
  doc/implementation drift listed there

### Test coverage

- Intentional, documented update of the memory tests that encode the old model
- Golden and error tests for copy, move, use-after-move, move-only types, `&`/`&mut` exclusivity,
  reference-return rules, const, and visibility
- Regression tests for the unified `Option` / `Result` / `Pair`
- Ownership and borrowing fuzzer plus the runtime allocation counter (see
  [testing_plan.md](testing_plan.md))

### Gate

No `Owned`/`Copyable` terminology remains in the language or docs. Copy, move, borrow, const
and visibility rules are enforced by the compiler and covered by tests. All existing programs
that are still valid under the new model pass; any change to a test's expectations is
documented in the changelog.

---

## 0.9.0 — Manticore

**Theme: Object model and standard library architecture.**

Java-style OOP that compiles to flat, statically dispatched code, and a standard library built
on it. Full design: [language_model_redesign.md](language_model_redesign.md) §5–§9.

**Already landed** (the Interfaces slice above, T-IF-01 to T-IF-09; reference:
[interfaces.md](../reference/interfaces.md)): interface declarations with `from`, type parameters
and `Self`; `implements`, `override` and conformance checks; `public` / `private` / `protected`
member visibility (from 0.8.0); static dispatch through `T: A + B` bounds on generic functions and
classes; conditional conformance and method-level `where`; the built-in `Equatable` and `Hashable`;
`HashMap` and `Set` on `Hashable`; `Pair`, `ArrayList` and `Set` equality. The value-semantics work
the slice needed from 0.8.0 (copy by default, `move`, `copy` / `drop` hooks, `unique`, inline class
layout, removal of `copyable`) landed with it (T-IF-05b). The tables below are what remains, except
where a row says otherwise.

### Language features

| Feature | Rationale |
|---|---|
| `&Interface` for dynamic dispatch (static dispatch, `Equatable` and `Hashable` have landed) | Abstraction over AST node types, type representations and backends; `Comparable`, `Iterable`. |
| Enums implementing interfaces; generic base classes (T-IF-04c) | Deferred out of the slice. |
| Abstract classes | Java-style class hierarchies. |
| `Object` root class, with vtable pointers only where dynamic dispatch needs them and whole-program devirtualization | A single related hierarchy without a universal per-object cost. |
| Primitive bindings (`@bind`, std-only), with implicit import, and `Integer` as an interface for generic `<T: Integer>` | `a.abs()` on an `int32`; accept any precision with type safety. |
| Function interfaces (`interface fn`) and non-capturing lambdas | Contracts on callable parameters. |
| Conversion methods on bindings replace the `as` keyword; `contains` replaces `in`-membership; `isInstance<T>()` / `isExactly<T>()` / `downcast<T>()` on `Object` | Fewer keywords, explicit conversion semantics, fallible parsing via `Result`. See design doc §8. |
| `Box<T>` and `Shared<T>` | Recursive types, owned polymorphism and dynamic lifetime. Lowest priority in this release; may slip. |
| Capturing and escaping closures | Depend on exclusivity and `Box`. Lowest priority; may slip. |
| Exceptions raised by language operations (overflow, division by zero, bounds, invalid casts) as catchable `Exception extends Object` subclasses with `try` / `catch` / `finally`; fallible function calls return `Result`; debug-build stack traces | Python-style error handling consistent with the safety model. See design doc §9. |
| The propagation operator `expr?` on `Result` and `Option` | Decided 2026-12-23 (Level FS-62). Needs `Result` and `Option` as generic enums. Without it every fallible call needs its own `match`. |
| Namespace imports (`import @firescript/std;`, `std.io.println(...)`), no `import path.*;`, and the `never` return type | Decided 2026-12-23 (Level FS-87; specification chapter 9). Builds on T-CS-09. |
| Generic enums and `Option<T>` as `enum { Some(T), None }`, matched with `match`; `Some`/`None` infer type arguments from the expected type; `null` and `T?` removed | One way to express absence, explicit and composable (nests, usable as a generic argument). Needs inline storage or a compact representation for small enums so `Option<int32>` does not allocate. See design doc §12. |
| Improved error messages / diagnostic infrastructure | The firescript compiler should produce rich, helpful diagnostics; implementing this in firescript requires the same. |

### Compiler improvements

- Abstract-class parsing, semantic checking and FIR/FLIR lowering; vtables only where needed for
  `&Interface` and class hierarchies, devirtualization of non-overridden methods (interface parsing,
  checks and monomorphized static dispatch have landed)
- Replace the parse-time copy-down inheritance with real subtyping
- Binding table (type to class) with deterministic implicit module loading; generalize
  `@builtin_method` beyond the string and array families
- Function-type syntax, signature matching, and lambda lowering (non-capturing first)
- Initial standard library abstractions modeled on Java: `Object`, `Comparable<T>`,
  `Iterable<T>`, `Printable` (`Hashable` and `Equatable` have landed, and `HashMap<K,V>` is on
  `Hashable`)

### Test coverage

- Golden tests for abstract classes, `Object` and dynamic dispatch (interfaces, bounds and static
  dispatch are covered in `tests/sources/interfaces/`)
- Tests that unoverridden methods are devirtualized and that vtables are emitted only where
  needed
- Binding tests (implicit import, every integer width, generic `Integer` bound)
- Function-interface and lambda golden and error tests
- Generated tests for dispatch, interface bounds, and bindings (see
  [testing_plan.md](testing_plan.md))

### Gate

Interfaces, abstract classes, `Object`, primitive bindings, and function interfaces work across
the full pipeline, and the standard library collections use the new abstractions. The language
is mature enough to begin writing a compiler front-end.

---

## 0.10.0 — Wyvern

**Theme: FCL configuration system.**

With collections, regex and the object model in place, this release delivers FCL — the config
language that kiln will use for package manifests.

### FCL

FCL (firescript config language) is a typed configuration DSL that kiln will use for
package manifests and project configuration. It is a mini-compiler: lexer, parser,
typechecker, and (eventually) interpreter. Implementing FCL in firescript serves as
a crucible for the self-hosting work in 0.11.0 — the same patterns (enums for tokens/AST,
recursive-descent parsing, interface-based visitors) are exercised here at smaller scale
before tackling the full firescript compiler.

- Lexer (tokenizer) — builds on the existing `std/fcl/lexer.fire` stub
- Parser — recursive-descent over FCL syntax, producing typed AST (enum-based)
- Typechecker — validates structure against expected types
- Runtime interpreter — evaluates FCL expressions and produces config values
- Compile-time import support for `.fcl` files in firescript source
- Document `.fcl` format and FCL import mechanism

### Compiler improvements

- Implement FCL pipeline in the firescript compiler (recognize `.fcl` imports, invoke
  FCL interpreter, merge results into the FIR module)

### Test coverage

- Comprehensive FCL golden tests (valid config files produce expected output)
- FCL error tests (invalid config syntax, type mismatches, missing values)
- End-to-end tests for `.fcl` imports in firescript source

### Gate

FCL is usable: valid `.fcl` files produce correct config values; invalid ones report clear
diagnostics. The compiler can import and consume FCL configuration.

---

## 0.11.0 — Dragon

**Theme: Self-hosted compiler front-end.**

Write the firescript compiler's front-end (lexer, parser, semantic analysis, FIR
construction) in firescript. The Python compiler remains the bootstrap compiler; the
firescript front-end is developed alongside it and tested against the same test suite.

### firescript/std/compiler/lexer.fire
- Token type definitions (enum-based)
- Source text → token stream conversion
- Character classification, string/number literal lexing, keyword recognition
- Error reporting with source locations

### firescript/std/compiler/parser.fire
- Recursive-descent parser producing AST nodes (enum-based)
- Expression, statement, type, and declaration parsing
- Operator precedence handling
- Error recovery / syntax error reporting

### firescript/std/compiler/semantic.fire
- Scope and binding analysis
- Type checking and type inference
- Ownership tracking (VALID/MOVED/MAYBE_MOVED/BORROWED/DROPPED)
- Generic monomorphization resolution
- Drop point / destructor insertion

### firescript/std/compiler/fir_builder.fire
- FIR type definitions
- AST → FIR lowering
- FIR textual dump (for round-trip testing against Python FIR dumps)

### Integration
- `python firescript/main.py --frontend firescript` toggle to use the firescript
  front-end instead of the Python front-end
- Run full test suite through firescript front-end, compare FIR snapshots
- Incremental rollout: lexer first, then parser, then semantic analysis, then FIR
- firescript front-end modules live under `firescript/std/compiler/` so they are
  importable like standard library modules

### Compiler improvements (Python side)

- Expose whatever compiler intrinsics or ABI hooks the firescript front-end needs
  (e.g., internal type representations, memory allocation patterns)
- Add `--frontend {python,firescript}` flag to `main.py`

### Test coverage

- firescript lexer produces identical token streams to Python lexer across all test files
- Fuzz both front-ends with the same inputs and require identical diagnostics (see
  [testing_plan.md](testing_plan.md))
- firescript parser produces identical ASTs across all test files
- firescript semantic analysis passes all golden and error tests (output-identical)
- firescript FIR builder produces FIR dumps matching Python FIR dumps (deterministic)

### Gate

firescript front-end passes 100% of the existing test suite with output-identical results
when run via `--frontend firescript`. The Python front-end is still the default, but the
firescript front-end is feature-complete.

---

## 0.12.0 — Behemoth

**Theme: Self-hosted backend and bootstrap (Windows and Linux).**

Write the code generator (FLIR lowering, assembly emission) and the self-hosted toolchain
(assembler, PE writer, ELF writer) in firescript. The firescript compiler compiles itself
end-to-end on Windows x86_64 and Linux x86_64 (the Linux target exists in the Python backend
since 0.7.0).

### firescript/std/compiler/codegen.fire
- FIR → FLIR lowering (monomorphization, class lowering, generator lowering)
- FLIR → x86-64 assembly text emission
- Support for all FLIR ops the Python backend emits (must achieve byte-identical assembly)

### firescript/std/compiler/assembler.fire
- Pure-firescript x86-64 assembler consuming the same GAS Intel text format
- Object image production (sections, symbols, relocations)
- Must produce byte-identical output to Python `backend/x86_64/assembler.py`

### firescript/std/compiler/pe_writer.fire
- Pure-firescript PE32+ writer
- DOS header, COFF header, optional header, section layout, import directory, IAT
- Must produce byte-identical output to Python `backend/windows/pe.py`

### firescript/std/compiler/elf_writer.fire
- Pure-firescript ELF64 writer for Linux x86_64
- ELF header, program headers, section headers, symbol table, relocation handling
- Must produce byte-identical output to Python `backend/linux/elf.py`
- Linux x86-64 syscall ABI and System V AMD64 calling convention in the firescript codegen

### Bootstrap
- `python firescript/main.py --compiler firescript` toggle uses the firescript
  compiler (front-end + backend) end-to-end
- The firescript compiler compiles itself: `python firescript/main.py --compiler firescript
  firescript/std/compiler/...` produces a working firescript compiler binary
- **First-stage bootstrap**: use the resulting binary to compile itself again:
  `./build/compiler.exe firescript/std/compiler/...` produces a byte-identical binary
  (or semantically equivalent)
- Document the bootstrap procedure in `docs/internal/development/bootstrap.md`

### Compiler improvements (Python side)

- Add `--compiler {python,firescript}` flag to `main.py`
- Expose any remaining intrinsics or runtime hooks the firescript backend needs
- Remove `--frontend` flag (superseded by `--compiler`)

### Test coverage

- firescript codegen passes all golden tests (output-identical)
- firescript assembler + PE writer pass `tests/python/backend/test_asm_encoding.py`
- Bootstrap binary passes full test suite on its own
- Determinism test: bootstrap binary is byte-identical on repeated compilations
- Fuzz the Python and firescript backends against each other: identical FIR, assembly, and bytes
  (see [testing_plan.md](testing_plan.md))

### Gate

`python firescript/main.py --compiler firescript <file>.fire` produces a working binary
for any test source (Windows x86_64 and Linux x86_64). The firescript compiler can compile itself end-to-end.
The resulting binary, when run on the firescript compiler sources, produces a byte-identical
(or semantically equivalent) copy of itself.

---

## 0.13.0 — Hydra

**Theme: kiln foundations.**

Build kiln basics on top of FCL.

### Package manifest format
- Define FCL-based package manifest format (`firescript.toml` or equivalent `.fcl` schema)
- Define lockfile format for deterministic dependency resolution

### Commands
- `kiln init` — scaffold a new project with a valid manifest
- `kiln build` — invoke the compiler on a project
- `kiln run` — build and execute a project
- Local-only dependency resolution (path/workspace deps; no network yet)

### Integration
- kiln is implemented in firescript (uses `std.cli.args`, `std.fs`, FCL)
- Python driver initially shells out to the firescript binary, later self-hosted
- kiln source lives at `firescript/tools/kiln/`

### Compiler improvements (Python side)

- Add any compiler API hooks needed by `kiln build` (compile a project given a root
  module, collect diagnostics, output binary to a specified path)

### Test coverage

- Kiln end-to-end CLI tests for `init`, `build`, `run` on a smoke project
- Kiln negative tests: invalid manifest, missing source, build failures
- Lockfile determinism tests

### Gate

Kiln can `init`, `build`, and `run` a simple project with local-only dependencies on both
targets.

---

## 0.14.0 — Leviathan

**Theme: std.net + kiln networking.**

Leviathan is the primordial sea beast — the vast network ocean. This release delivers
networking primitives and connects kiln to the world with registry support.

### @firescript/std.net

- TCP socket primitives (connect, listen, accept, send, receive, close)
- UDP socket primitives (sendto, recvfrom)
- Address and endpoint abstractions for IPv4/IPv6
- Non-blocking I/O and timeout semantics
- Consistent error model with clear diagnostics
- Backed by kernel32 sockets (Winsock) on Windows, POSIX sockets on Linux

### kiln networking

- Registry protocol definition (HTTP-based)
- `kiln publish` — package a project to a registry
- `kiln add` — add a dependency from a registry
- `kiln update` / `kiln sync` — resolve and lock dependencies from registries
- Install/cache layout for reproducible restores

### Compiler improvements

- Add `--platform`/`--arch` flags to the firescript backend (mirrors the Python flags)
- Ensure std.net compiles and runs on both targets

### Test coverage

- Loopback TCP client/server golden tests
- UDP send/receive tests
- Connection error, timeout, and invalid endpoint tests
- Kiln end-to-end tests for `publish`, `add`, `sync`, `update`
- Kiln lockfile determinism tests with registry fixtures
- Cross-target networking tests where applicable

### Gate

`std.net` provides working TCP/UDP on both Windows and Linux. Kiln supports the full
development lifecycle: init, build, run, test, publish, add, sync, update.

---

## 1.0.0 — Titan

**Theme: Stabilization, polish, and release.**

With the compiler self-hosted, running on both Windows and Linux, the full kiln toolchain
available, and the standard library covering networking, the 1.0.0 release focuses on
making firescript production-ready and retiring the Python compiler.

### Language and stdlib stabilization

- Finalize all language features for 1.0 (no breaking changes after this); this assumes the
  memory model (0.8.0) and object model (0.9.0) have shipped — see
  [language_model_redesign.md](language_model_redesign.md)
- Complete standard library documentation across all modules
- Performance profiling and optimization of the self-hosted compiler
- `@firescript/std.cli.args` final API surface

### Tooling

- kiln documentation: manifest format, command reference, tutorial
- LSP and VS Code extension polished and tested with the self-hosted compiler

### Compiler retirement

- Remove `--compiler python` flag; the firescript compiler is the only compiler
- Remove `--frontend` flag (long superseded)
- Remove Python test-runner dependency: test runners rewritten in firescript or
  kept as lightweight Python wrappers with no compiler logic
- firescript compiler source becomes the canonical implementation

### Release criteria

1. firescript compiler is fully self-hosted — compiles itself end-to-end with no Python
   compiler code invoked in the compile path
2. 100% test suite passes on the self-hosted compiler across both target platforms
3. Compiler runs on **Windows x86_64** (Tier 1) and **Linux x86_64** (Tier 1, CI-tested every
   commit)
4. kiln provides `init`, `build`, `run`, `test`, `publish`, `add`, `sync`, `update`
5. Standard library is documented, stable, and tested (`std.collections`, `std.text`,
   `std.types`, `std.io`, `std.math`, `std.fs`, `std.regex`, `std.fcl`, `std.ranges`,
   `std.cli.args`, `std.net`)
6. Changelog is complete; migration guide documents any breaking changes from 0.x
7. No feature in `docs/` carries `[IN DEVELOPMENT]`; `[PLANNED]` items are explicitly
   marked for post-1.0
8. The Python compiler is removed; `python firescript/main.py` is a thin shim or gone
9. A nightly fuzz run (see [testing_plan.md](testing_plan.md)) completes with no open crashers

## Post-1.0

Features deferred beyond 1.0, prioritized for subsequent releases:

### High priority
- **`@firescript/std.math.linalg`** — vectors, matrices, core linear algebra
- **macOS x86_64** Mach-O target

### Medium priority
- **`@firescript/std.io.input`** — keyboard/mouse/gamepad input APIs
- **Performance optimization** — codegen optimizations (constant folding, DCE, CSE)

### Lower priority / stretch
- JavaScript + Wasm compilation target
- Async/await
- Advanced generic features (higher-kinded types, GATs)
- Macro system
- `@firescript/window` and `@firescript/graphics` packages
