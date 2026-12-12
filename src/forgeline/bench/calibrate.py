"""Exploratory risk calibration (spec stretch): does a learned model rank prod failures better than the
hand-set risk score? Needs the ``calib`` extra (scikit-learn).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = [
    "lines_changed", "files_changed", "sensitive", "new_packages", "sast_warnings", "reviewer_major",
    "attempts", "diff_coverage", "tamper_events",
]  # fmt: skip


def _rows(df: pd.DataFrame) -> pd.DataFrame:
    """Successful runs with a prod result and a risk assessment."""
    prod = pd.to_numeric(df["prod_pass_rate"], errors="coerce")
    return df[df["success"].astype(bool) & prod.notna() & df["risk_lines_changed"].notna()]


def calibration_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """``X`` (the nine risk features), ``y`` (prod suite not fully passing) and ``groups`` (task ids)."""
    rows = _rows(df)
    columns = {
        f: rows["risk_sensitive_paths"].map(lambda p: int(bool(p))) if f == "sensitive" else rows[f"risk_{f}"]
        for f in FEATURES
    }
    X = pd.DataFrame(columns).astype(float)
    y = (pd.to_numeric(rows["prod_pass_rate"]) < 1.0).astype(bool)
    return X, y, rows["task_id"]


def compare_auc(df: pd.DataFrame) -> dict:
    """ROC AUC of the heuristic risk score against a logistic regression scored leave-one-task-out."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import LeaveOneGroupOut
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    X, y, groups = calibration_frame(df)
    positives = int(y.sum())
    if positives < 3:
        raise ValueError("too few prod failures to calibrate")
    if positives == len(y):
        raise ValueError("no fully passing prod runs to compare against")
    predicted = np.empty(len(y))
    for train, test in LeaveOneGroupOut().split(X, y, groups):
        if y.iloc[train].nunique() < 2:  # a held-out task took every failure: fall back to the base rate
            predicted[test] = y.iloc[train].mean()
            continue
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(X.iloc[train], y.iloc[train])
        predicted[test] = model.predict_proba(X.iloc[test])[:, 1]
    heuristic = pd.to_numeric(_rows(df)["risk_score"], errors="coerce").fillna(0)
    return {
        "heuristic_auc": float(roc_auc_score(y, heuristic)),
        "logreg_auc_lotocv": float(roc_auc_score(y, predicted)),
        "n": len(y),
        "positives": positives,
    }
