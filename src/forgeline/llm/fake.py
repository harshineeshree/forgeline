"""A scripted stand-in for the model, so the agent loop and pipeline run in tests for free."""

from __future__ import annotations

import copy
import itertools

from forgeline.domain import Usage
from forgeline.llm.base import LLMResponse, ToolUse

_ids = itertools.count(1)


def _next_id() -> str:
    return f"toolu_{next(_ids):04d}"


class FakeLLM:
    def __init__(self, scripts: dict[str, list[LLMResponse]]) -> None:
        self.scripts = {role: list(responses) for role, responses in scripts.items()}
        self.calls: list[tuple[str, list[dict]]] = []

    def create(self, *, role: str, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        self.calls.append((role, copy.deepcopy(messages)))
        queue = self.scripts.get(role) or []
        if not queue:
            raise AssertionError(f"no scripted response left for {role}")
        return queue.pop(0)


def fake_tool_calls(*calls: tuple[str, dict], cost: float = 0.01) -> LLMResponse:
    uses = [ToolUse(_next_id(), name, dict(tool_input)) for name, tool_input in calls]
    return LLMResponse(
        raw_content=[{"type": "tool_use", "id": t.id, "name": t.name, "input": t.input} for t in uses],
        text="",
        tool_uses=uses,
        stop_reason="tool_use",
        usage=Usage(cost_usd=cost),
        model="fake",
        latency_ms=0,
    )


def fake_tool_call(name: str, tool_input: dict, *, cost: float = 0.01) -> LLMResponse:
    return fake_tool_calls((name, tool_input), cost=cost)


def fake_text(text: str, *, stop_reason: str = "end_turn", cost: float = 0.01) -> LLMResponse:
    return LLMResponse(
        raw_content=[{"type": "text", "text": text}],
        text=text,
        tool_uses=[],
        stop_reason=stop_reason,
        usage=Usage(cost_usd=cost),
        model="fake",
        latency_ms=0,
    )
