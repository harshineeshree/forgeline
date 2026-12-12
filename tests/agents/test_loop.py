import json

import pytest
from helpers import write

from forgeline.agents.loop import Budget, BudgetExceeded, TranscriptWriter, run_agent
from forgeline.llm.anthropic_llm import AnthropicLLM
from forgeline.llm.fake import FakeLLM, fake_text, fake_tool_call, fake_tool_calls
from forgeline.sandbox import LocalSandbox
from forgeline.tools.toolbox import build_toolbox

SUBMIT = ("submit_change", {"summary": "s", "files_changed": []})
VIEW = ("str_replace_based_edit_tool", {"command": "view", "path": "."})


def agent(tmp_path, cfg, scripts, role="coder", budget=1.0, turns=5):
    f = FakeLLM({role: list(scripts)})
    r = run_agent(
        llm=f,
        role=role,
        system="sys",
        user_content="do the task",
        toolbox=build_toolbox(role, tmp_path, LocalSandbox(tmp_path), cfg),
        max_turns=turns,
        budget=Budget(budget),
        transcript=TranscriptWriter(tmp_path / ".forgeline" / "t.jsonl"),
    )
    return r, f


def test_submit_ends_loop(tmp_path, cfg):
    r, _ = agent(tmp_path, cfg, [fake_tool_call(*SUBMIT)])
    assert (r.status, r.turns, r.output["summary"]) == ("submitted", 1, "s")


def test_invalid_submit_reports_error_then_accepts(tmp_path, cfg):
    r, f = agent(tmp_path, cfg, [fake_tool_call("submit_change", {"summary": 3}), fake_tool_call(*SUBMIT)])
    assert r.status == "submitted" and r.turns == 2
    last = f.calls[1][1][-1]["content"][0]
    assert last["type"] == "tool_result" and last["is_error"] is True


def test_nudge_once_then_no_submit(tmp_path, cfg):
    r, f = agent(tmp_path, cfg, [fake_text("done?"), fake_text("yes")])
    assert r.status == "no_submit" and "submit_change" in f.calls[1][1][-1]["content"]


def test_refusal_and_turn_limit(tmp_path, cfg):
    assert agent(tmp_path, cfg, [fake_text("", stop_reason="refusal")])[0].status == "refused"
    assert agent(tmp_path, cfg, [fake_tool_call(*VIEW)] * 2, turns=2)[0].status == "turn_limit"


def test_budget_exceeded(tmp_path, cfg):
    with pytest.raises(BudgetExceeded):
        agent(tmp_path, cfg, [fake_tool_call(*VIEW)] * 3, budget=0.015)


def test_usage_is_summed_over_turns(tmp_path, cfg):
    r, _ = agent(tmp_path, cfg, [fake_tool_call(*VIEW, cost=0.25), fake_tool_call(*SUBMIT, cost=0.5)])
    assert r.usage.cost_usd == pytest.approx(0.75)


def test_history_is_append_only(tmp_path, cfg):
    _, f = agent(tmp_path, cfg, [fake_tool_call(*VIEW), fake_text("x"), fake_tool_call(*SUBMIT)])
    for (_, a), (_, b) in zip(f.calls, f.calls[1:], strict=False):
        assert b[: len(a)] == a


def test_max_tokens_tool_use_not_executed(tmp_path, cfg):
    cut = fake_tool_call("str_replace_based_edit_tool", {"command": "create", "path": "a.py", "file_text": "x"})
    cut.stop_reason = "max_tokens"
    _, f = agent(tmp_path, cfg, [cut, fake_tool_call(*SUBMIT)])
    assert not (tmp_path / "a.py").exists() and "max_tokens" in f.calls[1][1][-1]["content"][0]["content"]


def test_max_tokens_without_tool_use_asks_to_continue(tmp_path, cfg):
    _, f = agent(tmp_path, cfg, [fake_text("long", stop_reason="max_tokens"), fake_tool_call(*SUBMIT)])
    assert f.calls[1][1][-1] == {"role": "user", "content": "Your response was cut off. Continue with smaller steps."}


def test_parallel_tool_results_in_one_message(tmp_path, cfg):
    two = fake_tool_calls(
        ("str_replace_based_edit_tool", {"command": "create", "path": "a.py", "file_text": "1"}),
        ("str_replace_based_edit_tool", {"command": "create", "path": "b.py", "file_text": "2"}),
    )
    _, f = agent(tmp_path, cfg, [two, fake_tool_call(*SUBMIT)])
    assert len(f.calls[1][1][-1]["content"]) == 2 and (tmp_path / "b.py").exists()


def test_transcript_has_one_event_per_turn(tmp_path, cfg):
    agent(tmp_path, cfg, [fake_tool_call(*VIEW), fake_tool_call(*SUBMIT)])
    lines = (tmp_path / ".forgeline" / "t.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines if "content" in json.loads(line)]
    assert [e["turn"] for e in events] == [1, 2] and events[1]["content"][0]["name"] == "submit_change"
    assert events[0]["usage"]["cost_usd"] == pytest.approx(0.01)


def test_transcript_records_tool_results_after_the_turn(tmp_path, cfg):
    agent(tmp_path, cfg, [fake_tool_call(*VIEW), fake_tool_call(*SUBMIT)])
    events = [
        json.loads(line) for line in (tmp_path / ".forgeline" / "t.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert ["content" in e for e in events] == [True, False, True]
    results = events[1]
    assert (results["turn"], results["tool_results"][0]["type"]) == (1, "tool_result")


@pytest.mark.live
def test_live_coder_creates_file(tmp_path, cfg):
    write(tmp_path / "app" / "__init__.py", "")
    budget = Budget(0.50)
    r = run_agent(
        llm=AnthropicLLM(cfg),
        role="coder",
        system="You are a careful Python developer.",
        user_content="Create app/hello.py defining hello() that returns 'hi', then call submit_change.",
        toolbox=build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg),
        max_turns=10,
        budget=budget,
        transcript=TranscriptWriter(tmp_path / "t.jsonl"),
    )
    assert r.status == "submitted" and (tmp_path / "app" / "hello.py").exists()
