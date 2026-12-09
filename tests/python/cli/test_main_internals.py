"""Direct in-process unit tests for firescript/main.py: _normalize_cli_path,
setup_logging re-entry, _compile_asm's exception-handling branches,
_compile_runtime_file's parse/semantic error branches, compile_file()'s
exception-handling branches
(monkeypatching CompilerPipeline / ASTToFIRConverter / FIRToFLIRLowering
methods to raise), lint_text()'s early-exit branches, and main()'s CLI
error-handling branches (monkeypatching sys.argv / targets.resolve_target /
shutil.move and catching SystemExit).

Everything here runs in-process (not via subprocess), following the pattern
already used elsewhere in tests/python/cli for exception-branch coverage.
"""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

import logging  # noqa: E402
import main as main_mod  # noqa: E402
from main import (  # noqa: E402
    _normalize_cli_path,
    _compile_asm,
    _compile_runtime_file,
    compile_file,
    lint_text,
    setup_logging,
    main as cli_main,
)
from compiler_pipeline import CompilerPipeline  # noqa: E402

SOURCES_DIR = t.sources_dir


# --- _normalize_cli_path -----------------------------------------------------

@t.params([
    ("empty", "", "non-empty"),
    ("none", None, "non-empty"),
    ("nul-byte", "some\x00path.fire", "invalid NUL byte"),
])
def test_normalize_cli_path_rejects_invalid_path(case):
    _label, bad, needle = case
    try:
        _normalize_cli_path(bad)  # type: ignore[arg-type]
        t.require(False, "expected ValueError")
    except ValueError as e:
        t.require(needle in str(e), str(e))


# --- setup_logging re-entry (handlers.clear() branch) ------------------------

def test_setup_logging_clears_existing_handlers():
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    try:
        setup_logging(debug_mode=False)
        first_handler_count = len(root.handlers)
        t.require_eq(first_handler_count, 1)
        # Calling again must hit `if root_logger.hasHandlers(): clear()`
        # instead of accumulating a second handler.
        setup_logging(debug_mode=True)
        t.require_eq(len(root.handlers), 1)
        t.require_eq(root.level, logging.DEBUG)
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def test_setup_logging_json_format():
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    try:
        setup_logging(debug_mode=False, message_format="json")
        t.require_eq(len(root.handlers), 1)
        import io
        import json

        stream = io.StringIO()
        root.handlers[0].setStream(stream)
        logging.getLogger("json-format-test").error("hello json")
        record = json.loads(stream.getvalue().strip().splitlines()[-1])
        t.require_eq(record.get("type"), "log")
        t.require_eq(record.get("level"), "error")
        t.require("hello json" in json.dumps(record), stream.getvalue())
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


# --- _compile_asm exception branches -----------------------------------------

def _make_trivial_flir_module():
    """Build the smallest possible FLIR module compile_file's normal path
    would produce, so _compile_asm can be called directly."""
    src = os.path.join(SOURCES_DIR, "functions", "functions.fire")
    with open(src, "r") as f:
        content = f.read()
    pipeline = CompilerPipeline(content, "functions.fire", src)
    ast = pipeline.parse()
    if pipeline.has_imports():
        ast = pipeline.resolve_imports()
    ast = pipeline.preprocess()
    pipeline.analyze_semantics()
    from ast_to_fir import ASTToFIRConverter
    from flir import FIRToFLIRLowering

    fir_module = ASTToFIRConverter(ast, module_name="functions").convert()
    flir_module = FIRToFLIRLowering(fir_module, runtime_module=main_mod._runtime_fir_module()).lower()
    return flir_module


def test_compile_asm_codegen_failure_returns_false():
    import codegen.x86_64.flir_to_asm as flir_to_asm_mod

    flir_module = _make_trivial_flir_module()
    orig_generate = flir_to_asm_mod.FLIRToAsmBackend.generate

    def _raise_generate(self):
        raise RuntimeError("injected codegen failure")

    flir_to_asm_mod.FLIRToAsmBackend.generate = _raise_generate
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                import time as _time
                result = _compile_asm(flir_module, "functions.fire", None, _time.perf_counter_ns(), _time.perf_counter_ns())
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        flir_to_asm_mod.FLIRToAsmBackend.generate = orig_generate


def test_compile_asm_assembler_failure_returns_false():
    import backend.x86_64.assembler as assembler_mod

    flir_module = _make_trivial_flir_module()
    orig_assemble = assembler_mod.assemble

    def _raise_assemble(asm_text):
        raise assembler_mod.AssemblerError("injected assembler failure")

    assembler_mod.assemble = _raise_assemble
    main_mod_assemble_backup = None
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                import time as _time
                result = _compile_asm(flir_module, "functions.fire", None, _time.perf_counter_ns(), _time.perf_counter_ns())
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        assembler_mod.assemble = orig_assemble


def test_compile_asm_link_failure_returns_false():
    import backend.windows.pe as pe_mod

    flir_module = _make_trivial_flir_module()
    orig_write_pe = pe_mod.write_pe

    def _raise_write_pe(*args, **kwargs):
        raise RuntimeError("injected link failure")

    pe_mod.write_pe = _raise_write_pe
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                import time as _time
                result = _compile_asm(flir_module, "functions.fire", None, _time.perf_counter_ns(), _time.perf_counter_ns())
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        pe_mod.write_pe = orig_write_pe


# --- _compile_runtime_file: parse / semantic error branches ------------------

def test_compile_runtime_file_parse_error_raises():
    with t.tmpdir() as tmp:
        bad = os.path.join(tmp, "bad_runtime.fire")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("x: int32 = ;\n")
        try:
            _compile_runtime_file(bad)
            t.require(False, "expected RuntimeError")
        except RuntimeError as e:
            t.require("failed to parse" in str(e), str(e))


def test_compile_runtime_file_semantic_error_raises():
    with t.tmpdir() as tmp:
        bad = os.path.join(tmp, "bad_semantic_runtime.fire")
        # Syntactically valid, but a genuine use-after-move semantic error
        # (mirrors tests/sources/invalid/borrow/memory_errors.fire).
        with open(bad, "w", encoding="utf-8") as f:
            f.write(
                "owned_str: string = \"hello\";\n"
                "moved_str: string = move owned_str;\n"
                "len: int32 = owned_str.length();\n"
            )
        try:
            _compile_runtime_file(bad)
            t.require(False, "expected RuntimeError")
        except RuntimeError as e:
            t.require("failed semantic analysis" in str(e), str(e))


# --- compile_file: exception-handling branches -------------------------------

def _good_source_path():
    return os.path.join(SOURCES_DIR, "functions", "functions.fire")


def test_compile_file_invalid_path_argument_returns_false():
    result = compile_file("bad\x00path.fire", "windows/x86_64")
    t.require_eq(result, False)


def test_compile_file_invalid_output_path_returns_false():
    result = compile_file(_good_source_path(), "windows/x86_64", out_path="bad\x00out.exe", check=True)
    t.require_eq(result, False)


def test_compile_file_preprocess_exception_returns_false():
    orig = CompilerPipeline.preprocess

    def _raise(self):
        raise RuntimeError("injected preprocess failure")

    CompilerPipeline.preprocess = _raise
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                result = compile_file(_good_source_path(), "windows/x86_64", check=True)
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        CompilerPipeline.preprocess = orig


def test_compile_file_semantic_analysis_exception_returns_false():
    orig = CompilerPipeline.analyze_semantics

    def _raise(self):
        raise RuntimeError("injected semantic analysis failure")

    CompilerPipeline.analyze_semantics = _raise
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                result = compile_file(_good_source_path(), "windows/x86_64", check=True)
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        CompilerPipeline.analyze_semantics = orig


def test_compile_file_emit_deps_write_failure_is_logged_not_fatal():
    with t.tmpdir() as tmp:
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            base_name = os.path.splitext(os.path.basename(_good_source_path()))[0]
            deps_path = os.path.join("build", f"{base_name}.d")
            os.makedirs(deps_path, exist_ok=True)  # a directory where a file is expected
            result = compile_file(_good_source_path(), "windows/x86_64", check=True, emit_deps=True)
        finally:
            os.chdir(cwd)
    # Failure to write deps is only logged, not fatal -- check still succeeds.
    t.require_eq(result, True)


def test_compile_file_emit_ast_write_failure_returns_false():
    with t.tmpdir() as tmp:
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            base_name = os.path.splitext(os.path.basename(_good_source_path()))[0]
            ast_path = os.path.join("build", f"{base_name}.ast")
            os.makedirs(ast_path, exist_ok=True)  # a directory where a file is expected
            result = compile_file(_good_source_path(), "windows/x86_64", emit="ast")
        finally:
            os.chdir(cwd)
    t.require_eq(result, False)


def test_compile_file_ast_to_fir_exception_returns_false():
    import ast_to_fir as ast_to_fir_mod

    orig = ast_to_fir_mod.ASTToFIRConverter.convert

    def _raise(self):
        raise RuntimeError("injected AST->FIR failure")

    ast_to_fir_mod.ASTToFIRConverter.convert = _raise
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                result = compile_file(_good_source_path(), "windows/x86_64")
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        ast_to_fir_mod.ASTToFIRConverter.convert = orig


def test_compile_file_fir_to_flir_exception_returns_false():
    import flir as flir_mod

    orig = flir_mod.FIRToFLIRLowering.lower

    def _raise(self):
        raise RuntimeError("injected FIR->FLIR failure")

    flir_mod.FIRToFLIRLowering.lower = _raise
    try:
        with t.tmpdir() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                result = compile_file(_good_source_path(), "windows/x86_64")
            finally:
                os.chdir(cwd)
        t.require_eq(result, False)
    finally:
        flir_mod.FIRToFLIRLowering.lower = orig


# --- lint_text ----------------------------------------------------------------

def test_lint_text_parser_errors_no_imports_returns_early():
    errors = lint_text("x: int32 = ;\n")
    t.require(len(errors) > 0)
    # Parser errors only: analysis is skipped, so no semantic diagnostics.
    t.require(all(e.code.startswith("FS-PARSE-") for e in errors), [e.code for e in errors])
    t.require_eq((errors[0].line, errors[0].column), (1, 12))


def test_lint_text_reports_semantic_analysis_errors():
    # A use-after-move is only found by the semantic analyzer (not the
    # parser/preprocessor), so this fails if lint_text drops analyzer output.
    source = (
        "import @firescript/std.io.println;\n\n"
        "fn consume(s: string) -> void {\n    println(s);\n}\n\n"
        'value: string = "x";\n'
        "consume(move value);\n"
        "println(value);\n"
    )
    errors = lint_text(source)
    t.require_eq([e.code for e in errors], ["FS-VAL-0003"])
    t.require("Use-after-move" in errors[0].message, errors[0].message)
    t.require_eq((errors[0].line, errors[0].column), (9, 9))


def test_lint_text_clean_source_returns_no_errors():
    errors = lint_text("x: int32 = 1;\n")
    t.require_eq(errors, [])


def test_lint_text_preprocess_exception_is_reported():
    orig = CompilerPipeline.preprocess

    def _raise(self):
        raise RuntimeError("injected lint preprocess failure")

    CompilerPipeline.preprocess = _raise
    try:
        # The failure is surfaced as a diagnostic, like the CLI reports it.
        errors = lint_text("x: int32 = 1;\n")
        t.require_eq(len(errors), 1)
        t.require("injected lint preprocess failure" in errors[0].message, errors[0].message)
    finally:
        CompilerPipeline.preprocess = orig


def test_lint_text_semantic_analysis_exception_is_reported():
    orig = CompilerPipeline.analyze_semantics

    def _raise(self):
        raise RuntimeError("injected lint semantic failure")

    CompilerPipeline.analyze_semantics = _raise
    try:
        errors = lint_text("x: int32 = 1;\n")
        t.require_eq(len(errors), 1)
        t.require("injected lint semantic failure" in errors[0].message, errors[0].message)
    finally:
        CompilerPipeline.analyze_semantics = orig


def _write_module(directory, name, text):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def test_lint_text_reports_unresolved_import():
    with t.tmpdir() as tmp:
        path = os.path.join(tmp, "entry.fire")
        errors = lint_text("import no_such_module.thing;\n", path)
        t.require_eq([e.code for e in errors], ["FS-IMP-0001"])
        t.require_eq((errors[0].line, errors[0].column), (1, 1))


def test_lint_text_reports_missing_and_unexported_symbols():
    with t.tmpdir() as tmp:
        _write_module(tmp, "provider.fire", "export fn shown() -> int32 { return 1; }\nfn hidden() -> int32 { return 2; }\n")
        path = os.path.join(tmp, "entry.fire")
        errors = lint_text("import provider.{hidden, nothere, shown};\n", path)
        t.require_eq([e.code for e in errors], ["FS-IMP-0004", "FS-IMP-0003"])


def test_lint_text_reports_import_cycle():
    with t.tmpdir() as tmp:
        _write_module(tmp, "a.fire", "import b.g;\nexport fn f() -> int32 { return 1; }\n")
        _write_module(tmp, "b.fire", "import a.f;\nexport fn g() -> int32 { return 2; }\n")
        path = os.path.join(tmp, "entry.fire")
        errors = lint_text("import a.f;\n", path)
        t.require_eq([e.code for e in errors], ["FS-IMP-0002"])
        t.require("a -> b -> a" in errors[0].message, errors[0].message)


def test_lint_text_reports_parse_error_in_imported_module():
    with t.tmpdir() as tmp:
        _write_module(tmp, "broken.fire", "export fn f( -> int32 { return 1; }\n")
        path = os.path.join(tmp, "entry.fire")
        errors = lint_text("import broken.f;\n", path)
        t.require_eq(len(errors), 1)
        t.require("Import resolution failed" in errors[0].message, errors[0].message)


def test_lint_text_restores_log_level_in_finally():
    root = logging.getLogger()
    saved_level = root.level
    try:
        root.setLevel(logging.INFO)
        lint_text("x: int32 = 1;\n")
        t.require_eq(root.level, logging.INFO)
    finally:
        root.setLevel(saved_level)


# --- main(): CLI-level error branches -----------------------------------------

def _run_main_with_argv(argv):
    """Call main.main() with a patched sys.argv, capturing SystemExit."""
    orig_argv = sys.argv
    sys.argv = ["main.py"] + argv
    try:
        try:
            cli_main()
            return 0
        except SystemExit as e:
            return e.code
    finally:
        sys.argv = orig_argv


def test_main_unknown_host_error_exits_1():
    import targets

    orig_resolve = targets.resolve_target

    def _raise(platform, arch):
        raise targets.UnknownHostError("injected unknown host")

    targets.resolve_target = _raise
    try:
        code = _run_main_with_argv([_good_source_path(), "--check"])
        t.require_eq(code, 1)
    finally:
        targets.resolve_target = orig_resolve


def test_main_invalid_file_path_argument_exits_1():
    code = _run_main_with_argv(["bad\x00path.fire"])
    t.require_eq(code, 1)


def test_main_invalid_dir_path_argument_exits_1():
    code = _run_main_with_argv(["--dir", "bad\x00dir"])
    t.require_eq(code, 1)
