# 9. Modules, imports, and exports

> Draft. Source: [imports.md](../reference/imports.md) and [modules.md](../reference/modules.md), with
> the owner decisions of 2026-12-23. Nothing here is verified until it is recorded in
> [review.json](review.json).

A program is made of modules. A module keeps its declarations to itself unless it exports them, and
another module reaches them through an import. Importing a module gives a name to reach it by, so
`io.println("hi")` shows where `println` comes from.

## 9.1 Modules

### Modules and packages

#### Static semantics

r[mod.file.1]
A source file `name.fire` is the [[module]] `name`. A directory `name` is also the [[module]] `name`; its
declarations are those of the file `init.fire` in it, and it has none if there is no such file.

r[mod.file.2]
The files and directories in the directory `name`, other than `init.fire`, are the submodules of the
[[module]] `name`. A directory that contains no source file at any depth is not a [[module]].

r[mod.file.3]
A [[package]] is a [[module]] that is distributed as a unit, together with its submodules. It is named
`@owner/name`. The standard library is the [[package]] `@firescript/std`.

r[mod.file.4]
The entry [[module]] is the source file the program is compiled from. The directory that contains it is the
root of the program.

r[mod.file.5]
A program consists of its entry [[module]] and of every [[module]] that an import or a qualified name
([[mod.qual.1]]) in one of its modules designates. A submodule that nothing designates is not part of the
program.

#### Legality

r[mod.file.6]
A directory MUST NOT contain both a file `name.fire` and a directory `name` that is a [[module]]
(FS-MOD-0001).

```firescript invalid FS-MOD-0001
import math;     // both math.fire and math/init.fire exist
```

r[mod.file.7]
A [[module]] MUST NOT export a name that is also the name of one of its submodules (FS-MOD-0002).

```firescript invalid FS-MOD-0002
export fn trig() -> void { }     // in math/init.fire, next to math/trig.fire
```

## 9.2 Exports

### The export modifier

#### Syntax

r[mod.export.1]
`export` before a function, class, interface, enum, or variable declared at the top level of a [[module]]
exports it.

```firescript valid
export const MAX_SIZE: int32 = 100;
export fn add(a: int32, b: int32) -> int32 { return a + b; }
fn helper() -> void { }     // private to the module
```

#### Static semantics

r[mod.export.2]
A declaration that is not exported can be named only in its own [[module]].

r[mod.export.3]
An import does not export what it imports.

#### Notes

The signature of an exported function may use a class that is not exported. Another module can hold and use
such a value but cannot write the name of its type.

## 9.3 Imports

### Import declarations

#### Syntax

r[mod.import.1]
An import is written `import path;`, where the path is a list of names separated by `.`, optionally after a
[[package]] name and a `.`, or a [[package]] name alone. It is written at the top level of a [[module]].

```firescript valid
import @firescript/std;                       // a package
import @firescript/std.io;                    // a module
import @firescript/std.math.clamp;            // an exported declaration
import shapes.circle;                         // a module of this program
```

r[mod.import.2]
`import path as name;` gives what is imported the name `name`.

r[mod.import.3]
`import path.{a, b as c};` is short for `import path.a;` and `import path.b as c;`. The list may mix modules
and declarations.

```firescript valid
import @firescript/std.{io, cli};             // io.println(...), cli.args
import @firescript/std.math.{min, max as largest};
```

#### Static semantics

r[mod.import.4]
A path without a [[package]] name starts at the root of the program ([[mod.file.4]]). There are no paths
relative to the importing [[module]].

r[mod.import.5]
A path designates the [[module]] it leads to, or, if there is none, the declaration named by its last part
that the [[module]] before it exports.

r[mod.import.6]
An import declares one name in the importing [[module]]: the last part of the path, or the name after `as`.
For a path that is a [[package]] name, the last part is the name after the `/`. No other name becomes
available.

r[mod.import.7]
The order of imports has no meaning, and modules may import one another.

r[mod.import.8]
An imported name takes precedence over the same name provided by the core library ([[lib.scope.4]]).

#### Legality

r[mod.import.9]
The path of an import MUST designate a [[module]] or an exported declaration (FS-MOD-0003).

```firescript invalid FS-MOD-0003
import @firescript/std.no_such_module;
```

r[mod.import.10]
An import MUST NOT name a declaration that its [[module]] does not export (FS-MOD-0004).

```firescript invalid FS-MOD-0004
import shapes.circle.helper;     // helper is declared without export
```

r[mod.import.11]
Two different things MUST NOT be given the same name in a [[module]] by its imports, or by an import and a
declaration (FS-MOD-0005).

```firescript invalid FS-MOD-0005
import json.parse;
import xml.parse;
```

```firescript valid
import json;
import xml.parse as parseXml;
```

r[mod.import.12]
An import MUST be written at the top level of a [[module]], outside every other declaration (FS-MOD-0006).

```firescript invalid FS-MOD-0006
fn main() -> void {
    import @firescript/std.io;
}
```

#### Notes

There is no import of every name of a module (`import path.*;`). It would let a new export of a library
clash with a name of the program. Importing the module itself serves the same purpose.

## 9.4 Qualified names

### Naming through a module

#### Syntax

r[mod.qual.1]
`m.name`, where `m` designates a [[module]], designates the declaration `name` that the [[module]] exports, or
its submodule `name`. It may be written wherever the name of such a declaration may.

```firescript valid
import @firescript/std;
import @firescript/std.collections as col;

fn main() -> void {
    names: col.ArrayList<string> = col.ArrayList<string>();
    names.add("ann");
    std.io.println(names[0]);
}
```

#### Static semantics

r[mod.qual.2]
A name that an import gives to a [[module]] is visible throughout the importing [[module]], and is a
module-level name for [[stmt.scope.4]].

#### Legality

r[mod.qual.3]
In `m.name`, the [[module]] `m` MUST export a declaration `name` or have a submodule `name` (FS-MOD-0007).

```firescript invalid FS-MOD-0007
import @firescript/std.io;
fn main() -> void { io.printn("hi"); }
```

r[mod.qual.4]
The name of a [[module]] MUST be used only to the left of the `.` in a qualified name (FS-MOD-0008).

```firescript invalid FS-MOD-0008
import @firescript/std.io;
fn main() -> void { x: int32 = io; }
```

#### Notes

Because a local variable cannot reuse a module-level name, `io.println` never means a method of a variable
that happens to be called `io`. Importing a whole package costs nothing: only the submodules that are named
become part of the program ([[mod.file.5]]), and no module runs code before `main`.
