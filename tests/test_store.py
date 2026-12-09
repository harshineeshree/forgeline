from helpers import make_outcome

from forgeline.domain import GateResult, Usage
from forgeline.store import RunStore


def test_run_lifecycle(tmp_path):
    s = RunStore(tmp_path / "x.db")
    s.start_run("r1", "T01", "E0", 0, "abc123def456")
    s.log_stage("r1", "plan", 0, "ok", {"steps": 2})
    s.log_agent_call("r1", "coder", 1, 1, "claude-opus-5-5", Usage(input_tokens=10, cost_usd=0.01), "tool_use", 1200)
    s.log_gate(
        "r1",
        1,
        GateResult(gate="holdout", passed=False, summary="1/3", feedback="AC2", data={"failed_criteria": ["AC2"]}),
    )
    s.finish_run(make_outcome(run_id="r1", decision="draft_pr"))
    row = s.runs("E0")[0]
    assert row["decision"] == "draft_pr" and row["finished_at"] is not None
    assert s.gate_results("r1")[0]["data"]["failed_criteria"] == ["AC2"]
    assert s.stage_events("r1")[0]["detail"] == {"steps": 2}
    assert s.completed_keys("E0") == {("T01", 0)}


def test_unfinished_run_is_not_completed(tmp_path):
    s = RunStore(tmp_path / "x.db")
    s.start_run("r2", "T02", "E0", 1, "h")
    assert s.completed_keys("E0") == set()


def test_reopen_keeps_data(tmp_path):
    RunStore(tmp_path / "x.db").start_run("r3", "T03", "E1", 0, "h")
    assert RunStore(tmp_path / "x.db").runs("E1")[0]["run_id"] == "r3"
