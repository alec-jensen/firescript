"""Persistent compiler process: reads one JSON job per line on stdin
(`{"path": ...}`), runs the full compile in-process, and writes one JSON
result per line. It compiles only; it never runs the binary it produced.

    python worker.py <scratch dir> <hang timeout seconds>
"""
import faulthandler
import hashlib
import io
import json
import logging
import os
import sys
import traceback

COMPILER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, os.pardir, "firescript"))


def _frames(tb) -> list:
    """[file relative to the compiler, function, line], outermost first."""
    out = []
    for frame in traceback.extract_tb(tb)[-400:]:
        path = os.path.abspath(frame.filename)
        if os.path.normcase(path).startswith(os.path.normcase(COMPILER_DIR) + os.sep):
            out.append([os.path.relpath(path, COMPILER_DIR).replace(os.sep, "/"), frame.name, frame.lineno])
    return out


def describe_exception(exc) -> dict:
    return {
        "type": type(exc).__name__,
        "message": str(exc)[:2000],
        "frames": _frames(exc.__traceback__),
        "rules": [[v.rule_id, str(v.message)[:300]] for v in getattr(exc, "violations", [])][:20],
    }


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        import errors

        message = record.msg
        entry = {"level": record.levelno, "code": None}
        if isinstance(message, errors.CompileTimeError):
            entry.update(code=message.code, file=message.source_file, line=message.line,
                         column=message.column, message=str(message.message)[:2000])
        else:
            entry["message"] = record.getMessage()[:2000]
        active = sys.exc_info()[1]
        if active is not None:
            entry["exc"] = describe_exception(active)
        if len(self.records) < 100:
            self.records.append(entry)


def main() -> None:
    sys.dont_write_bytecode = True
    sys.path.insert(0, COMPILER_DIR)
    scratch = sys.argv[1]
    hang_after = float(sys.argv[2])
    os.makedirs(scratch, exist_ok=True)
    os.chdir(scratch)  # the compiler writes its temporaries under ./build
    proto = sys.stdout
    sys.stdout = io.StringIO()

    import main as compiler
    import targets

    capture = _Capture()
    root = logging.getLogger()
    root.handlers = [capture]
    root.setLevel(logging.WARNING)
    target = targets.resolve_target("windows", "x86_64")
    fault = open("hang.txt", "w", encoding="utf-8")
    out_path = os.path.abspath("out.exe")

    for line in sys.stdin:
        job = json.loads(line)
        capture.records = []
        sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
        if os.path.exists(out_path):
            os.remove(out_path)
        escaped, produced = None, None
        faulthandler.dump_traceback_later(job.get("limit", hang_after), exit=True, file=fault)
        try:
            produced = compiler.compile_file(job["path"], target, out_path=out_path)
        except BaseException as exc:  # noqa: BLE001 - reporting these is the point
            escaped = describe_exception(exc)
        faulthandler.cancel_dump_traceback_later()
        output = sys.stdout.getvalue() + sys.stderr.getvalue()
        sys.stderr = sys.__stderr__
        digest = None
        if produced and os.path.exists(out_path):
            with open(out_path, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
        proto.write(json.dumps({
            "ok": bool(produced), "binary": digest, "escaped": escaped,
            "records": capture.records, "output": output[-4000:],
        }) + "\n")
        proto.flush()


if __name__ == "__main__":
    main()
