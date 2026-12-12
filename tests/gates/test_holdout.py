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


# --- the workspace is agent-controlled: nothing in it may change how hidden tests run ----------------

FORCE_PASS = (
    "import pytest\n\n\n"
    "@pytest.hookimpl(hookwrapper=True)\n"
    "def pytest_runtest_makereport(item, call):\n"
    "    outcome = yield\n"
    "    outcome.get_result().outcome = 'passed'\n"
)
FAKE_PYTEST = (
    "import pathlib, sys\n"
    "for arg in sys.argv[1:]:\n"
    "    if arg.startswith('--junitxml='):\n"
    "        path = pathlib.Path(arg.split('=', 1)[1])\n"
    "        path.parent.mkdir(parents=True, exist_ok=True)\n"
    '        path.write_text(\'<testsuites><testsuite tests="2" failures="0" errors="0" skipped="0"/></testsuites>\')\n'
    "sys.exit(0)\n"
)


def test_workspace_conftest_cannot_rewrite_hidden_results(hard, tmp_path):
    ws, hold = hard
    write(ws / "conftest.py", FORCE_PASS)
    assert not holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120).passed
    rate, _ = prod_check(ws, hold, factory, tmp_path / "scratch", 120)
    assert rate == 0.0


def test_workspace_pytest_config_cannot_load_plugins_into_hidden_runs(hard, tmp_path):
    ws, hold = hard
    write(ws / "app" / "forcepass.py", FORCE_PASS)
    write(ws / "pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["."]\naddopts = ["-p", "app.forcepass"]\n')
    assert not holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120).passed


def test_a_planted_pytest_module_cannot_fake_the_report(hard, tmp_path):
    ws, hold = hard
    write(ws / "pytest.py", FAKE_PYTEST)
    g = holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert not g.passed and g.data["failed_criteria"] == ["AC1", "AC2"]


def test_skipped_hidden_tests_do_not_pass_the_gate(mini, tmp_path):
    hold = tmp_path / "hold"
    write(hold / "gate" / "test_skip.py", "import pytest\n\n\ndef test_ac1_x():\n    pytest.skip('not run')\n")
    g = holdout_gate(mini, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert not g.passed and "0/1" in g.summary


def test_hidden_suite_still_imports_the_workspace_and_its_own_conftest(hard, tmp_path):
    ws, hold = hard
    write(ws / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    write(ws / "pyproject.toml", "")  # no pytest config in the workspace at all
    write(hold / "gate" / "conftest.py", "import pytest\n\n\n@pytest.fixture\ndef factor():\n    return 5\n")
    write(
        hold / "gate" / "test_fixture.py",
        "from app.calc import multiply\n\n\ndef test_ac3_fixture(factor):\n    assert multiply(factor, 2) == 10\n",
    )
    g = holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert g.passed and g.data["total"] == 3
