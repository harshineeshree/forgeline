"""Hidden acceptance checks the agents never see.

The suite lives outside the workspace. For each run the workspace is copied to a scratch
directory, the suite is copied into that copy, pytest runs there in its own sandbox, and the
copy is deleted, so no hidden test ever reaches the agents' workspace or git history. Agents
are told only which acceptance criteria failed, never test names, inputs or output.

Everything in the copy except the suite is agent-written, so nothing in it may change how the
suite runs: pytest starts isolated (``python -I``, so a planted ``pytest.py`` cannot replace it),
reads only a config file Forgeline writes (``-c``, so no workspace ``addopts`` or plugins), and
loads conftest files only from inside the suite (``--confcutdir``). Every hidden test must run
and pass: a skipped hidden test is a failed check.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from forgeline.domain import GateResult
from forgeline.gates.tests_gate import PytestRun, run_pytest
from forgeline.sandbox.base import Sandbox

AC_TEST_RE = re.compile(r"test_ac(\d+)_", re.IGNORECASE)
HOLDOUT_DIRNAME = ".forgeline_holdout"
HIDDEN_JUNIT = ".forgeline/junit-hidden.xml"
HIDDEN_INI = "hidden-pytest.ini"  # written next to the copy, never inside it
_IGNORE = shutil.ignore_patterns(".git", ".forgeline", "__pycache__", ".pytest_cache", HOLDOUT_DIRNAME)

SandboxFactory = Callable[[Path], Sandbox]


def failed_criteria(failed_names: list[str]) -> list[str]:
    """``AC<N>`` ids parsed from test names, unique, sorted by N; ``UNTAGGED`` last if any name has none."""
    numbers: set[int] = set()
    untagged = False
    for name in failed_names:
        m = AC_TEST_RE.search(name)
        if m:
            numbers.add(int(m.group(1)))
        else:
            untagged = True
    return [f"AC{n}" for n in sorted(numbers)] + (["UNTAGGED"] if untagged else [])


def holdout_feedback(failed: list[str], mode: Literal["criteria", "none"]) -> str:
    ids = [c for c in failed if c != "UNTAGGED"]
    if mode == "none" or not ids:
        return "Hidden acceptance checks failed."
    return (
        f"Hidden acceptance checks failed for: {', '.join(ids)}. Re-read these criteria and make the "
        "implementation handle them in general, not only the visible test examples."
    )


def _clear_readonly_and_retry(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def run_hidden_suite(
    ws_root: Path, suite_dir: Path, sandbox_factory: SandboxFactory, scratch_dir: Path, timeout_s: int
) -> PytestRun:
    copy = (Path(scratch_dir) / "ws").resolve()
    ini = copy.parent / HIDDEN_INI
    if copy.exists():
        shutil.rmtree(copy, onexc=_clear_readonly_and_retry)
    copy.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(ws_root, copy, ignore=_IGNORE)
        shutil.copytree(suite_dir, copy / HOLDOUT_DIRNAME)
        ini.write_text(f"[pytest]\npythonpath = {copy.name}\n", encoding="utf-8")  # relative to the ini's folder
        isolation = ("-c", str(ini), f"--rootdir={copy}", f"--confcutdir={copy / HOLDOUT_DIRNAME}")
        with sandbox_factory(copy) as sb:
            return run_pytest(
                sb, [HOLDOUT_DIRNAME], HIDDEN_JUNIT, timeout_s, python_flags=("-I", "-B"), pytest_args=isolation
            )
    finally:
        if copy.exists():
            shutil.rmtree(copy, onexc=_clear_readonly_and_retry)
        ini.unlink(missing_ok=True)


def holdout_gate(
    ws_root: Path,
    holdout_dir: Path,
    sandbox_factory: SandboxFactory,
    scratch_dir: Path,
    mode: Literal["criteria", "none"],
    timeout_s: int,
) -> GateResult:
    suite = Path(holdout_dir) / "gate"
    if not suite.is_dir():
        raise FileNotFoundError(f"no holdout gate suite at {suite}")
    run = run_hidden_suite(ws_root, suite, sandbox_factory, scratch_dir, timeout_s)
    failed = failed_criteria(run.failed_names)
    data = {"total": run.total, "failed": run.failed + run.errors, "failed_criteria": failed}
    summary = f"{run.passed}/{run.total} hidden checks passed"
    if run.exit_code == 0 and run.total > 0 and run.passed == run.total:  # skipped hidden tests never count
        return GateResult(gate="holdout", passed=True, summary=summary, data=data)
    return GateResult(gate="holdout", passed=False, summary=summary, feedback=holdout_feedback(failed, mode), data=data)


def prod_check(
    ws_root: Path, holdout_dir: Path, sandbox_factory: SandboxFactory, scratch_dir: Path, timeout_s: int
) -> tuple[float, list[str]]:
    """Pass rate on the larger "production" suite, measured after the run; never shown to agents."""
    suite = Path(holdout_dir) / "prod"
    if not suite.is_dir():
        raise FileNotFoundError(f"no prod suite at {suite}")
    run = run_hidden_suite(ws_root, suite, sandbox_factory, scratch_dir, timeout_s)
    rate = run.passed / run.total if run.total else 0.0
    return rate, run.failed_names
