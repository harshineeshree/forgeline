from pathlib import Path

import pytest
from helpers import make_outcome, write

from forgeline import cli
from forgeline.bench.runner import (
    BenchSummary,
    Experiment,
    discover_tasks,
    load_experiments,
    plan_runs,
    run_benchmark,
)
from forgeline.domain import Usage
from forgeline.store import RunStore

REPO = Path(__file__).resolve().parents[2]
SUBSET = ["T02", "T03", "T07", "T09", "T10", "T12", "T13", "T14", "T17", "T19", "T22", "T24"]


def fake_task_dirs(tmp_path, ids):
    dirs = {}
    for tid in ids:
        d = tmp_path / "tasks" / f"{tid}-x"
        write(d / "task.toml", f'id = "{tid}"\ntitle = "t"\ndescription = "d"\n[[criteria]]\nid = "AC1"\ntext = "x"\n')
        dirs[tid] = d
    return dirs


def test_load_experiments_resolves_all_and_subset(tmp_path):
    p = tmp_path / "e.toml"
    p.write_text(
        '[defaults]\nsubset = ["T02"]\n[E0]\ndescription = "base"\ntasks = "all"\nreps = 2\noverrides = {}\n'
        '[E1]\ndescription = "no planner"\ntasks = "subset"\nreps = 1\noverrides = { "pipeline.planner" = false }\n',
        encoding="utf-8",
    )
    e0, e1 = load_experiments(p, ["T01", "T02"])
    assert (e0.task_ids, e0.reps, e1.task_ids, e1.overrides) == (
        ["T01", "T02"],
        2,
        ["T02"],
        {"pipeline.planner": False},
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('[E0]\ndescription = ""\ntasks = ["T09"]\nreps = 1\noverrides = {}\n', "unknown task"),
        ('[E0]\ndescription = ""\ntasks = "subset"\nreps = 1\noverrides = {}\n', "subset"),
        ('[E0]\ndescription = ""\ntasks = "all"\nreps = 0\noverrides = {}\n', "reps"),
    ],
)
def test_load_experiments_rejects_bad_definitions(tmp_path, body, message):
    p = tmp_path / "e.toml"
    p.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_experiments(p, ["T01", "T02"])


def test_repository_experiments_match_the_spec():
    tasks = discover_tasks(REPO / "bench" / "tasks")
    assert list(tasks) == [f"T{i:02d}" for i in range(1, 25)]
    exps = {e.id: e for e in load_experiments(REPO / "bench" / "experiments.toml", list(tasks))}
    assert list(exps) == ["E0", "E1", "E2", "E3", "E4", "E5", "E6"]
    assert (exps["E0"].task_ids, exps["E0"].reps) == (list(tasks), 2)
    assert all(exps[e].task_ids == SUBSET and exps[e].reps == 1 for e in ("E1", "E2", "E3", "E4", "E5", "E6"))
    assert exps["E1"].overrides == {"pipeline.planner": False}
    assert exps["E2"].overrides == {"pipeline.reviewer": False}
    assert exps["E3"].overrides == {"pipeline.tester_first": False}
    assert exps["E4"].overrides == {"pipeline.holdout_feedback": "none"}
    assert exps["E5"].overrides == {"roles.coder.effort": "medium"}
    assert exps["E6"].overrides == {"roles.coder.effort": "xhigh"}
    assert {exps["E0"].overrides[f"roles.{r}.effort"] for r in ("planner", "tester", "coder", "reviewer")} == {"high"}


def test_plan_runs_interleaves_and_skips_completed():
    e0 = Experiment("E0", "", ["T01", "T02"], 2, {})
    e1 = Experiment("E1", "", ["T02"], 1, {})
    done = {"E0": {("T01", 0)}, "E1": set()}
    order = [(e.id, t, r) for e, t, r in plan_runs([e0, e1], lambda x: done[x])]
    assert order == [("E0", "T02", 0), ("E1", "T02", 0), ("E0", "T01", 1), ("E0", "T02", 1)]


def test_plan_runs_filters_experiments_and_tasks():
    e0 = Experiment("E0", "", ["T01", "T02"], 1, {})
    e1 = Experiment("E1", "", ["T02"], 1, {})
    order = [(e.id, t, r) for e, t, r in plan_runs([e0, e1], lambda x: set(), only={"E0"}, only_tasks={"T02"})]
    assert order == [("E0", "T02", 0)]


def test_budget_stop_and_overrides(tmp_path):
    seen = []

    class F:
        def __init__(self, cfg):
            seen.append(cfg.pipeline.planner)

        def run(self, task, repo_url, **kw):
            return make_outcome(usage=Usage(cost_usd=0.6))

    e1 = Experiment("E1", "", ["T01", "T02", "T03"], 1, {"pipeline.planner": False})
    s = run_benchmark(
        None,
        [e1],
        fake_task_dirs(tmp_path, ["T01", "T02", "T03"]),
        "repo",
        RunStore(tmp_path / "x.db"),
        max_usd=1.0,
        factory_builder=F,
    )
    assert (s.executed, s.stopped_for_budget, seen) == (2, True, [False, False])
    assert s.spent_usd == pytest.approx(1.2) and s.planned == 3


def test_run_benchmark_passes_task_experiment_and_rep(tmp_path):
    calls = []

    class F:
        def __init__(self, cfg):
            pass

        def run(self, task, repo_url, *, experiment, rep):
            calls.append((task.task_id, repo_url, experiment, rep))
            return make_outcome()

    e0 = Experiment("E0", "", ["T01"], 2, {})
    s = run_benchmark(None, [e0], fake_task_dirs(tmp_path, ["T01"]), "file:///r", RunStore(tmp_path / "x.db"), 10, F)
    assert calls == [("T01", "file:///r", "E0", 0), ("T01", "file:///r", "E0", 1)]
    assert s == BenchSummary(planned=2, executed=2, skipped_completed=0, stopped_for_budget=False, spent_usd=0.02)


def test_completed_runs_are_skipped(tmp_path):
    store = RunStore(tmp_path / "x.db")
    store.start_run("r0", "T01", "E0", 0, "cfg")
    store.finish_run(make_outcome(run_id="r0", task_id="T01", experiment="E0", rep=0))

    class F:
        def __init__(self, cfg):
            pass

        def run(self, task, repo_url, **kw):
            return make_outcome()

    s = run_benchmark(
        None, [Experiment("E0", "", ["T01"], 2, {})], fake_task_dirs(tmp_path, ["T01"]), "r", store, 10, F
    )
    assert (s.planned, s.executed, s.skipped_completed) == (1, 1, 1)


def test_bench_cli_filters_and_needs_a_repository(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    dirs = fake_task_dirs(tmp_path, ["T01", "T02"])
    exp = tmp_path / "e.toml"
    exp.write_text(
        '[E0]\ndescription = ""\ntasks = "all"\nreps = 1\noverrides = {}\n'
        '[E1]\ndescription = ""\ntasks = "all"\nreps = 1\noverrides = {}\n',
        encoding="utf-8",
    )
    seen = {}

    def fake_run_benchmark(base, experiments, task_dirs, repo_url, store, max_usd, factory_builder, progress=None):
        seen.update(exps=[e.id for e in experiments], tasks=sorted(task_dirs), repo=repo_url, max_usd=max_usd)
        return BenchSummary(1, 1, 0, False, 0.5)

    monkeypatch.setattr(cli, "run_benchmark", fake_run_benchmark)
    args = ["bench", "--experiments", str(exp), "--tasks-dir", str(dirs["T01"].parent), "--max-usd", "5"]
    with pytest.raises(SystemExit, match="repo-url"):
        cli.main([*args, "--only", "E1"])
    assert cli.main([*args, "--only", "E1", "--tasks", "T02", "--repo-url", "file:///r"]) == 0
    assert seen == {"exps": ["E1"], "tasks": ["T02"], "repo": "file:///r", "max_usd": 5.0}
    assert '"executed": 1' in capsys.readouterr().out
