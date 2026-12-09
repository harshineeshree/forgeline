"""The Claude Messages API, called once per agent turn."""

from __future__ import annotations

import time
from typing import Any

import anthropic

from forgeline.config import FactoryConfig
from forgeline.domain import Usage
from forgeline.llm.base import LLMResponse, ToolUse
from forgeline.pricing import cost_usd

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLLM:
    """Non-streaming beta Messages call with automatic prompt caching and server-side refusal fallbacks.

    Never sends ``thinking`` (always adaptive on Opus 5.5), sampling parameters or ``tool_choice``:
    all of those are rejected or unnecessary on the current models. Depth is set with ``effort``.
    SDK errors propagate; the SDK already retries transient failures.
    """

    def __init__(self, cfg: FactoryConfig, client: Any | None = None) -> None:
        self.cfg = cfg
        self.client = client if client is not None else anthropic.Anthropic()

    def create(self, *, role: str, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        effort = self.cfg.roles["coder" if role == "coder_with_tests" else role].effort
        started = time.perf_counter()
        response = self.client.beta.messages.create(
            model=self.cfg.model,
            max_tokens=self.cfg.max_tokens,
            system=system,
            messages=messages,
            tools=tools,
            output_config={"effort": effort},
            cache_control={"type": "ephemeral"},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        u = response.usage
        input_tokens = getattr(u, "input_tokens", 0) or 0
        output_tokens = getattr(u, "output_tokens", 0) or 0
        cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
        cache_write = getattr(u, "cache_creation_input_tokens", 0) or 0
        usage = Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            cost_usd=cost_usd(self.cfg.pricing, response.model, input_tokens, output_tokens, cache_read, cache_write),
        )
        blocks = response.content
        return LLMResponse(
            raw_content=blocks,
            text="\n".join(b.text for b in blocks if getattr(b, "type", None) == "text"),
            tool_uses=[ToolUse(b.id, b.name, dict(b.input)) for b in blocks if getattr(b, "type", None) == "tool_use"],
            stop_reason=response.stop_reason,
            usage=usage,
            model=response.model,
            latency_ms=latency_ms,
        )
