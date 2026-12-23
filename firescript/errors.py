from __future__ import annotations

from enum import Enum
from typing import Optional


class ErrorCategory(str, Enum):
    PARSER = "parser"
    SEMANTIC = "semantic"
    CODEGEN = "codegen"
    IMPORT = "import"
    INTERNAL = "internal"


class CompileTimeError:
    code: str = "FS-COMP-0000"
    is_warning: bool = False  # reported, but does not stop the compile
    category: ErrorCategory = ErrorCategory.PARSER
    message_template: str = "{message}"

    def __init__(
        self,
        *,
        source_file: Optional[str] = None,
        line: int = 0,
        column: int = 0,
        snippet: Optional[str] = None,
        **context: object,
    ):
        self.source_file = source_file
        self.line = line
        self.column = column
        self.snippet = snippet
        self.message = self._render(context)

    def _render(self, context: dict[str, object]) -> str:
        try:
            return self.message_template.format(**context)
        except Exception:
            # Fallback to avoid formatter crashes hiding the actual compiler error.
            return self.message_template

    def to_log_string(self) -> str:
        header = self.message
        if (
            self.source_file
            and self.line > 0
            and self.column >= 0
            and self.snippet is not None
        ):
            return (
                header
                + f"\n> {self.snippet.rstrip()}\n"
                + " " * (self.column + 1)
                + "^"
                + f"\n({self.source_file}:{self.line}:{self.column})"
            )
        return header

    def __str__(self) -> str:
        return self.to_log_string()


class ParserError(CompileTimeError):
    code = "FS-PARSE-0001"
    category = ErrorCategory.PARSER
    message_template = "{message}"


class UnexpectedTokenError(CompileTimeError):
    code = "FS-PARSE-0002"
    category = ErrorCategory.PARSER
    message_template = "Expected {expected} but got {actual}"


class UndefinedIdentifierError(CompileTimeError):
    code = "FS-PARSE-0003"
    category = ErrorCategory.PARSER
    message_template = "Variable '{identifier}' not defined"


class SemanticError(CompileTimeError):
    code = "FS-SEM-0001"
    category = ErrorCategory.SEMANTIC
    message_template = "{message}"


class TypeError(CompileTimeError):
    code = "FS-SEM-0002"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class CodegenError(CompileTimeError):
    code = "FS-CGEN-0001"
    category = ErrorCategory.CODEGEN
    message_template = "{message}"


class ConversionError(CompileTimeError):
    """A construct the AST->FIR or FIR->FLIR conversion rejects."""
    code = "FS-CGEN-0002"
    category = ErrorCategory.CODEGEN
    message_template = "{message}"


class InternalCompilerError(CompileTimeError):
    """A bug in the compiler: `stage` raised an exception that is not a
    RejectedProgram. `FSC-` codes are not language rules (they are not in the
    specification)."""
    code = "FSC-INT-0001"
    category = ErrorCategory.INTERNAL
    message_template = "internal compiler error during {stage}: {detail}"

    def __init__(self, stage: str, exc: BaseException, source_file: Optional[str] = None):
        if isinstance(exc, IRVerificationError):
            # Already says that it is a compiler bug.
            detail = str(exc).removeprefix("internal compiler error: ")
        else:
            detail = (
                f"{type(exc).__name__}: {exc}\n"
                "This is a bug in the firescript compiler, not in your program. Please report it, "
                "with the source that triggers it (-d prints a traceback)."
            )
        super().__init__(source_file=source_file, stage=stage, detail=detail)


class TemporaryCopyWarning(CompileTimeError):
    """See temporary_copies.py. Not a language rule, hence the `FSC-` code."""
    code = "FSC-WARN-0001"
    category = ErrorCategory.SEMANTIC
    is_warning = True
    message_template = (
        "{change} a temporary copy returned by '{method}', so the change is lost; "
        "keep the copy in a variable, change it, and store it back"
    )


class ImportNotFoundError(CompileTimeError):
    code = "FS-IMP-0001"
    category = ErrorCategory.IMPORT
    message_template = "Module not found: {module}"


class CyclicImportError(CompileTimeError):
    code = "FS-IMP-0002"
    category = ErrorCategory.IMPORT
    message_template = "Cyclic import detected: {cycle}"


class ImportSymbolNotFoundError(CompileTimeError):
    code = "FS-IMP-0003"
    category = ErrorCategory.IMPORT
    message_template = "Module '{module}' has no symbol '{symbol}'"


class ImportSymbolNotExportedError(CompileTimeError):
    code = "FS-IMP-0004"
    category = ErrorCategory.IMPORT
    message_template = "Symbol '{symbol}' is not exported by module '{module}'"


class ImportSymbolConflictError(CompileTimeError):
    code = "FS-IMP-0005"
    category = ErrorCategory.IMPORT
    message_template = "Conflicting top-level symbol '{symbol}': defined in both '{first}' and '{second}'"


class SymbolNotImportedError(CompileTimeError):
    code = "FS-IMP-0006"
    category = ErrorCategory.IMPORT
    message_template = "'{symbol}' is defined in module '{module}' but not imported; add '{suggestion}'"


class NestingLimitError(CompileTimeError):
    code = "FS-PARSE-0017"
    category = ErrorCategory.PARSER
    message_template = "Code is nested too deeply (the limit is {limit} levels); split it into smaller parts"


# Additional Parser Errors for specific syntax issues
class ExpectedTokenError(CompileTimeError):
    code = "FS-PARSE-0010"
    category = ErrorCategory.PARSER
    message_template = "Expected {expected}"


class MissingIdentifierError(CompileTimeError):
    code = "FS-PARSE-0011"
    category = ErrorCategory.PARSER
    message_template = "Expected identifier"


class InvalidExpressionError(CompileTimeError):
    code = "FS-PARSE-0012"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class InvalidArrayAccessError(CompileTimeError):
    code = "FS-PARSE-0013"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class InvalidFieldAccessError(CompileTimeError):
    code = "FS-PARSE-0014"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class MissingBracesError(CompileTimeError):
    code = "FS-PARSE-0015"
    category = ErrorCategory.PARSER
    message_template = "The body of '{construct}' must be a braced block; write '{{ ... }}' around the statement"


class InvalidEscapeError(CompileTimeError):
    code = "FS-PARSE-0016"
    category = ErrorCategory.PARSER
    message_template = "Unknown escape sequence '\\{char}' in {literal} literal; valid escapes are \\n \\t \\r \\0 \\\\ \\' \\\""


# Type System Errors
class InvalidTypeError(CompileTimeError):
    code = "FS-SEM-0010"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class FieldNotFoundError(CompileTimeError):
    code = "FS-SEM-0011"
    category = ErrorCategory.SEMANTIC
    message_template = "Type '{type_name}' has no field '{field_name}'"


class MethodNotFoundError(CompileTimeError):
    code = "FS-SEM-0012"
    category = ErrorCategory.SEMANTIC
    message_template = "Type '{type_name}' has no method '{method_name}'"


class ConstructorNotFoundError(CompileTimeError):
    code = "FS-SEM-0013"
    category = ErrorCategory.SEMANTIC
    message_template = "No constructor defined for type '{type_name}'"


class InvalidOperatorError(CompileTimeError):
    code = "FS-SEM-0014"
    category = ErrorCategory.SEMANTIC
    message_template = "Operator '{operator}' is not valid for type '{type_name}'"


class ControlFlowError(CompileTimeError):
    code = "FS-SEM-0015"
    category = ErrorCategory.SEMANTIC
    message_template = "{statement} statement not within a loop"


class InvalidSuperError(CompileTimeError):
    code = "FS-SEM-0016"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class MissingReturnError(CompileTimeError):
    code = "FS-SEM-0017"
    category = ErrorCategory.SEMANTIC
    message_template = "{kind} '{name}' returns {return_type} but not every path through it returns a value"


class NullableConversionError(CompileTimeError):
    code = "FS-SEM-0018"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class ConstantOverflowError(CompileTimeError):
    code = "FS-SEM-0019"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class ConstantIndexError(CompileTimeError):
    code = "FS-SEM-0020"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class ConstantDivisionByZeroError(CompileTimeError):
    code = "FS-SEM-0021"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class MultipleVisibilityError(CompileTimeError):
    code = "FS-DECL-0002"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class ModifierNotApplicableError(CompileTimeError):
    code = "FS-DECL-0003"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class HookVisibilityError(CompileTimeError):
    code = "FS-DECL-0005"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class CopyOfMoveOnlyError(CompileTimeError):
    code = "FS-VAL-0001"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class GenericCopyOfMoveOnlyError(CompileTimeError):
    code = "FS-VAL-0002"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class UseAfterMoveError(CompileTimeError):
    code = "FS-VAL-0003"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class InvalidMoveOperandError(CompileTimeError):
    code = "FS-VAL-0004"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class DropHookNeedsUniqueError(CompileTimeError):
    code = "FS-VAL-0011"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class UniqueWithCopyHookError(CompileTimeError):
    code = "FS-VAL-0012"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class DropHookCallError(CompileTimeError):
    code = "FS-VAL-0014"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class InvalidDropHookError(CompileTimeError):
    code = "FS-VAL-0015"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class InvalidCopyHookError(CompileTimeError):
    code = "FS-VAL-0016"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class VisibilityError(CompileTimeError):
    code = "FS-DECL-0004"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class InterfaceMethodBodyError(CompileTimeError):
    code = "FS-DECL-0034"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class InterfaceMemberError(CompileTimeError):
    code = "FS-DECL-0035"
    category = ErrorCategory.PARSER
    message_template = "{detail}"


class NotAnInterfaceError(CompileTimeError):
    code = "FS-DECL-0008"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class StrayOverrideError(CompileTimeError):
    code = "FS-DECL-0023"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class MissingOverrideError(CompileTimeError):
    code = "FS-DECL-0024"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class OverrideSignatureError(CompileTimeError):
    code = "FS-DECL-0025"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class MissingInterfaceMethodError(CompileTimeError):
    code = "FS-DECL-0030"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class FromNotInterfaceError(CompileTimeError):
    code = "FS-DECL-0036"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class SelfInterfaceTypeError(CompileTimeError):
    code = "FS-DECL-0037"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class RecursiveClassError(CompileTimeError):
    code = "FS-DECL-0053"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class UnsatisfiedBoundError(CompileTimeError):
    code = "FS-TYPE-0012"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class InvalidBoundError(CompileTimeError):
    code = "FS-TYPE-0013"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class TypeParameterMemberError(CompileTimeError):
    code = "FS-TYPE-0017"
    category = ErrorCategory.SEMANTIC
    message_template = "{detail}"


class RejectedProgram(Exception):
    """Base of the exceptions a stage raises on purpose because the program is
    not acceptable. Any other exception out of a stage is a compiler bug and
    is reported as an InternalCompilerError."""


class IRVerificationError(Exception):
    """Internal compiler error: generated IR violates a validity rule.

    Not a CompileTimeError subclass: verifier failures have no source
    line/column contract and must never be silently collected alongside
    user diagnostics -- they abort compilation unconditionally. See
    docs/internal/development/ir_verifier_spec.md section 3.3.
    """

    def __init__(self, ir_level: str, violations: list, function_dump: str = ""):
        self.ir_level = ir_level
        self.violations = violations
        self.function_dump = function_dump
        first_rule = violations[0].rule_id if violations else "?"
        lines = [
            f"internal compiler error: {ir_level} verification failed ({first_rule}): "
            f"{len(violations)} violation(s) found in generated IR. This is a compiler "
            "bug, not a problem with your source -- please file a bug report.",
            "",
        ]
        for v in violations:
            lines.append(v.format())
        if function_dump:
            lines.append("")
            lines.append("-- first offending function --")
            lines.append(function_dump)
        super().__init__("\n".join(lines))
