"""The Gemini API (generateContent over REST), called once per agent turn.

The agent loop speaks Claude-style messages: text, ``tool_use`` and ``tool_result`` blocks.
This adapter translates them to Gemini ``contents`` and back, so the loop, the transcripts
and the fake LLM stay provider-neutral. Gemini's thought signatures ride along on the blocks
as ``thought_signature`` and are sent back unchanged, which function calling requires.
"""

from __future__ import annotations

import itertools
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from forgeline.config import FactoryConfig
from forgeline.domain import Usage
from forgeline.llm.base import LLMResponse, ToolUse, block_to_dict
from forgeline.pricing import cost_usd
from forgeline.secrets import read_secret

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
KEY_NAME = "GEMINI_API_KEY"
MAX_RETRIES = 8  # with the backoff below, about 4 minutes of retrying
MAX_WAIT_S = 120.0  # a quota that resets later than this (e.g. a daily limit) fails the call instead
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
REFUSAL_FINISHES = frozenset({"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"})
THINKING_LEVEL = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}

# Claude's built-in client tools carry no schema (the model is trained on them); Gemini needs one.
# These match the inputs forgeline.tools.bash and forgeline.tools.editor already accept.
BUILTIN_TOOLS: dict[str, dict] = {
    "bash_20250124": {
        "description": (
            "Run one shell command in the repository root and get its output. Each call starts a fresh shell, "
            "so `cd` and variables do not carry over. Only allowlisted programs run (by default python, pytest, "
            "ruff, git, ls, cat, grep, find, head, tail and wc); anything else is refused."
        ),
        "parametersJsonSchema": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "The command line to run."}},
            "required": ["command"],
        },
    },
    "text_editor_20250728": {
        "description": (
            "View, create and edit files in the repository; paths are relative to the repository root. "
            "view: show a file with line numbers (optionally only view_range [first, last]) or list a directory. "
            "create: write file_text to path, replacing any existing file. "
            "str_replace: replace old_str, which must occur exactly once in the file, with new_str. "
            "insert: insert insert_text after line insert_line (0 inserts at the top)."
        ),
        "parametersJsonSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "enum": ["view", "create", "str_replace", "insert"]},
                "path": {"type": "string", "description": "File or directory path, relative to the repository root."},
                "file_text": {"type": "string", "description": "create: the full file content."},
                "old_str": {"type": "string", "description": "str_replace: the exact text to replace."},
                "new_str": {"type": "string", "description": "str_replace: the replacement text."},
                "insert_line": {"type": "integer", "description": "insert: the line to insert after (0 = top)."},
                "insert_text": {"type": "string", "description": "insert: the text to insert."},
                "view_range": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "view: first and last line to show; -1 as last means the end of the file.",
                },
            },
            "required": ["command", "path"],
        },
    },
}


class GeminiError(RuntimeError):
    """The Gemini API refused a request, or kept failing after retries."""


def _declaration(tool: dict) -> dict:
    kind = tool.get("type")
    if kind is not None and kind != "custom":
        if kind not in BUILTIN_TOOLS:
            raise ValueError(f"no Gemini schema for built-in tool type {kind!r}")
        return {"name": tool["name"], **BUILTIN_TOOLS[kind]}
    return {
        "name": tool["name"],
        "description": tool.get("description", ""),
        "parametersJsonSchema": tool["input_schema"],
    }


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in (block_to_dict(x) for x in content or []))


def _contents(messages: list[dict]) -> list[dict]:
    calls: dict[str, dict] = {}  # tool_use id -> its block, so a tool_result can name its function
    contents = []
    for message in messages:
        raw = message["content"]
        blocks = [{"type": "text", "text": raw}] if isinstance(raw, str) else [block_to_dict(b) for b in raw]
        parts = []
        for b in blocks:
            kind = b.get("type")
            if kind == "text":
                if not b.get("text") and not b.get("thought_signature"):
                    continue
                part: dict = {"text": b.get("text", "")}
            elif kind == "tool_use":
                calls[b["id"]] = b
                call = {"name": b["name"], "args": b.get("input") or {}}
                if b.get("call_id"):
                    call = {"id": b["call_id"], **call}
                part = {"functionCall": call}
            elif kind == "tool_result":
                use = calls.get(b["tool_use_id"])
                if use is None:
                    raise ValueError(f"tool_result for unknown tool_use {b['tool_use_id']!r}")
                outcome = "error" if b.get("is_error") else "result"
                response = {"name": use["name"], "response": {outcome: _result_text(b.get("content"))}}
                if use.get("call_id"):
                    response = {"id": use["call_id"], **response}
                part = {"functionResponse": response}
            else:
                continue
            if b.get("thought_signature"):
                part["thoughtSignature"] = b["thought_signature"]
            parts.append(part)
        if parts:
            contents.append({"role": "model" if message["role"] == "assistant" else "user", "parts": parts})
    return contents


def _backoff(attempt: int) -> float:
    return min(2.0 ** (attempt + 1), 60.0)


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        for detail in response.json().get("error", {}).get("details", []):
            m = re.fullmatch(r"([\d.]+)s", str(detail.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    except ValueError:
        pass
    return _backoff(attempt)


def _error_message(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return response.text[:500]


class GeminiLLM:
    """Non-streaming generateContent with function calling and a thinking level set from the role's effort.

    Retries rate limits and server errors (honouring the API's retry delay); other errors raise
    ``GeminiError`` at once. The key goes in a header, never in the URL, so it stays out of logs.
    """

    def __init__(
        self,
        cfg: FactoryConfig,
        client: httpx.Client | None = None,
        *,
        api_key: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg
        self.api_key = api_key or read_secret(KEY_NAME)
        self.client = client if client is not None else httpx.Client(timeout=httpx.Timeout(600.0, connect=30.0))
        self.sleep = sleep
        self._ids = itertools.count(1)

    def create(self, *, role: str, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        effort = self.cfg.roles["coder" if role == "coder_with_tests" else role].effort
        request: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": _contents(messages),
            "generationConfig": {
                "maxOutputTokens": self.cfg.max_tokens,
                "thinkingConfig": {"thinkingLevel": THINKING_LEVEL[effort]},
            },
        }
        if tools:
            request["tools"] = [{"functionDeclarations": [_declaration(t) for t in tools]}]
        started = time.perf_counter()
        data = self._post(f"{API_ROOT}/models/{self.cfg.model}:generateContent", request)
        return self._parse(data, int((time.perf_counter() - started) * 1000))

    def model_info(self) -> dict:
        """The configured model's metadata; proves the key works and the model exists."""
        response = self.client.get(f"{API_ROOT}/models/{self.cfg.model}", headers={"x-goog-api-key": self.api_key})
        if response.status_code != 200:
            raise GeminiError(f"Gemini API error {response.status_code}: {_error_message(response)}")
        return response.json()

    def _post(self, url: str, request: dict) -> dict:
        headers = {"x-goog-api-key": self.api_key}
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self.client.post(url, json=request, headers=headers)
            except httpx.TransportError as e:
                if attempt == MAX_RETRIES:
                    raise GeminiError(f"Gemini API unreachable: {e}") from e
                self.sleep(_backoff(attempt))
                continue
            if response.status_code == 200:
                return response.json()
            delay = _retry_delay(response, attempt)
            if response.status_code not in RETRY_STATUSES or attempt == MAX_RETRIES or delay > MAX_WAIT_S:
                raise GeminiError(f"Gemini API error {response.status_code}: {_error_message(response)}")
            self.sleep(delay)
        raise AssertionError("unreachable")

    def _parse(self, data: dict, latency_ms: int) -> LLMResponse:
        candidates = data.get("candidates") or []
        candidate = candidates[0] if candidates else {}
        blocks: list[dict] = []
        for part in (candidate.get("content") or {}).get("parts") or []:
            if part.get("thought"):
                continue  # thought summaries are not part of the conversation
            if "functionCall" in part:
                call = part["functionCall"]
                block = {"type": "tool_use", "id": call.get("id") or f"call_{next(self._ids)}"}
                block |= {"name": call["name"], "input": dict(call.get("args") or {})}
                if call.get("id"):
                    block["call_id"] = call["id"]
            elif "text" in part:
                block = {"type": "text", "text": part["text"]}
            else:
                continue
            if part.get("thoughtSignature"):
                block["thought_signature"] = part["thoughtSignature"]
            blocks.append(block)

        tool_uses = [ToolUse(b["id"], b["name"], b["input"]) for b in blocks if b["type"] == "tool_use"]
        finish = candidate.get("finishReason", "STOP")
        if not candidates or finish in REFUSAL_FINISHES:
            stop_reason = "refusal"
        elif finish == "MAX_TOKENS":
            stop_reason = "max_tokens"
        else:
            stop_reason = "tool_use" if tool_uses else "end_turn"

        meta = data.get("usageMetadata") or {}
        cached = meta.get("cachedContentTokenCount", 0) or 0
        input_tokens = (meta.get("promptTokenCount", 0) or 0) - cached
        output_tokens = (meta.get("candidatesTokenCount", 0) or 0) + (meta.get("thoughtsTokenCount", 0) or 0)
        usage = Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cached,
            cache_write_tokens=0,
            # priced by the configured model: the served modelVersion carries a date suffix
            cost_usd=cost_usd(self.cfg.pricing, self.cfg.model, input_tokens, output_tokens, cached, 0),
        )
        return LLMResponse(
            raw_content=blocks,
            text="\n".join(b["text"] for b in blocks if b["type"] == "text"),
            tool_uses=tool_uses,
            stop_reason=stop_reason,
            usage=usage,
            model=data.get("modelVersion") or self.cfg.model,
            latency_ms=latency_ms,
        )
