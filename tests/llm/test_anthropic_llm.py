from types import SimpleNamespace

import pytest

from forgeline.config import load_config
from forgeline.llm.anthropic_llm import AnthropicLLM
from forgeline.llm.base import ToolUse, block_to_dict


def stub_client(resp):
    calls = {}

    def create(**kw):
        calls.update(kw)
        return resp

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))), calls


def test_request_shape_parsing_and_cost(cfg):
    resp = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="hi"),
            SimpleNamespace(type="tool_use", id="t1", name="bash", input={"command": "ls"}),
        ],
        stop_reason="tool_use",
        model="claude-opus-5-5",
        usage=SimpleNamespace(
            input_tokens=1000, output_tokens=200, cache_read_input_tokens=None, cache_creation_input_tokens=0
        ),
    )
    client, kw = stub_client(resp)
    out = AnthropicLLM(cfg, client).create(
        role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[]
    )
    assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] == 16000
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    assert kw["output_config"] == {"effort": "high"} and kw["cache_control"] == {"type": "ephemeral"}
    for banned in ("thinking", "temperature", "top_p", "top_k", "tool_choice"):
        assert banned not in kw
    assert out.text == "hi" and out.tool_uses == [ToolUse("t1", "bash", {"command": "ls"})]
    assert out.usage.cost_usd == pytest.approx(0.008) and out.raw_content is resp.content


def test_coder_with_tests_uses_coder_effort(cfg):
    cfg2 = load_config(overrides={"roles.coder.effort": "medium"})
    client, kw = stub_client(
        SimpleNamespace(
            content=[],
            stop_reason="end_turn",
            model="claude-opus-5-5",
            usage=SimpleNamespace(input_tokens=1, output_tokens=1),
        )
    )
    AnthropicLLM(cfg2, client).create(role="coder_with_tests", system="S", messages=[], tools=[])
    assert kw["output_config"] == {"effort": "medium"}


def test_thinking_and_fallback_blocks_are_not_text():
    resp = SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking="", signature="sig"),
            SimpleNamespace(type="text", text="a"),
            SimpleNamespace(type="text", text="b"),
        ],
        stop_reason="end_turn",
        model="claude-opus-4-8",
        usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=0),
    )
    client, _ = stub_client(resp)
    out = AnthropicLLM(load_config(), client).create(role="planner", system="S", messages=[], tools=[])
    assert out.text == "a\nb" and out.tool_uses == [] and out.model == "claude-opus-4-8"
    assert out.usage.cost_usd == pytest.approx(4.00)  # unpriced fallback model -> default price


def test_block_to_dict_handles_models_dicts_and_objects():
    class Block:
        def model_dump(self, exclude_none=False):
            return {"type": "text", "text": "x"} if exclude_none else {"type": "text", "text": "x", "citations": None}

    assert block_to_dict(Block()) == {"type": "text", "text": "x"}
    assert block_to_dict({"type": "text", "text": "y"}) == {"type": "text", "text": "y"}
    assert block_to_dict(SimpleNamespace(type="text", text="z")) == {"type": "text", "text": "z"}
