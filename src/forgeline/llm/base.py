"""What the agent loop needs from a model: one request in, one parsed response out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from forgeline.domain import Usage


@dataclass(frozen=True)
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class LLMResponse:
    raw_content: list[Any]  # appended to the history unchanged (thinking blocks must round-trip)
    text: str
    tool_uses: list[ToolUse]
    stop_reason: str
    usage: Usage
    model: str  # the model that served the request; differs from the configured one after a fallback
    latency_ms: int


class LLM(Protocol):
    def create(self, *, role: str, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


def block_to_dict(block: Any) -> dict:
    """A content block as a plain dict, whether it is an SDK model, a dict or a simple object."""
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    try:
        return dict(block)
    except (TypeError, ValueError):
        return dict(vars(block))
