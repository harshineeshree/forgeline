"""Where a finished change goes: merged, left for review, or nowhere."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from forgeline.domain import Decision, TaskSpec
from forgeline.gitops import Workspace, run_git

GhRunner = Callable[..., str]
GitRunner = Callable[[list[str], Path | str], str]


class Publisher(Protocol):
    def publish(self, ws: Workspace, task: TaskSpec, decision: Decision, body: str) -> str | None: ...


class LocalPublisher:
    """No remote: auto-merge squashes into the base branch inside the workspace; a draft stays on its branch."""

    def publish(self, ws, task, decision, body):
        if decision == "auto_merge":
            return f"local:{ws.squash_merge_into_base(f'feat: {task.title} ({task.task_id})')}"
        if decision == "draft_pr":
            return f"local-branch:{ws.branch}"
        return None


class GhError(RuntimeError):
    """A gh CLI call failed: binary missing, not authenticated, or a nonzero exit."""


def run_gh(args: list[str], input_text: str | None = None) -> str:
    try:
        proc = subprocess.run(
            ["gh", *args],
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            check=False,
        )
    except FileNotFoundError as e:
        raise GhError("gh CLI not found on PATH; install it and run `gh auth login`") from e
    if proc.returncode != 0:
        raise GhError(f"gh {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout.strip()


def _issue_number(task_id: str) -> str | None:
    n = task_id.removeprefix("issue-")
    return n if n != task_id and n.isdigit() else None


class GitHubPublisher:
    """Pushes the run branch and opens a PR. Only auto_merge merges, and only the exact commit the gates saw."""

    def __init__(self, repo: str, gh: GhRunner = run_gh, git: GitRunner = run_git) -> None:
        self.repo, self._gh, self._git = repo, gh, git

    def publish(self, ws, task, decision, body):
        issue = _issue_number(task.task_id)
        if decision == "failed":
            if issue is not None:
                self._gh(["issue", "comment", issue, "--repo", self.repo, "--body-file", "-"], input_text=body)
            return None
        if issue is not None:
            body = f"{body}\n\nCloses #{issue}"
        self._git(["push", "-u", "origin", ws.branch], ws.path)
        args = [
            "pr",
            "create",
            "--repo",
            self.repo,
            "--base",
            ws.base_ref,
            "--head",
            ws.branch,
            "--title",
            f"{task.title} ({task.task_id})",
            "--body-file",
            "-",
        ]
        if decision == "draft_pr":
            args.append("--draft")
        url = self._gh(args, input_text=body)
        if decision == "auto_merge":
            self._gh(
                [
                    "pr",
                    "merge",
                    url,
                    "--repo",
                    self.repo,
                    "--squash",
                    "--delete-branch",
                    "--match-head-commit",
                    ws.head_sha(),
                ]
            )
        return url
