import json

import httpx
import pytest

from forgeline.config import load_config
from forgeline.llm.gemini_llm import MAX_RETRIES, GeminiError, GeminiLLM
from forgeline.secrets import read_secret
from forgeline.tools.submit import submit_tool_definition

MODEL = "gemini-3.1-pro-preview"
BASH = {"type": "bash_20250124", "name": "bash"}
EDITOR = {"type": "text_editor_20250728", "name": "str_replace_based_edit_tool", "max_characters": 20000}


def gemini_cfg(**overrides):
    return load_config(overrides={"model": MODEL, **overrides})


def answering(*replies):
    """An httpx client that answers each request with the next (status, json) reply and records the requests."""
    seen: list[httpx.Request] = []
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        status, body = queue.pop(0)
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def reply(parts, finish="STOP", usage=None):
    return 200, {
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
        "usageMetadata": usage or {"promptTokenCount": 10, "candidatesTokenCount": 5},
        "modelVersion": "gemini-3.1-pro-preview-01-2026",
    }


def make(cfg, client, sleeps=None):
    return GeminiLLM(cfg, client, api_key="test-key", sleep=(sleeps.append if sleeps is not None else lambda s: None))


def body(request: httpx.Request) -> dict:
    return json.loads(request.content)


def test_request_shape(tmp_path):
    client, seen = answering(reply([{"text": "ok"}]))
    make(gemini_cfg(), client).create(
        role="coder",
        system="S",
        messages=[{"role": "user", "content": "x"}],
        tools=[submit_tool_definition("submit_change"), BASH, EDITOR],
    )
    req = seen[0]
    assert str(req.url).endswith(f"/v1beta/models/{MODEL}:generateContent")
    assert req.headers["x-goog-api-key"] == "test-key" and "test-key" not in str(req.url)
    b = body(req)
    assert b["systemInstruction"] == {"parts": [{"text": "S"}]}
    assert b["contents"] == [{"role": "user", "parts": [{"text": "x"}]}]
    assert b["generationConfig"] == {"maxOutputTokens": 16000, "thinkingConfig": {"thinkingLevel": "high"}}
    decls = b["tools"][0]["functionDeclarations"]
    assert [d["name"] for d in decls] == ["submit_change", "bash", "str_replace_based_edit_tool"]
    submit = submit_tool_definition("submit_change")
    assert decls[0] == {
        "name": "submit_change",
        "description": submit["description"],
        "parametersJsonSchema": submit["input_schema"],
    }


def test_builtin_tools_get_schemas_the_existing_tools_accept():
    client, seen = answering(reply([{"text": "ok"}]))
    make(gemini_cfg(), client).create(
        role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[BASH, EDITOR]
    )
    bash, editor = body(seen[0])["tools"][0]["functionDeclarations"]
    assert bash["parametersJsonSchema"]["required"] == ["command"] and bash["description"]
    schema = editor["parametersJsonSchema"]
    assert schema["properties"]["command"]["enum"] == ["view", "create", "str_replace", "insert"]
    assert {"path", "file_text", "old_str", "new_str", "insert_line", "insert_text", "view_range"} <= set(
        schema["properties"]
    )
    assert schema["required"] == ["command", "path"]


def test_unknown_builtin_tool_type_is_rejected():
    client, _ = answering()
    with pytest.raises(ValueError, match="computer_20250124"):
        make(gemini_cfg(), client).create(
            role="coder",
            system="S",
            messages=[{"role": "user", "content": "x"}],
            tools=[{"type": "computer_20250124", "name": "c"}],
        )


@pytest.mark.parametrize(
    ("role", "effort", "level"),
    [
        ("tester", "low", "low"),
        ("tester", "medium", "medium"),
        ("tester", "xhigh", "high"),
        ("coder_with_tests", "max", "high"),
    ],
)
def test_effort_sets_the_thinking_level(role, effort, level):
    key = "coder" if role == "coder_with_tests" else role
    client, seen = answering(reply([{"text": "ok"}]))
    make(gemini_cfg(**{f"roles.{key}.effort": effort}), client).create(
        role=role, system="S", messages=[{"role": "user", "content": "x"}], tools=[]
    )
    assert body(seen[0])["generationConfig"]["thinkingConfig"] == {"thinkingLevel": level}


def test_parses_tool_calls_text_usage_and_cost():
    usage = {
        "promptTokenCount": 1000,
        "cachedContentTokenCount": 400,
        "candidatesTokenCount": 50,
        "thoughtsTokenCount": 150,
    }
    client, _ = answering(
        reply(
            [
                {"text": "Let me look.", "thoughtSignature": "sigA"},
                {"functionCall": {"name": "bash", "args": {"command": "ls"}}, "thoughtSignature": "sigB"},
                {"functionCall": {"name": "bash", "args": {"command": "pwd"}}},
            ],
            usage=usage,
        )
    )
    cfg = gemini_cfg()
    out = make(cfg, client).create(role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[BASH])
    assert out.stop_reason == "tool_use" and out.text == "Let me look."
    assert [(t.name, t.input) for t in out.tool_uses] == [("bash", {"command": "ls"}), ("bash", {"command": "pwd"})]
    assert len({t.id for t in out.tool_uses}) == 2
    u = out.usage
    assert (u.input_tokens, u.cache_read_tokens, u.output_tokens, u.cache_write_tokens) == (600, 400, 200, 0)
    price = cfg.pricing[MODEL]
    assert u.cost_usd == pytest.approx((600 * price.input + 200 * price.output + 400 * price.cache_read) / 1_000_000)
    assert out.model == "gemini-3.1-pro-preview-01-2026"


def test_history_sends_back_signatures_and_tool_results():
    client, seen = answering(
        reply([{"functionCall": {"name": "bash", "args": {"command": "ls"}}, "thoughtSignature": "sigB"}]),
        reply([{"text": "done"}]),
    )
    llm = make(gemini_cfg(), client)
    first = llm.create(role="coder", system="S", messages=[{"role": "user", "content": "task"}], tools=[BASH])
    call = first.tool_uses[0]
    history = [
        {"role": "user", "content": "task"},
        {"role": "assistant", "content": first.raw_content},
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": call.id, "content": "app tests"},
            ],
        },
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "x2", "name": "bash", "input": {"command": "rm"}}],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "x2", "content": "denied", "is_error": True}],
        },
        {"role": "user", "content": "Finish by calling the submit_change tool."},
    ]
    llm.create(role="coder", system="S", messages=history, tools=[BASH])
    assert body(seen[1])["contents"] == [
        {"role": "user", "parts": [{"text": "task"}]},
        {
            "role": "model",
            "parts": [{"functionCall": {"name": "bash", "args": {"command": "ls"}}, "thoughtSignature": "sigB"}],
        },
        {"role": "user", "parts": [{"functionResponse": {"name": "bash", "response": {"result": "app tests"}}}]},
        {"role": "model", "parts": [{"functionCall": {"name": "bash", "args": {"command": "rm"}}}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "bash", "response": {"error": "denied"}}}]},
        {"role": "user", "parts": [{"text": "Finish by calling the submit_change tool."}]},
    ]


def test_server_call_ids_are_kept_and_echoed():
    client, seen = answering(
        reply([{"functionCall": {"id": "abc", "name": "bash", "args": {"command": "ls"}}}]), reply([{"text": "ok"}])
    )
    llm = make(gemini_cfg(), client)
    first = llm.create(role="coder", system="S", messages=[{"role": "user", "content": "t"}], tools=[BASH])
    assert first.tool_uses[0].id == "abc"
    llm.create(
        role="coder",
        system="S",
        messages=[
            {"role": "user", "content": "t"},
            {"role": "assistant", "content": first.raw_content},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "abc", "content": "out"}]},
        ],
        tools=[BASH],
    )
    model_turn, result_turn = body(seen[1])["contents"][1:]
    assert model_turn["parts"][0]["functionCall"]["id"] == "abc"
    assert result_turn["parts"][0]["functionResponse"] == {"id": "abc", "name": "bash", "response": {"result": "out"}}


def test_empty_assistant_turns_are_left_out():
    client, seen = answering(reply([{"text": "ok"}]))
    make(gemini_cfg(), client).create(
        role="coder",
        system="S",
        messages=[
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": []},
            {"role": "user", "content": "b"},
        ],
        tools=[],
    )
    assert [c["role"] for c in body(seen[0])["contents"]] == ["user", "user"]


@pytest.mark.parametrize(
    ("finish", "stop_reason"),
    [("STOP", "end_turn"), ("MAX_TOKENS", "max_tokens"), ("SAFETY", "refusal"), ("PROHIBITED_CONTENT", "refusal")],
)
def test_finish_reasons_map_to_stop_reasons(finish, stop_reason):
    client, _ = answering(reply([{"text": "t"}], finish=finish))
    out = make(gemini_cfg(), client).create(
        role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
    )
    assert out.stop_reason == stop_reason


def test_a_blocked_prompt_is_a_refusal():
    client, _ = answering(
        (200, {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 7}})
    )
    out = make(gemini_cfg(), client).create(
        role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
    )
    assert out.stop_reason == "refusal" and out.tool_uses == [] and out.usage.input_tokens == 7


def test_rate_limits_and_server_errors_are_retried():
    limited = {
        "error": {
            "code": 429,
            "message": "quota",
            "status": "RESOURCE_EXHAUSTED",
            "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3s"}],
        }
    }
    client, seen = answering(
        (429, limited), (503, {"error": {"code": 503, "message": "overloaded"}}), reply([{"text": "ok"}])
    )
    sleeps: list[float] = []
    out = make(gemini_cfg(), client, sleeps).create(
        role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
    )
    assert out.text == "ok" and len(seen) == 3
    assert sleeps[0] == 3.0 and len(sleeps) == 2


def test_client_errors_raise_at_once_with_the_api_message():
    bad = {"error": {"code": 400, "message": "Invalid JSON payload", "status": "INVALID_ARGUMENT"}}
    client, seen = answering((400, bad))
    with pytest.raises(GeminiError, match="400.*Invalid JSON payload"):
        make(gemini_cfg(), client).create(
            role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
        )
    assert len(seen) == 1


def test_server_errors_are_retried_for_minutes_then_given_up():
    # overload spikes ("high demand") can last minutes; an agent run should ride them out, not fail at once
    tries = MAX_RETRIES + 1
    client, seen = answering(*[(503, {"error": {"code": 503, "message": "overloaded"}})] * tries)
    sleeps: list[float] = []
    with pytest.raises(GeminiError, match="503"):
        make(gemini_cfg(), client, sleeps).create(
            role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
        )
    assert len(seen) == tries
    assert 180 <= sum(sleeps) <= 300 and max(sleeps) <= 60


def test_api_key_comes_from_the_environment_or_a_dotenv_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY.*\\.env"):
        read_secret("GEMINI_API_KEY")
    (tmp_path / ".env").write_text('# local secrets\n\nOTHER=1\nGEMINI_API_KEY="from-file"\n', encoding="utf-8")
    assert read_secret("GEMINI_API_KEY") == "from-file"
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert read_secret("GEMINI_API_KEY") == "from-env"


def test_reading_the_key_does_not_export_it(tmp_path, monkeypatch):
    # agent commands inherit this process's environment (filtered); the key should never be in it
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
    client, _ = answering()
    GeminiLLM(gemini_cfg(), client)
    import os

    assert "GEMINI_API_KEY" not in os.environ


def test_model_info_reaches_the_configured_model():
    client, seen = answering((200, {"name": f"models/{MODEL}", "displayName": "Gemini 3.1 Pro Preview"}))
    assert make(gemini_cfg(), client).model_info()["displayName"] == "Gemini 3.1 Pro Preview"
    assert str(seen[0].url).endswith(f"/v1beta/models/{MODEL}") and seen[0].headers["x-goog-api-key"] == "test-key"


def test_model_info_raises_on_an_unknown_model():
    client, _ = answering((404, {"error": {"code": 404, "message": "models/nope is not found"}}))
    with pytest.raises(GeminiError, match="404.*not found"):
        make(gemini_cfg(), client).model_info()


def test_a_quota_that_resets_much_later_fails_at_once_instead_of_waiting():
    exhausted = {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota",
            "status": "RESOURCE_EXHAUSTED",
            "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "60949s"}],
        }
    }
    client, seen = answering((429, exhausted))
    sleeps: list[float] = []
    with pytest.raises(GeminiError, match="429.*exceeded your current quota"):
        make(gemini_cfg(), client, sleeps).create(
            role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
        )
    assert len(seen) == 1 and sleeps == []
