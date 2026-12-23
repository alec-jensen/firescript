# firescript Test Suite

This document provides an overview of the test suite for the firescript compiler.

## Test Organization

Test source files live under `tests/sources/<category>/`, grouped by feature area (e.g. `tests/sources/arrays/`, `tests/sources/classes/`). Invalid/error-triggering sources live under the mirrored `tests/sources/invalid/<category>/`. All expectations for a `.fire` test live **inside the test file itself** as magic-comment directives and a trailing output block — there are no sidecar golden files (the one exception is FIR/FLIR IR snapshots; see "Snapshot Tests" below). Python-based tests (compiler-infrastructure unit tests, CLI invocation tests) live under `tests/python/<category>/test_*.py` and always run alongside the `.fire` suite.

The single entry point for every kind of test is `tests/run.py` (`python tests/run.py`). It replaces the previous eight separate runners (`golden_runner.py`, `error_runner.py`, `cli_runner.py`, `asm_encoding_tests.py`, `fir_unit_tests.py`, `fir_snapshot_runner.py`, `run_tests.py`, `float128_oracle.py`'s self-tests). See `docs/internal/development/test_harness_v2.md` for the full harness architecture spec.

Helper/provider modules that are imported by other tests but never compiled standalone (e.g. `utils.fire`, `math_utils.fire`, files ending in `_provider.fire`) live alongside the tests that import them, since imports resolve relative to the importing file's own directory, and carry a `//@ helper` directive so the harness never treats them as a standalone test case.

## Running Tests

```bash
# Run everything (all kinds: run, compile-fail, snapshot, python)
python tests/run.py

# Run a specific test file (works for .fire and .py)
python tests/run.py tests/sources/operators/operators_arithmetic.fire

# Run everything under a category (checks both sources/<cat> and python/<cat>)
python tests/run.py arrays

# Run only one kind
python tests/run.py kind:run
python tests/run.py kind:compile-fail
python tests/run.py kind:snapshot
python tests/run.py kind:python

# Fuzz the compiler (not part of the default run; see "`fuzz` kind" below)
python tests/run.py kind:fuzz

# Run one Python test function
python tests/run.py tests/python/cli/test_emit.py::test_emit_ast

# Glob test ids by name
python tests/run.py name:generics_*

# Bless mode: rewrite in-file EXPECT blocks / //~ annotations / snapshots to
# match current output (review the diff before committing!)
python tests/run.py --update

# List matching test ids without running them (also the discovery debugging tool)
python tests/run.py --list

# Verbose per-case output, stop after first failure, parallelism, fixed seed
python tests/run.py --verbose
python tests/run.py --fail-fast
python tests/run.py --jobs 4
python tests/run.py --seed 0x1c9e4d2ab0f37e51

# Coverage report. Off by default for the local profile (tracing every compiler subprocess
# costs about a quarter of the run); on for whole-suite `--profile ci` / `--profile full` runs
# when `coverage` is installed, and implied by --coverage-fail-under
python tests/run.py --coverage
python tests/run.py --uncovered   # show only uncovered lines

# CI profile (quick matrix, full determinism sampling)
python tests/run.py --profile ci
```

### Running on Linux (cross-target, via wine)

The only native backend target is Windows x86_64. To run the suite on a Linux
machine, set two opt-in environment variables (both unset by default, which
leaves behavior unchanged):

```bash
export FIRESCRIPT_TEST_TARGET=windows/x86_64   # appends --platform/--arch to every compile
export FIRESCRIPT_TEST_RUN_PREFIX=wine         # prefixes the command that runs a compiled binary
python tests/run.py
```

`tests/python/backend/test_asm_encoding.py` compares the encoder against the
`as` on `PATH` (required: those tests fail if it is missing), reading `.text` from either COFF (MinGW) or ELF (Linux) output.

The master seed for the run is always printed as the first and last line of
output (`Seed: 0x...`) so any run -- including anything that used sampling
(matrix cells, determinism sampling) -- is exactly reproducible with `--seed`.

### `run` kind (golden tests)

Discovers every `tests/sources/**/*.fire` not under `invalid/` and not marked
`//@ helper`. Compiles the file with `--memcheck` (so a double free fails the
test; other kinds use the normal build), runs the binary (verifying it imports only
`kernel32.dll` via the pure-Python PE inspector -- firescript binaries are
freestanding), and compares normalized stdout against the trailing `/* EXPECT
... */` block in the source file (see "EXPECT Block Format" below).

### `compile-fail` kind (error tests)

Discovers every `tests/sources/invalid/**/*.fire` not marked `//@ helper`.
Invokes `firescript/main.py --check --message-format json` in a subprocess
and compares the JSON diagnostic events against the file's `//~ ERROR`
line-anchored annotations (see "Invalid Tests" below). Message wording can
change freely without breaking tests; only the diagnostic code, line, and
(optionally) column are checked.

### `snapshot` kind (FIR/FLIR IR dumps)

Discovers every `.fire` file carrying `//@ snapshot: fir` and/or `//@
snapshot: flir` (a small, curated subset of the feature surface -- 30 cases
today). Compiles each case twice via `--emit-fir`/`--emit-flir` (the two
dumps must be byte-identical -- an IR-dump determinism check) and compares
against the golden file at `tests/snapshots/<category>/<name>.fir` /
`.flir`. This is the **one deliberate sidecar exception**: IR dumps are
large, machine-generated, and would harm readability if inlined into the
test source.

### `fuzz` kind (compiler fuzzing)

Mutates the `tests/sources/**/*.fire` corpus (character, token, line and
splice mutations, truncation, deep nesting, huge literals) and fully compiles
every mutant. Mutants are never executed. It is discovered only for
`kind:fuzz` or `--profile full`; a nightly workflow
(`.github/workflows/fuzz_nightly.yml`) runs it with a fresh seed and uploads
the failing inputs.

```bash
python tests/run.py kind:fuzz                                  # 2000 cases, fresh seed
python tests/run.py kind:fuzz --fuzz-time 600                  # time budget in seconds
python tests/run.py kind:fuzz --seed 0x1c9e --fuzz-cases 500   # reproduce
```

A failure is a traceback, an internal compiler error (anything
reported as `FSC-INT-0001`), a failure with no diagnostic, a
hang (`--fuzz-timeout`, default 30 s per compile), a process crash, a
diagnostic with an impossible location, or a second run (another process and
`PYTHONHASHSEED`) giving different diagnostics or a different binary. Each
distinct signature is reported once; `input.fire`, `minimized.fire` and
`report.txt` are written under
`build/test-work/fuzz/.../failures/<signature>/`. Case `i` of a seed is the
same input at any `--jobs`; hangs, and minimization (which has time limits),
can vary with machine speed. There is no allowlist: a known compiler bug keeps
failing the run until it is fixed.

### `python` kind (compiler-infrastructure and CLI tests)

Discovers every `tests/python/**/test_*.py`; every top-level `test_*`
callable is one test case, run in a worker process using the `pyunit`
micro-framework (`from harness import pyunit as t`; see
`tests/harness/pyunit.py` for the full API: `t.require`, `t.require_eq`,
`t.tmpdir()`, `t.run_compiler()`, `t.subtest()`, `t.params()`; there is no
`t.skip()` -- this harness has no skip capability, see CLAUDE.md).
Plain `assert` also works. Covers:

- `tests/python/parser/` -- direct (in-process) unit tests for
  `firescript/parser/` helpers that need a Parser constructed or driven
  directly. `test_parser_base.py` (comment-anchored diagnostic positions with
  exact line/column, literal-suffix inference table, token-helper EOF edge
  cases, `_looks_like_generic_constructor_call` positive and negative cases,
  `report_error` fallbacks), `test_member_visibility.py` (T-IF-02b: `private`/`protected` keyword tokens, the private default, `visibility`/`declaring_class` on members and on a derived class's copies of base members, FS-DECL-0002), `test_interface_declarations.py` (AST shape of interface/`implements`/`where`/
  modifier parsing, the new keyword tokens, FS-DECL-0034/0035 codes, an exported interface collected from a
  module, and a body-in-interface error inside an imported module), `test_declarations_coverage.py`
  (`_parse_function_definition`'s missing-name and missing-`(` rejections and
  an `owned` array parameter, none of which any `.fire` source reaches),
  `test_type_system.py` (the reachable `Cannot cast array type X to Y`
  rejection), `test_ast_node.py`
  (`ASTNode`'s None-children rejection), and `test_statements_coverage.py`
  (real-syntax cases the parser accepts but `ast_to_fir.py` cannot lower: a
  bare `arr[0];` statement, a nested `directive`, and a nested generic type
  argument -- newly-found, not-fixed bugs, see the test module docstring).
  `_helpers.py` is a shared (non-test) helper module. Contrived tests that
  forced unreachable defensive guards (monkeypatched `consume`, hand-built
  ASTNodes, blank placeholder tokens) were removed: defensive/unreachable
  lines do not need tests. `test_generic_self_reference.py` covers a
  generic class referencing itself inside its own body (a static factory
  returning the enclosing class, or a self-call like `this.isSome()` from
  another of its own methods) in a source string with *zero* import
  statements -- the sharp edge of a fix that's otherwise masked whenever the
  file happens to have an unrelated import (see `generics/generic_self_referential_static_factory.fire`).
- `tests/python/cli/` -- `firescript/main.py` invocation behavior never
  exercised by the golden/error/snapshot kinds (`-v`, `--check`, `--emit
  ast`/`asm`/`--emit-fir`, `--emit-deps`, `-o` renaming, `--dir` batch
  compilation, `--message-format json`, `-d` debug mode, import-resolution
  errors), split by area: `test_check.py`, `test_emit.py`,
  `test_dir_batch.py`, `test_output.py`, `test_diagnostics.py`,
  `test_imports.py`, `test_paths.py` (`safe_relpath` cross-drive fallback),
  `test_main_arg_errors.py` (argument-error exits, including the
  invalid-choice params test). `test_check.py`'s compile test uses whatever
  target the test run is configured for (`t.run_compiler()` adds
  `--platform/--arch` from `FIRESCRIPT_TEST_TARGET`), not necessarily the
  host default; host-default resolution is in `test_targets_resolution.py`.
  `test_main_internals.py` covers the rest of `main.py` in-process
  (not via subprocess): `_normalize_cli_path`, `setup_logging` re-entry
  (including that the json format emits JSON),
  `_compile_runtime_file`'s exception branches, the `FSC-INT-0001`
  internal-error report and exit status of every compiler stage
  (monkeypatching each stage to raise) and that an unwritable output is not
  one, `lint_text()`'s early-exit
  branches, its parser/semantic-analysis diagnostics, and its import diagnostics (unresolved/cyclic/unexported imports, parse errors in imported modules), and `main()`'s CLI-level error branches (invalid path args,
  unsupported target, output-move failure), driven by monkeypatched
  `sys.argv` and caught `SystemExit`.
  `test_compiler_pipeline.py` covers `firescript/compiler_pipeline.py`'s
  `CompilerPipeline` (the parse()-must-precede-later-stages guard clauses
  on `resolve_imports`/`preprocess`/`analyze_semantics`) in-process. `test_frontend_pipeline.py` covers
  `firescript/frontend_pipeline.py`'s import-merge and deferred-identifier
  logic in-process (real small on-disk import graphs via
  `CompilerPipeline`, plus a direct call with a hand-built resolver return
  value for the one branch -- a resolver-key mismatch on a stdlib-style
  short relative sibling import -- only reachable by editing
  `firescript/std/` itself). Note: these two call the pipeline in-process
  rather than via `t.run_compiler()` (subprocess), since subprocess runs
  don't register against this process's coverage measurement.
- `tests/python/backend/test_asm_encoding.py` -- differential + unit tests
  for the pure-Python x86-64 assembler. The differential tests (the
  `test_encode` table plus the conditional-jump/`jmp`/`call` label forms)
  compare against the `as` on `PATH` and **fail** if it is missing, rejects
  a line, or yields no bytes; the label forms compare the opcode against
  `as`'s short form since `as` relaxes branches while our assembler always
  emits rel32. The same file holds the error-path and directive unit tests
  (malformed memory operands, unsupported mnemonics/operand forms,
  `.bss`/`.data`/`.space`/`.long`/`.byte`, `.asciz` escapes, rip-relative
  label resolution). `test_assembler_unit.py` holds the few remaining
  cases it does not cover (unknown base in a base+index operand, a call to
  an undefined runtime symbol, exact `.quad`/`.long` bytes, `.align`
  emitting nothing, octal `.asciz` escapes).
- `tests/python/backend/test_flir_to_asm_errors.py` -- unit tests for
  `firescript/codegen/x86_64/flir_to_asm.py` branches impractical to reach
  through a full `.fire` compile (mutable-global `.bss` emission, f32/f64
  global encoding, the catch-all `AsmError` for an unhandled FLIR opcode,
  unsupported float/int `BinOp` operators, stack-spilled parameters beyond
  the 4th). FLIR modules are hand-built directly from `flir.ir` objects and
  handed straight to `FLIRToAsmBackend`, same construction style as
  `tests/python/flir/test_verifier_structure.py`. Also documents a known
  bug: driving the mutable-global path through actual `.fire` source
  (`runtime_state_get`/`runtime_state_set`) compiles but segfaults at
  runtime.
- `tests/python/backend/test_flir_to_asm_coverage.py::test_float_compare_handles_unordered` pins the NaN-safe float compare sequences (`comisd`/`comiss` operand swap for `<`/`<=`, parity flag for `==`/`!=`); `test_asm_encoding.py` differentially checks the `setp`/`setnp`/`and`/`or` encodings.
- `tests/python/backend/test_flir_to_asm_coverage.py` -- coverage-focused
  unit tests for `firescript/codegen/x86_64/flir_to_asm.py`, driving
  `FLIRToAsmBackend` directly against hand-built `flir.ir` modules (no
  assembler invoked): the `.asciz` escape-mapping branches, float128/f32
  module-level globals, 5th+ struct/float parameters and call arguments
  passed on the stack, the dangling-value/unhandled-opcode/unsupported-binop
  defensive `AsmError` paths, and the u64<->float and narrow-int conversion
  branches (exercised directly; the assembler-stage uint64<->float bug they
  originally worked around is fixed and covered end to end by
  `tests/sources/conversions/conversions_regression_uint64_to_float.fire`).
- `tests/python/backend/test_pe_writer.py`/`test_pe_writer_more.py` -- unit
  tests for `firescript/backend/windows/pe.py`'s `write_pe`, hand-building
  `ObjectImage`/`Reloc` instances to hit its defensive error branches
  (missing `firescript_entry` symbol, a `bss`-section symbol with no
  `.data` section, an unknown symbol section, an unsupported reloc kind)
  that a normal successful compile never reaches.
  through a full `.fire` compile (mutable-global `.bss` emission, exact
  f32/f64/int/f128 global encodings, the catch-all `AsmError` for an
  unhandled FLIR opcode, unsupported float/int `BinOp` operators,
  stack-spilled parameters beyond the 4th). FLIR modules are hand-built
  directly from `flir.ir` objects and handed straight to `FLIRToAsmBackend`,
  same construction style as `tests/python/flir/test_verifier_structure.py`.
- `tests/python/backend/test_flir_to_asm_coverage.py` -- unit tests for
  `firescript/codegen/x86_64/flir_to_asm.py`'s emitted instruction
  sequences, driving `FLIRToAsmBackend` directly against hand-built
  `flir.ir` modules (no assembler invoked): the `.asciz` escape-mapping
  table, 5th+ struct parameters and call arguments passed on the stack,
  extern float arguments, struct-by-value load/store copies, and the
  int->bool, u64<->float and narrow-int conversion sequences. (The u64->float
  sequence uses `js`/`shr`, which the in-tree assembler does not encode, so
  `uint64 as float64` currently fails at assembly -- a known bug.)
- `tests/python/backend/test_pe_writer.py` -- unit tests for
  `firescript/backend/windows/pe.py`'s `write_pe`: a smoke test that checks
  the COFF/optional header and that the entry point lands on the entry
  code, plus hand-built `ObjectImage`/`Reloc` instances that hit its
  defensive error branches (missing `firescript_entry` symbol, a
  `bss`-section symbol with no `.data` section, an unknown symbol section,
  an unsupported reloc kind). `test_pe_inspect.py` covers the harness's PE
  import reader: malformed-input errors and hand-built images with
  name-based and ordinal imports and several DLLs (checking
  `imported_dlls` really sorts).
- `tests/python/fir/` -- unit tests for `firescript/fir/`: builder
  construction (`test_builder.py`, including `BasicBlock.set_terminator`'s
  double-terminator guard), textual dump format verified against
  the spec example in `docs/internal/development/fir_spec.md`
  (`test_dump.py`, including char-literal/`Borrow`/`Copy`/`Unreachable`
  rendering, a global-constant dump, and the unsupported-operand-kind
  `TypeError` guard), the Tier-1 FIR verifier
  (`docs/internal/development/ir_verifier_spec.md`) -- structural/def-use
  rules (FIRV-S, FIRV-D) in `test_verifier_structure.py`, type/local/
  generator rules (FIRV-T, FIRV-L1-L2, FIRV-G1-G3) in
  `test_verifier_types.py`, and Tier-2 ownership dataflow rules (FIRV-O1-O7,
  FIRV-L3, FIRV-G4, FIRV-E1) in `test_verifier_ownership.py` plus
  `test_verifier_ownership_extra.py` (dataflow-merge divergent-state
  behavior, rarely hit identifier-resolution/enum-guard branches, and a
  few pure helper functions -- some cases call `verify_ownership`/
  `verify_no_shadowing`/`verify_generator_dominance`/
  `verify_enum_payload_guards` directly against a hand-built
  FIRFunction/CFG/idom, bypassing `FIRModule.validate()`'s Tier-1 pass, to
  reach a few Tier-2 branches Tier-1 would otherwise always intercept
  first). `test_ir_analysis.py` covers the shared CFG/dominance helpers in
  `firescript/ir_analysis.py` (used by both the FIR and FLIR verifiers)
  directly: `dominates()`'s missing-node and cyclic-idom-chain guards, and
  a basic `compute_dominators()` diamond shape. `test_verifier_more.py`
  is the one home for most single-corruption Tier-1 rule tests (FIRV-S6
  duplicate-name/type-def rules, FIRV-D1-D3 operand resolution including a
  single parametrized FIRV-D2 test that also asserts no other rule fires,
  and the per-instruction FIRV-T1-T12/L2/G1/G3 branches); the former
  duplicate copies of these cases in `test_verifier_structure.py`,
  `test_verifier_types.py`, `test_verifier_structural_and_method_call.py`
  and `test_verifier_types_extra.py` were removed. Also
  `test_ast_to_fir_errors.py` -- coverage-focused unit tests (each `FIRConversionError` case asserts its message) for
  `firescript/ast_to_fir.py`'s internal defensive branches and edge cases
  (malformed/edge-case AST shapes semantic analysis normally rejects
  first, or that no current parser rule can produce): every
  `FIRConversionError` site (unsupported statement/expression node shapes,
  break/continue outside a loop, enum-variant construction arity,
  match-as-expression block-arm rejection, ungated directive intrinsics,
  unsupported array methods, unresolved `super()`, etc.),
  `_expr_type`/`_fir_type` fallback branches, directive-gating,
  generic-construction type-arg inference, and
  `_seal_open_blocks`/`_synthesize_zero` edge cases. Drives
  `ASTToFIRConverter` directly with hand-built `ASTNode` trees (there is no
  builder for the AST layer), following `test_verifier_heap.py`'s "build IR
  objects by hand" pattern one layer up the pipeline. These errors carry no
  `FS-*` code for the `//~ ERROR <CODE>` compile-fail convention, so they
  can't be exercised through `tests/sources/**/*.fire`.
  `test_ast_to_fir_pipeline_errors.py` covers a different slice of the same
  file's `FIRConversionError` branches -- ones only reachable by feeding
  `ASTToFIRConverter` a real parsed/preprocessed/semantically-analyzed AST
  built from small malformed-at-the-FIR-level source snippets (driven
  directly through `compiler_pipeline.py`, since `--check` never reaches
  AST->FIR conversion), rather than a hand-built AST; it also documents
  several newly-found, not-fixed bugs (a `for-in`/`FIRV-T4` verifier crash
  for array-returning functions; `const string`/`const bool`/`const char`
  each failing to compile end-to-end for three separate, unrelated reasons
  downstream of `ast_to_fir.py`); it also pins the FIR a sized array without
  an initializer (zero-initialized array literal) and a bare `return;` in a
  non-void function (synthesized zero) lower to. Also
  `test_verifier_ownership_extra.py` -- additional gap-filling cases
  (FIRV-O6 via Move, FIRV-O4 via a doubled `borrow_mut` argument, FIRV-O7
  via a LoadVar-wrapped borrow parameter, the arg_modes/args
  length-mismatch no-cascade guard, and small pure helpers
  `_ident_text`/`_generator_identity`/`_enum_type_name`).
- `tests/python/flir/` -- unit tests for `firescript/flir/`'s verifier
  (`docs/internal/development/ir_verifier_spec.md`), FLIR modules built
  directly from `flir.ir` objects (there is no FLIRBuilder helper):
  structural rules (FLIRV-S) in `test_verifier_structure.py`, type/memory
  rules (FLIRV-T, FLIRV-M1-M3) in `test_verifier_types.py` and
  `test_verifier_checks.py` (each corrupts one thing and asserts the rule
  and message, with valid boundary twins), the gaps they leave
  (an empty block as the only violation, duplicate mutable globals,
  unresolved struct fields, T1 operand provenance, M1 base checks) in
  `test_verifier_extra.py`, and Tier-2 heap-token allocation-lifecycle
  rules (FLIRV-A1-A5, FLIRV-M4): A1/A2/A4 lifecycles, joins, loops, escapes
  and `__destroy` frees in `test_heap_verifier_checks.py`, and the A3/A5/M4
  cases it does not cover in `test_verifier_heap.py`.
  `test_ir_analysis_edges.py` covers the shared CFG/dominator/dataflow
  machinery in `firescript/ir_analysis.py` (including a subprocess test that
  builds the CFG under different `PYTHONHASHSEED` values to enforce the
  determinism rule) plus struct finalize and module-level dump lines.
  `test_ir_helpers.py` covers small standalone helpers in
  `firescript/flir/ir.py` (struct size/align without a module, `ConstF128`
  formatting, block/function guard clauses); `test_textual_dump.py` covers
  the textual dump's foreign-value rejection. Also unit tests for
  `firescript/flir/lowering.py` (FIRToFLIRLowering), driven directly via
  `fir.FIRBuilder`: `test_lowering_defensive_errors.py` (ensure_slot
  idempotence, generator frame-slot lookup, root-function scan skip rules,
  float128 `**` lowering to `fs_rt_f128_pow`, and the unsupported-operator
  `LoweringError`) and `test_lowering_type_edge_cases.py`
  (lower_type/lower_type_str/render_concrete branches for unsubstituted
  generic parameters and `GeneratorType`/`FunctionType`/
  `GenericInstanceType` shapes lowered outside their normal call sites).
  `test_owns_elements_destructor.py` (T-IF-05b-4b: the destructor of an `ArrayList<string>` emits the element-drop loop, an `ArrayList<int32>` does not; `TypeDef.decorators` was never set before),
  `test_inline_class_alloc.py` (T-IF-05b-7a allocation count: the lowered functions of `classes/inline_class_values.fire` and `nullable/nullable_class_inline.fire` that make, copy, move, pass, return, borrow and drop class values call no heap allocator, and class locals are struct slots; T-IF-05b-7b: the lowered functions of the `embedded_class_fields*.fire`, `nullable_class_field_embedded.fire` and `classes_regression_field_assign_drops_old.fire` tests that construct, copy, mutate, reassign and drop classes with class-typed fields (nested three deep, generic, inherited, nullable), including the generated `__copy_into_*` / `*__drop_in_place` helpers, call no heap allocator, and a class field is a struct field of its parent with a presence flag; T-IF-05b-7c: an array of class values allocates only its buffer (`arrays_inline_class_elements.fire`, also `__copy_arr_Counter`), `ArrayList<Counter>` allocates only on construction and growth and `get`/`set`/`removeLast`/its drop and copy allocate nothing (`arraylist_inline_class_elements.fire`), generators taking, holding and yielding class values and their consumers allocate nothing (`generators_inline_class_values.fire`), array elements are `__cell_<S>` cells (value + presence flag) and a generator frame holds a class parameter inline).
  `test_copy_lowering.py` (the generated copy helpers: a class with a string field duplicates the string, a class of primitives and `int32[]` copy bitwise, a class nested in another copies through its own helper, an array of strings duplicates each element; `_is_inline_str` per instantiation).
  `test_lowering_float128.py` -- the compile-time decimal-string -> IEEE
  binary128 literal converter (`_decimal_to_f128_bits`) cross-checked against
  `tests/support/float128_oracle.py`, an independent implementation --
  and `test_lowering_f128_decimal.py` (exact-bit inf/nan aliases, suffix
  stripping, malformed text, signed overflow/underflow, rounding carry and
  ties, `_round_half_even`; subnormal rounding that carries into the
  smallest normal number) are distinct from `tests/python/float128/`'s
  oracle tests.
- `tests/python/float128/` -- self-tests for the binary128 correctness
  oracle (`tests/support/float128_oracle.py`): hand-verified constants and
  arithmetic/comparison/parse/format checks (`test_oracle_units.py`),
  including exact round-half-even tie cases for binary rounding and decimal
  formatting, whose expectations are computed independently of the oracle's
  own helpers.
- `tests/python/harness/` -- the harness's own tests (directive parser,
  EXPECT/`//~` parsing and rewriting (directive error tests assert which
  error fires), seed derivation, matrix engine, selector matching, and `test_fuzz.py` for the fuzz kind: reproducible generation, failure classification, minimizer, discovery gating). The harness ships with its own test coverage since it
  is the arbiter of every other test.
- `tests/python/imports/test_module_resolver.py` -- direct unit tests for
  `firescript/imports.py`'s `ModuleResolver` and `build_merged_ast`:
  `_stdlib_package_for`'s package derivation, real A->B->A cycle detection
  (FS-IMP-0002; a diamond import is not a cycle), and `build_merged_ast`'s
  entry-vs-import conflict recording (including its `ValueError` fallback),
  surfaced by the frontend as FS-IMP-0005.
  `test_module_resolver_extra.py` covers the rest of `ModuleResolver`/
  `build_merged_ast` with real temp files or hand-built ASTs: default
  `import_root`, `dotted_to_path`/`path_to_dotted` fallbacks, `parse_file`
  error paths, external/relative-import rejection, mutual-recursion
  resolving guard, stdlib sibling-relative-import resolution, and
  `append_symbol_with_deps`/`append_export` dedup branches (asserting no
  spurious conflict is logged).
- `tests/python/docs/test_docs_navigation.py` -- every user-facing page under `docs/` (the reference, Getting Started, Philosophy, Glossary, Changelog) is listed in `mkdocs.yml`'s navigation (regression: the Collections page among others was never shown on the site), and every navigation entry points at an existing file. `docs/internal/` and the draft `docs/spec/` are not part of the site navigation.
- `tests/python/lsp/test_document_text.py` -- `lsp_utils.current_text`: the language server (incremental sync) gets the full workspace document, not the edited fragment, on every change (regression: diagnostics, hover and completion were computed from a single typed character), with the fallback for an untracked document.
- `tests/python/lsp/test_member_completion.py` -- `firescript/lsp/lsp_members.py`, the language
  server's member completion after `.`: receiver extraction (`member_context`), then the offered fields and
  methods for a variable of an imported class, a class imported by symbol, method-call and field-access
  chains, `this`, static vs instance members, enum variants, generic type-argument substitution
  (`ArrayList<int32>.get`), the methods of a type parameter's interface bounds (through `from`, `Self` and built-ins), methods hidden when a `where` clause does not hold (method-level and conditional conformance), the `string`/array built-in methods, and the call snippets inserted for a
  method or function (`name(${1:param})`, `name()`, none when a `(` already follows); plus the empty-list and `None`
  (not a member position) fallbacks.
- `tests/python/semantic/test_ownership_kinds.py` -- T-IF-05b-1: unit tests of the derived ownership predicates in `firescript/ownership_kind.py` (trivially copyable / needs destructor / copyable vs move-only; an enum is never trivially copyable) over primitives, `string`, nested classes, array fields, move-only fields, `unique` classes and subclasses, copy-hook classes, enums with and without move-only payloads, `generator<T>`, generic instantiations, `ArrayList<T>`, imported classes, a recursive class and an unknown type.
- `tests/python/semantic/test_class_bounds_imported.py` -- T-IF-04b: compiles a provider + entry pair and checks provider-side diagnostics for an imported bounded class (FS-TYPE-0017 for an unprovided method on a bounded `T` and a method on an unbounded `T`, FS-TYPE-0013 for a non-interface/unknown/`Union` bound, FS-TYPE-0012 for an unsatisfied bound or an unbounded enclosing parameter inside the provider) and the valid case.
- `tests/python/semantic/test_equatable_imported.py` -- T-IF-05: compiles a provider + entry pair and checks the provider-side diagnostics (`==`/`!=` on an unbounded `T` in an imported function or class method FS-TYPE-0017, `==` on a non-Equatable class FS-SEM-0014) and that a correctly bounded provider compiles.
- `tests/python/semantic/test_interface_bounds_imported.py` -- T-IF-04: compiles a provider/entry pair and checks the diagnostics (code and provider file) for an imported bounded generic function: a method not provided by a bound (FS-TYPE-0017), a method on an unbounded `T`, a bound that is a class or an unknown name (FS-TYPE-0013), `Union<...>` mixed with an interface, and a valid bound compiling.
- `tests/python/semantic/test_semantic_analyzer_internals.py` -- direct unit
  tests for `firescript/semantic_analyzer.py`'s less-common branches:
  `report_error()`'s node-less, no-`source_code` and out-of-range fallbacks,
  `_expr_is_owned_value` fallbacks (including an array return type being
  Owned), `_merge_state_pair`'s full truth table (including
  MOVED + VALID -> MAYBE_MOVED), `_definitely_terminates`'s default-False
  fallback, `_validate_match_arms`' empty-arms/enum-mismatch/unknown-enum
  branches, and the "no
  children -> return early" guards plus ELIF/ELSE recursion (observed through
  a spy on `_analyze_node`) in its dispatch.
- `tests/python/preprocessor/test_preprocessor_internals.py` -- direct unit
  tests for `firescript/preprocessor.py`'s internal helpers and
  `enable_and_insert_drops()`'s less-common branches: directive-already-
  present, `_mentions_var` (direct, nested, absent), `_is_drop_call`
  var_name matching, return-expression transfer detection through
  FUNCTION_CALL/CONSTRUCTOR_CALL borrow flags (an owned parameter transfers
  the argument, a borrowed twin leaves it marked for a post-return drop),
  implicit-declaration inference from a method call on a constructor or
  identifier receiver (asserting the inferred variable is auto-dropped), and
  a C-style for-loop with an omitted (`None`) middle clause.
- `tests/python/log_formatter/test_log_formatter_internals.py` -- direct
  unit tests for `firescript/log_formatter.py`'s two hard-to-reach branches:
  `Colors`' Windows-console VT-mode setup (module-level code that only runs
  when `sys.stdout.isatty()` is True on Windows; exercised with faked
  `isatty`/`platform.system`/`ctypes.windll` and a module reload, asserting
  the `SetConsoleMode(handle, 7)` call) and `JsonFormatter.format()`'s
  `except ImportError` fallback (forced via the `sys.modules[name] = None`
  trick).

- Decision-point and error-path unit tests added to close verifier, CLI and utility gaps:
  - `tests/python/fir/test_verifier_checks.py` -- single-corruption tests of the FIR Tier-1 verifier (generic-parameter skips FIRV-T1/T2/T5/T6/T7/T9, array-size and nullable argument assignability, StoreVar nullable assignment FIRV-L2, ArrayAlloc/ArrayCopy FIRV-T8, LoadField/StoreField/Allocate field type mismatches), each asserting the specific rule id.
  - `tests/python/fir/test_ownership_verifier_checks.py` -- Tier-2 ownership verifier: dataflow meet of differing binding sets, StoreArray consuming its value, borrow-parameter check (FIRV-O1/O7), FIRV-G4 with a generator held in a local, and FIRV-E1 enum-guard cases (matching tag accepted; another variant's tag or a non-literal comparison does not protect the payload).
  - `tests/python/flir/test_verifier_checks.py` -- single-corruption tests of FLIR Tier-1 verifier decision points with valid counterparts: jmp/br targets, slot dominance and parameter slots, FLIRV-T2 null-check and narrow-int exemptions, pointee leniency on ret/calls, M1/M2 field checks, ptradd scale, Tier-2 gating after a Tier-1 failure and violation ordering.
  - `tests/python/flir/test_heap_verifier_checks.py` -- one heap lifecycle per test: leak, double free, use after free, free of a non-heap pointer, A5 destructor totality, meet semantics at joins, escapes by store/call/return, slot re-binding.
  - `tests/python/flir/test_heap_verifier_loops.py` -- heap-lifecycle verifier across loop back-edges: a pre-loop allocation never freed (A4), freed inside the body (A1 on the next iteration), use-after-free across the back-edge, nested loops and a conditional free in a while body, with valid counterparts that must report nothing.
  - `tests/python/flir/test_ir_analysis_edges.py` -- CFG, reverse postorder and dominators on diamond/loop/unreachable/nested shapes, `dominates`/`instruction_dominates` boundaries, `forward_dataflow` fixpoint and reachability, Violation formatting, `FLIRStruct.finalize`/`field`, and textual FLIR dump of entry, externs and globals.
  - `tests/python/cli/test_warnings.py` -- a compiler warning does not fail the build, is located in the imported module it comes from, and is marked `is_warning` by `lint_text`.
  - `tests/python/cli/test_memcheck.py` -- `--memcheck` leaves a clean program's output unchanged, is opt-in (normal binaries carry none of it) and builds deterministically.
  - `tests/python/cli/test_targets_resolution.py` -- `targets.py` host platform/arch mapping for every recognized string, `UnknownHostError` for unrecognized ones, `resolve_target` defaults/explicit flags/invalid values, `is_supported`, `supported_targets_str`.
  - `tests/python/cli/test_main_arg_errors.py` -- CLI black-box tests: invalid `--emit`/`--message-format`, extra positional files, no input, `--emit obj` unsupported, unsupported-target text, `--check` skipping the target check, `--dir` with an unsupported target, a non-UTF-8 source file, a missing file, the JSON read-error log event, `-d`. Also: the source file is read as UTF-8 even when the platform default encoding is not (forced via `LC_ALL=C PYTHONUTF8=0`).
  - `tests/python/cli/test_conversion_errors.py` -- Regression: AST->FIR conversion failures (moving an owned module-level variable, `directive` inside a function, a missing intrinsic argument, replacing an array with one of another size, copying an array field whose length is not recorded) print a coded `FS-CGEN-0002` diagnostic with a line and no Python traceback; needs a full compile since `--check` accepts them.
  - `tests/python/cli/test_main_check_output_flag.py` -- Regression: `--check -o <file>` exits 0 and writes nothing (compile_file returned a bare `True` that main() tried to `shutil.move`).
  - `tests/python/errors/test_errors_subclasses.py` -- `CompileTimeError.to_log_string` caret and location rendering, subclass codes/categories/templates, unique error codes, `IRVerificationError` message assembly.
  - `tests/python/log_formatter/test_log_formatter_formats.py` -- `LogFormatter` format per log level and `JsonFormatter` diagnostic vs plain-log events.
  - `tests/python/utils/test_type_utils_classes.py` and `tests/python/utils/test_file_utils.py` -- `type_utils.py` registries and the derived `is_owned` (`test_type_utils.py`: a class of primitives, a string field, `unique`, per-instantiation generics, a nullable-used class, an enum), and `file_utils.py` index-to-line/column mapping and `get_line` including out-of-range cases.

## Test Categories

Each heading below is a directory under `tests/sources/`.

### `operators/`
- **operators_arithmetic.fire** - All arithmetic operators (+, -, *, /, %, **), compound assignment (+=, -=, etc.), increment/decrement. Includes `**` with float operands (routes through `fs_rt_pow_f64`, not the integer `fs_rt_pow_i64` path).
- **operators_boolean.fire** - Boolean operator behavior
- **operators_comparison.fire** - Equality (==, !=), relational (<, >, <=, >=) for all numeric types and strings
- **operators_logical.fire** - Logical operators (`&&`, `||`, `!`) including nested and combined conditions
- **unary_test.fire** - Unary numeric operators (-, +)
- **operators_regression_float_nan_comparisons.fire** - Regression (B01): `float64`/`float32` comparisons with a NaN operand (`==`, `!=`, `<`, `<=`, `>`, `>=`, both operand orders, NaN vs NaN, in `if` conditions) follow IEEE 754 (unordered compares are false except `!=`); plus ordered, infinity and signed-zero comparisons that must not change
- **operators_regression_float_pow_fractional.fire** - Regression (B02): float `**` with fractional exponents (`2.0 ** 0.5`, `10.0 ** 2.5`, cube roots), bit-exact and 4-ulp checks against Python `math.pow`, negative bases (integer vs fractional exponent), IEEE special values (+-0, +-inf, NaN, `0 ** 0`, `1 ** NaN`), overflow/underflow, and integer exponents unchanged
- **operators_regression_power_assign.fire** - Regression: `**=` on int32, float64 and int64, plus right-associative `**`; `**=` was lexed and documented but rejected by the parser ("Expected assignment, function call, or method call")
- **operators_logical_short_circuit.fire** - `&&`/`||` evaluate the right operand only when needed (observable via println), chained, and guarding a division by zero

### `control_flow/`
- **control_flow_if.fire** - if/else/else-if chains, nested if
- **control_flow_while.fire** - while loops, break, continue, nested while
- **control_flow_mixed_nesting.fire** - Interaction between for/if/while nested together
- **control_flow_nested_break_continue.fire** - `break`/`continue` affect only the innermost for/while loop
- **for_c_style.fire** - C-style for loop variations (including break/continue, nesting); also the header variants (was `for_header_variants.fire`)
- **for_in.fire** - For-in loop over arrays (including break/continue)
- **for_in_and_match_temporaries.fire** - `for-in` over a non-identifier collection (array literal, function-call-returning string) and `match` over a non-identifier scrutinee (function-call result), exercising `ast_to_fir.py`'s temporary-value ownership-drop paths; also a sized-array declaration with no initializer and one initialized from another array identifier (not an array literal). Documents that `char` cannot be used as a `for-in` loop-variable type (the parser's for-in header only recognizes built-in type keywords).
- **empty_statements.fire** - Empty statement forms (bare `;`, empty scope `{}`) parsing cleanly in various statement positions
- **control_flow_regression_conditional_move.fire** - An owned local moved into an outer variable on only one arm of an `if`/`else` (the other arm only borrows it): previously either leaked on the borrowing arm (FIRV-O3) or double-dropped on the moving arm (FIRV-O2) once tracking was fixed to notice it, since a single trailing drop after the whole `if`/`else` can't be correct for only one of two diverging paths.

### `generators/`
- **generators_basic.fire** - Generator functions (`fn` returning `generator<T>`), `yield`, stdlib `range`/`rangeFrom`/`rangeStep`, user-defined generators, for-in over generators
- **generators_break_continue.fire** - `break`/`continue` inside a for-in loop over a generator, and nested for-in-over-generator loops
- **generators_frame_zero_init_types.fire** - A generator with `bool`/`float128`/inline-class local variables, exercising `_zero_value`'s per-`FLIRType`-kind branches used to zero-initialize the generator's frame struct up front. Documents a newly-found bug: a *pointer*-kind generator local (`string`, a non-copyable class, or an array) currently crashes the compiler with an internal `FLIRV-T1` type-mismatch error, so this file intentionally avoids that combination.
- **generators_advanced.fire** - Early `return` from within a generator body (exhaustion before the loop condition would naturally end it), multiple `yield` points in one generator, and calling the same generator function from two separate for-in sites (exercises the FLIR lowering's "generator already lowered" guard). Also a two-parameter generator with three yield sites (multi-way resume dispatch; parameters persist across resumes), merged from the former `generators_multi_yield_sites.fire`.
- **generators_regression_nested_generator.fire** - Regression: a generator whose body loops over other generators (three levels, sequential inner loops, per-iteration inner generators with parameters, string yields, a std `range`); previously FLIRV-T5
- **generators_regression_return_from_for_in.fire** - Regression: `return` out of a for-in over a generator (previously FIRV-O3), `break` out of a nested for-in inside a generator, repeated in a loop
- **generators_regression_by_value_argument_copy.fire** - Regression: a by-value argument to a generator is copied (class with copy/drop hook counters, `move` variant, generic `T`, string, `ArrayList`, array); the caller's original is unchanged and every value is dropped exactly once (previously a bitwise duplicate / shared storage with double drops)
- **generators_inline_class_values.fire** - Generators keep class values inline (T-IF-05b-7c): a by-value class argument mutated in the frame and moved out by `yield move`, a class local in the frame, a generator consuming another one (nested frame and out value), a `&mut` class argument changed through the generator, and `enumerate` over an `ArrayList<Counter>` yielding `Pair<int32, Counter>`; drop-hook counters end at `live=0`.
- **generators_regression_stored_in_variable.fire** - Regression: a generator stored in a variable (module level, function local, nested scope) is dropped at the end of its scope (previously FIRV-O3)
- **generators_regression_break_owned_yield.fire** - Regression: `break`/`continue` out of a for-in over a generator yielding a class or string drop the current element once, and moving it out of the loop variable does not drop it again (drop/copy hook counters; previously FIRV-O3 / double drop)
- **generators_regression_reassign_by_value_parameter.fire** - Regression: reassigning a by-value string or class parameter in a generator and in a function drops the old value and the new one once each (previously FIRV-O1)
- **generators_drop_end_of_scope.fire** - Locals of a generator body are dropped at the end of their scope (a loop body's guard each iteration after resuming past `yield`, every live guard on `return` and at the end of the body)

### `enums/`
- **enum_body_formatting.fire** - Enum bodies tolerate comments, trailing commas, a line or block comment after the last variant (tag-only and payload forms; was `enum_trailing_comment.fire`) and a stray leading comma (was `enum_leading_comma.fire`); also tag-only enum declarations, an `export`ed enum, variant construction (`EnumName.Variant`), and reassignment (verifies the previously-held owned enum value is dropped without corrupting later allocations; was `enum_tag_only.fire`).
- **enum_payload_construct.fire** - Enum variants with named data payloads (e.g. `Circle(radius: float64)`), positional construction with arguments, and reassignment across variants with different payload shapes sharing the same tagged-union storage.
- **enum_owned_payload_drop.fire** - Owned payload data (a `string` field, and a class field elsewhere) is dropped correctly when the active variant goes out of scope; the destructor is tag-dispatched so only the active variant's owned fields are ever freed (never a different variant's, since payload storage is shared/overlapping). Also covers a class with an owned-enum-typed field, and 5000 construct/match/drop cycles as a leak/double-free sanity check.
- **enum_field_in_class_drop.fire** - Regression: an owned identifier (a class instance) passed as an enum variant's payload argument (`Slot.Holds(b)`) must be moved into the payload, not also auto-dropped at its own scope exit. Covers both a plain owned field (`Holder.note: Note`) and a nested owned-class-inside-enum-inside-class field (`Shelf.slot: Slot` where `Slot.Holds` carries a `Box`), verifying the payload's data survives to the point it's read via `match`.
- **enum_owned_payload_no_destructor_needed.fire** - Companion to `enum_owned_payload_drop.fire`: an owned-class payload field whose class has *no* owned fields of its own (`class_needs_destructor` is False for it), so the enum's generated destructor must free it directly via `fs_rt_free` instead of calling a nested per-class destructor.
- **enums_regression_variant_argument.fire** - A variant written directly as a constructor or method argument

### `match/`
- **match_statement_basic.fire** - Statement-form `match` over a tag-only enum with per-arm print side effects; also a `_` wildcard arm covering every remaining variant (was `match_wildcard.fire`)
- **match_payload_destructure.fire** - Payload variants destructured by declared field name, including renaming a field to a different local (`field: local`) and omitting fields a given arm doesn't need
- **match_expression_value.fire** - `match` used as a value-producing expression: as a function's `return` expression and as a variable declaration's initializer
- **match_regression_borrowed_place.fire** - Regression (double free): `match` on a field, `this.field`, array element or a field inside a generator borrows the payload (string, class, move-only class) and leaves it to its owner, also when matched repeatedly
- **match_regression_arm_results.fire** - Regression: a binding returned from an arm or used as its value is copied; a temporary or `move`d scrutinee is dropped once, also on `return` inside an arm
- **match_borrow_allows_unrelated_changes.fire** - Changes that stay legal inside an arm: other variables, read-only calls, and arms that bind nothing or only primitives
- **invalid/match/match_borrow_mutation.fire** - `FS-SEM-0001` for assigning, moving, `&mut this` calls and `&mut` arguments on a borrowed scrutinee (local, field, element)
- **invalid/match/match_borrow_global_call.fire** - `FS-SEM-0001` for calling something that may access a borrowed module-level variable (also indirectly), and for `yield`
- **invalid/match/match_move_only_binding_escapes.fire** - `FS-VAL-0001` for returning a move-only binding or making it an arm's value

### `types/`
Per-type min/max value and overflow/underflow behavior, split by numeric type:
- **types_fixed_width_numeric.fire** - Boundary values, literals and basic arithmetic for `int8`, `int16`, `int32`, `uint8`, `uint16`, `uint32`, `uint64`, `float32` and `float64` (merged from the former per-type `types_int8` ... `types_float64` files)
- **types_int64.fire** - The same for `int64`; kept apart because it carries IR snapshots
- **types_literals_typed_from_declared_type.fire** - Unsuffixed numeric literals take the type they initialize (declaration, assignment, argument, return value, `float32`/`int8`/`uint16`/`int64`, array elements incl. sized arrays), per `docs/reference/type_system.md`
- **types_deep.fire** - Deep type testing (arithmetic across all widths with arbitrary values, distinct focus from the `types_<type>.fire` min/max-boundary files above)
- **char_type.fire** - `char` type: literals (`'A'`, escape chars `'\t'` `'\n'` `'\\'`), copyability, cast to string
- **const_declarations.fire** - Top-level `const` declarations (int32/float64/float32) becoming module-level constants; also a `const float32` read via `println`, string literal escape edge cases (`\'`, trailing `\\`) that exercise the asm backend's `.asciz` escaping, and a `const float128` read back in full (16 bytes) via the global-constant rodata path (was `const_declarations_wide_types.fire`)
- **const_regression_bool_char_string.fire** - Regression: top-level `const` bool/char/string/float128 (previously a backend crash for bool/char and FLIRV-A3 for string); string consts are initialized by the entry prologue and never dropped

### `conversions/`
Split by conversion category:
- **conversions_int_float.fire** - int<->float, float-to-int truncation
- **conversions_float_precision.fire** - float32<->float64
- **conversions_in_expressions.fire** - Casts combined with arithmetic operations (including int8+int16 widening and float32 division)
- **numeric_casts.fire** - Numeric type casting (downcast-focused, distinct scenarios from the `conversions_*` files above)
- **int_float_cast_matrix.fire** - `float64`/`float32` -> `uint64` (including large values requiring the sign-bit correction dance) and `float64` -> narrow `int8`/`int16`/`uint8`/`uint16`/`uint32` (in-range values only: out-of-range float-to-int casts trap, see `runtime_traps/`). Notes two real bugs found and not worked around: `int32 as bool` (and other numeric-to-bool casts) is rejected by the frontend even though `flir/lowering.py`'s `Cvt` lowering and `flir_to_asm.py`'s `_emit_cvt` both have code for an int-to-bool target, and (now fixed, see `conversions_regression_uint64_to_float.fire`) `uint64 as float64`/`float32` used to fail to assemble ("unsupported mnemonic: js") because the backend emits a `js` instruction the self-hosted assembler didn't support.
- **int_float_cast_matrix.fire** - `float64`/`float32` -> `uint64` (including large values requiring the sign-bit correction dance) and `float64` -> narrow `int8`/`int16`/`uint8`/`uint16`/`uint32`. Notes two real bugs found and not worked around: `int32 as bool` (and other numeric-to-bool casts) is rejected by the frontend even though `flir/lowering.py`'s `Cvt` lowering and `flir_to_asm.py`'s `_emit_cvt` both have code for an int-to-bool target, and (now fixed, see `conversions_regression_uint64_to_float.fire`) `uint64 as float64`/`float32` used to fail to assemble ("unsupported mnemonic: js") because the backend emits a `js` instruction the self-hosted assembler didn't support.
- **conversions_regression_uint64_to_float.fire** - Regression: `uint64 as float64`/`float32` across 0, small values, 2^63 and the maximum, plus round-to-nearest-even tie / just-above-tie cases for both targets (values at 2^63+1024, +1025, +3072, +3073 and the float32 equivalents) that only pass when the sticky bit is kept (verified against a Python oracle and by mutation: dropping the `or rax, rcx` fails it); previously failed to assemble because the self-hosted assembler lacked `js` and `shr r64, 1`
- **conversions_string_to_numeric_all_types.fire** - `string as T` for every numeric type (int8 through uint32, float64, float128) at range extremes, with `+`, `-` and exponent forms, plus int64/uint64 maxima and float32
- **conversions_to_string_all_types.fire** - `as string` for every numeric type at its extremes, plus bool and char, positive extremes, zero, float precision, `string as string` identity, and use in concatenation
- **conversions_integer_wraparound.fire** - Narrowing truncation, sign- vs zero-extension, float-to-int truncation toward zero, in-range narrowing, value-preserving (chained) widening, and uint8->int8 wrap

### `strings/`
Split from a single `string_operations_comprehensive.fire` into per-behavior files (see "Splitting large test files" below):
- **strings_concatenation.fire** - Concatenation (literal, repeated, with a cast expression, via variables)
- **strings_escapes.fire** - Escape sequences (`\n`, `\t`, `\"`, `\\`) and raw newline/tab characters inside a literal; also every valid escape sequence in string and char literals, including the redundant `\'` in a double-quoted string (valid twin of the unknown-escape compile-fail tests; was `strings_all_escapes.fire` and the snapshot test `string_escape_edge_cases.fire`)
- **strings_comparison.fire** - `==` / `!=`
- **strings_unicode.fire** - Emoji and accented characters
- **strings_upper_lower.fire** - `.upper()` / `.lower()` ASCII case folding (mixed case, already-uppercase, empty string); implemented via `@builtin_method` in `firescript/std/internal/strings.fire`
- **strings_index_of_substring.fire** - `.indexOf()` / `.substring()`: found/not-found/empty-needle, in-range/out-of-range/reversed-range slicing; implemented via `@builtin_method` directly decorating the existing `fs_rt_str_index_of`/`fs_rt_str_slice` internal primitives
- **strings_starts_ends_with.fire** - `.startsWith()` / `.endsWith()`, including the empty-string case (every string starts/ends with `""`)
- **strings_trim.fire** - `.trim()`: leading/trailing space, tab, `\n`, `\r`; all-whitespace and empty-string inputs; interior whitespace untouched
- **strings_regression_builtin_method_on_imported_call_result.fire** - Regression: a string builtin method (`.length()`, `.upper()`) on the result of a method call on an imported class (`sb.build().length() as string`) has a resolved result type in AST->FIR conversion instead of failing lowering with "cannot convert void to string"
- **strings_replace.fire** - `.replace()`: replaces every occurrence (not just the first), no-match and empty-`old` no-ops, whole-string match
- **strings_for_in.fire** - for-in iteration over strings: bare-identifier vs. fresh-expression collection, and `break`/`continue` inside the loop
- **strings_index.fire** - `s[i]` returns a `char`: positive and negative indices, a call-result string, `uint8`/`int64` index types, and indexing in a loop and a function
- **strings_regression_char_type_without_imports.fire** - Regression: `char` annotations (field, parameter, return type, array) in a file with no imports were rejected because `char` had no type keyword
- **strings_for_in_regression_conditional_move.fire** - `for (chr: string in s)` where the loop variable is moved into an outer variable on only one arm of an `if`/`else` (the run-length-encoding accumulator pattern): previously crashed with an internal FIR verifier error (FIRV-O2, "possibly moved on some paths") because the automatic per-iteration drop of the loop variable was inserted unconditionally after the whole `if`/`else` instead of only on the arm that didn't already move it. Also covers the harder variant where the moving `if`/`else` is not the last statement of the loop body or of its branch (per-branch continuation duplication in `ast_to_fir.py`; was `strings_for_in_regression_conditional_move_mid_body.fire`) and a `break` right after the loop variable was moved (the interaction with `_drop_loop_cleanup`; was `strings_for_in_regression_conditional_move_break.fire`).
- **strings_for_in_regression_char_variable.fire** - Regression: `for (ch: char in <string>)` over a variable, a call result and a literal, with the character compared as a string; it failed with an internal FLIR verifier error (the per-character read returned `u8`, a `char` variable is `i8`)
- **strings_regression_char_comparison.fire** - Regression: `==`, `!=`, `<`, `<=`, `>`, `>=` between two `char` values (rejected as "Cannot compare types char and char"), including inside a `for (ch: char in ...)` loop and a byte above 127 sorting after ASCII (unsigned ordering)

### `arrays/`
Split from a single `array_operations_comprehensive.fire` into per-behavior files, plus pre-existing focused tests:
- **arrays_basics.fire** - Declaration, indexing, `.length()`, empty array, large array, bounds access; also int8/int64/float32/float64/string/bool element arrays (was `arrays_typed.fire`), a fixed-size array test suite of declaration, indexing, length, iteration and a string array (was `array_tests.fire`), and an array passed to a function, summed and iterated with for-in (was `arrays_function_param.fire`)
- **arrays_length_param.fire** - `.length()` / `.size()` called on a borrowed array function parameter (size not statically known at the call site, unlike a local from an array literal)
- **arrays_regression_call_result_length.fire** - Regression: an array returned from a call keeps its length (`.length()` on the bound variable and on the call result)
- **arrays_regression_call_result_negative_index.fire** - Regression: negative indexing on an array bound from a call result
- **arrays_regression_call_result_for_in.fire** - Regression: `for-in` over an array bound from a call result
- **arrays_regression_bare_index_statement.fire** - Regression: a bare `arr[0];` statement at top level and inside a function (previously "Unsupported statement node ARRAY_ACCESS")
- **array_to_string.fire** - `array as string` conversion for int32, float64, string, and empty arrays (`[a, b, c]` formatting); also regression: `println`/`print` of an array (int32/string/bool/float64, empty, via an array parameter and a generic function) prints `[a, b, c]`, same as `array as string`, previously the `[...]` placeholder (was `arrays_regression_println_array.fire`)
- **array_index_count.fire** - `.index()` / `.count()` array methods
- **array_negative_indexing.fire** - Negative index access
- **array_length_propagation.fire** - Length propagation when an unsized-array local is initialized from another array: from a runtime-length-tracked function parameter (slot metadata) and from a statically-sized array literal (const metadata). Also a move from an unsized array-literal local (formerly `arrays_move_assign_from_var.fire`) and positive-index element reassignment (formerly `arrays_mutation.fire`).
- **arrays_of_class_instances.fire** - Arrays whose element type is a user class (both inline, all-primitive classes), forcing element/index/store lowering to resolve a bare class name string through `lower_type_str`'s typedef-lookup and generic-instance branches rather than `lower_type`'s `FIRType`-object path.
- **arrays_inline_class_elements.fire** - A fixed array of class values stores its elements inline (T-IF-05b-7c): `arr[i].bump()` and a `&mut` borrow of an element change it in place, a by-value read copies, assigning an element drops the old one, copying the array (assignment, by-value argument) copies each element, a returned array, negative indexing, and every element dropped exactly once in index order (drop-hook counters, `live=0`).
- **arrays_inline_class_literal.fire** - Array literals of a class with an embedded class field (T-IF-05b-7c): a literal iterated directly and one passed by value are dropped with their elements, a local literal mutated in place through an element, and a module-level array dropped with its elements at program end.
- **arrays_inline_class_elements_imported.fire** + helper `arrays_inline_class_elements_provider.fire` - Inline class elements with an imported class: a fixed array, an `ArrayList` filled from an imported generator yielding the class, `set` and `get`, each value dropped once.
- **array_dynamic_alloc.fire** - `fs_rt_array_new<T>`/`fs_rt_array_copy<T>` (compiler intrinsics gated behind `directive enable_lowlevel_runtime;`, private to `std/collections/`): allocate a `T[]` buffer of a runtime-determined element count, write/read elements, copy into a larger buffer, for `int32` and `string` element types. The primitive `std.collections.ArrayList<T>` (`tests/sources/std/collections/`) is built on.

### `functions/`
- **functions_basic_params.fire** - No/single/multiple parameters, return values
- **functions_calling_functions.fire** - One function calling another, multi-step internal logic
- **functions_recursion.fire** - Recursive functions (factorial)
- **functions_regression_user_function_named_typeof.fire** - `typeof` is not a built-in (it is planned), so a user function with that name and two parameters is an ordinary function (regression: a legacy single-argument arity check was applied to it)
- **fibonacci.fire** - Tree-recursive fibonacci over `int64` (relocated from `performance/`); FIR/FLIR snapshots
- **functions_return_types.fire** - float/bool/string return types, and an if/else where both arms `return` (dead join block, exercising dead-block pruning). The former fall-off-the-end cases moved to `invalid/functions/missing_return_*.fire`.
- **functions_all_paths_return.fire** - Every form the all-paths-return analysis accepts: trailing return, if/else-if/else chain, `while (true)` and `for (;;)` without `break`, and a `match` statement whose arms all return (valid twin of `invalid/functions/missing_return_*.fire`)
- **functions_array_return.fire** - Array-typed function return value used in further expressions (array access)
- **functions_regression_array_literal_return.fire** - Regression: a function declared `-> int32[]`/`-> string[]` returning a fixed-size array literal (previously FIRV-T4); only positive indexing is used on the result (array length after a call is untracked).
- **functions_early_and_multiple_returns.fire** - Early return, multiple return paths
- **functions_void.fire** - Void functions with side effects
- **functions_rare_constructs.fire** - `.length()` called on an array *parameter* (size not statically known, vs. a locally-sized array) and `for-in` over a named array identifier (vs. an array literal), exercising less-common `ast_to_fir.py` array-size-lookup paths
- **functions_many_params.fire** - Functions with more than 4 parameters (int, float, and inline-struct), exercising the Windows x64 calling convention's stack-spill path for the 5th+ argument (only the first 4 are passed in registers)
- **functions.fire** - Basic function examples (multi-return-type, array param, string concat, void with multiple args — a different set of scenarios from the `functions_*` files above)
- **functions_sized_array_param.fire** - Fixed-size array parameter type (`int32[N]`), distinct from the unsized `int32[]` form
- **functions_nullable_scalar_param.fire** - A nullable *scalar* function parameter (`count: int32?`): a legitimate zero argument is distinguishable from an omitted (`null`) one via the implicit trailing has-value companion parameter `_function_params` appends. See `ast_to_fir.py`'s "Nullable scalars" section.

### `scoping/`
- **scoping_block_nesting.fire** - Global/block scope, deeply nested blocks, complex nesting across block/if/while; also declared-before-use and the same names in separate sibling scopes (was `scoping_variable_declaration_order.fire`)
- **scoping_control_flow.fire** - if/else, while, for, for-in loop scope
- **scoping_function.fire** - Function scope (parameters and locals not visible outside)
- **scoping_regression_function_global_variables.fire** - Regression: functions, methods and generators reading and writing top-level variables (scalar, owned string/array/class, nullable scalar), including reassigning an owned global in a loop (previously FIRV-L1)
- **scoping_regression_global_variables_user_main.fire** - Regression: with a user `main()`, top-level declarations (and `const` bool/char/string) are still initialized in declaration order before `main`, and visible to functions
- **scoping_regression_global_variable_types.fire** - Regression: module-level variables of by-value struct shapes (inline class, float128) and float32/char/uint64, written from a function
- **scoping_regression_global_variable_ownership.fire** - Regression: owned (class/string/array) and nullable (`int32?`, `string?`) module-level variables used from functions, including reassigning an owned global 500 times
- **scoping_regression_name_reuse_across_functions.fire** - Regression: a local in one function and a same-named parameter of another function with a different type (assigning to the parameter previously failed with a type mismatch from a stale type-checker table)

### `expressions/`
- **expression_comment_between_tokens.fire** - Regression: a comment between an operator and its operand is skipped rather than parsed as the operand.
- **expressions_function_calls.fire** - Function call expressions, nested function calls
- **operator_precedence.fire** - Operator precedence (each expression commented with the expected value, so a wrong precedence produces an obviously-wrong number)
- **expressions_constant_edges.fire** - Valid twin of the constant-expression errors: results exactly at type limits, `**` within range, and in-range / negative constant array indices

### `edge_cases/`
- **edge_cases_zero_values.fire** - Zero/empty values across types
- **edge_cases_overflow_underflow.fire** - int8/uint8 overflow, int8 underflow
- **edge_cases_loops.fire** - Zero-iteration and single-iteration loops

### `memory/`
- **memory_branching.fire** - Scope-exit drops of fixed-size array locals on if/else exit, bare-block exit and early `return` (merged from the former `memory_scopes` and `memory_early_return`); the FIR snapshot pins the drops
- **memory_loop_moves_that_are_fine.fire** - Moving a for-in loop variable inside the loop body is not a loop-carried move (guards the loop-move check against a false positive)
- **memory_regression_while_true_consume_break.fire** - Owned value moved inside `while (true)` that always exits via `break` compiles (was FIRV-O3)
- **memory_class_owned_fields.fire** - Classes with owned fields (string) use generated destructors
- **memory_constructor_move.fire** - Owned objects moved into a constructor not double-freed
- **memory_early_exit_precision.fire** - Precise drop insertion around early exits (only variables actually in scope at the exit point are dropped)
- **memory_move_no_use_after_free.fire** - Moving an owned value via declaration/assignment does not drop the moved-from variable (no use-after-free / double-drop)
- **memcheck_double_free.fire** - `--memcheck` (all run tests are built with it): a second drop of a string block exits 99, also after the allocation registry has grown
- **memcheck_raw_double_free.fire** - `--memcheck`: a second `win_heap_free` of a block exits 99
- **memcheck_poison.fire** - `--memcheck`: freed blocks read as `0xDD` and their addresses are not reused
- **memory_reassign.fire** - Memory during reassignment (int and string)
- **move_semantics_test.fire** - Move semantics
- **borrow_test.fire** - Borrowing tests
- **trivially_copyable_class.fire** - A class of only primitives is stored inline; assignment copies it
- **borrow_any_type.fire** - Borrowing works for every type (T-IF-05b-5): `&`/`&mut` of an `int32`, an array, an inline class (field and `&mut this` method), a heap class with a string field and an inline `Pair<int32, int32>`; `&mut` changes reach the caller
- **receiver_mut.fire** - `&this` / `&mut this` borrow receivers on class methods
- **move_keyword.fire** / **move_keyword_imported.fire** (+ helper **move_keyword_imported_provider.fire**) - The explicit `move x` prefix operator (T-IF-05b-3): into an initializer, a function argument, a `return`, an assignment, a constructor argument, an enum variant payload and an `if` branch, for a class with a drop hook (dropped exactly once, by the new owner), a `string`, an enum and an `int32`; the imported variant moves a `unique` class and passes it through exported functions, and also checks end-of-scope drops for an imported class (was `drop_end_of_scope_imported.fire`)
- **implicit_copy_independent.fire** - `b = a`, an initializer and a by-value argument copy (T-IF-05b-4a): mutating the copy leaves the original for a string, array, class, nested class, enum with a payload, `ArrayList` and a generic constructor argument
- **implicit_copy_drop_counts.fire** - Drop-hook counters: every copy and every original is dropped exactly once for an initializer, an assignment, by-value arguments (also nested), a generic constructor argument, `move` and a returned local
- **element_read_copies_arraylist.fire** - Regression for the T-IF-08 double free (T-IF-05b-4b): `ArrayList<Tracked>` (a hook class) `get`, `set` (drops the replaced element), `copy()`, `removeLast` and the list's own drop leave every element dropped exactly once (`live` returns to 0), and the list is intact after an element is read out by value
- **element_read_copies_field.fire** - Reading an owned field by value copies it (T-IF-05b-4b): into a local, a by-value argument, an assignment and through a getter; the object keeps its own `Tracked` and `string`, mutating the copy leaves it unchanged, drop counters balance. Also covers reading an owned array element by value (also through a borrowed array parameter and for `string` elements): each copy and every element the array owns is dropped exactly once (was `element_read_copies_array.fire`)
- **element_read_copies_enum.fire** - A `match` binding of an enum payload used by value copies it (initializer, by-value argument, building another enum, a value-producing `match`); the enum keeps its payload and every `Tracked` is dropped once
- **borrowed_projection_copies.fire** - Returning, binding, passing on or storing a field or element of a borrowed parameter is a copy and valid (it was a compile error before T-IF-05b-4b); the borrowed value is untouched
- **implicit_copy_from_borrow.fire** - A borrowed parameter can be copied into a local, a constructor argument and a field; the caller's value is untouched
- **reassign_after_move.fire** - A moved variable can be assigned again and used (plain, through a call, in a branch, in a loop, a string); the old value is not dropped twice
- **module_class_variable_inline.fire** - A module-level class variable stored in place (T-IF-05b-7d), shown by `drop` and `copy` hooks: method, `&mut` borrow and field store mutate in place (also through an embedded field), reads and returns copy, self-assignment and assignment drop the old value once, a `C?` variable set, cleared and filled by `move local`, and each variable dropped once at program end in reverse order. The allocation-count check is in `tests/python/flir/test_inline_class_alloc.py`.
- **module_class_variable_plain_regression_field_write.fire** - Regression: a field store or `&mut this` call on a plain-data module-level class variable (also nested and generic) changed a temporary copy
- **array_literal_regression_element_copy.fire** - Regression: a local, parameter, borrow, field, element, `this` or type-parameter value named in an array literal is copied, shown by `drop` counts (each value dropped exactly once); `[move x]` hands it over
- **argument_regression_by_value_copy.fire** - Regression: by-value arguments of a static method and of array `count`/`index` are copied; `this.super(...)` borrows for a `&` base parameter
- **argument_move_only_moves.fire** - A move-only value written `move x` is accepted in every by-value argument position and array literal, and dropped exactly once
- **invalid/memory/temporary_copy_warnings.fire** - `FSC-WARN-0001` (the program is valid; every annotation is a `WARNING`): a `&mut this` call or a field assignment on the copy a method returned, in a method (inherited, reported once), through a bounded type parameter and as a `match` arm; and the forms that are not reported (result used, copy kept, move-only value, function or constructor result, change made in place)
- **invalid/memory/move_only_positions.fire** / **move_only_positions_imported.fire** (+ helper **move_only_provider.fire**) - A move-only value without `move` in each by-value argument position (constructors, methods, static methods, functions, generators, enum variants, `this.super`) and array literal is `FS-VAL-0001`, same-file and imported; the same-file file also covers a move-only module-level variable as an array literal element (was `module_variable_move_only_array_element.fire`)
- **invalid/memory/move_only_generic_positions.fire** - Generic functions that copy a type parameter into an array literal, constructor, method or static method reject a move-only instantiation (`FS-VAL-0002`)
- **drop_end_of_scope.fire** / **drop_end_of_scope_main.fire** - Drops at the end of scope (T-IF-05b-6), shown by a guard's `drop` hook: reverse declaration order at the end of a block and nested blocks, an early `return` from nested blocks (after the return value is evaluated; inner then outer), `break`/`continue` dropping the iteration's guards, a guard moved out on one branch only (dropped once, at the end of the other branch), parameters after locals, reassignment dropping the old value at once, and module-level variables at program end in reverse order (top-level code; with a user `main()`, also on an early `return` from main); an owned string local is also dropped on `break`/`continue` (was `memory_break_continue_owned.fire`); the end-of-scope drops of an imported class (a class from `move_keyword_imported_provider.fire`) are covered in `move_keyword_imported.fire` (was `drop_end_of_scope_imported.fire`)
- **memory_owned_function_param.fire** - Explicit `owned` keyword on a plain (non-receiver) function parameter
- **memory_implicit_receiver_borrow.fire** - Regression: a method declared with no receiver parameter at all (found while building `std.collections.ArrayList<T>`) now correctly defaults its implicit `this` to borrowed instead of owned; the object survives repeated calls instead of being destroyed on the first one (previously affected any such method on a class with an owned field, including `Option<T>.isSome()`/`isNone()`)
- **memory_field_receiver_method_move.fire** - Regression: an owned parameter/local moved via a method call whose *receiver* is a field access (`this.field.method(x)`) -- both a non-generic field (`this.sink.take(s)`) and a generic-typed one (`this.items.add(s)`, an `ArrayList<string>` field) -- is now correctly recognized as moved, so it isn't also auto-dropped at scope exit (previously an internal FIR verifier crash, FIRV-O2). Two root causes: `semantic_analyzer.py`'s `METHOD_CALL` handling and `preprocessor.py`'s drop-insertion pass each only resolved a receiver's type for a bare-identifier receiver; and once fixed, the generic-field case needed the same "strip generic type arguments before the `method_sigs` lookup" normalization `ast_to_fir.py` already applied elsewhere. Discovered while building `@firescript/std.text.StringBuilder`.

### `classes/`
- **classes_regression_ctor_borrowed_and_owned_param.fire** - Regression: a constructor with a `&`/`&mut` borrowed regular parameter next to an `owned` one; borrowed arguments stay usable after the call (previously FIRV-O1/O2); includes an allocation-heavy loop
- **classes_smoke.fire** - Basic class smoke tests (also the import-free source used by `tests/python/cli/test_imports.py`)
- **classes_field_access.fire** - Class field access
- **classes_methods.fire** - Class methods
- **classes_deep.fire** - Deep class testing
- **classes_static_methods.fire** - Static methods
- **inheritance.fire** - Class inheritance, `super()`, multi-level (double/triple/quad) inheritance chains
- **return_class_test.fire** - Returning a class instance from a function
- **classes_nested_inline_field.fire** - A class holding an inline (by-value) struct field: whole-struct assignment/read (not just scalar sub-field access), including a method returning the nested struct by value and field-to-field struct assignment (`l.start = l.end;`). Exercises the struct-sized Load/Store codegen paths.
- **unique_and_copy_hooks.fire** - `unique` classes (with and without a `drop` hook, and a plain subclass of one) and a class with `copy` and `drop` hooks compile and run; a `drop` hook runs when its value is dropped and an explicit `d.copy()` calls the `copy` hook.
- **copy_deep_independent.fire** - `x.copy()` is a deep, independent copy: a string, an array, a class with a nested class and strings, a class with a string field and an enum with a payload (mutating the copy leaves the original unchanged).
- **copy_hook.fire** - A `copy` hook is what `x.copy()` calls and it replaces the derived copy, also when the class is a field of a copied class and for a generic class.
- **copy_imported.fire** + helper `copy_imported_provider.fire` - `x.copy()`, a `copy` hook and a `drop` hook on classes imported from another module.
- **embedded_class_fields.fire** - Embedded class fields (T-IF-05b-7b), three levels deep (`Outer { Mid { Inner } }`): a `&mut this` method on a nested field and nested field stores change the parent in place, a by-value field read copies, copying the parent copies each embedded value through its own copy (hooks log it), a move takes the fields along, and drops run each embedded value's hook exactly once (a class's hook before its fields).
- **embedded_class_fields_generic_inherited.fire** - Embedded class fields through a generic class (`Box<Item>`'s `T` field) and an inherited class field (`Labeled from Base`, set through `this.super(...)`): in-place mutation, copy, reassignment and drops.
- **embedded_class_fields_imported.fire** + helper `embedded_class_fields_provider.fire` - Embedded class fields of imported classes: nested mutation, a `C?` field set and cleared, an imported generic holder, copies and drops.
- **classes_regression_super_inline_base.fire** - Regression (`FLIRV-T4`): `this.super(...)` into an empty or primitive-only (inline) base, from inline and heap subclasses, multi-level chains, a generic subclass, nullable-used (heap) bases and subclasses, generator/array values, and base or subclass `drop` hooks running exactly once; field values are checked.
- **classes_regression_super_inline_base_imported.fire** + helper `classes_regression_super_inline_base_provider.fire` - The same for imported empty, primitive-only, inherited and drop-hook base classes.
- **classes_regression_field_assign_drops_old.fire** - Regression (T-IF-05b-7b): assigning a class-typed field drops its old value exactly once (outside and inside methods, and with `move`); a constructor's first assignment drops nothing.
- **inline_class_values.fire** - Inline class values (T-IF-05b-7a): a class with a `string` and an `ArrayList` field (copy and drop hooks) made and returned by value, borrowed `&`/`&mut`, copied, passed by value, moved, reassigned and declared in a loop, plus a hook-less class with a list field; the drop hook shows every value dropped exactly once.
- **inline_class_generic_imported.fire** - Inline values of an imported generic class (`Pair<string, int32>`) made, passed, returned, copied and moved, also through a generic function.
- **drop_hook_order.fire** - A `drop` hook runs exactly once per owned value, before the class's own fields are dropped (verified by printed order), also for a subclass (derived hook, derived fields, base hook), a by-value argument and a loop.
- **classes_inline_borrow_receiver.fire** - A method of an inline (all-primitive) class declaring the `&this` receiver.
- **class_copy_inline_and_heap.fire** - `a = b` on a class of primitives (inline, bitwise) and a class with a string field and a nested inline field (heap, deep copy): copies are independent, `&mut this` methods and nested field stores change the right value (T-IF-05b-5)
- **classes_method_nullable_param.fire** - A regular (non-constructor) instance method with a nullable parameter (`name: string?`)
- **classes_explicit_constructor_call.fire** - Explicit type-qualified constructor call `ClassName.ClassName(args)`, parsed as `TYPE_METHOD_CALL` where the resolved method is the constructor itself
- **classes_constructor_owned_borrowed_param.fire** - Constructor with `owned`/borrowed markers on regular (non-receiver) parameters, following an explicit receiver
- **classes_owned_this_constructor.fire** - Regression: `owned this` as a constructor receiver (moved back from `known_issues/` — see "Known-Failing Regression Tests" below)
- **classes_array_field.fire** - An unsized array-typed class field (`data: int32[];`): construction (via a value round-tripped through a free function's owned `int32[]` parameter/return, the only way to produce a genuinely unsized-typed array value before `fs_rt_array_new<T>` existed), field element read/write, and destructor-frees-the-buffer (the null-guarded free path, since the field is always owned) on scope exit. Precursor to `std.collections.ArrayList<T>`, which stores its backing buffer the same way.
- **classes_nullable_scalar_field.fire** - A nullable *scalar* class field (`balance: int32?;`, not `string?`/a class-typed field, which are already unambiguously null-able via their pointer's 0 value): constructor parameter, field assignment, and a `!= null`/`== null` field read all correctly distinguish "no value" from a stored zero. See `ast_to_fir.py`'s "Nullable scalars" section.
- **classes_zero_arg_constructor_bare_call.fire** - Regression: a same-file class's bare `Foo(args)` constructor call resolves against the real declared constructor (matching `new Foo(args)`), not an implicit field-order constructor, when the two differ (moved back from `known_issues/` — see "Known-Failing Regression Tests" below)
- **classes_cross_module_bare_construct_field_access.fire** / **classes_widget_helper.fire** - Regression: a raw field access on an instance constructed via bare `ClassName(args)` for a class *imported from another module* resolves correctly (moved back from `known_issues/` — see "Known-Failing Regression Tests" below)
- **classes_cross_module_bare_static_method.fire** / **classes_cross_module_helper.fire** - Regression: a bare (no explicit type arguments), type-qualified static method call on a class imported from another module (`Counter.fromDouble(5)`) resolves correctly instead of crashing AST->FIR conversion — there was previously no deferred-import parsing fallback for the bare form at all, only the `<TypeArgs>` form
- **classes_regression_method_call_chain.fire** - Regression: a call chained directly off an instance method call's result (`obj.method().other()`) on an imported class parses instead of failing with "Expected ')' after argument list"
- **visibility_public_private.fire** - Member visibility (T-IF-02b): `public`/`private`/unmarked fields, methods, a private static helper and a public constructor, used inside the declaring class (including on another instance) and via the public API from outside.
- **visibility_protected.fire** - `protected` field, method and static method used in a derived class (through `this` and a derived-typed parameter), in a grandchild, and by an inherited base method; the base class reaches its own protected members through any instance.
- **visibility_generic_class.fire** - Private and protected members of a generic class (`Cell<T>`), used inside its own methods; public API from outside.
- **visibility_import.fire** / **visibility_import_provider.fire** - The public members of an imported class are usable; its private/protected members are exercised through public methods (deriving from an imported class is not supported by the compiler yet).

### `generics/`
- **generic_class_local_argument_regression.fire** - Regression (T-IF-05b-4a): `Box<Color>(g1)` with `g1` an enum local (and a class, a string, an inferred `Box(g1)`) used to fail with an internal FIRV-O2; the argument is copied and the local stays usable
- **generic_class_inline_and_heap_instances.fire** - A generic class is inline or heap per instantiation (`Holder<int32>`, `Holder<Point>` inline, `Holder<string>` heap): copies are independent and `&mut this` methods change the receiver (T-IF-05b-5)
- **generics_basic.fire** - Basic generic functions
- **generics_regression_generic_param_composite_arg.fire** - Regression: `count<int32>(xs)` on `fn count<T>(&list: ArrayList<T>)` -- a type parameter nested in a composite parameter type was not substituted, so the argument check compared `ArrayList<T>` with `ArrayList<int32>`
- **generics_regression_array_field_other_instance.fire** - Regression: an array field indexed through another instance of a generic class (`other.cells[0]`) lost its `[]` (found in T-IF-08)
- **generics_regression_generic_return_type.fire** - Regression: a type parameter nested in a return type is substituted at the call site (`-> Cell<T>`, `-> ArrayList<Cell<T>>`, explicit and inferred type arguments, instance and static methods of a generic class, members used directly on the result)
- **generics_regression_imported_generic_return_type.fire** / **generics_return_type_helper.fire** - The same with the generic classes and function imported from another module (explicit and inferred type arguments, an imported method returning a generic class)
- **generics_regression_return_generic_class_no_imports.fire** - Regression: in a file with no imports, a generic function returning a same-file generic class is accepted instead of "Return type 'Cell' is not a declared type parameter"
- **generics_regression_zero_arg_composite_constructor.fire** - Regression: `Cell<int32>()` / `Cell<float64>()` on a same-file generic class whose declared constructor takes no arguments but which has two fields (the constructor was looked up under the composite name and compared against the field count instead)
- **generics_new_with_type_arguments.fire** - `new Box<int32>(5)` is accepted exactly like `Box<int32>(5)` (regression: "No constructor defined for type 'Box<int32>'")
- **generics_simple.fire** - Simple generic examples
- **generics_clamp.fire** - Generic clamp function
- **generics_swap.fire** - Generic swap function
- **constraint_alias_test.fire** - Constraint aliases; also nested constraints (was `nested_constraint_test.fire`)
- **generics_class_basic.fire** - Generic classes (`class Pair<T, U>`) with explicit type arguments at both declaration and construction sites
- **generics_class_inferred_construct.fire** - Generic class construction with type arguments omitted at the call site (`Pair<int32, string> p = Pair(1, "x");`), inferred from the declared variable type
- **constraint_union_syntax.fire** - `Union<A, B, ...>` constraint syntax: inline bound, alias, nested union
- **generic_function_same_type_param_modulo.fire** - Generic function reusing the same type parameter for multiple arguments (`fn<T>(a: T, b: T)` both typed `T`), exercising type-parameter unification during call inference
- **generics_array_param_inference.fire** - A generic function taking an array parameter (`&arr: T[]`) infers `T` from the argument's *element* type, not the whole array type (regression: `int32[]` used to infer `T="int32[]"` instead of `T=int32`); also exercises the implicit array-length ABI parameter across a generic call, previously skipped for generic calls entirely
- **generic_class_static_method_explicit.fire** - Regression: a `static fn` on a generic class can be called with explicit type arguments (`Box<int32>.make(5)`) — the parser previously only expected a constructor call immediately after `<TypeArgs>`, never a `.method(...)` call (moved back from `known_issues/` — see "Known-Failing Regression Tests" below); also with inferred type arguments (`Box.make(5)` for `class Box<T>`), inferred from the call's argument types since there's no receiver instance to read them from (was `generic_class_static_method_inferred.fire`)
- **generic_self_referential_static_factory.fire** - Regression: a generic class's own static factory returning an instance of the enclosing class itself (`Box<T>`), and an instance method calling another method on `this`, both parse and compile correctly; the sharper zero-import edge of this same fix is covered separately by `tests/python/parser/test_generic_self_reference.py` (see below), since this file's own `import @firescript/std.io.println;` for output happens to also exercise a different, unrelated fallback
- **generics_compound_assignment.fire** - `+= *= -= /=` on a constrained generic `T` with int32, float64 and int64
- **generics_regression_imported_class_type_arg.fire** - Regression: an imported class used as a generic type argument (`ArrayList<Match>`, `ArrayList<RegexPattern>`), in a type annotation and a constructor call, parses instead of failing with "Expected type argument in generic instantiation"
- **generics_regression_explicit_nested_constructor.fire** - Regression: explicit nested generic constructor `Pair<Pair<int32, int32>, int32>(Pair<int32, int32>(1, 2), 3)` parses and runs (the type-argument list of a call did not accept a nested generic argument)
- **strings_regression_uppercase_const_length.fire** - Regression: `TITLE.length()` on an uppercase `const` string, in a file with imports, is a string method call rather than a static call on a type named `TITLE`
- **generics_regression_nested_generic_type_argument.fire** - Regression: `Pair<Pair<int32, int32>, int32>` (heap and inline, two/three levels, built with nested constructor calls and in a loop); previously FLIRV-T4

### `identifiers/`
- **identifiers_keyword_prefix.fire** - Regression: an identifier starting with a keyword-like literal token as a prefix (`false_flag`, `true_flag`, `nullable_count`) lexes as a single `IDENTIFIER`, not the literal token (`true`/`false`/`null`) followed by a stray remainder identifier (see `firescript/lexer.py`'s `BOOLEAN_LITERAL`/`NULL_LITERAL`/`VOID_LITERAL` patterns, which were missing the trailing `\b` word boundary every other keyword pattern has)

### `imports/`
- **imported_enums.fire** - Regression (FS-13): an imported `export enum` (tag-only and data variants): construction, `match`, `==`/`equals`, `hash`, copy/move, `Set`/`HashMap`/`ArrayList`/`Option` type arguments, imported class fields, inferred and explicit generic calls, and an exported function using a private enum
- **imported_classes.fire** - Regression (FS-13): `new` on an imported class, inheriting from one (inherited methods using the module's private base class and helper), imported generic class construction and static calls, and the statement form `pick<Item>(item, item);`
- **imported_type_aliases.fire** - Imported classes and enums renamed with `as`, and reached through a whole-module import
- **imported_types_provider.fire** - Helper for the three tests above
- `invalid/imports/imported_*.fire` - Diagnostics for imported types: private enum (FS-IMP-0004; now in `export_visibility_private.fire`, was `imported_enum_private.fire`), enum used without import (FS-IMP-0006), unknown variant, wrong variant arity, non-exhaustive match, copying a move-only enum, wrong imported constructor and `this.super` arguments (`imported_class_wrong_args.fire`, which also covers the former `imported_class_super_wrong_args.fire`; helper `invalid/imports/imported_types_provider.fire`)
- **imports_multi.fire** - Multiple symbol imports (merges `math_utils` and `string_utils`)
- **imports_wildcard.fire** - Wildcard imports (`utils.*`)
- **utils.fire**, **math_utils.fire**, **string_utils.fire**, **visibility_provider.fire** - Helper modules, not standalone tests
- **imports_alias.fire** - Import aliasing (`as`) on a symbol import and on a whole-module import; calls through the symbol alias. Qualified access through a module alias (e.g. `U.helper(...)`) is still `[PLANNED]` (see `docs/reference/imports.md`), so the whole-module alias is imported but only called through its unaliased import

### `interfaces/`
Interface declarations (T-IF-02): parsed and accepted, nothing uses them yet.
- **interface_declarations.fire** - `interface` with type parameters, a `from` list, `Self`-typed prototypes and an empty body; a class with an `implements` list that conforms (every prototype, `public override`), a `public` field, all running as ordinary classes.
- **conditional_conformance.fire** - (T-IF-07) Conditional conformance (`implements Hashable where T: Hashable, U: Equatable + Hashable`), a method-level `where` before the method body, `T: A + B` joining bounds in one class-level `where` clause (was `interface_where_clauses.fire`); several `implements ... where` groups with their own bounds inside conditional methods; `equals` shared by the `Equatable` and `Hashable` groups takes the weaker condition; a `Two<float64, int32>` that compares but does not hash, instantiations where the conditional methods are never compiled, and a conditional method copying `T` not counting against a move-only type that does not meet the condition.
- **conditional_imported.fire** + helper **conditional_provider.fire** - Imported conditionally conforming classes (nested `Label<Label<Cat>>`, `Box<float64>` vs `Box<int32>`) and `Pair` of types that are not `Hashable`.
- **set_pair_equality.fire** - `Set<Pair<int32, int32>> == ...` in different insertion orders and after removals, unequal sets, `Set<Pair<string, string>>`, and owned pairs of a class with `copy`/`drop` hooks (comparisons drop nothing, every value dropped once); float pairs compare; a large hash wraps.
- **method_where.fire** - (T-IF-08) Method-level `where` on generic classes: bounds inside the body (a method with a weaker clause called from a stronger one), static methods (spelled-out and inferred type arguments), two type parameters, a clause on an interface method implied by the `implements` list, and instantiations where the conditional methods are never compiled.
- **method_where_imported.fire** + helper **method_where_provider.fire** - The same for an imported generic class, plus `ArrayList` of imported classes that are not `Equatable`.
- **interface_conformance.fire** - Conforming classes (T-IF-03): a `from` chain with a diamond (`Both from Resettable, Named`), a `&mut this` prototype, a generic interface (`Container<float64>`, and a generic class implementing `Container<T>`), `Self` replaced by the class, a class implementing two interfaces, and the methods called as ordinary calls.
- **interface_export_import.fire** + helper **interface_provider.fire** - `export interface` (with `from` and type parameters, plus a private interface and an exported class that implements the exported ones) imported by name; the importing file names an imported interface in its own `implements` and `from` lists.
- **interface_bounds.fire** - Interface bounds on a free generic function (T-IF-04): `T: Named`, `T: Greeter + Pairable` (a `from` chain and `Self`), a generic-interface bound (`T: Container<float64>`), a borrowed `&a: T` parameter, explicit and inferred type arguments, and a bounded function calling another one with its own bounded parameter; each call monomorphizes to a direct method call.
- **class_bounds.fire** - Interface bounds on a generic class (T-IF-04b): `Box<T: Named>` with a method, constructor and static method calling `T`'s method, a `from` chain, two bounds (`Greeter + Pairable`, `Self`), a generic-interface bound (`Container<float64>`), explicit and inferred type arguments (`Box<Dog>(d)`, `Box(d)`, `Box.make(d)`), a bounded class nested in another generic (`Wrapper<U: Named>`) and in `ArrayList<Box<Dog>>`, a bounded function called with a class `T`, and a bounded generic class deriving from an ordinary class.
- **class_bounds_imported.fire** + helper **class_bounds_provider.fire** - Bounded generic classes imported from another module, instantiated with explicit and inferred type arguments, on an imported class and on a class of the entry file, and nested in a generic class of the entry file.
- **interface_bounds_imported.fire** + helper **interface_bounds_provider.fire** - Bounded generic functions imported from another module (`T: Named`, `T: Shape<float64>`, `T: Shape<float64> + Scalable`), called with explicit and inferred type arguments on an imported class and on a class of the importing file that implements the imported interfaces.
- **equatable_operators.fire** - Built-in `Equatable` (T-IF-05): `==`/`!=` on a user class and on an inline (all-primitive) class call `equals` (`!=` is its negation), the operands are only borrowed, `Self` names the class in `&other: Self`.
- **equatable_bounds.fire** - `T: Equatable` on a free function and a generic class, with `==`, `!=` and `a.equals(b)`, instantiated with `int32`, `string`, `float64`, `bool`, `char`, a class, an inline class, a tag-only enum and a data enum (several instantiations of one definition in one program); concrete enum `==`.
- **hashable_hash_calls.fire** - Built-in `Hashable` (T-IF-06): `hash()` on integers, `bool`, `char`, `string`, tag-only and data enums, directly and through `T: Hashable`; equal values hash equally; a user `hash` combining large values with `std.math.wrapping`.
- **hashable_set_user_class.fire** - `Set<UserClass>` with colliding, negative user hashes: duplicates, growth, removal, `items()`; every element dropped exactly once.
- **hashable_hashmap_user_class.fire** - `HashMap<UserClass, UserClass>` with one shared hash: set, overwrite, get, remove, growth, `keys()`/`values()`; every key and value dropped exactly once.
- **hashable_enum_keys.fire** - Tag-only and data enums (string, enum and class payloads) as `Set` elements and `HashMap` keys.
- **hashable_imported.fire** + helper **hashable_provider.fire** - Imported `Hashable` class as element and key, imported `T: Hashable` class and function, `hash()` on an imported function's result.
- **equatable_regression_direct_equals.fire** - Direct `a.equals(b)` is `a == b` on every integer and float type, `bool`, `char`, `string`, tag-only and data enums (also with a move-only payload), on variables, parameters, borrows, fields, array elements and call results, as an expression and a statement (it was always `false` on numbers and an internal error on enums).
- **equals_direct_imported.fire** + helper **equals_direct_provider.fire** - Direct `equals`/`hash()` on fields and method results of an imported class and on an imported function's result.
- **equatable_imported.fire** + helper **equatable_provider.fire** - `==`/`!=` on imported heap and inline `Equatable` classes, an imported bounded function and class instantiated with them, with a class of the importing file, and with `int32`.

### `io/`
- **io_test.fire** - Input/output functions

### `runtime_traps/`
Runtime safety traps. A trap ends the program, so a trap case cannot share a run with another case, but cases share a compile: each `trap_*.fire` is a **multi-run** test (`//@ run: <case>` lines, each with `//@ run-exit-code: 101` and the `firescript runtime error: <Kind>: <detail>` text as `//@ run-stderr-contains:`). The compiled binary reads its case name from `positional_value(0, "")` and calls that case's function; the EXPECT block lists each run's stdout under a `== run N: <case> ==` header, so the output printed before the trap still has to appear. A trap case that cannot live in a function without changing what it tests (a module-level initializer, for instance) would stay in its own single-run file; none currently does.
- **trap_int16_arithmetic.fire** - Checked arithmetic traps for `int16`: `add_overflow`, `add_underflow`, `compound_add_overflow`, `sub_underflow`, `mul_overflow`, `neg_min`, `div_by_zero`, `div_min_by_minus_one`, `mod_by_zero`, `mod_min_by_minus_one`.
- **trap_int32_arithmetic.fire** - Checked arithmetic traps for `int32`, including `++`, compound `*=`/`/=` and `**` (overflow and negative exponent): `add_overflow`, `add_underflow`, `sub_underflow`, `mul_overflow`, `neg_min`, `div_by_zero`, `div_min_by_minus_one`, `mod_by_zero`, `mod_min_by_minus_one`, `compound_div_by_zero`, `compound_mul_overflow`, `increment_overflow`, `pow_negative_exponent`, `pow_overflow`.
- **trap_int64_arithmetic.fire** - Checked arithmetic traps for `int64`, including `**` overflow: `add_overflow`, `add_underflow`, `sub_underflow`, `mul_overflow`, `pow_overflow`, `neg_min`, `div_by_zero`, `div_min_by_minus_one`, `mod_by_zero`, `mod_min_by_minus_one`.
- **trap_int8_arithmetic.fire** - Checked arithmetic traps for `int8`: `add_overflow`, `add_underflow`, `sub_underflow`, `mul_overflow`, `neg_min`, `div_by_zero`, `div_min_by_minus_one`, `mod_by_zero`, `mod_min_by_minus_one`.
- **trap_uint16_arithmetic.fire** - Checked arithmetic traps for `uint16`: `add_overflow`, `sub_underflow`, `mul_overflow`, `div_by_zero`, `mod_by_zero`.
- **trap_uint32_arithmetic.fire** - Checked arithmetic traps for `uint32`: `add_overflow`, `sub_underflow`, `mul_overflow`, `div_by_zero`, `mod_by_zero`.
- **trap_uint64_arithmetic.fire** - Checked arithmetic traps for `uint64`, including `**` overflow: `add_overflow`, `sub_underflow`, `mul_overflow`, `pow_overflow`, `div_by_zero`, `mod_by_zero`.
- **trap_uint8_arithmetic.fire** - Checked arithmetic traps for `uint8`, including `--`: `add_overflow`, `decrement_underflow`, `sub_underflow`, `mul_overflow`, `div_by_zero`, `mod_by_zero`.
- **trap_float64_to_signed_int.fire** / **trap_float64_to_uint_narrow.fire** / **trap_float64_to_uint64.fire** / **trap_float_casts.fire** - Float-to-integer cast traps (`InvalidConversion`): `float64` out of range above and below for every integer target, NaN and +-infinity (`int32`, `uint8`, `uint64`), plus `float32` and `float128` sources. Runs: trap_float64_to_signed_int.fire: `int8_too_large`, `int8_too_small`, `int16_too_large`, `int16_too_small`, `int32_too_large`, `int32_too_small`, `int32_infinity`, `int32_negative_infinity`, `int32_nan`, `int64_too_large`, `int64_too_small`; trap_float64_to_uint64.fire: `uint64_infinity`, `uint64_nan`, `uint64_negative_infinity`, `uint64_too_large`, `uint64_too_small`; trap_float64_to_uint_narrow.fire: `uint8_too_large`, `uint8_too_small`, `uint16_too_large`, `uint16_too_small`, `uint32_too_large`, `uint32_too_small`, `uint8_infinity`, `uint8_nan`, `uint8_negative_infinity`; trap_float_casts.fire: `float128_to_int32_out_of_range`, `float128_to_int64_out_of_range`, `float128_to_uint64_negative`, `float32_to_int32_nan`, `float32_to_int32_out_of_range`, `float32_to_int8_out_of_range`, `float32_to_uint16_out_of_range`.
- **trap_index_bounds.fire** - Bounds traps (`IndexOutOfBounds: index N, length L`): array read/write past the end, negative index past the start, `int64`/`uint8` index types, array parameter hidden length, string elements, `ArrayList` `get`/`set`/`removeLast` past size (`arraylist_get_past_size`'s index is both the size boundary and inside spare capacity) and `s[i]` on a string. Runs: `array_int64_index`, `array_param_hidden_length`, `array_read_negative_past_start`, `array_read_past_end`, `array_string_elements`, `array_uint8_index`, `array_write_negative_past_start`, `array_write_past_end`, `arraylist_get_past_size`, `arraylist_remove_last_empty`, `arraylist_set_past_size`, `string_index_negative_out_of_bounds`, `string_index_out_of_bounds`.
- **ok_integer_boundaries.fire** - Valid boundary cases that must NOT trap (MAX, MIN, MAX - 1 + 1, `MIN / 1`, `MIN + 1` / `-1`, `-MAX`, ...) for every integer type, one function per type with a `--- <type> ---` separator.
- **ok_valid_boundaries.fire** - Float-to-integer casts exactly at or just inside the range (truncation toward zero, `-0.5 as uint8` is 0, `2^63 - 1024` as `int64`, `float128` sources) and valid array indices (first/last, `-1`..`-length`, reads and writes, several index types, array parameters, `ArrayList` within size) must NOT trap.

### `performance/`
- **stress_integer_overflow.fire** - Integer overflow behavior under repeated operations

### `special_types/`
- **float128_ops.fire** - binary128 soft-float: arithmetic (`+ - * /`, unary `-`), comparisons, and conversions (int, float64, string parse)
- **float128_regression_nan_comparisons.fire** - float128 NaN is unordered under `== != < <= > >=`; infinity and signed-zero comparisons
- **float128_regression_pow.fire** - Regression (B11): `float128 ** float128` (previously an uncaught compiler `LoweringError`): exact integer exponents incl. negative and large, fractional exponents at binary64 precision, IEEE special values, overflow/underflow
- **float128_differential_oracle.fire** - Differential test: 24 seeded random `+ - * /` cases and integer-exponent `**` cases whose expected binary128 values come from `tests/support/float128_oracle.py` (exact Fraction arithmetic); each line prints whether the soft-float runtime result is bit-identical (or within 8 ulp for two squaring cases)
- **float128_narrow_casts.fire** - float128 <-> narrower numeric types not covered by `float128_ops.fire` (which only covers float128 <-> int64/uint64/float64): int8/int16/int32 -> float128 (widened via int64), float128 -> int8/int16/int32 (narrowed via int64), and float128 <-> float32.

### `std/regex/`
- **std_regex_basic.fire** - `is_match` over literals, `.`, alternation, quantifiers (`* + ?`), groups, character classes (including ranges and negation), and `last_error` for invalid patterns; also anchor handling (`^`, `$`) in `is_match` (was `std_regex_anchors.fire`)
- **std_regex_find_at.fire** - Position-aware matching via `find_at`: plain, with `^`/`$` anchors, and lexer-style alternation (merged from the former `std_regex_find_at_anchors` and the `find_at` blocks of `std_regex_anchors`)
- **std_regex_invalid_pattern.fire** - An invalid pattern never matches through `find_first`, `replace`, `is_match`, `find_at` and `find_all` (merged from the former `std_regex_find_first_invalid_pattern` and `std_regex_replace_invalid_pattern`)
- **std_regex_regression_generic_matcher.fire** - Regression: quantifier/group/class patterns (`xy?z`, `(cd)+e`, `[b-d]+`, `x*z`) must go through the generic matcher; guards against reintroducing per-pattern hard-coded results in `is_match`
- **std_regex_shorthand_classes.fire** - Shorthand classes `\d \D \w \W \s \S` outside and inside `[...]` (including negated classes and combinations; the inside-`[...]` cases were `std_regex_shorthand_in_class.fire`)
- **std_regex_counted_quantifiers.fire** - Counted quantifiers `{n}`, `{n,}` and `{n,m}` through `is_match` (merged from the former `std_regex_counted_exact`, `_open` and `_range` tests); also counted quantifiers on groups (alternation, non-capturing, nested counts, groups that can match empty; was `std_regex_counted_group.fire`) and combined with `^`/`$` in `find_at` and `is_match` (was `std_regex_counted_with_anchors.fire`)
- **std_regex_captures_basic.fire** - `Match` accessors; also nested groups, non-participating groups, last-iteration capture of a quantified group, `(?:...)`, alternation captures (were `std_regex_captures_nested.fire`, `_noncapturing`, `_alternation`, `_quantified_group`) and greedy-versus-backtracking capture results with earlier-alternative priority (was `std_regex_captures_greedy_backtrack.fire`)
- **std_regex_find_first_basic.fire** - `find_first`: leftmost match, `start_pos`, no-match `Match`; also empty text and empty matches (was `std_regex_find_first_empty.fire`) and anchors (was `std_regex_find_first_anchors.fire`)
- **std_regex_find_all_basic.fire** - `find_all`: non-overlapping scan; also empty-match advancement, anchors and per-match captures (were `std_regex_find_all_empty_matches.fire`, `_anchors`, `_groups`)
- **std_regex_replace_basic.fire** - `replace`: plain replacement; also `$0..$9` and `$$` (was `std_regex_replace_groups.fire`) and empty matches (was `std_regex_replace_empty_matches.fire`)
- **std_regex_regexpattern_search.fire** - `RegexPattern` reuse across `is_match`/`find_at`/`find_first`/`find_all`/`replace`/`group_count`, including an invalid pattern
- **std_regex_error_misc.fire** - `last_error` messages for invalid patterns (unterminated class, unbalanced parentheses, dangling quantifier, bad counted quantifier; were `std_regex_error_unterminated_class.fire`, `_unbalanced_parens`, `_dangling_quantifier`, `_bad_counted`), plus no error for valid anchored patterns (run tests; there is no compile-time check)
- **std_regex_regression_full_backtracking.fire** - Regression: `is_match`/`find_at` must backtrack into earlier quantifiers and alternatives (`a*a`, `a|ab`)
- **std_regex_regression_escaped_dollar.fire** - Regression: a trailing `\$` is a literal dollar, not the end anchor
- **std_regex_regression_deep_text.fire** - A repeat over a ~1000-character text must not overflow the matcher's recursion (guards the small `RegexExec.run` stack frame)

### `std/fs/`
- **std_fs_basic.fire** - Basic `File`/`FileResult` usage; also `exists()` and `err_code()` on a missing file (merged from the former `std_fs_helpers.fire`)
- **std_fs_path_ops.fire** - Path manipulation operations

### `std/cli/`
- **std_cli_args_basic.fire** - Basic `std.cli.args` usage; also the no-argument fallbacks of `has_flag`, `option_value`, `positional` (merged from the former `std_cli_args_parser.fire`)
- **std_cli_args_with_argv.fire** / **std_cli_args_edge_with_argv.fire** - Argument handling with real argv input (`.args` sidecar supplies the process's own command-line tokens)

### `std/process/`
- **std_process_exit_basic.fire** - `std.process.exit(7)`: the program ends at once with exit status 7 (`//@ exit-code: 7`); output printed before the call appears, later statements never run
- **std_process_exit_nested.fire** - `exit()` called from a function called from inside a `for` loop ends the whole program, not just the calling function (exit status 3)

### `std/fcl/`
- **std_fcl_lexer.fire** - FCL (firescript config language) lexer: tokens, kinds, lexemes, positions

### `std/types/`
- **std_types_test.fire** - `std.types` `Pair`/`Option` basic usage
- **result_isok_iserr.fire** - `Result<T,E>` basic usage: `Ok`/`Err` construction via the direct constructor (`Result<T,E>(value, error)` with the unused side `null` — designed before static methods on generic classes worked, see `generics/generic_class_static_method_explicit.fire`; kept as direct construction rather than revisited, no functional need to change it) and `isOk()`/`isErr()` correctness for Owned `T`/`E`; also `Result<int32, bool>` construction and an independent copy (was `result_copy_independent.fire`), regression: `Result<T,E>` for scalar `T`/`E` distinguishes `null` from a legitimately-stored `0`/`false` across both of its nullable fields (`value: T?`, `error: E?`; was `result_null_vs_zero.fire`), and `unwrapOr(default)` on `Result<string, string>` and `Result<int32, bool>` (non-draining, like `Option`) plus the `Result<int32, string>.Ok/.Err` static factories (was `result_unwrap_or.fire`)
- **pair_copy.fire** - `Pair<T, U>` copies are independent for an inline (`Pair<int32, bool>`) and a heap (`Pair<string, int32>`) instantiation
- **option_unwrap_or.fire** - `unwrapOr(default)` on `Option<string>`, `Option<int32>` and `Option<bool>`: returns a copy or the default and leaves the Option unchanged (`isSome()` stays true); static factories; also regression: `Option<int32>`/`Option<bool>` (a primitive payload type) distinguish `null` from a legitimately-stored `0`/`false`, now that `Option`'s own `value: T?` field gets real nullable-scalar-field compiler support (see `ast_to_fir.py`'s "Nullable scalars" section) (was `option_null_vs_zero.fire`)

### `std/collections/`
- **arraylist_basic.fire** - `ArrayList<int32>` basic `add`/`removeLast`/`get`/`size`, `set()` overwriting an element by index, and enough `add()` calls (25) to force several capacity-doubling grow-and-copy cycles (merged from the former `arraylist_add_remove_last`, `arraylist_get_set` and `arraylist_growth`); also `ArrayList<string>` (an Owned element type): `add`/`removeLast`/`set` correctly transfer ownership (`removeLast` shrinks the tracked length before reading, so it never aliases a slot the destructor would also try to free); many construct/populate/drop cycles double as a leak/double-free sanity check for the `@owns_elements` destructor hook (same technique as `tests/sources/enums/enum_owned_payload_drop.fire`; was `arraylist_of_strings.fire`)
- **arraylist_copy.fire** - `list.copy()` is an independent deep copy of an `ArrayList` (own buffer with the same spare capacity, own strings for `ArrayList<string>`, and an empty list).
- **arraylist_contains.fire** - (T-IF-08) `contains` for `int32`, `string`, `float64`, enums, user classes (plain data and with owned fields), `Pair`, nested lists, through a generic function and a generic class's field; a list of a non-`Equatable` class works when `contains` is not called.
- **arraylist_equality.fire** - (T-IF-08) `==` / `!=` / `equals` on lists: different lengths and orders, spare capacity, strings, user classes, nested lists, lists of `Pair` and `Set`, a `Pair` of lists, through `T: Equatable`.
- **arraylist_compare_drops.fire** - (T-IF-08) `contains` and `==` over a class with `copy`/`drop` hooks copy and drop nothing; every value is dropped once (except the known undropped temporary of `get`).
- **arraylist_enumerate.fire** - `enumerate<T>` generator yielding `Pair<int32,T>` (index, value) pairs while iterating an `ArrayList<int32>` via `for`-in. Regression coverage for a compound-generic-type substitution bug (`Pair<int32, T>`'s nested `T` was never resolved) and a generic-generator type-argument inference gap, both fixed alongside this test — see `docs/changelog.md`'s 0.6.0 Bug Fixes.
- **hashmap_int_keys.fire** - `HashMap<int32,int32>` basic `set`/`get`/`has`/`remove`, including overwriting an existing key; 50 inserts starting from capacity 8 force several capacity-doubling rehash cycles and every key stays reachable afterward (linear-probing collisions surviving a rehash into a differently-sized table; was `hashmap_growth.fire`); also `HashMap<string,int32>` string keys (`fs_rt_hash_string`), including overwrite-by-equal-key and removal (was `hashmap_string_keys.fire`), and `.keys()`/`.values()` across growth and two removals (tombstones excluded): sizes, key/value sums, `values()[i]` matches `keys()[i]`, an empty map gives empty lists (was `hashmap_keys_values.fire`)
- **arraylist_of_arraylists.fire** - Regression: `ArrayList<ArrayList<bool>>` (failed with `unknown class ArrayList<bool>[]`): growth at both levels, replacing an element (`get()` returns a copy, so a change is stored back with `set()`), 200 build-and-drop rounds, and a nested list of strings
- **set_int_uniqueness.fire** - `Set<int32>`: `add` reports new vs duplicate, `has`/`remove`/`size`, growth with every value added twice, tombstone reuse, and `items()`; also `Set<string>`/`Set<char>`: equal strings built separately are one element, `has`/`remove` borrow their argument, `items()` copies survive changes to the set (was `set_strings_and_chars.fire`)
- **hashmap_keys_string_independent.fire** - `HashMap<string,int32>.keys()` returns independent string copies: the list stays valid after the map removes/adds keys, and both are dropped at scope end without a double free
- **arraylist_reverse.fire** - `ArrayList<T>.reverse()` in place: sizes 0 to 5 and a full buffer, reversing twice then growing, `string`, class and nested-list elements, and equal copy and drop hook counts
- **arraylist_inline_class_elements.fire** - `ArrayList<Counter>` (copy and drop hooks) stores its elements inline (T-IF-05b-7c): 9 `add`s with two growths run no copy hook, `get` copies, `set` drops the replaced element, `removeLast` copies out and drops the original, copying the list copies each element and leaves the original intact, counters end at `live=0`.
- **hashmap_values_drop_counts.fire** - `HashMap<string, Tracked>` owns its values (T-IF-05b-4b): `set` overwrite drops the old value, `get`/`values()` hand out copies, `remove` copies out and drops the original, growth moves every entry, and the map's drop drops the rest, with drop-hook counters ending at `live=0`
- **hashmap_of_owned_values.fire** - `HashMap<int32,string>` (an Owned value type): `remove()` safely transfers ownership out and tombstones the slot in the same operation, matching `ArrayList<T>.removeLast()`'s equivalent safety argument; 1000 construct/populate/remove/drop cycles with both `K` and `V` owned (`HashMap<string,string>`, leaving 2 of 3 entries live each cycle so the destructor's states-guarded sweep is exercised, not just `remove()`'s own drop) double as a leak/double-free sanity check for the `@owns_elements` destructor hook's occupancy-aware sweep

### `std/math/`
- **math_abs_min_max_clamp.fire** - std.math's exported `abs`, `min`, `max` and `clamp` across int, float and uint8, including ties and every clamp branch; also a generic call passed directly as an argument to another generic call (was `generics/generic_nested_call.fire`)

### `std/ranges/`
- **ranges_empty_and_negative.fire** - Empty and reversed ranges, negative starts, a step larger than the span, and `break` out of a range loop

### `std/text/`
- **stringbuilder_basic.fire** - `StringBuilder`: `append()` accumulates fragments, `length()` tracks total character count, `build()` joins and drains them (`length()` reads 0 afterward), empty appends, and reuse after `build()`. No zero-arg constructor -- `StringBuilder("")` starts empty; designed before bare zero-arg constructor calls worked reliably, see `classes/classes_zero_arg_constructor_bare_call.fire` (kept as-is, no functional need to change it).
- **split_basic.fire** - `split(s, delim)`: splits on every occurrence including leading/trailing/adjacent empty fields, no-match (whole string as a single element), and a multi-character delimiter; also `split` on an empty source, an empty delimiter, and delimiter-only sources (was `split_edge_cases.fire`). Returns `ArrayList<string>`, drained here with `removeLast()` (LIFO) rather than `get()`/`enumerate()`, which aren't safe for an Owned element type.

### `std/syscalls/`
- **syscall_basic.fire** - Low-level syscall intrinsics (open/read/write/close/etc.)

### `nullable/`
- **nullable_basic.fire** - Nullable variables, `== null` / `!= null` checks
- **nullable_advanced.fire** - Nullable class fields
- **nullable_regression_string_param_and_return.fire** - Regression: `string?` function/method parameters accepting `null`, a `string?` variable and a plain string, and a `-> string?` function returning a string literal (previously FIRV-T4/T5/T6).
- **nullable_class_field_embedded.fire** - A `C?` class field embedded with a presence flag (T-IF-05b-7b): null from the constructor, assigned a value, replaced and set back to null (each old value dropped once), copied with the parent only when present.
- **nullable_regression_null_field_assignment.fire** - Regression (T-IF-05b-7b): `o.s = null;` on a `string?` field, `o.c = null;` on a `C?` field and `Box(null, null)` for nullable fields of a class without a constructor (formerly FIRV-T7/T9 internal errors).
- **nullable_class_inline.fire** - A nullable class local, by-value parameter and return value (`Tag?`) with null and non-null values (presence flag + inline value, T-IF-05b-7a); `return null;` and `x = null;` for a class type (formerly an internal error); only existing values are dropped, once.
- **nullable_plain_class_everywhere.fire** - A plain-data class used as `C?` (T-IF-05b-7d), null and non-null, as a local, parameter, return value, field, value read from an array element, generator local and module-level variable and field
- **nullable_regression_null_class_drop.fire** - Regression: dropping a nullable class local or module-level variable that holds `null` (a class with a destructor, with and without a `drop` hook) is a no-op instead of a crash in the destructor
- **nullable_narrowing.fire** - Valid uses of a `T?` as `T` after a null check: true/else branches, early return, `&&`/`||` chains, `&&` right operand, field paths (`this.value`). Valid twin of `invalid/nullable/nullable_*.fire`
- **nullable_scalar_local.fire** - A nullable *scalar* local variable (`int32?`, not `string?`/a class?/an array?, which are already unambiguously null-able via 0): a nullable int32 holding the value `0` must still compare not-equal to `null`, via the compiler-tracked has-value companion binding. See `ast_to_fir.py`'s "Nullable scalars" section.
- **nullable_scalar_return.fire** - A plain function declared `-> int32?` (a nullable-scalar return type): the callee is actually compiled to return an internal `__NullableReturn<T>` struct (`ast_to_fir.py`'s "Nullable-scalar return values" section), unwrapped transparently at the call site; also confirms a side-effecting nullable-scalar-returning call is evaluated exactly once even when both its value and has-value flag are needed.

### `integration/`
Larger multi-feature programs (coding-challenge solutions used as integration-style tests, not focused unit tests):
- **hackathon8_mission1.fire** / **hackathon8_mission2.fire** - `std.io` + `std.fs` combined usage
- **run_length_encoding.fire** - Run-length-encodes a CLI argument (`std.cli.args` + `std.io` + `for`-in-`string`); the for-in-string loop variable is conditionally moved into an outer variable across an if/else-if chain, the real-world pattern behind `strings_for_in_regression_conditional_move.fire`

## Splitting large test files

Every `.fire` file costs a full compile (several CPU-seconds) regardless of its size, so closely related cases of the same feature and the same kind belong in one file, each case in its own function or clearly commented section. Keep cases in separate files only when they need different header directives, when one diagnostic would mask another (verify with `--update` that every `//~ ERROR` annotation is still emitted), when a runtime trap ends the program, when a file carries an IR snapshot, or when a helper/import layout requires it. Regression cases keep a `// regression: <name>: <what it guards>` comment so the old name stays findable. When a category needs more than one file, name them `<category>_<specific_behavior>.fire` (e.g. `arrays_iteration_for_in.fire`, `strings_escapes.fire`). Drop redundant content already covered by a sibling file in the same category and drop commented-out "not yet implemented" placeholder assertions rather than preserving them.

## Known-Failing Regression Tests

`tests/sources/known_issues/*.fire` cases are **expected to fail** under the `run` kind right now — they were added to lock in known compiler bugs before a fix lands, per CLAUDE.md's "always add a test that would have failed before the fix" rule, applied here in advance of the fix rather than alongside it. Do not "fix" them by editing the EXPECT block or deleting the case; they should start passing once the underlying bug referenced in each file's header comment is fixed, at which point re-run with `--update`, review the diff, and move the file into its normal feature category. The three prior entries (`Option`/`CopyableOption` `isSome()`/`isNone()` wrong values, and two generic-call FIR->FLIR lowering crashes) were all traced to one root cause in `ast_to_fir.py`'s `_find_method_def()`/`_expr_type()` (methods/calls on a class or function imported from another module could resolve against a stale or unsubstituted generic type instead of the concrete instantiation) and fixed; the regression tests now live at `std/types/option_issome_isnone.fire`, `std/math/math_abs_min_max_clamp.fire` (the nested generic call), and `generics/generic_method_if_condition.fire`. Three more entries were fixed since: `owned this` constructor receivers dropping `this` before the constructor's synthesized return, and aliased-import call sites never being rewritten to the original symbol name (regression tests now at `classes/classes_owned_this_constructor.fire` and `imports/imports_symbol_alias.fire`); and a generic generator function's compound yield type (e.g. `enumerate<T>`'s `generator<Pair<int32, T>>`) mis-lowering its per-yield "out" value slot -- traced to `flir/lowering.py`'s `lower_type_str` substituting a compound generic type string's *outer* type but never the type parameters nested inside it, plus generators having no type-argument inference/monomorphization at all (regression test now at `std/collections/arraylist_enumerate.fire`). Three more entries were fixed since: a same-file class's bare `Foo(args)` constructor call resolved against field order instead of the real declared constructor whenever they diverged (regression test now at `classes/classes_zero_arg_constructor_bare_call.fire`); a class imported from another module lost its type for raw field access (not method calls) after a bare-call construction (regression test now at `classes/classes_cross_module_bare_construct_field_access.fire`); and a `static fn` on a generic class couldn't be called in any form -- the parser's `Type.method(...)` special case, and its `Identifier<TypeArgs>.method(...)` counterpart, only ever recognized a *concrete* class name, never a generic template, which `TYPE_METHOD_CALL` type-checking and FIR monomorphization needed a fallback for too (regression tests now both in `generics/generic_class_static_method_explicit.fire`). As of this writing the category is empty.

This category is specifically for currently-known, not-yet-fixed bugs (expected to fail). Normal regression tests added alongside a fix (per CLAUDE.md's standard "Bug Fix Tests" workflow — a test that would have failed before the fix and passes after) go in their feature's regular category directory, not here.


## Invalid Tests

Tests in `tests/sources/invalid/<category>/` are expected to fail compilation and test error handling. Categories:

- **arrays/** - `array_errors.fire`, `array_slice_errors.fire`, `array_method_call_errors.fire` (mutation methods on fixed-size arrays, wrong arg counts/types for length/index/count, unknown array/string methods), `array_access_undefined_index_errors.fire` (indexing with an undefined-variable index reports only the undefined-variable error, not a second misleading index-type error), `array_literal_undefined_element_errors.fire` (an array literal's first element being an undefined variable reports only the undefined-variable error, not a second misleading element-type error), `array_index_assignment_target_errors.fire` (malformed index expression on an array-index assignment target), `array_size_literal_suffix.fire`. `array_errors.fire` exercises the real diagnostics (element/initializer/assignment types and sizes: declared size vs initializer element count, arrays of different declared sizes, mixed element types in a literal, a wrongly typed element assignment, a missing expression after an element assignment; formerly `array_element_assignment_missing_expr.fire`, `array_literal_mixed_types.fire`, `array_element_assignment_type.fire`, `array_initializer_size_mismatch.fire`, `array_assignment_size_mismatch.fire`). Constant index out of range (FS-SEM-0020): `array_constant_index_out_of_range.fire` (also negative indices, formerly `array_constant_negative_index_out_of_range.fire`), `array_constant_index_assignment_out_of_range.fire`. `arrays_regression_empty_literal_argument.fire` is listed under "Compiler crash regressions" below.
- **borrow/** - `move x` (T-IF-05b-3): `move_operand_errors.fire` (FS-VAL-0004 for a field, array element, call result and parenthesized operand), `move_semantic_errors.fire` (a module-level variable and a borrowed parameter as operand FS-VAL-0004, `move` into a borrowed parameter, use after `move`), `move_undefined_error.fire` (undefined operand), `move_in_loop_error.fire` (loop-carried move); the built-in drop is not user-callable: `drop_builtin_errors.fire` / `drop_builtin_errors_imported.fire` (`__drop(x)` FS-VAL-0014) and `drop_plain_name_error.fire` / `drop_plain_name_error_imported.fire` (`drop(x)` is an undefined function). Earlier: `borrow_alias_escape_errors.fire`, `borrow_escape_projection_errors.fire` (returning a borrowed string or array; a field or element of a borrow is a copy and valid since T-IF-05b-4b, see `memory/borrowed_projection_copies.fire`; the former `borrow_alias_escape_errors.fire` moved there), `borrow_move_errors.fire`, `constructor_borrow_move_errors.fire`, `constructor_move_errors.fire`, `for_in_move_errors.fire`, `loop_move_errors.fire`, `method_move_errors.fire`. Added `borrow_stored_in_field.fire`, `borrow_mutated_through_parameter.fire` (write/reassignment through a `&` parameter), `borrow_mutating_method_on_borrowed_receiver.fire` (`&mut this` method on a read-only borrow); a variable moved inside a `while` or `for` loop body is now covered by `loop_move_errors.fire`, formerly `move_inside_while_loop.fire`/`move_inside_for_loop.fire`; a move inside an `if` branch with a non-constant condition by `use_after_move_keyword.fire`, formerly `branch_move_errors.fire`); `loop_move_errors.fire`/`for_in_move_errors.fire` now also demand the in-loop move itself, `use_after_move_imported_generic_class.fire` (regression: an `ArrayList<int32>` moved into a function and used afterwards is a use-after-move error, not an internal FIR verifier error) Implicit copy (T-IF-05b-4a): the use-after-move tests (`use_after_move_keyword.fire`, `loop_move_errors.fire`, `for_in_move_errors.fire`, `method_move_errors.fire`, `constructor_move_errors.fire`, `move_in_loop_error.fire`, `use_after_move_imported_generic_class.fire`) now move with `move` and expect FS-VAL-0003 (they relied on the old implicit move); `borrow_move_errors.fire`, `borrow_stored_in_field.fire` and `constructor_borrow_move_errors.fire` use `move` of a borrowed parameter (FS-VAL-0004), since copying a borrow is now valid.
- **classes/** - Recursive classes (T-IF-05b-7a): `recursive_class_errors.fire` (a class containing itself directly, through a nullable field, another class, `Option<C>`, a generic class's field or its base class is FS-DECL-0053; an array or `ArrayList` of itself is fine), `recursive_class_imported.fire` + helper `recursive_class_provider.fire` (the same for an imported class, reported at the provider's line). Removed modifier (T-IF-05b-5): `copyable_removed.fire` (writing the removed `copyable` modifier, also with `unique`, is FS-PARSE-0012 with a message saying every class is copyable unless `unique` or holding a move-only value). Reading a field, element or payload by value (T-IF-05b-4b): `copy_read_move_only.fire` + `copy_read_move_only_imported.fire` (a move-only field, array element or `match` binding in an initializer, assignment, by-value argument or return: FS-VAL-0001, same file and imported). Explicit copy (T-IF-05b-2): `copy_move_only.fire` (`x.copy()` on a `unique` class, a class holding one, a subclass of one, an array of one and an enum with one as payload: FS-VAL-0001), `copy_move_only_imported.fire` + helper `copy_move_only_provider.fire` (the same for imported classes), `copy_unrecorded_length.fire` (a class with a plain array field, FS-SEM-0001). Hooks and `unique` (T-IF-05b-1): `hook_declaration_errors.fire` (wrong `copy`/`drop` signature FS-VAL-0016/0015, visibility on a hook FS-DECL-0005, `unique` on an interface or enum FS-DECL-0003), `hook_rule_errors.fire` (drop hook without `unique` or a copy hook FS-VAL-0011, `unique` or inherited-`unique` with a copy hook FS-VAL-0012, calling a drop hook FS-VAL-0014), `hook_errors_imported.fire` + helper `hook_rule_errors_provider.fire` and `hook_declaration_errors_imported.fire` + helper `hook_declaration_errors_provider.fire` (the same rules for imported classes; a violation inside an imported class is reported at its own line in the provider, so the importer's annotation sits on the same line number, which the harness matches by line only), `unique_reserved.fire`. `class_errors.fire`, `receiver_readonly_mutation_errors.fire` (also mutation through `&this`, formerly `receiver_mutate_through_shared.fire`), `receiver_missing_method.fire`, `receiver_missing_constructor.fire`, `receiver_plain_this_method.fire` (plain `this` and consuming `owned this` receivers on ordinary methods; the latter formerly `receiver_owned_method.fire`), `receiver_assign_this.fire` (explicit-receiver rule, one diagnostic each), `super_call_errors.fire` (`this.super(...)` with no base class, outside a constructor, and wrong arg count/type), `constructor_and_type_method_call_errors.fire` (`new` constructor arg count/type mismatches and an unknown type in a `new` declaration, unknown `Type.method(...)`, instance method called in type-call form, static method arg count/type mismatches; also the former `class_new_constructor_errors.fire`, `class_static_method_errors.fire` and `new_wrong_constructor_argument_type.fire`), `type_method_call_constructor_form.fire`, `field_access_errors.fire` (unknown field on a class type, field access on a non-class type), `constructor_param_syntax_errors.fire` (malformed constructor parameter lists, including the static-constructor-with-receiver double error), `class_def_syntax_errors.fire`, `class_method_syntax_errors.fire`, `new_constructor_syntax_errors.fire`, `class_method_duplicate_param.fire`, `constructor_call_arg_errors.fire`, `field_access_missing_identifier.fire`, `instance_method_arg_errors.fire`, `unknown_instance_method.fire`. Visibility (T-IF-02b, FS-DECL-0004 / FS-DECL-0002): `visibility_private_access.fire` (private/unmarked field read and write, method, static method, constructor, and a function taking the class), `visibility_inheritance.fire` (a base's private member in a derived class; protected through a base-typed expression, and protected from outside), `visibility_generic_access.fire` (private/protected members of a generic class and a field chain), `visibility_imported_access.fire` + helper `visibility_imported_provider.fire` (the same violations against an imported class, an imported private constructor and an imported generic class), `visibility_multiple_modifiers.fire` (FS-DECL-0002). Added `class_name_shadowed_by_variable.fire`, `class_unknown_base.fire`, `class_unknown_base_with_import.fire`, `class_cyclic_inheritance.fire`; `class_errors.fire` was rewritten for the current syntax and diagnostics and also covers a duplicate class definition, a duplicate field, a field type mismatch and a method return type mismatch (formerly `class_duplicate_definition.fire`, `class_duplicate_field.fire`, `field_assignment_type_mismatch.fire`, `method_return_type_mismatch.fire`) Implicit copy (T-IF-05b-4a): `copy_implicit_move_only.fire` and `copy_implicit_move_only_imported.fire` (a move-only value in an initializer, assignment, by-value argument, field assignment, returned global or field: FS-VAL-0001) and `use_after_move_keyword_imported.fire` (FS-VAL-0003 for an imported class).
- **control_flow/** - `control_flow_invalid.fire` (`break`/`continue` outside a loop, also at module level with one diagnostic each and no extra "expected semicolon" error, and non-bool `if`/`while` conditions; the module-level case was `top_level_break_continue.fire`), `for_in_extra_tokens.fire`, `unterminated_if_body.fire` (now also reports FS-PARSE-0015 for the absent braced body). Braceless bodies are rejected with FS-PARSE-0015: `braceless_if_else.fire` (if and else), `braceless_while.fire`, `braceless_for.fire`, `for_in_braceless_body.fire`; a braceless `if` whose body is absent at end of file is covered by `unterminated_if_body.fire` (was `braceless_if_at_eof.fire`). Added `for_in_non_iterable.fire` (`for ... in` over a non-iterable; formerly a known issue)
- **declarations/** - `const_missing_type.fire` (a `const` declaration missing its type token), `builtin_method_decorator_outside_std_internal.fire` (`@builtin_method` is restricted to `firescript/std/internal/`; a user source file declaring one is rejected at parse time)
- **control_flow/** - `control_flow_invalid.fire` (`break`/`continue` outside a loop, also at module level with one diagnostic each and no extra "expected semicolon" error, and non-bool `if`/`while` conditions; the module-level case was `top_level_break_continue.fire`), `for_in_extra_tokens.fire`, `unterminated_if_body.fire`. Added `for_in_non_iterable.fire` (`for ... in` over a non-iterable; formerly a known issue)
- **declarations/** - `const_reassign.fire` (plain, compound, `++`/`--` assignment to module-level and local `const` bindings is rejected), `const_missing_type.fire` (a `const` declaration missing its type token), `builtin_method_decorator_outside_std_internal.fire` (`@builtin_method` is restricted to `firescript/std/internal/`; a user source file declaring one is rejected at parse time)
- **enums/** - `enum_generic_unsupported.fire` (generic enums `enum Foo<T>` are rejected with a clear, intentional "not yet supported" error rather than a confusing parse failure), `enum_variant_arity_mismatch.fire` (constructing a payload variant with too many/too few arguments is rejected with a clear arity-mismatch error), `enum_construct_move_errors.fire` (regression: passing an owned identifier as an enum variant's payload argument moves it, so using that identifier afterward is a use-after-move error, same as passing it to a function/constructor/method call), `enum_body_syntax_errors.fire` (malformed enum variant declarations)
- **expressions/** - `cast_to_non_type_token.fire`, `compound_assignment_missing_rhs.fire`, `expression_at_eof.fire` (missing initializer expression at true EOF), `implicit_assign_undefined_receiver.fire`, `implicit_assign_undefined_rhs.fire`, `postfix_cast_after_broken_paren.fire`
- **functions/** - `function_errors.fire`, `reserved_name_typeof_arg_count.fire`
- **generics/** - `generics_imported_return_type_mismatch.fire` + helper `generics_return_type_provider.fire` (a call into another module is checked against the declared type: explicit/inferred type arguments, a non-generic function, an imported method), `generics_errors.fire` (also an explicit type argument that violates an inline union-of-types constraint, and a substituted generic return type that is still checked against the declared type; formerly `generic_constraint_violation_errors.fire` and `generics_return_type_arg_mismatch.fire`), `generic_declaration_errors.fire`, `generic_class_field_access_unknown.fire` (unknown field access inside a generic class template's own method body, before any concrete instantiation; also the former `generic_class_template_field_errors.fire`), `generic_func_empty_type_args.fire`, `new_constructor_empty_type_args.fire`, `generic_class_type_arg_errors.fire` (malformed or unclosed type-argument lists in a generic class instantiation, including nested ones), `generic_function_inference_errors.fire`, `constraint_syntax_errors.fire` (`|`, `&`, `Intersection<...>` and unknown names in constraints) Interface bounds (T-IF-04): `interface_bound_errors.fire` (FS-TYPE-0012 for a type argument that does not implement a bound, explicit/inferred, through `from`, with a generic interface's type arguments, a primitive, and a bounded parameter passed on to a stricter function; FS-TYPE-0017 for an unprovided method on a bounded and on an unbounded `T`; wrong argument type/count and result type of a bound method), `interface_bound_mixed_errors.fire` (FS-TYPE-0013, interface list mixed with `Union<...>`, a built-in type or a constraint alias), `interface_bound_imported.fire` + helper `interface_bound_provider.fire` (FS-TYPE-0012 against imported bounded functions). Declaration-side errors inside an *imported* function are covered by `tests/python/semantic/test_interface_bounds_imported.py`. Interface bounds on classes (T-IF-04b): `class_bound_errors.fire` (FS-TYPE-0012 at every kind of use: declared variable/field/parameter/return types, explicit and inferred constructor and static calls, nested instances, an enclosing parameter without the bound, through a generic-interface and `from` bound; FS-TYPE-0017 for an unprovided method on a bounded `T` and any method on an unbounded class `T`), `class_bound_declaration_errors.fire` (FS-TYPE-0013 for a class, unknown or later-declared name as a bound; wrong type-argument count; the same bound checks on a function type parameter were `interface_bound_declaration_errors.fire`), `class_bound_syntax_errors.fire` (FS-TYPE-0013 for a built-in type, `Union<...>` or a constraint alias on a class parameter), `class_bound_imported.fire` + helper `class_bound_provider.fire` (the same use-site errors against imported bounded classes); provider-side errors in `tests/python/semantic/test_class_bounds_imported.py`. `copy_read_generic_element.fire` + `copy_read_generic_element_imported.fire` (+ helper `copy_read_generic_provider.fire`) (T-IF-05b-4b: a generic class or function that reads a field or element of its type parameter by value, and std `ArrayList<T>`, instantiated with a move-only type: FS-VAL-0002; same file and imported); `copy_read_generic_element.fire` also covers (T-IF-05b-4a) a generic class or function that copies its type parameter instantiated with a move-only type, spelled out, inferred, and for a function: FS-VAL-0002 (was `copy_move_only_instantiation.fire`).
- **imports/** - `import_module_not_found.fire` (FS-IMP-0001), `import_symbol_not_found.fire` (FS-IMP-0003), `export_visibility_private.fire` (importing a non-exported symbol, a private value or enum, FS-IMP-0004), `import_cycle_a.fire` + helper `import_cycle_b_provider.fire` (FS-IMP-0002), `import_symbol_conflict_entry.fire` / `import_symbol_conflict_modules.fire` + helper `conflict_provider.fire` (FS-IMP-0005), `visibility_provider.fire` (helper, not a standalone test), `deferred_generic_call_empty_type_args.fire`/`deferred_generic_call_errors.fire`, `deferred_method_not_found.fire` (regression: a method an imported class lacks, `xs.length()` on an `ArrayList`, is FS-SEM-0012 instead of an internal FIR verifier error), `unknown_type_never_imported.fire` (a type whose module is never imported from is FS-IMP-0006 with the std import to add, or `Unknown type`), `unimported_symbol_used.fire` (FS-IMP-0006: `HashMap` / `FileResult` used after importing only `ArrayList` / `File`), `deferred_static_call_on_instance_method.fire` (regression: an imported class's instance method called through the type name, `FileResult.result_status()`, is a clean diagnostic instead of an internal FIR verifier error), `deferred_binary_operand_type_mismatch.fire` (regression: `string + int32` / `int32 && bool` with an operand that is a method call on an imported class is a clean diagnostic instead of an internal FIR verifier error), `import_trailing_dot_eof.fire` (dotted import path ending right at EOF after the trailing `.`), `import_inside_function.fire` (import statement nested inside a function body)
- **interfaces/** - Interface and class-header legality (T-IF-02) and conformance (T-IF-03: `conformance_errors.fire` and `conformance_errors_imported.fire` + helper `conformance_errors_provider.fire` cover FS-DECL-0030/0025/0024/0023/0008/0036 for a missing method, wrong receiver, parameter, return type, `Self` and type-argument substitution, missing and stray `override`, non-public implementation, and a class/enum named in `implements` or `from`, same-file and imported; `conformance_private_interface.fire` and `conformance_private_interface_imported.fire` + helper `conformance_private_interface_provider.fire` cover an exported class naming a non-exported interface; `interface_declaration_errors.fire` and `interface_self_as_type_imported.fire` + helper `interface_self_as_type_provider.fire` cover FS-DECL-0037. A violation inside an *imported* class is reported at that class in its own file, which the harness cannot annotate). `interface_declaration_errors.fire` (declaration rules checked after parsing, one section each: FS-DECL-0035 for a field, `static` method or constructor in an interface, FS-DECL-0034 for an interface method body (skipped without cascades), an interface vs class/interface of the same name, a `where` bound on a non-type-parameter at class and method level, an interface used as a type, `Self` as a parameter or return type; formerly `interface_members.fire`, `interface_method_body.fire`, `interface_name_conflicts.fire`, `implements_where_errors.fire`, `interface_as_type.fire`, `interface_self_as_type.fire`), `interface_parse_errors.fire` (syntax errors, one section each: a non-`fn` member, a missing `->` return type, a missing `;`, an interface with no name, `implements` with no name, a `where` entry without `:`; formerly `interface_bad_member.fire`, `interface_missing_return_type.fire`, `interface_missing_semicolon.fire`, `interface_declaration_syntax_errors.fire`, `implements_missing_name.fire`, `where_clause_missing_colon.fire`), `interface_syntax_errors.fire` (parse-level rules: an interface naming itself in `from` or called `Self`, a missing receiver, `public`/`override` on an interface method, a duplicate prototype, a duplicate `public`/`static`/`override` or `override` on a field, a class-level `where` without `implements`, a `where` on a constructor or hook; formerly `interface_header_errors.fire`, `interface_member_rules.fire`, `class_modifier_errors.fire`, `conditional_where_without_implements.fire`, `method_where_placement.fire`), `interface_imported_as_type.fire` + helper `interface_imported_as_type_provider.fire` (an imported interface is not yet a type; a diagnostic, not an internal error), `reserved_names.fire` (new reserved words and `Self` as class/type-parameter names). An invalid declaration inside an *imported* module is covered by `tests/python/parser/test_interface_declarations.py` (the harness cannot annotate another file's diagnostic). `Equatable` (T-IF-05): `equatable_errors.fire` and `equatable_errors_imported.fire` + helper `equatable_errors_provider.fire` (`==`/`!=` on a class that is not Equatable FS-SEM-0014, `==` on an unbounded `T` in a function and a class FS-TYPE-0017, `T: Equatable` unmet by a class and by an array FS-TYPE-0012, same-file and imported), `equatable_collections_errors.fire` (`Set`/`HashMap` need an Equatable key; an enclosing generic must declare the bound), `equatable_reserved.fire` (the name is reserved and not a type), `equatable_errors.fire` also covers an enum with a non-Equatable payload and `implements Equatable` without `equals` (formerly `equatable_value_errors.fire`). `Hashable` (T-IF-06): `equatable_collections_errors.fire` also covers (class, `Equatable`-only class, float, float-payload enum as key/element, and `hash()` on a float, array and such an enum, FS-TYPE-0012; a `unique` element, FS-VAL-0002; formerly `hashable_errors.fire` and `hashable_move_only.fire`), `hashable_errors_imported.fire` + helper `hashable_errors_provider.fire` (the same with the class and generics imported); the reserved-name check formerly in `hashable_reserved.fire` is covered by `equatable_reserved.fire` (both names go through the same built-in interface reservation). Direct `equals` calls: `equals_direct_errors.fire` (array and non-Equatable enum receiver FS-TYPE-0012, wrong argument type or count, out-of-range literal, missing methods on primitives and enums FS-SEM-0012, `copy`/`hash` with arguments), `equals_class_errors.fire` (the same kinds found while parsing: a class without `equals`, the `bool` result used as `int32`), `equals_direct_errors_imported.fire` + helper `equals_direct_errors_provider.fire` (argument checks and a missing method on imported values). Conditional conformance (T-IF-07): `conditional_errors.fire` and `conditional_errors_imported.fire` + helper `conditional_errors_provider.fire` (calling a conditional method, `==`, and a `Set` of pairs on instantiations that do not meet the `where` clause, FS-TYPE-0012/FS-SEM-0014; FS-VAL-0002 when the condition holds and the method copies a move-only `T`), `conditional_declaration_errors.fire` (a method required under unrelated conditions, an unknown bound, and the method-level `where` declaration errors formerly in `method_where_declaration_errors.fire`; the class-level `where` without `implements`, FS-PARSE-0012, is in `interface_syntax_errors.fire`). Method-level `where` (T-IF-08): `method_where_errors.fire` and `method_where_errors_imported.fire` + helper `method_where_errors_provider.fire` (instance and static conditional calls, `contains` on a list of a non-Equatable class, through an unbounded generic function and from a method without the bound, `==` on such lists, FS-TYPE-0012/FS-SEM-0014, and a body using more than its clause, FS-TYPE-0017), the declaration errors (unknown bound; a clause on an interface method that the `implements` list does not imply, FS-SEM-0010) are in `conditional_declaration_errors.fire` and the placement error (constructor and `drop` hook, FS-PARSE-0012) in `interface_syntax_errors.fire`.
- **literals/** - `literal_errors.fire`
- **match/** - `match_pattern_errors.fire` (pattern problems, one section each: missing variant arms and no `_` wildcard, the same variant matched twice, a pattern referencing a variant that doesn't exist on the enum, a pattern binding a field name the variant doesn't declare, the same payload field bound twice in one pattern; formerly `match_non_exhaustive.fire`, `match_duplicate_variant.fire`, `match_unknown_variant.fire`, `match_unknown_payload_field.fire`, `match_duplicate_field_binding.fire`), `match_wildcard_not_last.fire` (arms after a wildcard `_` are unreachable), `match_syntax_errors.fire` (malformed match expression syntax), `match_missing_scrutinee.fire`, `match_pattern_bad_binding.fire`, `match_pattern_missing_variant.fire`
- **nullable/** - `nullable_errors.fire`
- **operators/** - `operator_errors.fire`, `logical_and_increment_errors.fire`, `increment_on_non_variable.fire` (postfix `++`/`--` on a method-call result or array element is a clear 'can only be applied to a variable' error, not "Variable 'get' not defined"), `compound_assignment_type_errors.fire` (compound assignment with mismatched types, `%=` on a float, `-=` on a string, an array target, an undefined target)
- **expressions/** - `cast_to_non_type_token.fire`, `compound_assignment_missing_rhs.fire`, `expression_at_eof.fire` (missing initializer expression at true EOF; also produces a parse-level "unexpected token" alongside the higher-level "expected expression" diagnostic), `implicit_assign_undefined_receiver.fire`, `implicit_assign_undefined_rhs.fire`, `postfix_cast_after_broken_paren.fire` Constant-expression errors: `constant_overflow.fire` (FS-SEM-0019: `int8`/`int32` addition, multiplication, negating the minimum, `**`, unsigned underflow and a nested expression; the cases of the former `constant_overflow_int8_add.fire`, `_int32_add`, `_int8_mul`, `_negate_min`, `_power`, `_unsigned_underflow` and `_nested`), `constant_division_by_zero.fire` (FS-SEM-0021, also the compound-assignment form formerly `constant_compound_division_by_zero.fire`).
- **functions/** - `function_errors.fire` (argument count/type, undefined function, calling a variable, duplicate function, return type mismatches), `call_non_function_variable.fire` (calling a variable in a file with no imports, a separate check from the one in `function_errors.fire`), `typeof_is_not_a_builtin.fire`, `call_undefined_function_in_expression_with_import.fire`/`call_undefined_function_with_import.fire` (undefined callee with imports; without imports it is in `function_errors.fire`, together with the former `call_undefined_function_in_expression.fire`, `function_call_arg_type_mismatch.fire`, `function_call_too_few_args.fire`, `function_call_too_many_args.fire` and `return_type_mismatch.fire`), `imported_function_wrong_argument_count.fire`, `return_missing_value.fire`/`return_value_in_void_function.fire` (the former `known_issues/` cases) Missing return (FS-SEM-0017): `missing_return_if_no_else.fire` (also an if / else-if chain with no final `else`; was `missing_return_else_if_chain.fire`), `missing_return_float_bool.fire`, `missing_return_string.fire`, `missing_return_empty_body.fire`, `missing_return_while_with_break.fire`, `missing_return_conditional_loop.fire`, `missing_return_method.fire`, `missing_return_match_arm.fire`.
- **expressions/** - `cast_to_non_type_token.fire`, `compound_assignment_missing_rhs.fire`, `expression_at_eof.fire` (missing initializer expression at true EOF; also produces a parse-level "unexpected token" alongside the higher-level "expected expression" diagnostic), `implicit_assign_undefined_receiver.fire`, `implicit_assign_undefined_rhs.fire`, `postfix_cast_after_broken_paren.fire`
- **functions/** - `function_errors.fire` (argument count/type, undefined function, calling a variable, duplicate function, return type mismatches), `call_non_function_variable.fire` (calling a variable in a file with no imports, a separate check from the one in `function_errors.fire`), `typeof_is_not_a_builtin.fire`, `removed_conversion_builtins.fire` (the removed `toInt`/`toString`/`i32_to_f64`... builtins are rejected as undefined), `call_undefined_function_in_expression_with_import.fire`/`call_undefined_function_with_import.fire` (undefined callee with imports; without imports it is in `function_errors.fire`, together with the former `call_undefined_function_in_expression.fire`, `function_call_arg_type_mismatch.fire`, `function_call_too_few_args.fire`, `function_call_too_many_args.fire` and `return_type_mismatch.fire`), `imported_function_wrong_argument_count.fire`, `return_missing_value.fire`/`return_value_in_void_function.fire` (the former `known_issues/` cases)
- **generators/** - `yield_errors.fire` (`yield` outside a generator and a yielded type that differs from the element type; formerly the known issues `yield_outside_generator.fire` and `yield_type_mismatch.fire`), plus the generator definition errors; `generator_move_only_argument.fire` (a `unique` value passed by value to a generator without `move`, FS-VAL-0001)
- **generics/** - `generics_imported_return_type_mismatch.fire` + helper `generics_return_type_provider.fire` (a call into another module is checked against the declared type: explicit/inferred type arguments, a non-generic function, an imported method), `generics_errors.fire` (also an explicit type argument that violates an inline union-of-types constraint, and a substituted generic return type that is still checked against the declared type; formerly `generic_constraint_violation_errors.fire` and `generics_return_type_arg_mismatch.fire`), `generic_declaration_errors.fire`, `generic_class_field_access_unknown.fire` (unknown field access inside a generic class template's own method body, before any concrete instantiation; also the former `generic_class_template_field_errors.fire`), `generic_func_empty_type_args.fire`, `new_constructor_empty_type_args.fire`, `generic_class_type_arg_errors.fire` (malformed or unclosed type-argument lists in a generic class instantiation, including nested ones), `generic_function_inference_errors.fire`. Added `generic_float_constraint_modulo.fire` (`%` on a float-constrained type parameter), `generic_class_method_arg_type_mismatch.fire` (formerly a known issue); `generics_errors.fire` and `generic_class_field_access_unknown.fire` were rewritten for the current syntax (`new Box<int32>(5)` is valid); `generics_errors.fire` also covers a wrong type-argument count on a generic class and a wrongly typed explicit function type argument (formerly `generic_class_type_argument_count.fire` and `generic_function_explicit_argument_type.fire`)
- **imports/** - `import_errors.fire`, `export_visibility_private.fire` (importing a non-exported symbol), `visibility_provider.fire` (helper, not a standalone test), `deferred_generic_call_empty_type_args.fire`/`deferred_generic_call_errors.fire`, `deferred_method_not_found.fire` (regression: a method an imported class lacks, `xs.length()` on an `ArrayList`, is FS-SEM-0012 instead of an internal FIR verifier error), `unknown_type_never_imported.fire` (a type whose module is never imported from is FS-IMP-0006 with the std import to add, or `Unknown type`), `unimported_symbol_used.fire` (FS-IMP-0006: `HashMap` / `FileResult` used after importing only `ArrayList` / `File`), `deferred_static_call_on_instance_method.fire` (regression: an imported class's instance method called through the type name, `FileResult.result_status()`, is a clean diagnostic instead of an internal FIR verifier error), `deferred_binary_operand_type_mismatch.fire` (regression: `string + int32` / `int32 && bool` with an operand that is a method call on an imported class is a clean diagnostic instead of an internal FIR verifier error), `import_trailing_dot_eof.fire` (dotted import path ending right at EOF after the trailing `.`), `import_inside_function.fire` (import statement nested inside a function body)
- **literals/** - `literal_errors.fire` (rewritten: int32/suffixed/declared-type literal range errors; an invalid string escape such as `"\q"` is diagnosed separately -- see `invalid/strings/unknown_escape_string.fire` and `invalid/types/unknown_escape_char.fire` (FS-PARSE-0016))
- **match/** - `match_pattern_errors.fire` (pattern problems, one section each: missing variant arms and no `_` wildcard, the same variant matched twice, a pattern referencing a variant that doesn't exist on the enum, a pattern binding a field name the variant doesn't declare, the same payload field bound twice in one pattern; formerly `match_non_exhaustive.fire`, `match_duplicate_variant.fire`, `match_unknown_variant.fire`, `match_unknown_payload_field.fire`, `match_duplicate_field_binding.fire`), `match_wildcard_not_last.fire` (arms after a wildcard `_` are unreachable), `match_syntax_errors.fire` (malformed match expression syntax), `match_missing_scrutinee.fire`, `match_pattern_bad_binding.fire`, `match_pattern_missing_variant.fire`. Added `match_arm_value_type_mismatch.fire`, `match_pattern_from_other_enum.fire`, `match_non_enum_scrutinee.fire`
- **nullable/** - `nullable_errors.fire` (also the `null` literal passed to a non-nullable parameter and `return null;` from a non-nullable function; formerly `null_argument_non_nullable_parameter.fire` and `return_null_from_non_nullable_function.fire`), `nullable_flow_errors.fire` (FS-SEM-0018, nullable into non-nullable, one section each: initializer, assignment, argument, return, call result, field store, method argument, plus the narrowing limits: wrong branch, narrowing ending after the `if`, reassignment, a field after a method call, an `||` condition; formerly `nullable_init_non_nullable_variable.fire`, `nullable_assign_non_nullable_variable.fire`, `nullable_argument_non_nullable_parameter.fire`, `nullable_return_non_nullable.fire`, `nullable_call_result_non_nullable.fire`, `nullable_field_into_non_nullable_field.fire`, `nullable_method_argument.fire`, `nullable_narrowing_wrong_branch.fire`, `nullable_narrowing_ends_after_if.fire`, `nullable_narrowing_reassigned.fire`, `nullable_narrowing_field_after_method_call.fire`, `nullable_narrowing_or_condition.fire`), `nullable_string_method_receiver.fire` (method call on a `string?`).
- **operators/** - `operator_errors.fire`, `logical_and_increment_errors.fire`, `increment_on_non_variable.fire` (postfix `++`/`--` on a method-call result or array element is a clear 'can only be applied to a variable' error, not "Variable 'get' not defined"), `compound_assignment_type_errors.fire` (compound assignment with mismatched types, `%=` on a float, `-=` on a string, an array target, an undefined target). `operator_errors.fire` also covers `5 = 10;` / `(5 + 3) = 10;` (formerly `assignment_to_non_lvalue.fire`)
- **operators/** - `operator_errors.fire` `operator_errors.fire` now also expects FS-SEM-0021 for the constant `10 / 0` and `15 % 0`.
- **scoping/** - `scope_errors.fire` (variable shadowing not allowed, use before declaration, out-of-scope access; also function and class-method parameters that shadow an outer-scope variable, formerly `parameter_shadowing_errors.fire`), `bare_assignment_without_declaration_errors.fire` (bare `name = expr;` to a never-declared name is always rejected, even when the RHS is a constructor call or an instance method call whose type could plausibly be inferred). `scope_errors.fire` also covers use before declaration at top level and in a function, same-scope redeclaration and a duplicate parameter (formerly `top_level_use_before_declaration.fire` and `same_scope_redeclaration.fire`)
- **strings/** - `string_implicit_conv_error.fire`, `string_index_errors.fire` (assigning to a string element; non-integer index); a wrong argument count for `length` and an unknown string method are covered by `invalid/arrays/array_method_call_errors.fire` (was `string_method_errors.fire`)
- **syntax/** - `syntax_errors.fire` (missing semicolons, unclosed parens/brackets, invalid tokens, malformed `if`/`while`, dangling `else`), `export_errors.fire` (invalid uses of `export`), `expression_operand_errors.fire` (missing right-hand operands and malformed primary expressions), `declaration_dispatch_errors.fire`, `statement_dispatch_errors.fire` (also a malformed if-condition expression where recovery lands directly on the closing `)`, was `invalid/control_flow/if_condition_syntax_errors.fire`), `stray_closing_bracket_in_scope.fire` / `stray_token_statement_start.fire` (a statement starting with a token that cannot begin one is reported, not dropped), `stray_closing_paren_top_level.fire` (a stray `]` / `)` is reported, not silently skipped)
- **types/** - `type_mismatches.fire`, `type_errors_comprehensive.fire` (type mismatches in assignments, function calls, operators, conditions, indexing), `semantic_modulo_mismatch.fire`, `binary_operator_type_errors.fire` (one mismatch per operator: `+`, `-`, `%`, `==`, `&&`, `||`), `cast_undefined_operand.fire`, `unary_operator_type_errors.fire`

### Error Test System

- **Location**: `tests/sources/invalid/<category>/*.fire`
- **Expected diagnostics**: in-file `//~ ERROR <CODE> [@<column>]` annotations, anchored to the offending source line (see "Directive Reference" below) -- no sidecar files.
- **Kind**: `compile-fail` (`python tests/run.py kind:compile-fail`)

### How It Works

1. `firescript/main.py --check --message-format json` is invoked in a subprocess against the invalid source.
2. Structured JSON diagnostic events are parsed from its output.
3. Diagnostics are compared against the file's `//~ ERROR` annotations: the multiset of `(code, line, column?)` must match exactly (column is only checked when the annotation specifies one).
4. Test passes when all annotations match with no missing or extra diagnostics.

### Benefits

- **Message-Independent**: Error message text can evolve without brittle test churn (an optional quoted substring can still assert on wording when useful).
- **Regression Prevention**: Error code and location regressions are caught immediately.
- **Location Accuracy**: Ensures diagnostics point to the right source coordinates.
- **Self-Maintaining Line Numbers**: `//~^` caret-stacking anchors an annotation to a line *relative to itself*, so annotations don't silently go stale when lines are inserted/removed elsewhere in the file (the classic problem with absolute-line-number sidecar files).

## Test Coverage Summary

| Feature Category | Coverage |
|-----------------|----------|
| Operators | ✅ Comprehensive |
| Control Flow | ✅ Comprehensive |
| Types | ✅ Comprehensive |
| Type Conversions | ✅ Comprehensive |
| Strings | ✅ Comprehensive |
| Arrays | ✅ Comprehensive |
| Functions | ✅ Comprehensive |
| Scoping | ✅ Comprehensive |
| Expressions | ✅ Comprehensive |
| Memory Management | ✅ Good |
| Classes/OOP | ⚠️ Partial (feature in development) |
| Generics | ✅ Good |
| Imports | ✅ Good |
| Edge Cases | ✅ Comprehensive |

## Adding New Tests

### A golden (`run` kind) test

1. Pick (or create) the matching category subdirectory under `tests/sources/`, e.g. `tests/sources/arrays/`. Prefer one focused behavior per file over adding more assertions to an existing file — see "Splitting large test files" above.
2. Write the `.fire` file with test cases producing expected output via `println()`. Add any `//@` header directives it needs (`//@ args:`, `//@ exit-code:`, etc. -- see "Directive Reference" below).
3. Run `python tests/run.py tests/sources/<category>/<name>.fire --update` to write the trailing `/* EXPECT ... */` block *into the file itself*.
4. Review the EXPECT block the update wrote (it's part of the diff now, not a separate golden file).
5. Commit the source file.
6. Update this manifest.

### An error (`compile-fail` kind) test

1. Add the file to `tests/sources/invalid/<category>/`.
2. Either hand-write `//~ ERROR <CODE> [@<column>]` annotations on the offending lines, or run `python tests/run.py tests/sources/invalid/<category>/<name>.fire --update` to have the harness insert them from the compiler's actual diagnostics.
3. Review the inserted annotations.
4. Commit the source file.

### A Python test

Add a `test_*` function to an existing (or new) `tests/python/<category>/test_*.py` module; it always runs, no registration needed. Use `from harness import pyunit as t` for assertions/helpers.

## EXPECT Block Format

The trailing `/* EXPECT ... */` block (or its `// EXPECT: <line>` fallback form, used only when the expected output itself contains a `*/`) holds the expected stdout from running the compiled test binary, normalized the same way the actual output is: Unix-style line endings (`\n`), trailing whitespace stripped per line. It must be the last non-blank content in the file. `--update` rewrites it in place.

## Directive Reference

Header directives (`//@ key: value` in `.fire` files, `#@ key: value` in `.py` files) must appear in the leading comment block at the top of the file -- one found after the first code token is a discovery-time error, never a silent skip. `//~` diagnostic annotations are the opposite: only valid *after* code starts, anchored to source lines.

**There is no skip directive and no skip capability anywhere in this harness, on purpose** -- see CLAUDE.md's "never skip tests" rule. A test that can't currently pass must fail or error loudly (optionally moved into a `known_issues/` directory with a header comment explaining why, per the conventions above), never silently disappear from the results.

| Directive | Applies to | Meaning |
|---|---|---|
| `//@ mode: run \| compile-fail` | `.fire` | Explicit kind override; normally inferred from location (`invalid/` -> compile-fail). Conflicting with location is a discovery error. |
| `//@ helper` | `.fire` | File is imported by other tests; never a standalone test case. |
| `//@ args: <tokens>` | `.fire` | argv for the compiled binary, shlex-split (repeatable, concatenates with `arg:` in file order). |
| `//@ arg: <verbatim>` | `.fire` | One argv token, verbatim to end of line (repeatable). |
| `//@ stdin: <text>` | `.fire` | One line of stdin (repeatable, joined with `\n`). Mutually exclusive with `stdin-file:`. |
| `//@ stdin-file: <path>` | `.fire` | stdin from a file, path relative to the test file. |
| `//@ exit-code: <int>` | `.fire` | Expected binary exit code (default 0). |
| `//@ stderr-contains: <text>` | `.fire` | The run binary's stderr must contain this text (repeatable, one substring per line, verbatim to end of line). Used to assert runtime trap messages together with `exit-code:`. |
| `//@ run: <argv tokens>` | `.fire` | Multi-run test: the file is compiled once and the binary is run once per `run:` line, with those arguments (shlex-split; repeatable). Cannot be combined with `args:`, `arg:`, `exit-code:` or `stderr-contains:`. The EXPECT block is every run's stdout, each under a `== run N: <argv> ==` header. Use it where a compile is the cost and the cases cannot share one program run (runtime traps). |
| `//@ run-exit-code: <int>` | `.fire` | Expected exit code of the preceding `run:` (default 0; at most once per run). |
| `//@ run-stderr-contains: <text>` | `.fire` | A substring the preceding `run:`'s stderr must contain (repeatable). |
| `//@ timeout: <seconds>` | `.fire` | Binary run timeout (default: harness config). |
| `//@ compile-timeout: <seconds>` | `.fire` | Compile timeout (default: harness config). |
| `//@ compile-flags: <flags>` | `.fire` | Extra flags appended to the compiler invocation. |
| `//@ snapshot: fir[, flir]` | `.fire` | Opt into the `snapshot` kind in addition to `run`. |
| `//@ no-matrix` | `.fire` | Run only in the default matrix cell. |
| `//@ no-determinism: <reason>` | `.fire` | Exclude from determinism-kind sampling; reason required. |
| `//~ [^*] ERROR <CODE> [@<col>] ["substr"]` | `.fire` (`invalid/`) | Expected diagnostic, anchored to its own line minus one per leading `^`. |

Unknown directive keys, and directives outside the rules above (misplaced `//@`, a `compile-fail` file with zero `//~` annotations, a duplicate EXPECT block), are always loud discovery errors -- never silently skipped.

## Test Naming Conventions

- `<category>_<specific_behavior>.fire` - One focused behavior per file, in the `<category>/` directory (the standard convention — see "Splitting large test files"). Do not introduce new `*_comprehensive.fire` multi-assertion files.
- `<feature>_test.fire` - Specific feature test
- `<feature>_<variant>.fire` - Specific variant of a feature (e.g., for_c_style, for_in)

## Continuous Integration

Tests run automatically on GitHub Actions for:
- Push to main branch
- Pull requests to main
- Changes to workflow, compiler, or tests

See `.github/workflows/windows_x86_64_test.yml` for CI configuration.

### Compiler crash regressions

Each file was an internal compiler error, a Python traceback or a memory bug.

- **`invalid/*/*_regression_*`** added for these: `nullable/` (operand, yield), `functions/` (name as value), `control_flow/` (`for_in_regression_element_type`, `for_in_regression_void_collection`), `generics/` (unknown constructor, field on `T`, constructor arity, type argument count), `strings/` (class to string), `imports/` (argument type of a nested call), `borrow/` (two `&mut`, borrow and move, `&mut` array/class reassigned, move/reassign under `for ... in`, stored generator, move then `break`), `generators/` (return value), `classes/` (duplicate constructor, constructor return value), `expressions/` (deep parentheses, long operator chain)
- **memory/memory_regression_mut_string.fire** - assigning and `+=` on a `&mut string` reaches the caller
- **generators/generators_regression_for_in_stored.fire** - `for ... in` over a generator variable
- **match/match_regression_move_in_one_arm.fire** - a value and the scrutinee moved in one arm only
- **nullable/nullable_regression_narrowed_increment.fire** - `x++` / `x += 1` on a narrowed `int32?`
- **arrays/arrays_regression_reassigned_length.fire** - an unsized array keeps the right length after reassignment
- **Fuzzer finds** - `expressions/cast_regression_void`, `scoping/scoping_regression_self_initializer`, `enums/enums_regression_payload_type`, `generics/generics_regression_static_method_argument`, `arrays/arrays_regression_empty_literal_argument`, `imports/imports_regression_return_type_of_nested_call` (all under `invalid/`), `special_types/literals_regression_leading_zero.fire` (leading-zero literals, nullable field without a constructor), `imports/imports_regression_file_result_only.fire`, `invalid/types/types_regression_function_as_type`, `invalid/imports/imports_regression_unknown_field`
- **`tests/python/cli/test_repeated_compile.py`** - several compiles in one process do not share type information
- **`tests/python/cli/test_build_cache.py`** - the on-disk build cache (`firescript/build_cache.py`): an entry round-trips and is rejected once the compiler fingerprint changes, `FIRESCRIPT_NO_CACHE` bypasses it, and a compile served from the cache produces the same binary as an uncached one
- `invalid/enums/enums_regression_duplicate_name`, `invalid/generics/generics_regression_print_bare_constructor`, `invalid/classes/classes_regression_constructor_on_value`, `generics/generics_regression_bare_constructor_statement.fire`, `invalid/generics/generics_regression_enumerate_element_type`
