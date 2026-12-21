"""One fuzzing run: generate, compile, classify, then confirm and minimize the
first input of every distinct failure and write it under `<work dir>/failures`."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field

from harness.fuzzing.classify import classify, line_reader
from harness.fuzzing.minimize import minimize
from harness.fuzzing.mutate import generate, load_corpus
from harness.fuzzing.pool import Pair

MUTANT_NAME = "_fuzz_mutant.fire"
MINIMIZE_CHECKS = 600
MINIMIZE_CHECKS_HANG = 20
MINIMIZE_SECONDS = 180.0  # per failure
MINIMIZE_TOTAL_SECONDS = 1500.0  # for the whole run, so a nightly job still finishes


@dataclass
class Found:
    signature: tuple
    detail: str
    index: int
    origin: str
    kind: str
    count: int = 1
    reproduced: bool = True
    directory: str = ""


@dataclass
class Report:
    cases: int = 0
    seconds: float = 0.0
    found: list = field(default_factory=list)


class Slot:
    """A worker pair plus its own writable copy of the corpus, so mutants sit
    next to the files their original imports."""

    def __init__(self, work_dir: str, name: str, corpus_root: str, timeout: float):
        self.scratch = os.path.join(work_dir, name)
        self.mirror = os.path.join(self.scratch, "corpus")
        shutil.copytree(corpus_root, self.mirror, dirs_exist_ok=True)
        self.pair = Pair(self.scratch, timeout)

    def run(self, origin: str, text: str) -> list:
        path = os.path.join(self.mirror, os.path.dirname(origin), MUTANT_NAME)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        try:
            results = self.pair.compile(path)
            failures = classify(results, line_reader(path, text, os.path.join(self.scratch, "a")))
        finally:
            os.remove(path)
        if failures:
            self.pair.close()  # a crash may leave the process's caches broken
        return failures


def record(by_signature: dict, failures: list, case) -> None:
    """Fold one case's failures in. The representative of a signature is its
    lowest case index, whatever order cases finish in."""
    for failure in failures:
        known = by_signature.get(failure.signature)
        count = known.count + 1 if known else 1
        if known is None or case.index < known.index:
            known = Found(failure.signature, failure.detail, case.index, case.origin, case.kind)
            by_signature[failure.signature] = known
        known.count = count


def _slug(signature: tuple) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", "-".join(signature)).strip("-")[:60]
    return f"{text}-{hashlib.sha256(repr(signature).encode()).hexdigest()[:8]}"


def _run_slots(slots: list, body) -> None:
    """Run `body(slot)` on one thread per slot; re-raise the first error."""
    errors: list[BaseException] = []

    def guarded(slot):
        try:
            body(slot)
        except BaseException as e:  # noqa: BLE001 - re-raised on the caller's thread
            errors.append(e)
        finally:
            slot.pair.close()

    threads = [threading.Thread(target=guarded, args=(slot,), daemon=True) for slot in slots]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        raise errors[0]


def run_campaign(master_seed: str, corpus_root: str, work_dir: str, *, max_cases: int,
                 max_seconds: float | None, jobs: int, timeout: float) -> Report:
    """Case `i` is the same input for a given seed whatever `jobs` is; a time
    budget only changes how many cases are reached."""
    corpus = load_corpus(corpus_root)
    started = time.time()
    lock = threading.Lock()
    next_index = 0
    by_signature: dict[tuple, Found] = {}
    report = Report()

    def campaign_loop(slot: Slot) -> None:
        nonlocal next_index
        while True:
            with lock:
                if next_index >= max_cases or (
                        max_seconds is not None and time.time() - started >= max_seconds):
                    return
                index = next_index
                next_index += 1
            case = generate(master_seed, index, corpus)
            failures = slot.run(case.origin, case.text)
            with lock:
                report.cases += 1
                record(by_signature, failures, case)

    slots = [Slot(work_dir, f"w{i}", corpus_root, timeout) for i in range(max(1, jobs))]
    _run_slots(slots, campaign_loop)
    report.seconds = time.time() - started
    report.found = sorted(by_signature.values(), key=lambda f: (f.index, f.signature))

    pending = list(report.found)
    stop_minimizing = time.time() + MINIMIZE_TOTAL_SECONDS

    def minimize_loop(slot: Slot) -> None:
        while True:
            with lock:
                if not pending:
                    return
                found = pending.pop(0)
            _write_failure(slot, found, generate(master_seed, found.index, corpus), master_seed,
                           os.path.join(work_dir, "failures"), stop_minimizing)

    _run_slots(slots, minimize_loop)
    return report


def _reproduces(slot: Slot, found: Found, text: str) -> bool:
    return any(f.signature == found.signature for f in slot.run(found.origin, text))


def _write_failure(slot: Slot, found: Found, case, master_seed: str, out_dir: str,
                   stop_minimizing: float) -> None:
    found.directory = os.path.join(out_dir, _slug(found.signature))
    os.makedirs(found.directory, exist_ok=True)

    def write(name: str, text: str) -> None:
        with open(os.path.join(found.directory, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    write("input.fire", case.text)
    slot.pair.close()
    found.reproduced = _reproduces(slot, found, case.text)
    minimized = case.text
    if found.reproduced:
        deadline = min(time.time() + MINIMIZE_SECONDS, stop_minimizing)
        checks = MINIMIZE_CHECKS_HANG if found.signature[0] == "HANG" else MINIMIZE_CHECKS
        smaller = minimize(
            case.text,
            lambda text: time.time() < deadline and _reproduces(slot, found, text),
            checks,
        )
        slot.pair.close()
        if _reproduces(slot, found, smaller):
            minimized = smaller
    write("minimized.fire", minimized)
    write("report.txt", (
        f"signature: {' | '.join(found.signature)}\n"
        f"seed: 0x{master_seed}  case: {found.index}  mutation: {found.kind}\n"
        f"derived from: tests/sources/{found.origin} (imports resolve relative to its directory)\n"
        f"cases hit: {found.count}\n"
        f"reproduced in a fresh compiler process: {'yes' if found.reproduced else 'NO'}\n\n"
        f"{found.detail}\n"
    ))
