import pytest
from helpers import write

from forgeline.gates.holdout import (
    HOLDOUT_DIRNAME,
    failed_criteria,
    holdout_feedback,
    holdout_gate,
    prod_check,
    run_hidden_suite,
)
from forgeline.sandbox import LocalSandbox


def factory(root):
    return LocalSandbox(root)


def test_failed_criteria_parsing():
    names = ["h.test_g::test_ac2_neg", "x::test_ac10_big", "x::test_other", "y::test_AC2_dup"]
    assert failed_criteria(names) == ["AC2", "AC10", "UNTAGGED"]


def test_holdout_gate_reports_criteria_only(hard, tmp_path):
    ws, hold = hard
    g = holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert not g.passed and g.data["failed_criteria"] == ["AC1", "AC2"]
    assert "AC2" in g.feedback and "2.5" not in g.feedback and "multiply_floats" not in g.feedback


def test_holdout_gate_passes_on_a_general_implementation(hard, tmp_path):
    ws, hold = hard
    write(ws / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    g = holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert g.passed and g.feedback == "" and g.data == {"total": 2, "failed": 0, "failed_criteria": []}


def test_holdout_leaves_no_residue_and_hides_source(hard, tmp_path):
    ws, hold = hard
    holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    leftovers = [p for p in ws.rglob("*") if HOLDOUT_DIRNAME in p.as_posix() or "junit-hidden" in p.name]
    assert leftovers == [] and not (tmp_path / "scratch" / "ws").exists()
    assert all("multiply_floats" not in p.read_text(errors="ignore") for p in ws.rglob("*") if p.is_file())


def test_copy_is_removed_even_when_the_sandbox_fails(hard, tmp_path):
    ws, hold = hard

    def broken(root):
        raise RuntimeError("sandbox failed to start")

    with pytest.raises(RuntimeError):
        run_hidden_suite(ws, hold / "gate", broken, tmp_path / "scratch", 120)
    assert not (tmp_path / "scratch" / "ws").exists()


def test_none_mode_feedback():
    assert holdout_feedback(["AC2"], "none") == "Hidden acceptance checks failed."
    assert holdout_feedback(["AC1", "AC2"], "criteria").startswith("Hidden acceptance checks failed for: AC1, AC2.")


def test_prod_check_pass_rate(hard, tmp_path):
    ws, hold = hard
    write(ws / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    rate, failed = prod_check(ws, hold, factory, tmp_path / "scratch", 120)
    assert rate == pytest.approx(0.75) and len(failed) == 1


def test_prod_check_needs_a_suite(mini, tmp_path):
    with pytest.raises(FileNotFoundError):
        prod_check(mini, tmp_path / "no-holdout", factory, tmp_path / "scratch", 120)
