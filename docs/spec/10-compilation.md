# 10. Compilation and diagnostics

> Draft. Source: [spec_and_versioning.md](../internal/spec_and_versioning.md) and
> [firescript_philosophy.md](../firescript_philosophy.md). Every open point is marked TBD; nothing here is
> verified until it is recorded in [review.json](review.json).

The other chapters say which programs are valid and what they do. This one says what an implementation, such
as fsc, owes to the people who use it: what it has to accept, reject, and report, and where it may choose.

## 10.1 Implementations

### Conformance

#### Static semantics

r[comp.conf.1]
An implementation takes the modules of a program and either accepts the program, and then can run it, or
rejects it. It MUST accept every valid program, within its limits ([[comp.limit.1]]), and MUST reject every
other.

r[comp.conf.2]
A program is valid if no rule under a Legality heading of this specification is broken in it. Such a rule has a
diagnostic code, and is checked before the program runs.

r[comp.conf.3]
A rejected program MUST NOT run, not even in part.

r[comp.conf.4]
An implementation MAY offer more than this specification describes, such as directives for its own library. It
MUST NOT thereby change the meaning of a valid program, and it MUST be able to report the use of such an
extension.

### Limits

#### Static semantics

r[comp.limit.1]
An implementation MAY limit the size of a program: for example how deeply expressions nest, how long a name is,
or how many elements an array has. Each limit is IMPL-DEFINED and documented.

r[comp.limit.2]
A program that exceeds a limit MUST be rejected with a report that names the limit. It MUST NOT be compiled
into a program that behaves differently.

## 10.2 What is checked

### Extent of the checks

#### Static semantics

r[comp.check.1]
Every [[module]] of the program ([[mod.file.5]]) is checked in full, including functions that are never called
and statements that are never reached.

r[comp.check.2]
The body of a generic function or class is checked once, with its type parameters unknown, and is checked again
for each [[instantiation]] only where a rule says so ([[type.gen.5]]).

r[comp.check.3]
Whether a use of a declaration from another [[module]] is valid depends only on how it is declared, not on the
body of a function. The one exception is a generic body, for what is checked for each [[instantiation]]
([[type.gen.5]]).

#### Notes

So a change to a body that is not generic cannot make another module invalid. A generic body can: if it starts
to copy a `T`, it no longer works for a move-only type.

## 10.3 Diagnostics

### Errors

#### Static semantics

r[comp.diag.1]
When an implementation rejects a program it MUST report at least one broken rule, with the code of that rule,
the file, and the line and column of a token involved. Lines and columns are counted from 1, and a column counts
Unicode scalars.

r[comp.diag.2]
An implementation SHOULD report every independent error it finds in one run, and SHOULD NOT report one that only
follows from another it has reported.

r[comp.diag.3]
The code of a rule means that rule in every implementation. The text of a report is IMPL-DEFINED.

### Warnings

#### Static semantics

r[comp.warn.1]
An implementation MAY report a warning about a valid program, for example code that has no effect. A warning
MUST NOT cause the program to be rejected, unless the user asks for that.

r[comp.warn.2]
A warning, and any other report that is not about a rule of this specification, MUST NOT use a code that starts
with `FS-`.

#### Notes

fsc uses codes that start with `FSC-` for its warnings, its limits, and its own internal errors.

## 10.4 Results

### Freedom to translate

#### Static semantics

r[comp.result.1]
How a program is translated, optimized, and laid out in memory is up to the implementation, as long as the
program behaves as this specification says. Behavior means its output and other effects, their order, the
exceptions it throws, and its exit status. How long it takes and how much memory it uses are not part of it.

r[comp.result.2]
Compiling the same modules twice, with the same version of an implementation and the same options, MUST give the
same result, byte for byte.

r[comp.result.3]
Where this specification says that something is IMPL-DEFINED, an implementation MUST document its choice and MUST
make the same choice every time.

#### Notes

These points are IMPL-DEFINED: the limits of [[comp.limit.1]]; the text of reports ([[comp.diag.3]]); the report
and the exit status of a fatal error ([[err.fatal.2]]) and of an uncaught exception ([[err.unc.2]]); the messages
of the exceptions that the language throws ([[lib.exc.3]]); and which exit statuses exist and how others are
reduced ([[lib.exit.3]]).

## 10.5 Versions

### The version of the language

#### Static semantics

r[comp.ver.1]
This specification has a version `MAJOR.MINOR.PATCH`. A new major version may change or invalidate valid
programs. A new minor version only adds. A new patch version changes neither which programs are valid nor what
they do.

r[comp.ver.2]
Each version of an implementation MUST state the version of this specification that it implements. It implements
the earlier versions with the same major number too.

r[comp.ver.3]
A program may state the version it is written for, its target. An implementation MUST reject a use of anything
added after the target, and MUST reject the program if it does not implement the target.

#### Notes

How a program states its target belongs to the build tool. Until version 1.0.0 is released, this specification
is a draft and gives no such guarantees.
