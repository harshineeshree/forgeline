"""Live model calls: opt-in (``pytest -m live``), they need an API key and cost money."""

import os
from pathlib import Path

import pytest

from forgeline.config import load_config
from forgeline.llm.anthropic_llm import AnthropicLLM
from forgeline.llm.gemini_llm import GeminiLLM
from forgeline.secrets import read_secret
from forgeline.tools.submit import submit_tool_definition

# the Gemini live tests exercise whatever model forgeline.toml configures
GEMINI_MODEL = load_config(Path(__file__).resolve().parents[2] / "forgeline.toml").model


def _need(name: str) -> None:
    try:
        read_secret(name)
    except RuntimeError:
        pytest.skip(f"{name} is not set (environment or .env)")
    if name == "GEMINI_API_KEY" and not GEMINI_MODEL.startswith("gemini"):
        pytest.skip(f"forgeline.toml configures {GEMINI_MODEL}, not a Gemini model")


@pytest.mark.live
def test_live_claude_request_is_accepted(cfg):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    r = AnthropicLLM(cfg).create(
        role="planner",
        system="You finish by calling submit_change.",
        messages=[{"role": "user", "content": "Call submit_change with summary 'ok' and files_changed []."}],
        tools=[submit_tool_definition("submit_change")],
    )
    assert r.stop_reason in ("tool_use", "end_turn") and r.usage.input_tokens > 0


@pytest.mark.live
def test_live_gemini_tool_call_round_trip():
    """One tool call, its result sent back (with Gemini's thought signature), then the submit call."""
    _need("GEMINI_API_KEY")
    llm = GeminiLLM(load_config(overrides={"model": GEMINI_MODEL, "roles.planner.effort": "low"}))
    tools = [{"type": "bash_20250124", "name": "bash"}, submit_tool_definition("submit_change")]
    system = "Use the bash tool when asked, then finish by calling submit_change."
    messages = [
        {
            "role": "user",
            "content": "Run `git --version` with bash, then call submit_change with summary 'ok' and files_changed [].",
        }
    ]

    first = llm.create(role="planner", system=system, messages=messages, tools=tools)
    assert first.stop_reason == "tool_use" and first.tool_uses[0].name == "bash", first
    assert first.usage.input_tokens > 0 and first.usage.cost_usd > 0
    messages += [
        {"role": "assistant", "content": first.raw_content},
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": t.id, "content": "git version 2.47.0"} for t in first.tool_uses
            ],
        },
    ]
    second = llm.create(role="planner", system=system, messages=messages, tools=tools)
    assert [t.name for t in second.tool_uses] == ["submit_change"], second


@pytest.mark.live
def test_live_end_to_end_run_with_gemini(env):
    """The whole pipeline on T00 (add multiply) with real Gemini agents: plan, tests, code, gates, review."""
    _need("GEMINI_API_KEY")
    out, _, store = env({}, make_llm=GeminiLLM, model=GEMINI_MODEL, run_budget_usd=3.0)
    calls = store.agent_calls(out.run_id)
    print(
        f"\nstatus={out.status} decision={out.decision} attempts={out.attempts} calls={len(calls)} cost=${out.usage.cost_usd:.4f} holdout={out.holdout_passed}"
    )
    assert out.status == "done" and out.decision in ("auto_merge", "draft_pr"), out
