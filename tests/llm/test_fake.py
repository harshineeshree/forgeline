import pytest

from forgeline.llm.fake import FakeLLM, fake_text, fake_tool_call, fake_tool_calls


def test_fake_llm_records_copies_and_runs_out():
    f = FakeLLM({"planner": [fake_text("a")]})
    msgs = [{"role": "user", "content": "q"}]
    f.create(role="planner", system="s", messages=msgs, tools=[])
    msgs.append({"role": "assistant", "content": "z"})
    assert f.calls[0] == ("planner", [{"role": "user", "content": "q"}])
    with pytest.raises(AssertionError, match="no scripted response left for planner"):
        f.create(role="planner", system="s", messages=msgs, tools=[])


def test_builders_make_tool_use_responses_with_unique_ids():
    one = fake_tool_call("bash", {"command": "ls"}, cost=0.5)
    two = fake_tool_calls(("bash", {"command": "ls"}), ("submit_change", {"summary": "s", "files_changed": []}))
    assert one.stop_reason == "tool_use" and one.usage.cost_usd == 0.5
    assert [t.name for t in two.tool_uses] == ["bash", "submit_change"]
    ids = [one.tool_uses[0].id, *(t.id for t in two.tool_uses)]
    assert len(set(ids)) == 3 and all(i.startswith("toolu_") for i in ids)
    assert two.raw_content[1] == {
        "type": "tool_use",
        "id": ids[2],
        "name": "submit_change",
        "input": {"summary": "s", "files_changed": []},
    }
    assert fake_text("done").raw_content == [{"type": "text", "text": "done"}]
