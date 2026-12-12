import pytest

from forgeline.domain import Review, ReviewIssue, RiskFeatures
from forgeline.gates.diffstat import DiffSummary
from forgeline.gates.security import SecurityReport
from forgeline.risk import extract_features, score_risk


def F(**kw):
    base = {
        "lines_changed": 40,
        "files_changed": 2,
        "sensitive_paths": [],
        "new_packages": 0,
        "sast_warnings": 0,
        "reviewer_major": 0,
        "attempts": 1,
        "diff_coverage": 1.0,
        "tamper_events": 0,
    }
    return RiskFeatures(**{**base, **kw})


def test_small_clean_change_is_low(cfg):
    a = score_risk(F(), cfg.risk, 3)
    assert a.score == pytest.approx(0.04) and a.tier == "low"
    assert a.reasons == ["lines: +0.02 (40 lines changed)", "files: +0.02 (2 files changed)"]


def test_everything_maxed_scores_one(cfg):
    a = score_risk(
        F(lines_changed=900, files_changed=12, diff_coverage=0.0, sast_warnings=5, reviewer_major=4, attempts=3),
        cfg.risk,
        3,
    )
    assert a.score == pytest.approx(1.0) and a.tier == "high" and len(a.reasons) == 6


def test_threshold_is_exclusive(cfg):
    assert score_risk(F(lines_changed=0, files_changed=10, diff_coverage=0.0), cfg.risk, 3).tier == "high"


def test_attempts_term_is_zero_with_a_single_attempt_budget(cfg):
    assert score_risk(F(attempts=1), cfg.risk, 1).score == score_risk(F(attempts=5), cfg.risk, 1).score


@pytest.mark.parametrize("kw", [{"sensitive_paths": ["requirements.txt"]}, {"new_packages": 1}, {"tamper_events": 1}])
def test_hard_rules_force_high(cfg, kw):
    a = score_risk(F(**kw), cfg.risk, 3)
    assert a.tier == "high" and any(r.startswith("hard rule") for r in a.reasons)
    assert a.score == pytest.approx(0.04)  # hard rules change the tier, not the score


def test_extract_features(cfg):
    diff = DiffSummary(files=["app/main.py", "requirements.txt"], lines_added=30, lines_deleted=10, added_lines={})
    review = Review(
        verdict="approve",
        summary="",
        issues=[
            ReviewIssue(severity="major", file="a", line=0, comment="c"),
            ReviewIssue(severity="minor", file="a", line=0, comment="c"),
        ],
    )
    sec = SecurityReport(sast_warnings=2, new_packages=["requests"])
    f = extract_features(diff, sec, review, 2, 0.8, 0, cfg.risk.sensitive_globs)
    assert (f.lines_changed, f.sensitive_paths, f.reviewer_major, f.sast_warnings, f.new_packages) == (
        40,
        ["requirements.txt"],
        1,
        2,
        1,
    )
    none = extract_features(diff, None, None, 1, 1.0, 0, [])
    assert (none.sast_warnings, none.new_packages, none.reviewer_major, none.sensitive_paths) == (0, 0, 0, [])
