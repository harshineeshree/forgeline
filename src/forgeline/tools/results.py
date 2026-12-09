"""What a tool hands back to the agent loop."""

from __future__ import annotations

from dataclasses import dataclass

_HEAD_CHARS = 4000


@dataclass(frozen=True)
class ToolResult:
    content: str
    is_error: bool = False


def truncate_output(text: str, max_chars: int) -> str:
    """Keep the first 4,000 and the last ``max_chars - 4000`` characters; the tail is where test failures are."""
    if len(text) <= max_chars:
        return text
    tail_chars = max_chars - _HEAD_CHARS
    omitted = len(text) - _HEAD_CHARS - tail_chars
    return f"{text[:_HEAD_CHARS]}\n...[{omitted} chars truncated]...\n{text[-tail_chars:]}"
