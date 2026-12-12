"""Explainable risk score that decides auto-merge versus a draft PR for a human (spec §8)."""

from __future__ import annotations

from fnmatch import fnmatchcase

from forgeline.config import RiskConfig
from forgeline.domain import Review, RiskAssessment, RiskFeatures
from forgeline.gates.diffstat import DiffSummary
from forgeline.gates.security import SecurityReport

# A term reaches its full weight at these values.
LINES_CAP = 400
FILES_CAP = 10
WARNINGS_CAP = 3
MAJOR_CAP = 2


def extract_features(
    diff: DiffSummary,
    security: SecurityReport | None,
    review: Review | None,
    attempts: int,
    diff_cov: float,
    tamper_events: int,
    sensitive_globs: list[str],
) -> RiskFeatures:
    return RiskFeatures(
        lines_changed=diff.lines_added + diff.lines_deleted,
        files_changed=len(diff.files),
        sensitive_paths=[f for f in diff.files if any(fnmatchcase(f, g) for g in sensitive_globs)],
        new_packages=len(security.new_packages) if security else 0,
        sast_warnings=security.sast_warnings if security else 0,
        reviewer_major=sum(1 for i in review.issues if i.severity == "major") if review else 0,
        attempts=attempts,
        diff_coverage=diff_cov,
        tamper_events=tamper_events,
    )


def score_risk(f: RiskFeatures, cfg: RiskConfig, max_attempts: int) -> RiskAssessment:
    w = cfg.weights
    attempts_frac = 0.0 if max_attempts <= 1 else min(max(f.attempts - 1, 0) / (max_attempts - 1), 1.0)
    terms = [
        ("lines", w["lines"] * min(f.lines_changed / LINES_CAP, 1.0), f"{f.lines_changed} lines changed"),
        ("files", w["files"] * min(f.files_changed / FILES_CAP, 1.0), f"{f.files_changed} files changed"),
        (
            "coverage_gap",
            w["coverage_gap"] * (1.0 - min(max(f.diff_coverage, 0.0), 1.0)),
            f"{f.diff_coverage:.0%} of added lines covered",
        ),
        (
            "sast_warnings",
            w["sast_warnings"] * min(f.sast_warnings / WARNINGS_CAP, 1.0),
            f"{f.sast_warnings} SAST warnings",
        ),
        (
            "reviewer_major",
            w["reviewer_major"] * min(f.reviewer_major / MAJOR_CAP, 1.0),
            f"{f.reviewer_major} major review issues",
        ),
        ("attempts", w["attempts"] * attempts_frac, f"{f.attempts} of {max_attempts} attempts used"),
    ]
    score = round(sum(value for _, value, _ in terms), 6)
    reasons = [f"{name}: +{value:.2f} ({detail})" for name, value, detail in terms if value > 0]

    hard = []
    if f.sensitive_paths:
        hard.append(f"hard rule: sensitive paths changed ({', '.join(f.sensitive_paths)})")
    if f.new_packages:
        hard.append(f"hard rule: {f.new_packages} new package(s) added")
    if f.tamper_events:
        hard.append(f"hard rule: {f.tamper_events} test tampering event(s)")

    tier = "low" if score < cfg.threshold and not hard else "high"
    return RiskAssessment(score=score, tier=tier, reasons=reasons + hard, features=f)
