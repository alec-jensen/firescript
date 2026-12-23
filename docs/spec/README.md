# firescript Language Specification (fls)

**Version: 1.0.0-draft.1** — a draft. Everything here may change without notice until fls 1.0.0
is released together with fsc 1.0.0. See
[spec_and_versioning.md](../internal/spec_and_versioning.md) for the versioning and governance
rules.

## What this document is

The fls defines the firescript language: what programs are valid and what they mean. It is
implementation-independent. **fsc** (the firescript Compiler) is an implementation of it; where
fsc and the fls disagree, the fls is the intent and fsc has a bug or is not there yet. How much of
the draft fsc implements is tracked in the implementation-status table, never in the spec text.

The draft describes the best design of the language, not the behavior of the current compiler:
it is never bent to what fsc does today, and where they differ, fsc is changed. The user guide under [docs/reference](../reference) describes the current compiler.

## Conventions

### Normative language
- The key words **MUST**, **MUST NOT**, **SHOULD**, **SHOULD NOT**, and **MAY** are used as in
  RFC 2119 and are normative only when capitalized.
- No status markers (`[IMPLEMENTED]` etc.) appear in spec text; implementation status lives in a
  table generated from the feature registry.
- **No undefined behavior.** Every program is either rejected at compile time, has a defined
  meaning, or traps. The words "undefined" and "unspecified" MUST NOT appear in rules. Behavior an
  implementation may choose is marked `IMPL-DEFINED` and listed in chapter 10.

### Structure
Each feature section is split into fixed subsections, so a reader always knows what kind of rule
they are verifying:

- `#### Syntax`: the grammar and lexical form.
- `#### Legality`: what makes a program invalid (a compile-time error). Every rule states exactly one
  diagnostic code (`FS-AREA-NNNN`, or `FS-TBD` until allocated); see "Diagnostic codes" below.
- `#### Static semantics`: properties the compiler derives and the meaning of declarations
  (for example, which types are move-only). Not errors themselves.
- `#### Dynamic semantics`: what a valid program does at run time, including traps.
- `#### Notes`: non-normative explanation and examples.

### Rules
- A rule is one paragraph that states **one** thing, introduced by an ID line `r[area.topic.N]`.
  IDs are stable; never reuse or renumber one (retire it instead).
- Rules do not restate each other. They refer by ID: `[[value.move.1]]`.
- A defined term is defined once, in [glossary.md](glossary.md) (`d[term]`), and every use in a
  rule is a link: `[[term]]`.
- An example is a fenced block whose info string is `firescript valid` or `firescript invalid
  FS-CODE`, placed inside the rule it illustrates. Examples double as conformance tests.
- Anything not yet decided is written `**TBD:** ...` and is never filled with a guess.

### Diagnostic codes
The spec owns the `FS-AREA-NNNN` codes. Each Legality rule has exactly one code and a code belongs
to exactly one rule, so a code identifies the rule that was violated. Codes are never reused or
renumbered. Areas follow the chapters (listed in the glossary), not compiler phases. Diagnostics
that are not language-rule violations (internal errors, platform limits, directives) use a
separate `FSC-*` prefix and are not part of the spec. An `invalid FS-CODE` example must name a
code that some rule allocates.

### Naming style (non-normative)
Examples follow the names of the [style guide](style-guide.md). To stay short, they put an opening brace on
the same line, which the guide does not recommend for programs.

### Referring to library items
Prose and examples use `std.` plus the module for the standard library (`std.collections.HashMap`),
`Type.member` for a member (`ArrayList.add`), the bare name for a core item (`Hashable`), and the full
path of the `import` line (`@firescript/std.collections.HashMap`) where the text is meant to be copied.

### Review
Every rule is verified by the owner. [review.json](review.json) maps each rule ID to a hash of its
text (including its examples) and the verification date. Editing a rule changes its hash and
returns it to *unreviewed*. Only the owner's explicit say-so marks a rule verified.

```
python docs/spec/check.py                 # lint + review summary per chapter
python docs/spec/check.py --unreviewed    # list rules awaiting review
python docs/spec/check.py --term move     # every rule that mentions a term, side by side
python docs/spec/check.py --tbd           # every open TBD
python docs/spec/check.py --verify ID...  # record owner verification (owner-directed only)
python docs/spec/check_grammar.py         # parse every example with the grammar of chapter 2
```

## Scope

In: the language, and the **core library contract** (`Object`, the primitive bindings,
`Exception`, `Result`, `Option`, the standard interfaces).
Out: the rest of the standard library, platform targets, compiler directives, runtime internals,
kiln, and the FCL tooling. Those belong to fsc and its ecosystem.
Out of the draft (deferred past 1.0): async, macros.

## Chapters

| # | Chapter | Main source material | State |
|---|---|---|---|
| 1 | Lexical structure | reference/overview, variables | drafted, unverified |
| 2 | Grammar (EBNF) | the Syntax sections of the other chapters | drafted, unverified |
| 3 | Types | reference/type_system, arrays; redesign §14–§17 | drafted, unverified |
| 4 | Expressions, operators, conversions, traps | reference/operators; redesign §14–§18 | drafted, unverified |
| 5 | Statements and control flow | reference/control_flow, match, scoping; redesign §19 | drafted, unverified |
| 6 | Declarations and visibility | functions, classes, enums, variables; redesign §4, §5 | drafted, unverified |
| 7 | Values, copy, move, borrow, const | redesign §1–§3 | drafted, unverified |
| 8 | Errors: traps, exceptions, `Result`, `Option` | redesign §9, §12 | drafted, unverified |
| 9 | Modules, imports, exports | reference/modules, imports | drafted, unverified |
| 10 | Compilation model and diagnostics | spec_and_versioning, philosophy | drafted, unverified |
| 11 | Core library contract | redesign §5–§7, §20 | drafted, unverified |

Each chapter lives in its own file, `NN-name.md`. [Annex A](style-guide.md) is the recommended style; it is not
normative.
