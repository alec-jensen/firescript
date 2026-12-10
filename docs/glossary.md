# Glossary

This glossary contains definitions of terms commonly used in the firescript documentation. For authoritative rules on ownership and lifetimes see [Memory Management](./reference/memory_management.md).

## Memory Management Terms

| Term | Definition |
|------|------------|
| Plain data | A value with no destructor (primitives, and classes made only of plain data); copied bitwise. |
| Move-only | A value that cannot be copied (`unique` classes, generators, and anything holding one); it can only be moved. |
| Move | Transfer of ownership; original binding becomes invalid. |
| Borrow (`&T`, `&mut T`) | Non-owning view (read-only, or mutable with `&mut`) whose lifetime is limited to an expression or call boundary. |
| Copy (`a = b`, `x.copy()`) | Duplication of a value that is not move-only: an independent deep copy. |
| Drop | Deterministic destruction at the end of the value's scope (or on an early exit from it). |
| Module | A piece of firescript code that is imported or included in another firescript file. |
| Package | A module or collection of modules that is installed via the package manager. |
| Library | A module or collection of modules that is provided with the firescript installation. |

### Expanded Definitions

- **Plain data:** `intN`, `uintN`, `floatN`, `bool`, `char`, and any class whose fields are all plain data (no hooks, not `unique`); derived, never declared. Such a class is stored inline; copies are bitwise and no destructor runs.
- **Needs cleanup:** strings, arrays, enums, and classes holding one. These are stored on the heap with a pointer in place. Each value has a single owner unless an explicit sharing container (future `Rc`, `Arc`) is used; copying duplicates the held data.
- **Move-only:** `unique` classes, generators, and anything holding one. `a = b` on one is `FS-VAL-0001`; use `move`.
- **Move:** Written `move x` (explicit), or implied when a local or by-value parameter is returned. `a = b` and by-value arguments copy instead. After a move, the source binding cannot be used until it is assigned again (use-after-move error `FS-VAL-0003`).
- **Borrow:** Lightweight access to a value of any type, read-only with `&` and mutable with `&mut`. Cannot be stored in owned fields or escape its originating scope/call. Does not incur runtime overhead.
- **Copy:** `a = b`, a by-value argument and `x.copy()` create an independent deep copy of a value that is not move-only (implemented). A class may define its own copy with a `copy` hook; the copy always preserves logical independence. (There is no `.clone()`.)
- **Drop:** Compiler-inserted destructor invocation (never written by user code) ensuring timely resource release (files, sockets, buffers) without tracing GC.
- **Module:** A single `.fire` file or a collection of files that can be imported. Modules encapsulate code and can expose public APIs.
- **Package:** A distributable unit of code, often hosted in a package registry. Packages can contain multiple modules and dependencies.
- **Library:** A set of pre-written modules provided with the firescript installation, offering standard functionality (e.g., `std.io`, `std.math`).