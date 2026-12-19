import re

from forgeline.agents.roles import coder_input, planner_input, reviewer_input, system_prompt
from forgeline.agents.roles import tester_input as build_tester_input  # a bare "tester_input" is collected by pytest
from forgeline.domain import Plan, PlanStep
from forgeline.tools.submit import SUBMIT_TOOL_NAMES

ROLES = ("planner", "tester", "coder", "coder_with_tests", "reviewer")


def test_prompts_exist_are_static_and_name_submit_tool():
    for r in ROLES:
        p = system_prompt(r)
        assert SUBMIT_TOOL_NAMES[r] in p and "/workspace" in p
        assert not re.search(r"\d{4}-\d{2}-\d{2}", p) and len(p.splitlines()) <= 60


def test_tester_prompt_requires_float_safe_checks():
    # T22 failed on correct code: the Tester checked abs(33.34 - 33.33) <= 0.01 on floats.
    p = system_prompt("tester")
    assert "pytest.approx" in p and "cents" in p


def test_all_inputs_include_every_criterion(task):
    for s in (
        planner_input(task, "app/\n"),
        build_tester_input(task, None),
        coder_input(task, None, ["tests/test_mul.py"], [], 8000),
        reviewer_input(task, None, "+x", []),
    ):
        assert "AC1: multiply returns the product of two integers" in s and "AC2" in s


def test_coder_feedback_newest_first_and_capped(task):
    s = coder_input(task, None, [], ["OLD" * 10, "NEW"], max_feedback_chars=20)
    assert "NEW" in s and s.count("OLD") < 10
    both = coder_input(task, None, [], ["first", "second"], 8000)
    assert both.index("second") < both.index("first")


def test_reviewer_input_has_diff_and_gates(task):
    s = reviewer_input(task, None, "+def multiply(a, b):", ["visible_tests: 5/5 passed"])
    assert "+def multiply(a, b):" in s and "visible_tests: 5/5 passed" in s


def test_plan_and_test_files_are_rendered(task):
    plan = Plan(
        steps=[PlanStep(id=1, description="Add multiply", files=["app/calc.py"])],
        test_strategy="AC1 -> test_ac1_product",
        risks=["float rounding"],
    )
    s = coder_input(task, plan, ["tests/test_mul.py"], [], 8000)
    assert "1. Add multiply (files: app/calc.py)" in s and "AC1 -> test_ac1_product" in s
    assert "float rounding" in s and "tests/test_mul.py" in s
    assert "rethink" in build_tester_input(task, plan, ["rethink the fixtures"])
