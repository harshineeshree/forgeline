import pytest

from forgeline.llm.anthropic_llm import AnthropicLLM
from forgeline.tools.submit import submit_tool_definition


@pytest.mark.live
def test_live_request_is_accepted(cfg):
    r = AnthropicLLM(cfg).create(
        role="planner",
        system="You finish by calling submit_change.",
        messages=[{"role": "user", "content": "Call submit_change with summary 'ok' and files_changed []."}],
        tools=[submit_tool_definition("submit_change")],
    )
    assert r.stop_reason in ("tool_use", "end_turn") and r.usage.input_tokens > 0
