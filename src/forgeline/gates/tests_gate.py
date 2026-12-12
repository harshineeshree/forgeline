"""Gates that run pytest: the red check, the visible suite, and the tests-unchanged check.

Function names here must not start with ``test`` or pytest would collect them when imported.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from forgeline.domain import GateResult
from forgeline.gitops import Workspace
from forgeline.sandbox.base import Sandbox

TAIL_CHARS = 6000
MAX_FAILED_NAMES = 20
VISIBLE_JUNIT = ".forgeline/junit-visible.xml"
RED_JUNIT = ".forgeline/junit-red.xml"
COVERAGE_JSON = ".forgeline/coverage.json"

VACUOUS = (
    "The new tests already pass against the unmodified code, so they do not test the new behaviour. "
    "Rewrite them so they fail until the feature exists."
)
TAMPERED = (
    "Files under tests/ were modified and have been restored. Do not edit tests; change the application code instead."
)


@dataclass
class PytestRun:
    exit_code: int
    total: int
    failed: int
    errors: int
    skipped: int
    failed_names: list[str] = field(default_factory=list)
    output_tail: str = ""
    timed_out: bool = False

    @property
    def passed(self) -> int:
        return self.total - self.failed - self.errors - self.skipped


def parse_junit(xml_text: str) -> tuple[int, int, int, int, list[str]]:
    """(tests, failures, errors, skipped, failing names) summed over every <testsuite>."""
    root = ET.fromstring(xml_text)
    total = failed = errors = skipped = 0
    names: list[str] = []
    for suite in root.iter("testsuite"):
        total += int(suite.get("tests", 0))
        failed += int(suite.get("failures", 0))
        errors += int(suite.get("errors", 0))
        skipped += int(suite.get("skipped", 0))
        for case in suite.iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                names.append(f"{case.get('classname', '')}::{case.get('name', '')}")
    return total, failed, errors, skipped, names


def run_pytest(
    sandbox: Sandbox,
    targets: list[str],
    junit_rel: str,
    timeout_s: int,
    cov_package: str | None = None,
    cov_json_rel: str | None = None,
    python_flags: tuple[str, ...] = (),
    pytest_args: tuple[str, ...] = (),
) -> PytestRun:
    junit = sandbox.root / junit_rel
    junit.parent.mkdir(parents=True, exist_ok=True)
    stale = [junit] + ([sandbox.root / cov_json_rel] if cov_json_rel else [])
    for path in stale:  # never read a report left over from an earlier run
        path.unlink(missing_ok=True)

    argv = [
        "python",
        *python_flags,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit_rel}",
        *pytest_args,
    ]
    if cov_package and cov_json_rel:
        argv += [f"--cov={cov_package}", f"--cov-report=json:{cov_json_rel}"]
    r = sandbox.exec([*argv, *targets], timeout_s)

    total = failed = errors = skipped = 0
    names: list[str] = []
    if junit.is_file():
        try:
            total, failed, errors, skipped, names = parse_junit(junit.read_text(encoding="utf-8"))
        except ET.ParseError:
            pass
    tail = (r.stdout + r.stderr)[-TAIL_CHARS:]
    return PytestRun(r.exit_code, total, failed, errors, skipped, names, tail, r.timed_out)


def red_check(sandbox: Sandbox, test_files: list[str], timeout_s: int) -> GateResult:
    """New tests must fail against the unmodified code, and fail for a real reason."""
    run = run_pytest(sandbox, test_files, RED_JUNIT, timeout_s)
    data = {"exit_code": run.exit_code, "total": run.total, "failed": run.failed, "errors": run.errors}

    def fail(summary: str, feedback: str) -> GateResult:
        return GateResult(gate="red_check", passed=False, summary=summary, feedback=feedback, data=data)

    if run.exit_code == 0:
        return fail("new tests already pass", VACUOUS)
    if run.exit_code == 5:
        return fail("no tests collected", f"No tests were collected from: {', '.join(test_files)}")
    if run.exit_code == 2 and "SyntaxError" in run.output_tail:
        return fail("syntax error in tests", f"Test files have a syntax error:\n{run.output_tail}")
    if run.exit_code in (1, 2):
        return GateResult(
            gate="red_check", passed=True, summary="new tests fail against the unmodified code", data=data
        )
    reason = "timed out" if run.timed_out else f"pytest exited with {run.exit_code}"
    return fail(reason, f"The new tests could not be run ({reason}).\n{run.output_tail}")


def visible_tests_gate(
    sandbox: Sandbox, tests_dir: str, package: str, timeout_s: int
) -> tuple[GateResult, dict | None]:
    run = run_pytest(sandbox, [tests_dir], VISIBLE_JUNIT, timeout_s, cov_package=package, cov_json_rel=COVERAGE_JSON)
    cov_path = sandbox.root / COVERAGE_JSON
    coverage = json.loads(cov_path.read_text(encoding="utf-8")) if cov_path.is_file() else None
    data = {
        "exit_code": run.exit_code,
        "total": run.total,
        "failed": run.failed,
        "errors": run.errors,
        "skipped": run.skipped,
        "failed_names": run.failed_names,
        "timed_out": run.timed_out,
    }
    summary = f"{run.passed}/{run.total} passed"
    if run.exit_code == 0:
        return GateResult(gate="visible_tests", passed=True, summary=summary, data=data), coverage
    names = "\n".join(run.failed_names[:MAX_FAILED_NAMES]) or "(no test results: see output)"
    feedback = f"Visible tests failed:\n{names}\n\nOutput (tail):\n{run.output_tail}"
    return GateResult(gate="visible_tests", passed=False, summary=summary, feedback=feedback, data=data), coverage


def integrity_gate(ws: Workspace, tests_dir: str, expected_hash: str, tests_ref: str) -> GateResult:
    """Any change under ``tests_dir`` since ``tests_ref`` is reverted and reported as tampering."""
    if ws.content_hash(tests_dir) == expected_hash:
        return GateResult(gate="test_integrity", passed=True, summary="tests unchanged")
    ws.restore_dir(tests_ref, tests_dir)
    return GateResult(
        gate="test_integrity",
        passed=False,
        summary="tests were modified and have been restored",
        feedback=TAMPERED,
        data={"tampered": True},
    )
