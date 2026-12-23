# Glossary

Each term is defined once, here. Use `[[term]]` in rules to refer to it.

## Diagnostic code areas

Codes have the form `FS-AREA-NNNN`. The spec owns them: each Legality rule states exactly one code,
a code belongs to exactly one rule, and codes are never reused or renumbered (retire, don't
recycle). Areas follow the chapters, not the compiler's phases. `FSC-*` codes are compiler-internal
(internal errors, platform limits, directives) and never appear in the spec.

Retired, never to be reused: codes FS-VAL-0005, FS-VAL-0024 and FS-DECL-0049, and rules value.ref.3,
value.excl.6, value.excl.7, value.drop.10 and decl.init.1 to decl.init.3 (module-level variables became
constants, 2026-12-23).

areas: LEX, SYN, TYPE, EXPR, STMT, DECL, VAL, ERR, MOD, COMP, LIB

## Terms

d[binding]
A name that denotes a value: a local variable, a parameter, a constant, or a module-level variable.

d[member]
A field, method, or [[constructor]] declared in the body of a class, enum, or interface.

d[constructor]
A function that initializes a new instance of a class. It is declared in the class body with the name of the class.

d[module]
A source file, or a directory of source files, that can be imported ([[mod.file.1]]).

d[package]
A [[module]] distributed as a unit and named `@owner/name` ([[mod.file.3]]).

d[overload set]
The functions, methods, or [[constructor|constructors]] that share one name in one scope.

d[exception]
An instance of the class `Exception`, or of a class derived from it, that is thrown to signal a failure and propagates until a `catch` clause handles it.

d[fatal error]
A failure that ends the program immediately, without unwinding, and cannot be caught.

d[widening conversion]
An implicit conversion of a numeric value to a type that can represent every value of its own type (chapter 3).

d[instantiation]
The concrete type or function obtained by giving a generic its type arguments.

d[bound]
An interface that a type parameter must implement, written after the colon in `T: A + B`.

d[expected type]
The type that the context of an expression requires, if it requires one (chapter 4).

d[place]
An expression that designates storage: a [[binding]], a field of a place, or an element of a place.

d[unpackable]
Describes a type whose values can be unpacked into a list of variables. Such a type has a fixed, ordered list of at least two fields, its parts.

d[value]
The contents denoted by a [[binding]], a field, or an array element. Every type is a value type; a class instance is stored inline in the place that holds it.

d[copy]
A new [[value]] equal to an existing one and independent of it (no shared storage). Also the operation that creates it.

d[plain data]
Describes a type whose values own nothing that needs cleanup and are cheap to copy: the numeric types, `bool`, `char`, a [[shared reference]], and a class or enum made only of [[plain data]] that is not [[unique]] and has no hooks ([[value.copy.17]]).

d[implicitly copyable]
Describes a type whose values are [[copy|copied]] without being asked: [[plain data]] and `string`.

d[copy hook]
A function a class defines to replace its memberwise [[copy]].

d[move]
The operation that transfers a [[value]] out of its source, which is then unusable until it is assigned again.

d[move-only]
Describes a type whose values cannot be [[copy|copied]] and can only be [[move|moved]].

d[drop hook]
A function a class defines that runs when an instance is [[drop|dropped]], before its fields are dropped. It is called by the language, never by user code.

d[drop]
The destruction of a [[value]]: running its cleanup, then dropping its fields.

d[unique]
Describes a class declared with the `unique` modifier, or derived from one. Such a class is [[move-only]] and has no [[copy hook]].

d[reference]
A non-owning access to a [[value]] held elsewhere, either a [[shared reference]] or a [[mutable reference]].

d[shared reference]
A [[reference]] written `&T`; it gives read-only access, transitively.

d[mutable reference]
A [[reference]] written `&mut T`; it gives read-write access and is [[exclusive]].

d[reference-carrying]
Describes a type that is a [[reference]] or contains one, directly or through type arguments. Its values are subject to the same escape rules as [[reference|references]].

d[exclusive]
Describes a [[mutable reference]] while it is [[live]]: no other [[reference]] to the same [[value]] is live.

d[live]
Describes a [[reference]] that may still be used later within its enclosing lexical scope.
