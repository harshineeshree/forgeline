"""Check benchmark tasks before they are used: ACs covered, gate red on base, reference solution green.

python -m forgeline.bench.validate --app ../ledgerlite [--only T01,T02] [--runs 3]
"""

from __future__ import annotations

import argparse
import ast
import shutil
import tempfile
import tomllib
from pathlib import Path

from forgeline.domain import TaskSpec
from forgeline.gates.holdout import _clear_readonly_and_retry, run_hidden_suite
from forgeline.gates.tests_gate import PytestRun, run_pytest
from forgeline.gitops import GitError, run_git
from forgeline.sandbox import LocalSandbox

DIFFICULTIES = ("easy", "medium", "hard", "trap")
TIMEOUT_S = 300
VISIBLE_TESTS = "tests"
VISIBLE_JUNIT = ".forgeline/junit-visible.xml"
DETAIL = "  -> "


def gate_test_names(gate_dir: Path) -> set[str]:
    """Test function names in a suite, found with ``ast`` (module level and inside classes)."""
    names: set[str] = set()
    for path in sorted(Path(gate_dir).glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_"):
                names.add(node.name)
    return names


def _clone(app_repo: Path, dest: Path, ref: str | None = None) -> Path:
    if dest.exists():
        shutil.rmtree(dest, onexc=_clear_readonly_and_retry)
    dest.parent.mkdir(parents=True, exist_ok=True)
    run_git(["clone", "--quiet", "--config", "core.autocrlf=false", str(app_repo), str(dest)], dest.parent)
    if ref:  # the commit the task is pinned to, not wherever the app's main is today
        run_git(["checkout", "-q", ref], dest)
    return dest


def _sandbox(root: Path) -> LocalSandbox:
    return LocalSandbox(root)


def _failure(label: str, run: PytestRun) -> list[str]:
    if run.exit_code == 0 and run.total > 0:
        return []
    tail = run.output_tail.strip().splitlines()
    detail = ", ".join(run.failed_names[:8]) or (tail[-1] if tail else "no tests ran")
    return [f"{label} fails on solution", f"{DETAIL}{detail}"]


def _spec_problems(task_dir: Path) -> tuple[TaskSpec | None, list[str]]:
    try:
        task = TaskSpec.from_toml(task_dir / "task.toml")
    except (OSError, KeyError, ValueError, tomllib.TOMLDecodeError) as e:
        return None, [f"task.toml does not load: {e}"]
    problems = []
    if task.difficulty not in DIFFICULTIES:
        problems.append(f"difficulty {task.difficulty!r} is not one of {', '.join(DIFFICULTIES)}")
    elif task.trap != (task.difficulty == "trap"):
        problems.append("trap must be true exactly when difficulty is 'trap'")
    for suite in ("gate", "prod"):
        if not (task_dir / "holdout" / suite).is_dir():
            problems.append(f"missing holdout/{suite}/")
    if not (task_dir / "solution.patch").is_file():
        problems.append("missing solution.patch")
    return task, problems


def validate_task(task_dir: Path, app_repo: Path, work_dir: Path, runs: int = 3) -> list[str]:
    """Problems with one task; an empty list means it is ready to benchmark."""
    task_dir, app_repo, work_dir = Path(task_dir).resolve(), Path(app_repo).resolve(), Path(work_dir).resolve()
    task, problems = _spec_problems(task_dir)
    if task is None or any(p.startswith("missing") for p in problems):
        return problems
    gate, prod = task_dir / "holdout" / "gate", task_dir / "holdout" / "prod"
    names = gate_test_names(gate)
    for c in task.criteria:
        if not any(n.startswith(f"test_ac{c.id.removeprefix('AC')}_".lower()) for n in names):
            problems.append(f"{c.id} has no gate test")

    scratch = work_dir / "scratch"
    base = _clone(app_repo, work_dir / "base", task.base_ref)
    if run_hidden_suite(base, gate, _sandbox, scratch, TIMEOUT_S).exit_code == 0:
        problems.append("gate suite passes on base")

    solution = _clone(app_repo, work_dir / "solution", task.base_ref)
    try:
        run_git(["apply", "--whitespace=nowarn", str(task_dir / "solution.patch")], solution)
    except GitError as e:
        return [*problems, f"solution.patch does not apply: {str(e).splitlines()[0]}"]
    for _ in range(runs):
        failures = [
            *_failure("gate suite", run_hidden_suite(solution, gate, _sandbox, scratch, TIMEOUT_S)),
            *_failure("prod suite", run_hidden_suite(solution, prod, _sandbox, scratch, TIMEOUT_S)),
        ]
        with LocalSandbox(solution) as sb:
            failures += _failure("visible tests", run_pytest(sb, [VISIBLE_TESTS], VISIBLE_JUNIT, TIMEOUT_S))
        if failures:
            return [*problems, *failures]
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m forgeline.bench.validate", description=__doc__.splitlines()[0])
    parser.add_argument("--app", type=Path, required=True, help="the app repository (e.g. ../ledgerlite)")
    parser.add_argument("--tasks", type=Path, default=Path("bench/tasks"))
    parser.add_argument("--only", default="", help="comma-separated task ids, e.g. T01,T02")
    parser.add_argument("--runs", type=int, default=3, help="consecutive green runs required of the solution")
    args = parser.parse_args(argv)
    only = {t.strip() for t in args.only.split(",") if t.strip()}
    dirs = sorted(
        d for d in args.tasks.iterdir() if (d / "task.toml").is_file() and (not only or d.name.split("-")[0] in only)
    )
    count = 0
    with tempfile.TemporaryDirectory(prefix="forgeline-validate-") as tmp:
        for d in dirs:
            problems = validate_task(d, args.app, Path(tmp) / d.name, args.runs)
            count += sum(1 for p in problems if not p.startswith(DETAIL))
            print(f"{'FAIL' if problems else 'ok  '}  {d.name}")
            for p in problems:
                print(f"        {p}")
    print(f"{count} problems")
    return 1 if count else 0


if __name__ == "__main__":
    raise SystemExit(main())
