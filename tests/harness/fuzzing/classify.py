"""What counts as a fuzz failure, and the signature that deduplicates it.

The invariant: every input ends in a binary or a diagnostic. A signature is a
tuple of strings whose first element is the category."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

# Exceptions the compiler raises on purpose to reject a program.
_DELIBERATE_IMPORT_ERRORS = ("RuntimeError", "CyclicImportException", "ImportNotFoundException")
_IMPORT_FILES = ("imports.py", "frontend_pipeline.py")
# Codes that wrap whatever exception a conversion stage raised.
_WRAPPER_CODES = ("FS-CGEN-0002",)


@dataclass(frozen=True)
class Failure:
    signature: tuple
    detail: str

    @property
    def category(self) -> str:
        return self.signature[0]


def normalize(message: str) -> str:
    """First line of a message with names and numbers blanked, for dedup."""
    line = (message or "").strip().split("\n")[0]
    line = re.sub(r"'[^']*'|\"[^\"]*\"", "'_'", line)
    return re.sub(r"\d+", "N", line)[:120]


def _site(frames: list) -> str:
    if not frames:
        return "?"
    path, function, line = frames[-1]
    return f"{path}:{function}:{line}"


def exception_signature(exc: dict) -> tuple:
    """Signature of an internal exception. Verifier failures go by rule and
    message; a RecursionError by the file that recurses most (where the stack
    happens to overflow is arbitrary); anything else by where it was raised."""
    if exc.get("rules"):
        rule, message = exc["rules"][0]
        return ("ICE", rule, normalize(message))
    if exc["type"] == "RecursionError":
        counts: dict[str, int] = {}
        for path, _function, _line in exc["frames"]:
            counts[path] = counts.get(path, 0) + 1
        dominant = min(counts, key=lambda p: (-counts[p], p)) if counts else "?"
        return ("ICE", "RecursionError", dominant)
    return ("ICE", exc["type"], _site(exc["frames"]))


def _is_internal(record: dict) -> bool:
    exc = record.get("exc")
    if exc is None:
        return False
    # A coded diagnostic reported from inside an `except` block is a normal
    # rejection; only a conversion wrapper or a bare log message hides a crash.
    if record.get("code") and record["code"] not in _WRAPPER_CODES:
        return False
    if exc["type"] == "FIRConversionError":
        return False
    if (exc["type"] in _DELIBERATE_IMPORT_ERRORS and exc["frames"]
            and exc["frames"][-1][0] in _IMPORT_FILES):
        return False
    return True


def bad_location(record: dict, lines_of) -> str | None:
    """Why a coded diagnostic's location cannot exist, or None. Line 0 means
    "no location"; lines and columns are otherwise 1-based."""
    line, column = record.get("line") or 0, record.get("column") or 0
    if line < 0 or column < 0:
        return "negative line or column"
    if line == 0 or not record.get("file"):
        return None
    lines = lines_of(record["file"])
    if lines is None:
        return "nonexistent file"
    if line > len(lines):
        return "line past end of file"
    if column > len(lines[line - 1]) + 1:
        return "column past end of line"
    return None


def _describe(exc: dict) -> str:
    frames = "\n".join(f"  {p}:{line} in {f}" for p, f, line in exc["frames"][-12:])
    return f"{exc['type']}: {exc['message'][:600]}\n{frames}"


def _single(result: dict, lines_of) -> list[Failure]:
    """Failures visible in one run."""
    if "hang" in result:
        frames = result["hang"]
        where = f"{frames[0][0]}:{frames[0][1]}" if frames else "?"
        return [Failure(("HANG", where),
                        "compile did not finish in time\n" + "\n".join(map(str, frames[:20])))]
    if "died" in result:
        return [Failure(("CRASH", str(result["died"])),
                        f"compiler process died with exit status {result['died']}")]

    failures = []
    escaped = result.get("escaped")
    if escaped:
        failures.append(Failure(("TRACEBACK",) + exception_signature(escaped)[1:], _describe(escaped)))
    errors = [r for r in result.get("records", []) if r["level"] >= 40]
    for record in errors:
        if _is_internal(record):
            failures.append(Failure(exception_signature(record["exc"]), _describe(record["exc"])))
        elif "internal compiler error" in (record.get("message") or "").lower():
            failures.append(Failure(("ICE", "message", normalize(record["message"])), record["message"]))
        if record.get("code"):
            why = bad_location(record, lines_of)
            if why:
                failures.append(Failure(
                    ("BADLOC", why, record["code"], normalize(record["message"])),
                    f"{record['code']} at {record.get('file')}:{record.get('line')}:{record.get('column')}: "
                    f"{record['message']}",
                ))
    output = result.get("output", "")
    if "Traceback (most recent call last)" in output and not failures:
        last = output.strip().split("\n")[-1]
        failures.append(Failure(("TRACEBACK", "printed", normalize(last)), output))
    if not result.get("ok") and not errors and not escaped:
        failures.append(Failure(("NODIAG",), "compile failed without reporting any error"))
    return failures


def _diagnostics(result: dict) -> list:
    return [
        (r["level"], r.get("code"), r.get("file"), r.get("line"), r.get("column"), r.get("message"))
        for r in result.get("records", [])
    ]


def classify(results: list[dict], lines_of) -> list[Failure]:
    """Failures of one input, given its runs. Unique by signature, in order."""
    first = results[0]
    failures = _single(first, lines_of)
    crashed = any(f.category in ("ICE", "TRACEBACK", "HANG", "CRASH") for f in failures)
    for other in results[1:]:
        if crashed or "hang" in other or "died" in other or other.get("escaped"):
            failures += _single(other, lines_of)
            continue
        a, b = _diagnostics(first), _diagnostics(other)
        if a != b or first.get("ok") != other.get("ok"):
            differing = next((d for d in a + b if d not in a or d not in b), None)
            what = (differing[1] or normalize(differing[5])) if differing else "order or outcome"
            failures.append(Failure(("NONDET", "diagnostics", what), f"run 1: {a[:8]}\nrun 2: {b[:8]}"))
        elif first.get("binary") != other.get("binary"):
            failures.append(Failure(("NONDET", "binary"), "the two runs produced different binaries"))
    unique: dict[tuple, Failure] = {}
    for failure in failures:
        unique.setdefault(failure.signature, failure)
    return list(unique.values())


def line_reader(mutant_path: str, mutant_text: str, worker_cwd: str):
    """`lines_of` for diagnostics produced by a worker running in `worker_cwd`."""
    mutant = os.path.normcase(os.path.abspath(mutant_path))

    def lines_of(source_file: str):
        path = os.path.abspath(os.path.join(worker_cwd, source_file))
        if os.path.normcase(path) == mutant:
            text = mutant_text
        else:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
            except (OSError, UnicodeDecodeError):
                return None
        # The compiler reads with universal newlines.
        return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    return lines_of
