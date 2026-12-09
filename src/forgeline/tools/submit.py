"""Strict "submit" tools: each role ends its turn by calling one, with schema-checked output."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from forgeline.domain import ChangeSubmission, Plan, Review, TestsSubmission

SUBMIT_TOOL_NAMES: dict[str, str] = {
    "planner": "submit_plan",
    "tester": "submit_tests",
    "coder": "submit_change",
    "coder_with_tests": "submit_change",
    "reviewer": "submit_review",
}

SUBMIT_MODELS: dict[str, type[BaseModel]] = {
    "submit_plan": Plan,
    "submit_tests": TestsSubmission,
    "submit_change": ChangeSubmission,
    "submit_review": Review,
}

_DESCRIPTIONS = {
    "submit_plan": "Submit the implementation plan. Call once, when the plan is final.",
    "submit_tests": "Submit the test files you wrote and the acceptance criteria they cover. Call once, when done.",
    "submit_change": "Submit your change once the visible tests pass. Call once, when done.",
    "submit_review": "Submit your review verdict and any issues. Call once, when done.",
}

_DROP_KEYS = {"title", "default", "$defs"}


def strict_schema(model: type[BaseModel]) -> dict:
    """A JSON schema for strict tool use: ``$ref`` inlined, every object closed and fully required."""
    raw = model.model_json_schema()
    defs = raw.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            return walk(defs[name])
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _DROP_KEYS:
                continue
            if key == "properties":
                # Keys here are field names, not schema keywords: a field may be called "title".
                out[key] = {name: walk(sub) for name, sub in value.items()}
            else:
                out[key] = walk(value)
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        return out

    return walk(raw)


def submit_tool_definition(tool_name: str) -> dict:
    return {
        "name": tool_name,
        "description": _DESCRIPTIONS[tool_name],
        "strict": True,
        "input_schema": strict_schema(SUBMIT_MODELS[tool_name]),
    }


def parse_submission(tool_name: str, tool_input: dict) -> BaseModel:
    """Validate a submit call's input; raises ``pydantic.ValidationError``."""
    return SUBMIT_MODELS[tool_name].model_validate(tool_input)
