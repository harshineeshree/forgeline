import json
from pathlib import Path

import pytest
from helpers import make_outcome, write
from streamlit.testing.v1 import AppTest

import forgeline.dashboard
from forgeline import cli
from forgeline.domain import GateResult, Usage
from forgeline.store import RunStore

APP = Path(forgeline.dashboard.__file__).parent / "app.py"


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """One finished run with a stage, an agent call, two gates, a transcript and a diff."""
    s = RunStore(tmp_path / "f.db")
    s.start_run("r1", "T01", "E0", 0, "h")
    s.log_stage("r1", "coder", 1, "done")
    s.log_agent_call("r1", "coder", 1, 1, "claude-opus-5-5", Usage(input_tokens=900, cost_usd=0.02), "tool_use", 800)
    s.log_gate("r1", 1, GateResult(gate="visible_tests", passed=True, summary="12 passed"))
    s.log_gate("r1", 1, GateResult(gate="holdout", passed=False, summary="1 failed", feedback="AC2 failed"))
    s.finish_run(make_outcome(run_id="r1"))
    transcript = tmp_path / "r1" / "transcripts" / "coder-a1.jsonl"
    events = [
        {"role": "coder", "turn": 1, "content": [{"type": "text", "text": "Reading the app."},
                                                  {"type": "tool_use", "id": "t1", "name": "view_file",
                                                   "input": {"path": "app/main.py"}}]},
        {"role": "coder", "turn": 1, "tool_results": [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * 5000}]},
    ]  # fmt: skip
    write(transcript, "\n".join(json.dumps(e) for e in events) + "\n")
    write(tmp_path / "r1" / "artifacts" / "diff.patch", "--- a/app/x.py\n+++ b/app/x.py\n@@ -1 +1 @@\n-a\n+b\n")
    monkeypatch.setenv("FORGELINE_DB", str(tmp_path / "f.db"))
    monkeypatch.setenv("FORGELINE_RUNS", str(tmp_path))
    return tmp_path


def test_dashboard_renders_with_seeded_db(seeded):
    at = AppTest.from_file(str(APP)).run(timeout=30)
    assert not at.exception and at.title[0].value == "Forgeline"
    assert [m.label for m in at.metric] == ["Runs", "Success rate", "Total cost", "Auto-merges"]
    assert at.metric[0].value == "1"


def test_dashboard_empty_db(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGELINE_DB", str(tmp_path / "empty.db"))
    monkeypatch.setenv("FORGELINE_RUNS", str(tmp_path))
    at = AppTest.from_file(str(APP)).run(timeout=30)
    assert not at.exception and "No runs yet" in at.info[0].value
    assert not (tmp_path / "empty.db").exists()  # looking never creates a database


def test_run_detail_shows_gates_transcript_and_diff(seeded):
    at = AppTest.from_file(str(APP)).run(timeout=30)
    at.sidebar.radio[0].set_value("Run detail").run(timeout=30)
    assert not at.exception
    labels = [e.label for e in at.expander]
    assert any("PASS" in label and "visible_tests" in label for label in labels)
    assert any("FAIL" in label and "holdout" in label for label in labels)
    assert any(c.language == "diff" and "+b" in c.value for c in at.code)
    assert any("AC2 failed" in c.value for c in at.code)
    results = [c.value for c in at.code if c.value.startswith("x")]
    assert results and len(results[0]) < 5000 and "more characters" in results[0]


def test_experiments_page(seeded):
    at = AppTest.from_file(str(APP)).run(timeout=30)
    at.sidebar.radio[0].set_value("Experiments").run(timeout=30)
    assert not at.exception and len(at.dataframe) >= 1


def test_dash_cli_starts_streamlit_with_the_store_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    class Done:
        returncode = 0

    def fake_run(argv, env, check):
        seen.update(argv=argv, env=env)
        return Done()

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    assert cli.main(["dash", "--port", "8600"]) == 0
    argv = seen["argv"]
    assert argv[1:5] == ["-m", "streamlit", "run", str(APP)] and "8600" in argv
    # never blocks on streamlit's first-run e-mail prompt, never sends usage statistics
    assert argv[argv.index("--server.headless") + 1] == "true"
    assert argv[argv.index("--browser.gatherUsageStats") + 1] == "false"
    # reachable from this machine only, not from the local network
    assert argv[argv.index("--server.address") + 1] == "127.0.0.1"
    assert seen["env"]["FORGELINE_DB"] == str(Path("runs/forgeline.db"))
    assert seen["env"]["FORGELINE_RUNS"] == str(Path("runs"))
