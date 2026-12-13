import json
from types import SimpleNamespace

import pytest
from helpers import make_outcome, write

from forgeline import cli
from forgeline.cli import build_deps, main, parse_set
from forgeline.config import load_config
from forgeline.domain import AcceptanceCriterion, TaskSpec
from forgeline.llm.fake import FakeLLM
from forgeline.publish import GitHubPublisher, LocalPublisher
from forgeline.sandbox import LocalSandbox

TASK_TOML = 'id = "T01"\ntitle = "Add notes"\ndescription = "d"\n[[criteria]]\nid = "AC1"\ntext = "note saved"\n'


def test_parse_set_types():
    assert parse_set(["pipeline.planner=false", "roles.coder.effort=medium", "pipeline.max_attempts=2"]) == {
        "pipeline.planner": False,
        "roles.coder.effort": "medium",
        "pipeline.max_attempts": 2,
    }


def test_parse_set_rejects_items_without_equals():
    with pytest.raises(ValueError, match="key=value"):
        parse_set(["pipeline.planner"])


def test_build_deps_runs_locally_and_wires_security_only_when_enabled(tmp_path, cfg):
    deps = build_deps(cfg, LocalPublisher(), llm=FakeLLM({}))
    sb = deps.sandbox_factory(tmp_path, "r1")
    assert isinstance(sb, LocalSandbox) and sb.root == tmp_path
    assert deps.security is None and deps.base_packages is None
    on = load_config(overrides={"runs_dir": cfg.runs_dir, "db_path": cfg.db_path})
    deps_on = build_deps(on, LocalPublisher(), llm=FakeLLM({}))
    assert deps_on.security.keywords == {"cfg": on.security} and deps_on.base_packages is not None


def test_run_requires_task_or_issue():
    with pytest.raises(SystemExit):
        main(["run"])


def test_issue_run_requires_repo():
    with pytest.raises(SystemExit):
        main(["run", "--issue", "12"])


@pytest.mark.parametrize("bad", ["pipeline.planner.deeper=1", "nope.x=1"])
def test_bad_set_exits_cleanly(tmp_path, bad):
    write(tmp_path / "T01" / "task.toml", TASK_TOML)
    with pytest.raises(SystemExit, match="bad configuration"):
        main(["run", "--task", str(tmp_path / "T01"), "--repo-url", "x", "--set", bad])


@pytest.fixture
def factory_stub(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # the run store is created relative to the working directory
    seen = SimpleNamespace()

    class StubFactory:
        def __init__(self, cfg, deps):
            seen.cfg, seen.deps = cfg, deps

        def run(self, task, repo_url, *, experiment):
            seen.task, seen.repo_url, seen.experiment = task, repo_url, experiment
            return make_outcome(task_id=task.task_id, experiment=experiment, status=seen.status)

    seen.status = "done"
    monkeypatch.setattr(cli, "Factory", StubFactory)
    monkeypatch.setattr(cli, "AnthropicLLM", lambda cfg: FakeLLM({}))
    return seen


def test_task_run_prints_outcome_json_and_publishes_locally(tmp_path, factory_stub, capsys):
    write(tmp_path / "T01" / "task.toml", TASK_TOML)
    code = main(["run", "--task", str(tmp_path / "T01"), "--repo-url", "file:///r", "--set", "pipeline.max_attempts=2"])
    out, err = capsys.readouterr()
    assert code == 0 and json.loads(out)["task_id"] == "T01"
    assert factory_stub.repo_url == "file:///r" and factory_stub.experiment == "adhoc"
    assert factory_stub.cfg.pipeline.max_attempts == 2
    assert isinstance(factory_stub.deps.publisher, LocalPublisher)
    assert factory_stub.task.holdout_dir == tmp_path / "T01" / "holdout"
    # honest: environment secrets are hidden, but code the agent runs can read any file you can
    assert "keys and tokens in your environment are hidden" in err and "files you can read are not" in err


def test_task_run_without_repo_url_exits(tmp_path, factory_stub):
    write(tmp_path / "T01" / "task.toml", TASK_TOML)
    with pytest.raises(SystemExit, match="repo-url"):
        main(["run", "--task", str(tmp_path / "T01")])


def test_failed_run_exits_nonzero(tmp_path, factory_stub, capsys):
    write(tmp_path / "T01" / "task.toml", TASK_TOML)
    factory_stub.status = "failed"
    assert main(["run", "--task", str(tmp_path / "T01" / "task.toml"), "--repo-url", "file:///r"]) == 1


def test_issue_run_uses_github_publisher(factory_stub, monkeypatch, capsys):
    issue = TaskSpec(task_id="issue-12", title="t", description="", criteria=[AcceptanceCriterion(id="AC1", text="x")])
    monkeypatch.setattr(cli, "fetch_issue_task", lambda repo, number: issue)
    assert main(["run", "--issue", "12", "--repo", "u/ledgerlite", "--experiment", "demo"]) == 0
    assert factory_stub.repo_url == "https://github.com/u/ledgerlite.git" and factory_stub.experiment == "demo"
    assert (
        isinstance(factory_stub.deps.publisher, GitHubPublisher) and factory_stub.deps.publisher.repo == "u/ledgerlite"
    )


def test_doctor_reports_every_check_and_fails_if_any_fails(monkeypatch, capsys):
    def broken():
        raise RuntimeError("not logged in")

    monkeypatch.setattr(cli, "doctor_checks", lambda cfg_path: [("python", lambda: "3.12.9"), ("gh", broken)])
    assert main(["doctor"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == ["ok    python: 3.12.9", "FAIL  gh: not logged in"]


def test_build_deps_calls_gemini_for_a_gemini_model_and_claude_otherwise(cfg, monkeypatch):
    from forgeline.llm.anthropic_llm import AnthropicLLM
    from forgeline.llm.gemini_llm import GeminiLLM

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    gemini = load_config(
        overrides={"runs_dir": cfg.runs_dir, "db_path": cfg.db_path, "model": "gemini-3.1-pro-preview"}
    )
    assert isinstance(build_deps(gemini, LocalPublisher()).llm, GeminiLLM)
    assert isinstance(build_deps(cfg, LocalPublisher()).llm, AnthropicLLM)
