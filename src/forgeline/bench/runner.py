"""Benchmark runs: experiments × tasks × reps, resumable and budget-capped."""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from forgeline.config import FactoryConfig
from forgeline.config import load_config as _load_config
from forgeline.domain import TaskSpec
from forgeline.store import RunStore

Run = tuple["Experiment", str, int]


@dataclass(frozen=True)
class Experiment:
    id: str
    description: str
    task_ids: list[str]
    reps: int
    overrides: dict[str, Any] = field(default_factory=dict)


@dataclass
class BenchSummary:
    planned: int
    executed: int
    skipped_completed: int
    stopped_for_budget: bool
    spent_usd: float


def discover_tasks(tasks_dir: Path) -> dict[str, Path]:
    """Task id (from each task.toml) → task directory, sorted by id."""
    found = {}
    for d in Path(tasks_dir).iterdir():
        if (d / "task.toml").is_file():
            with open(d / "task.toml", "rb") as f:
                found[str(tomllib.load(f)["id"])] = d
    return dict(sorted(found.items()))


def load_experiments(path: Path, all_task_ids: Iterable[str]) -> list[Experiment]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    known = list(all_task_ids)
    subset = [str(t) for t in data.get("defaults", {}).get("subset", [])]
    experiments = []
    for exp_id, spec in data.items():
        if exp_id == "defaults":
            continue
        tasks = spec.get("tasks", "all")
        if tasks == "all":
            ids = known
        elif tasks == "subset":
            if not subset:
                raise ValueError(f'{exp_id}: tasks = "subset" but [defaults].subset is empty')
            ids = subset
        elif isinstance(tasks, list):
            ids = [str(t) for t in tasks]
        else:
            raise ValueError(f'{exp_id}: tasks must be "all", "subset" or a list of ids, got {tasks!r}')
        unknown = [t for t in ids if t not in known]
        if unknown:
            raise ValueError(f"{exp_id}: unknown task ids {unknown}")
        reps = int(spec.get("reps", 1))
        if reps < 1:
            raise ValueError(f"{exp_id}: reps must be at least 1, got {reps}")
        experiments.append(
            Experiment(exp_id, str(spec.get("description", "")), list(ids), reps, dict(spec.get("overrides", {})))
        )
    return experiments


def plan_runs(
    experiments: list[Experiment],
    completed: Callable[[str], set[tuple[str, int]]],
    only: set[str] | None = None,
    only_tasks: set[str] | None = None,
) -> list[Run]:
    """Runs still to do, ordered rep → task → experiment, so stopping early leaves balanced results."""
    chosen = [e for e in experiments if only is None or e.id in only]
    done = {e.id: completed(e.id) for e in chosen}
    tasks = sorted({t for e in chosen for t in e.task_ids if only_tasks is None or t in only_tasks})
    plan: list[Run] = []
    for rep in range(max((e.reps for e in chosen), default=0)):
        for task in tasks:
            plan += [
                (e, task, rep) for e in chosen if rep < e.reps and task in e.task_ids and (task, rep) not in done[e.id]
            ]
    return plan


def run_benchmark(
    base_cfg_path: Path | None,
    experiments: list[Experiment],
    task_dirs: dict[str, Path],
    repo_url: str,
    store: RunStore,
    max_usd: float,
    factory_builder: Callable[[FactoryConfig], Any],
    progress: Callable[[str], None] | None = None,
) -> BenchSummary:
    """Run every planned (experiment, task, rep); stop starting runs once ``max_usd`` is spent."""
    plan = plan_runs(experiments, store.completed_keys, only_tasks=set(task_dirs))
    possible = sum(e.reps * sum(1 for t in e.task_ids if t in task_dirs) for e in experiments)
    summary = BenchSummary(len(plan), 0, possible - len(plan), False, 0.0)
    for e, task_id, rep in plan:
        if summary.spent_usd >= max_usd:
            summary.stopped_for_budget = True
            break
        cfg = _load_config(base_cfg_path, e.overrides)
        task = TaskSpec.from_toml(task_dirs[task_id] / "task.toml")
        outcome = factory_builder(cfg).run(task, repo_url, experiment=e.id, rep=rep)
        summary.executed += 1
        summary.spent_usd += outcome.usage.cost_usd
        if progress is not None:
            progress(
                f"{e.id} {task_id} rep {rep}: {outcome.status}/{outcome.decision} "
                f"${outcome.usage.cost_usd:.2f} (spent ${summary.spent_usd:.2f} of ${max_usd:.2f})"
            )
    return summary
