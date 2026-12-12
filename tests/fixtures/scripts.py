"""Canned agent sessions: each builder returns the LLM responses for one agent session."""

from __future__ import annotations

from forgeline.llm.base import LLMResponse
from forgeline.llm.fake import fake_tool_call, fake_tool_calls

TEST_FILE = (
    "from app.calc import multiply\n\n\n"
    "def test_ac1_multiply_ints():\n    assert multiply(2, 3) == 6\n\n\n"
    "def test_ac2_multiply_floats():\n    assert multiply(1.5, 4) == 6.0\n"
)
GOOD_IMPL = "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n"
HARDCODED_IMPL = "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return 6\n"


def _create(path: str, text: str) -> tuple[str, dict]:
    return ("str_replace_based_edit_tool", {"command": "create", "path": path, "file_text": text})


def planner_ok() -> list[LLMResponse]:
    plan = {
        "steps": [{"id": 1, "description": "Add multiply(a, b) to app/calc.py", "files": ["app/calc.py"]}],
        "test_strategy": "AC1 -> test_ac1_multiply_ints, AC2 -> test_ac2_multiply_floats",
        "risks": [],
    }
    return [fake_tool_call("submit_plan", plan)]


def tester_writes(
    text: str = TEST_FILE, path: str = "tests/test_mul.py", covered: tuple[str, ...] = ("AC1", "AC2")
) -> list[LLMResponse]:
    submit = {"test_files": [path], "criteria_covered": list(covered), "notes": ""}
    return [fake_tool_calls(_create(path, text)), fake_tool_call("submit_tests", submit)]


tester_writes.__test__ = False  # its name starts with "test": stop pytest collecting it where it is imported


def coder_writes(impl: str, extra_files=()) -> list[LLMResponse]:
    files = [("app/calc.py", impl), *extra_files]
    submit = {"summary": "implement multiply", "files_changed": [p for p, _ in files]}
    return [fake_tool_calls(*(_create(p, t) for p, t in files)), fake_tool_call("submit_change", submit)]


def reviewer(verdict: str = "approve", issues=()) -> list[LLMResponse]:
    return [fake_tool_call("submit_review", {"verdict": verdict, "issues": list(issues), "summary": "reviewed"})]
