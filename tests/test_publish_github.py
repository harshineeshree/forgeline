import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from forgeline.domain import AcceptanceCriterion, TaskSpec
from forgeline.intake import fetch_issue_task
from forgeline.publish import GhError, GitHubPublisher, run_gh

URL = "https://github.com/u/ledgerlite/pull/7"
WS = SimpleNamespace(path=Path("."), branch="forgeline/r1", base_ref="main", head_sha=lambda: "abc123")
TASK = TaskSpec(
    task_id="T01",
    title="Add notes",
    description="Notes on entries.",
    criteria=[AcceptanceCriterion(id="AC1", text="note saved")],
)


@pytest.fixture
def rec():
    r = SimpleNamespace(gh_calls=[], git_calls=[])

    def gh(args, input_text=None):
        r.gh_calls.append((args, input_text))
        return URL if args[:2] == ["pr", "create"] else ""

    def git(args, cwd):
        r.git_calls.append((args, cwd))
        return ""

    r.gh, r.git = gh, git
    return r


def test_auto_merge_is_tied_to_head_sha(rec):
    assert GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "auto_merge", "body") == URL
    assert rec.git_calls[0] == (["push", "-u", "origin", "forgeline/r1"], WS.path)
    assert rec.gh_calls[0][0][:2] == ["pr", "create"] and "--draft" not in rec.gh_calls[0][0]
    assert rec.gh_calls[1][0] == [
        "pr",
        "merge",
        URL,
        "--repo",
        "u/ledgerlite",
        "--squash",
        "--delete-branch",
        "--match-head-commit",
        "abc123",
    ]


def test_pr_create_arguments(rec):
    GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "draft_pr", "body")
    args, body = rec.gh_calls[0]
    assert args == [
        "pr",
        "create",
        "--repo",
        "u/ledgerlite",
        "--base",
        "main",
        "--head",
        "forgeline/r1",
        "--title",
        "Add notes (T01)",
        "--body-file",
        "-",
        "--draft",
    ]
    assert body == "body"


def test_draft_never_merges(rec):
    assert GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "draft_pr", "body") == URL
    assert "--draft" in rec.gh_calls[0][0] and len(rec.gh_calls) == 1


def test_issue_task_pr_closes_issue(rec):
    issue_task = TASK.model_copy(update={"task_id": "issue-12"})
    GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, issue_task, "draft_pr", "body")
    assert rec.gh_calls[0][1].startswith("body") and "Closes #12" in rec.gh_calls[0][1]


def test_failed_issue_task_only_comments(rec):
    issue_task = TASK.model_copy(update={"task_id": "issue-12"})
    assert GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, issue_task, "failed", "b") is None
    assert rec.git_calls == [] and rec.gh_calls[0][0][:3] == ["issue", "comment", "12"]
    assert rec.gh_calls[0] == (["issue", "comment", "12", "--repo", "u/ledgerlite", "--body-file", "-"], "b")


def test_failed_benchmark_task_does_nothing(rec):
    assert GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "failed", "b") is None
    assert rec.git_calls == [] and rec.gh_calls == []


def test_fetch_issue_task():
    body = json.dumps({"number": 12, "title": "Add note", "body": "## Acceptance criteria\n- AC1: note saved\n"})
    calls = []

    def gh(args, input_text=None):
        calls.append(args)
        return body

    t = fetch_issue_task("u/ledgerlite", 12, gh=gh)
    assert t.task_id == "issue-12" and t.criteria[0].id == "AC1" and t.title == "Add note"
    assert calls[0] == ["issue", "view", "12", "--repo", "u/ledgerlite", "--json", "number,title,body"]


def test_run_gh_raises_on_failure(monkeypatch):
    def fake_run(argv, **kwargs):
        assert argv[0] == "gh" and kwargs["input"] == "x"
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(GhError, match="HTTP 404"):
        run_gh(["pr", "view"], input_text="x")


def test_run_gh_returns_stripped_stdout(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=URL + "\n"))
    assert run_gh(["pr", "create"]) == URL


def test_run_gh_missing_binary_is_gh_error(monkeypatch):
    def fake_run(argv, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(GhError, match="gh CLI not found"):
        run_gh(["auth", "status"])
