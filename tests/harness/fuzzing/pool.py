"""Driving worker processes. A `Pair` is two workers with different (fixed)
PYTHONHASHSEEDs that compile the same input, so anything that depends on hash
order shows up as a difference between the two runs."""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading

WORKER_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
STARTUP_LIMIT = 300.0
_HANG_FRAME = re.compile(r'File "([^"]+)", line (\d+) in (\S+)')


def hang_frames(dump: str) -> list:
    """Compiler frames of a faulthandler dump, innermost first."""
    frames = []
    for path, number, name in _HANG_FRAME.findall(dump):
        parts = path.replace("\\", "/").split("/")
        if "harness" not in parts and "firescript" in parts:
            frames.append([parts[-1], name, int(number)])
    return frames


class Worker:
    def __init__(self, scratch: str, hash_seed: int, timeout: float):
        self.scratch = scratch
        self.hash_seed = hash_seed
        self.timeout = timeout
        self.process = None
        self.lines = None

    def start(self) -> None:
        os.makedirs(self.scratch, exist_ok=True)
        env = dict(os.environ, PYTHONHASHSEED=str(self.hash_seed), PYTHONUTF8="1")
        env.pop("COVERAGE_PROCESS_START", None)
        self.process = subprocess.Popen(
            [sys.executable, "-B", WORKER_PY, self.scratch, str(self.timeout)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env,
        )
        self.lines = queue.Queue()

        def read(process, lines):
            for line in process.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, args=(self.process, self.lines), daemon=True).start()
        # Warm up (the runtime library compiles once per process) so that
        # cost never counts against a mutant's time limit.
        warm = os.path.join(self.scratch, "warm.fire")
        with open(warm, "w", encoding="utf-8") as f:
            f.write('import @firescript/std.io.{println};\nprintln("warm");\n')
        self._send(warm, STARTUP_LIMIT)
        first = self._receive(STARTUP_LIMIT)
        if not first.get("ok"):
            self.close()
            raise RuntimeError(f"fuzz worker cannot compile the warm-up program: {first}")

    def close(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process = None

    def _send(self, path: str, limit: float | None = None) -> None:
        job = {"path": path}
        if limit is not None:
            job["limit"] = limit
        self.process.stdin.write(json.dumps(job) + "\n")
        self.process.stdin.flush()

    def _receive(self, limit: float) -> dict:
        try:
            # The worker's own watchdog fires first; this is the backstop.
            line = self.lines.get(timeout=limit + 15)
        except queue.Empty:
            self.close()
            return {"hang": []}
        if line is not None:
            return json.loads(line)
        code = self.process.wait()
        self.process = None
        try:
            with open(os.path.join(self.scratch, "hang.txt"), "r", encoding="utf-8") as f:
                dump = f.read()
        except OSError:
            dump = ""
        if dump.startswith("Timeout"):
            return {"hang": hang_frames(dump)}
        return {"died": code}

    def submit(self, path: str) -> None:
        if self.process is None:
            self.start()
        try:
            self._send(path)
        except OSError:
            self.close()
            self.start()
            self._send(path)

    def collect(self) -> dict:
        return self._receive(self.timeout)


class Pair:
    def __init__(self, scratch: str, timeout: float):
        self.workers = [
            Worker(os.path.join(scratch, name), seed, timeout) for name, seed in (("a", 1), ("b", 2))
        ]

    def compile(self, path: str) -> list[dict]:
        for worker in self.workers:
            worker.submit(path)
        return [worker.collect() for worker in self.workers]

    def close(self) -> None:
        """Drop both processes; the next compile starts from a clean one."""
        for worker in self.workers:
            worker.close()
