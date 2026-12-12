import ast

import pytest
from fixtures.scripts import GOOD_IMPL, coder_writes, planner_ok, reviewer, tester_writes
from helpers import write

from forgeline.domain import AcceptanceCriterion, TaskSpec
from forgeline.incidents import incident_task, prod_failures_with_docs

PROD = '''from app.calc import multiply

LIMIT = 10


def helper(x):
    return multiply(x, 1)


def test_ac2_negative():
    """multiply keeps the sign of a negative factor"""
    assert multiply(-2, 3) == -6


def test_zero():
    """multiply by zero is zero"""
    assert multiply(0, 7) == 0


def test_no_doc():
    assert helper(3) == 3


class TestBig:
    def test_large(self):
        """multiply handles
        large integers"""
        assert multiply(10**12, 3) == 3 * 10**12

    def test_small(self):
        assert multiply(1, 1) == 1
'''


@pytest.fixture
def parent(tmp_path):
    hold = tmp_path / "holdout"
    write(hold / "gate" / "test_t00_gate.py", "def test_ac1_x():\n    pass\n")
    write(hold / "prod" / "conftest.py", "import pytest\n")
    write(hold / "prod" / "test_t00_prod.py", PROD)
    write(hold / "prod" / "test_other_prod.py", "def test_unrelated():\n    pass\n")
    return TaskSpec(
        task_id="T00",
        title="Add multiply",
        description="Add multiply(a, b) to app/calc.py.",
        criteria=[AcceptanceCriterion(id="AC1", text="multiply works")],
        holdout_dir=hold,
        difficulty="easy",
    )


FAILED = [
    ".forgeline_holdout.test_t00_prod::test_ac2_negative",
    ".forgeline_holdout.test_t00_prod.TestBig::test_large",
    ".forgeline_holdout.test_t00_prod::test_no_doc",
]


def test_prod_failures_with_docs_finds_functions_and_methods(parent):
    found = prod_failures_with_docs(parent.holdout_dir, FAILED)
    assert found == [
        ("test_ac2_negative", "multiply keeps the sign of a negative factor"),
        ("test_no_doc", ""),
        ("TestBig.test_large", "multiply handles\nlarge integers"),
    ]


def test_parametrised_failures_count_once(parent):
    names = [".forgeline_holdout.test_t00_prod::test_zero[a]", ".forgeline_holdout.test_t00_prod::test_zero[b]"]
    assert prod_failures_with_docs(parent.holdout_dir, names) == [("test_zero", "multiply by zero is zero")]


def test_incident_task_carries_docstrings_and_only_the_failing_tests(parent, tmp_path):
    failures = prod_failures_with_docs(parent.holdout_dir, FAILED)
    task = incident_task(parent, failures, tmp_path / "run")
    assert (task.task_id, task.title, task.difficulty) == ("T00-INC1", "Incident: Add multiply", "easy")
    assert [(c.id, c.text) for c in task.criteria] == [
        ("AC1", "multiply keeps the sign of a negative factor"),
        ("AC2", "Production check test_no_doc passes"),
        ("AC3", "multiply handles large integers"),
    ]
    hold = tmp_path / "run" / "incident_holdout"
    assert task.holdout_dir == hold and not (hold / "prod").exists()
    gate = hold / "gate"
    assert sorted(p.name for p in gate.iterdir()) == ["conftest.py", "test_t00_prod.py"]
    tree = ast.parse((gate / "test_t00_prod.py").read_text(encoding="utf-8"))
    functions = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert functions == ["helper", "test_ac1_negative", "test_ac2_no_doc"]
    (big,) = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert [m.name for m in big.body if isinstance(m, ast.FunctionDef)] == ["test_ac3_large"]
    assert "LIMIT = 10" in (gate / "test_t00_prod.py").read_text(encoding="utf-8")
    assert "Add multiply(a, b)" in task.description and "test_ac2_negative" in task.description


def test_incident_task_numbering(parent, tmp_path):
    failures = prod_failures_with_docs(parent.holdout_dir, FAILED[:1])
    assert incident_task(parent, failures, tmp_path / "r", n=2).task_id == "T00-INC2"


def test_incident_task_needs_failures(parent, tmp_path):
    with pytest.raises(ValueError, match="no failing prod tests"):
        incident_task(parent, [], tmp_path / "r")


# --- orchestrator follow-up -------------------------------------------------------

SIGNLESS_IMPL = "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return abs(a) * abs(b)\n"
NEGATIVE_TEST = "from app.calc import multiply\n\n\ndef test_ac1_negative():\n    assert multiply(-2, 3) == -6\n"


def _incident_tests():
    """The follow-up's tester session: a new test file for the incident's single criterion."""
    return tester_writes(NEGATIVE_TEST, path="tests/test_incident.py", covered=("AC1",))


def test_incident_loop_runs_exactly_one_follow_up(env):
    scripts = {
        "planner": planner_ok() + planner_ok(),
        "tester": tester_writes() + _incident_tests(),
        "coder": coder_writes(SIGNLESS_IMPL) + coder_writes(GOOD_IMPL),
        "reviewer": reviewer() + reviewer(),
    }
    out, fake, store = env(scripts, **{"pipeline.incident_loop": True})
    assert (out.decision, out.prod_pass_rate) == ("auto_merge", 0.5)
    parent_row, child = store.runs()
    assert (child["task_id"], child["parent_run_id"], child["experiment"]) == ("T00-INC1", out.run_id, "adhoc")
    assert (child["status"], child["holdout_passed"], child["prod_pass_rate"]) == ("done", 1, None)
    assert parent_row["run_id"] == out.run_id
    stages = [(e["stage"], e["status"]) for e in store.stage_events(out.run_id)]
    assert stages[-1] == ("incident", "done")
    assert all(not queue for queue in fake.scripts.values())  # the follow-up used its whole script, no more


def test_incident_loop_off_by_default(env):
    scripts = {"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(SIGNLESS_IMPL),
               "reviewer": reviewer()}  # fmt: skip
    out, _, store = env(scripts)
    assert out.prod_pass_rate == 0.5 and len(store.runs()) == 1
