"""One agent's conversation: call the model, run its tools, repeat until it submits.

The message history is append-only: every request is the previous request plus new turns,
so prompt caching keeps working and thinking blocks stay valid.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pydantic

from forgeline.domain import AgentResult, Usage
from forgeline.llm.base import LLM, LLMResponse, block_to_dict
from forgeline.tools.submit import parse_submission
from forgeline.tools.toolbox import ToolBox

MAX_TOKENS_TOOL_ERROR = "Not executed: the response hit max_tokens. Use smaller steps."
MAX_TOKENS_NUDGE = "Your response was cut off. Continue with smaller steps."


class BudgetExceeded(RuntimeError):
    """The run has spent more than its USD budget."""


class Budget:
    def __init__(self, limit_usd: float) -> None:
        self.limit_usd = limit_usd
        self.spent_usd = 0.0

    def charge(self, cost_usd: float) -> None:
        self.spent_usd += cost_usd
        if self.spent_usd > self.limit_usd:
            raise BudgetExceeded(f"spent ${self.spent_usd:.4f} of a ${self.limit_usd:.2f} budget")


class TranscriptWriter:
    """Append-only JSONL log of every model turn."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def write(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(event, default=str) + "\n")


def _tool_result(tool_use_id: str, content: str, is_error: bool = False) -> dict:
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block


def run_agent(
    *,
    llm: LLM,
    role: str,
    system: str,
    user_content: str,
    toolbox: ToolBox,
    max_turns: int,
    budget: Budget,
    transcript: TranscriptWriter,
    on_call: Callable[[int, LLMResponse], None] | None = None,
) -> AgentResult:
    messages: list[dict] = [{"role": "user", "content": user_content}]
    tools = toolbox.definitions()
    usage = Usage()
    nudged = False

    for turn in range(1, max_turns + 1):
        resp = llm.create(role=role, system=system, messages=messages, tools=tools)
        usage = usage + resp.usage
        if on_call is not None:
            on_call(turn, resp)
        transcript.write(
            {
                "role": role,
                "turn": turn,
                "stop_reason": resp.stop_reason,
                "model": resp.model,
                "content": [block_to_dict(b) for b in resp.raw_content],
                "usage": resp.usage.model_dump(),
            }
        )
        budget.charge(resp.usage.cost_usd)

        if resp.stop_reason == "refusal":
            return AgentResult(role=role, status="refused", output=None, usage=usage, turns=turn)

        messages.append({"role": "assistant", "content": resp.raw_content})

        if resp.stop_reason == "max_tokens":
            if resp.tool_uses:
                results = [_tool_result(t.id, MAX_TOKENS_TOOL_ERROR, is_error=True) for t in resp.tool_uses]
                messages.append({"role": "user", "content": results})
            else:
                messages.append({"role": "user", "content": MAX_TOKENS_NUDGE})
            continue

        if not resp.tool_uses:
            if nudged:
                return AgentResult(role=role, status="no_submit", output=None, usage=usage, turns=turn)
            nudged = True
            messages.append({"role": "user", "content": f"Finish by calling the {toolbox.submit_name} tool."})
            continue

        results = []
        for tool_use in resp.tool_uses:
            if tool_use.name == toolbox.submit_name:
                try:
                    submission = parse_submission(tool_use.name, tool_use.input)
                except pydantic.ValidationError as e:
                    results.append(_tool_result(tool_use.id, f"invalid submission:\n{e}", is_error=True))
                    continue
                return AgentResult(
                    role=role, status="submitted", output=submission.model_dump(), usage=usage, turns=turn
                )
            result = toolbox.dispatch(tool_use.name, tool_use.input)
            results.append(_tool_result(tool_use.id, result.content, result.is_error))
        messages.append({"role": "user", "content": results})
        transcript.write({"role": role, "turn": turn, "tool_results": results})

    return AgentResult(role=role, status="turn_limit", output=None, usage=usage, turns=max_turns)
