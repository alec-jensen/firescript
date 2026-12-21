"""`fuzz` kind: mutate the tests/sources corpus and require that every mutant
ends in a binary or a diagnostic (testing_plan.md 1.1). Mutants are compiled,
never run.

One case; it manages its own compiler processes. It is discovered only for
`--profile full` or a `kind:fuzz` selector, so default runs stay fast."""
from __future__ import annotations

import os

from harness import seeds
from harness.config import SOURCES_DIR
from harness.fuzzing.campaign import run_campaign
from harness.kinds.base import ExecContext, Kind
from harness.model import Status, TestCase, TestId, TestResult

DEFAULT_CASES = 2000


class FuzzKind(Kind):
    name = "fuzz"

    def discover(self, config) -> list[TestCase]:
        if config.profile != "full" and "kind:fuzz" not in config.selectors:
            return []
        return [TestCase(id=TestId(kind="fuzz", path="tests/sources", name="frontend"))]

    def execute(self, case: TestCase, ctx: ExecContext) -> TestResult:
        config = ctx.config
        max_cases = config.fuzz_cases
        if max_cases is None:
            # A time budget on its own is the only limit.
            max_cases = DEFAULT_CASES if config.fuzz_time is None else 10**9
        report = run_campaign(
            ctx.master_seed, SOURCES_DIR, ctx.work_dir,
            max_cases=max_cases, max_seconds=config.fuzz_time,
            # Two compiler processes per slot.
            jobs=max(1, config.jobs // 2), timeout=config.fuzz_timeout,
        )
        seed = seeds.format_seed(ctx.master_seed)
        rate = report.cases / report.seconds if report.seconds else 0.0
        summary = f"{report.cases} cases, {rate:.1f}/s, seed {seed}, {len(report.found)} distinct failures"
        if not report.found:
            return TestResult(case.id, Status.PASS, message=summary, seed=ctx.master_seed)
        blocks = []
        for found in report.found:
            note = "" if found.reproduced else " (NOT reproduced in a fresh compiler process)"
            blocks.append(
                f"- {' | '.join(found.signature)}{note}\n"
                f"  case {found.index} ({found.kind} of {found.origin}), {found.count} hit(s)\n"
                f"  {os.path.join(found.directory, 'minimized.fire')}"
            )
        details = "\n".join(blocks) + (
            f"\nreproduce: python tests/run.py kind:fuzz --seed {seed} --fuzz-cases {report.cases}"
        )
        return TestResult(case.id, Status.FAIL, message=summary, details=details,
                          artifacts=[found.directory for found in report.found], seed=ctx.master_seed)
