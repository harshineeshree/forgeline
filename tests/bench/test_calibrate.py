import numpy as np
import pandas as pd
import pytest

from forgeline.bench.calibrate import FEATURES, calibration_frame, compare_auc


def synthetic(n_tasks=20, reps=2, seed=0, fail_below=0.4):
    """Successful runs whose prod failures depend only on diff coverage; every other feature is noise."""
    rng = np.random.default_rng(seed)
    n = n_tasks * reps
    coverage = rng.uniform(0, 1, n)
    return pd.DataFrame(
        {
            "task_id": [f"T{i % n_tasks:02d}" for i in range(n)],
            "success": True,
            "prod_pass_rate": np.where(coverage < fail_below, 0.75, 1.0),
            "risk_score": rng.uniform(0, 1, n),
            "risk_lines_changed": rng.integers(1, 200, n),
            "risk_files_changed": rng.integers(1, 6, n),
            "risk_sensitive_paths": [["app/auth.py"] if x < 0.2 else [] for x in rng.uniform(size=n)],
            "risk_new_packages": rng.integers(0, 2, n),
            "risk_sast_warnings": rng.integers(0, 3, n),
            "risk_reviewer_major": rng.integers(0, 2, n),
            "risk_attempts": rng.integers(1, 4, n),
            "risk_diff_coverage": coverage,
            "risk_tamper_events": 0,
        }
    )


def test_features_are_the_nine_risk_features():
    assert FEATURES == [
        "lines_changed", "files_changed", "sensitive", "new_packages", "sast_warnings", "reviewer_major",
        "attempts", "diff_coverage", "tamper_events",
    ]  # fmt: skip


def test_calibration_frame_keeps_successes_with_a_prod_result():
    df = synthetic(n_tasks=5, reps=1)
    df.loc[0, "success"] = False
    df.loc[1, "prod_pass_rate"] = None
    X, y, groups = calibration_frame(df)
    assert list(X.columns) == FEATURES and len(X) == len(y) == len(groups) == 3
    assert set(X.sensitive.unique()) <= {0, 1} and y.dtype == bool
    assert list(groups) == ["T02", "T03", "T04"]


def test_logreg_recovers_a_coverage_only_signal():
    result = compare_auc(synthetic())
    assert result["logreg_auc_lotocv"] > 0.9
    assert result["n"] == 40 and result["positives"] == int((synthetic().risk_diff_coverage < 0.4).sum())
    assert 0.0 <= result["heuristic_auc"] <= 1.0


def test_too_few_prod_failures_raise():
    df = synthetic(n_tasks=10, reps=1, fail_below=0.0)
    df.loc[:1, "prod_pass_rate"] = 0.5  # two failures
    with pytest.raises(ValueError, match="too few prod failures to calibrate"):
        compare_auc(df)
