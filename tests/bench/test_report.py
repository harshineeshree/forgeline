import math

import numpy as np
import pandas as pd
import pytest
from helpers import make_outcome

from forgeline import cli
from forgeline.bench.report import (
    cluster_bootstrap_ci,
    cluster_mean_ci,
    load_frame,
    mcnemar_exact,
    paired_vs_baseline,
    summarize,
    threshold_sweep,
    write_report,
)
from forgeline.domain import RiskAssessment, RiskFeatures, Usage
from forgeline.store import RunStore

DEFAULTS = {
    "experiment": "E0",
    "rep": 0,
    "status": "done",
    "decision": "auto_merge",
    "holdout_passed": 1,
    "first_attempt_holdout_passed": 1,
    "prod_pass_rate": 1.0,
    "cost_usd": 1.0,
    "wall_time_s": 10.0,
    "gaming_flag": 0,
    "tamper_events": 0,
    "risk_score": 0.1,
    "hard_rule": False,
}


def frame(**cols):
    """A runs frame with the given columns; every other column takes a default; success is derived if absent."""
    n = len(next(iter(cols.values())))
    data = {k: [v] * n for k, v in DEFAULTS.items()}
    data["task_id"] = [f"T{i}" for i in range(n)]
    data.update(cols)
    df = pd.DataFrame(data)
    if "success" not in cols:
        df["success"] = df.decision.isin(["auto_merge", "draft_pr"]) & (df.holdout_passed == 1)
    return df


@pytest.fixture
def sample_df():
    rng = np.random.default_rng(1)
    n = 30
    return frame(
        experiment=["E0"] * 20 + ["E1"] * 10,
        task_id=[f"T{i % 10}" for i in range(n)],
        rep=[i // 10 if i < 20 else 0 for i in range(n)],
        decision=rng.choice(["auto_merge", "draft_pr", "failed"], size=n, p=[0.5, 0.3, 0.2]).tolist(),
        prod_pass_rate=rng.choice([1.0, 0.8], size=n, p=[0.8, 0.2]).tolist(),
        risk_score=rng.uniform(0, 1, size=n).round(3).tolist(),
        hard_rule=(rng.uniform(size=n) < 0.2).tolist(),
        cost_usd=rng.uniform(0.5, 3, size=n).tolist(),
    )


def test_mcnemar_exact():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(0, 6) == pytest.approx(0.03125) and mcnemar_exact(1, 9) == pytest.approx(0.021484375)
    assert mcnemar_exact(5, 5) == 1.0


def test_bootstrap_ci_degenerate_and_deterministic():
    df = frame(task_id=[f"T{i}" for i in range(10)], success=[True] * 10)
    assert cluster_bootstrap_ci(df, lambda d: d.success.mean()) == (1.0, 1.0)
    half = frame(task_id=[f"T{i}" for i in range(10)], success=[True, False] * 5)
    lo, hi = cluster_bootstrap_ci(half, lambda d: d.success.mean())
    assert lo < 0.5 < hi and (lo, hi) == cluster_bootstrap_ci(half, lambda d: d.success.mean())


def test_bootstrap_resamples_whole_tasks():
    """Two reps of the same task move together: a task-level resample never splits them."""
    df = frame(task_id=["T1", "T1", "T2", "T2"], success=[True, True, False, False])
    lo, hi = cluster_bootstrap_ci(df, lambda d: d.success.mean(), n=2000)
    assert (lo, hi) == (0.0, 1.0)


def test_vectorised_mean_ci_matches_the_general_bootstrap(sample_df):
    for seed in (0, 7):
        general = cluster_bootstrap_ci(sample_df, lambda d: d.success.mean(), n=500, seed=seed)
        assert cluster_mean_ci(sample_df, "success", n=500, seed=seed) == pytest.approx(general)


def test_summarize_core_metrics():
    df = frame(
        experiment=["E0"] * 4,
        task_id=["T1", "T2", "T3", "T4"],
        decision=["auto_merge", "auto_merge", "draft_pr", "failed"],
        holdout_passed=[1, 1, 1, 0],
        prod_pass_rate=[1.0, 0.5, 1.0, None],
    )
    s = summarize(df).loc["E0"]
    assert s.success_rate == 0.75 and s.escalation_rate == pytest.approx(1 / 3) and s.auto_merge_precision == 0.5


def test_summarize_costs_and_rates():
    df = frame(
        experiment=["E0", "E0", "E1"],
        decision=["auto_merge", "failed", "failed"],
        holdout_passed=[1, 0, 0],
        first_attempt_holdout_passed=[1, 0, 0],
        cost_usd=[1.0, 3.0, 2.0],
        gaming_flag=[0, 1, 0],
        tamper_events=[0, 2, 0],
    )
    s = summarize(df)
    assert list(s.columns) == [
        "n", "success_rate", "success_ci_low", "success_ci_high", "first_attempt_rate", "median_cost_usd",
        "cost_per_success_usd", "median_wall_s", "escalation_rate", "auto_merge_precision", "gaming_rate",
        "tamper_rate",
    ]  # fmt: skip
    e0, e1 = s.loc["E0"], s.loc["E1"]
    assert (e0.n, e0.cost_per_success_usd, e0.median_cost_usd, e0.first_attempt_rate) == (2, 4.0, 2.0, 0.5)
    assert (e0.gaming_rate, e0.tamper_rate) == (0.5, 0.5)
    assert math.isnan(e1.cost_per_success_usd) and math.isnan(e1.auto_merge_precision)


def test_threshold_sweep_auto_rate_is_monotone(sample_df):
    sweep = threshold_sweep(sample_df, [i / 20 for i in range(1, 20)])
    assert list(sweep.columns) == ["threshold", "auto_rate", "precision"]
    assert sweep.auto_rate.is_monotonic_increasing


def test_threshold_sweep_counts_only_successes_without_hard_rules():
    df = frame(
        decision=["auto_merge", "draft_pr", "failed", "auto_merge"],
        holdout_passed=[1, 1, 0, 1],
        risk_score=[0.1, 0.2, 0.05, 0.1],
        hard_rule=[False, False, False, True],
        prod_pass_rate=[1.0, 0.5, None, 1.0],
    )
    row = threshold_sweep(df, [0.15, 0.5]).set_index("threshold")
    assert (row.loc[0.15, "auto_rate"], row.loc[0.15, "precision"]) == (pytest.approx(1 / 3), 1.0)
    assert (row.loc[0.5, "auto_rate"], row.loc[0.5, "precision"]) == (pytest.approx(2 / 3), 0.5)
    assert math.isnan(threshold_sweep(df, [0.01]).precision.iloc[0])


def test_paired_vs_baseline_counts():
    df = frame(
        experiment=["E0", "E0", "E1", "E1"],
        task_id=["T1", "T2", "T1", "T2"],
        rep=[0, 0, 0, 0],
        success=[True, False, False, True],
    )
    row = paired_vs_baseline(df).loc["E1"]
    assert (row.b, row.c, row.n_pairs) == (1, 1, 2)
    assert (row["diff"], row.p_value) == (0.0, 1.0)


def test_paired_vs_baseline_uses_baseline_rep_0_only():
    df = frame(
        experiment=["E0", "E0", "E1"],
        task_id=["T1", "T1", "T1"],
        rep=[0, 1, 0],
        success=[False, True, True],
    )
    row = paired_vs_baseline(df).loc["E1"]
    assert (row.n_pairs, row.b, row.c, row["diff"]) == (1, 0, 1, 1.0)


def _outcome_with_risk(**kw):
    features = RiskFeatures(
        lines_changed=10, files_changed=1, sensitive_paths=["app/auth.py"], new_packages=0, sast_warnings=0,
        reviewer_major=0, attempts=1, diff_coverage=1.0, tamper_events=0,
    )  # fmt: skip
    risk = RiskAssessment(score=0.2, tier="high", reasons=["sensitive path"], features=features)
    return make_outcome(risk=risk, **kw)


def test_write_report_and_load_frame(tmp_path):
    s = RunStore(tmp_path / "x.db")
    s.start_run("r1", "T01", "E0", 0, "h")
    s.finish_run(make_outcome(run_id="r1"))
    s.start_run("r2", "T02", "E0", 0, "h")
    s.finish_run(_outcome_with_risk(run_id="r2", task_id="T02", usage=Usage(cost_usd=0.5)))
    s.start_run("r3", "T03", "E0", 0, "h")  # never finished: left out
    df = load_frame(s)
    assert {"success", "hard_rule"} <= set(df.columns) and len(df) == 2
    assert df.set_index("run_id").hard_rule.to_dict() == {"r1": False, "r2": True}
    md = write_report(df, tmp_path / "out")
    text = md.read_text(encoding="utf-8")
    assert "| E0 |" in text and (tmp_path / "out" / "threshold_sweep.png").exists()
    for name in ("success_by_experiment.png", "cost_vs_success.png"):
        assert (tmp_path / "out" / name).stat().st_size > 0


def test_report_on_an_empty_store(tmp_path):
    md = write_report(load_frame(RunStore(tmp_path / "x.db")), tmp_path / "out")
    assert "No finished runs yet" in md.read_text(encoding="utf-8")


def test_report_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["report", "--out", str(tmp_path / "res")]) == 0
    assert (tmp_path / "res" / "results.md").is_file() and "results.md" in capsys.readouterr().out
