"""Where a finished change goes: merged, left for review, or nowhere."""

from __future__ import annotations

from typing import Protocol

from forgeline.domain import Decision, TaskSpec
from forgeline.gitops import Workspace


class Publisher(Protocol):
    def publish(self, ws: Workspace, task: TaskSpec, decision: Decision, body: str) -> str | None: ...


class LocalPublisher:
    """No remote: auto-merge squashes into the base branch inside the workspace; a draft stays on its branch."""

    def publish(self, ws: Workspace, task: TaskSpec, decision: Decision, body: str) -> str | None:
        if decision == "auto_merge":
            return f"local:{ws.squash_merge_into_base(f'feat: {task.title} ({task.task_id})')}"
        if decision == "draft_pr":
            return f"local-branch:{ws.branch}"
        return None
