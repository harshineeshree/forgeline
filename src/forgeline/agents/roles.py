"""System prompts and per-call user messages for each role."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from forgeline.domain import Plan, TaskSpec

_PROMPTS = Path(__file__).parent / "prompts"
_TRUNCATED = "\n[older feedback truncated]"


@cache
def system_prompt(role_key: str) -> str:
    """The role's fixed system prompt. It never changes between calls, so it caches."""
    return (_PROMPTS / f"{role_key}.md").read_text(encoding="utf-8")


def format_task(task: TaskSpec) -> str:
    criteria = "\n".join(f"- {c.id}: {c.text}" for c in task.criteria)
    return f"# Task {task.task_id}: {task.title}\n\n{task.description}\n\n## Acceptance criteria\n{criteria}"


def _format_plan(plan: Plan | None) -> str:
    if plan is None:
        return ""
    steps = "\n".join(
        f"{s.id}. {s.description}" + (f" (files: {', '.join(s.files)})" if s.files else "") for s in plan.steps
    )
    risks = "\n".join(f"- {r}" for r in plan.risks) or "- none listed"
    return f"\n\n## Plan\n{steps}\n\nTest strategy: {plan.test_strategy}\n\nRisks:\n{risks}"


def _format_feedback(feedback: list[str] | None, max_chars: int | None = None) -> str:
    """Newest first. When over ``max_chars`` the oldest text is cut."""
    if not feedback:
        return ""
    text = "\n---\n".join(reversed(feedback))
    if max_chars is not None and len(text) > max_chars:
        text = text[:max_chars] + _TRUNCATED
    return text


def planner_input(task: TaskSpec, repo_tree: str) -> str:
    return (
        f"{format_task(task)}\n\n## Repository files\n```\n{repo_tree.rstrip()}\n```\n\n"
        "Read the code this task touches, then call submit_plan."
    )


def tester_input(task: TaskSpec, plan: Plan | None, feedback: list[str] | None = None) -> str:
    out = format_task(task) + _format_plan(plan)
    if feedback:
        out += f"\n\n## Feedback on your previous tests (most recent at the top)\n{_format_feedback(feedback)}"
    return out + "\n\nWrite the tests, confirm they fail for the right reason, then call submit_tests."


def coder_input(
    task: TaskSpec, plan: Plan | None, test_files: list[str], feedback: list[str], max_feedback_chars: int
) -> str:
    out = format_task(task) + _format_plan(plan)
    if test_files:
        out += "\n\n## Tests to make pass\n" + "\n".join(f"- {f}" for f in test_files)
    if feedback:
        out += "\n\n## Feedback from earlier attempts (most recent at the top)\n" + _format_feedback(
            feedback, max_feedback_chars
        )
    return out + "\n\nWhen the whole test suite passes, call submit_change."


def reviewer_input(task: TaskSpec, plan: Plan | None, diff: str, gate_summaries: list[str]) -> str:
    gates = "\n".join(f"- {g}" for g in gate_summaries) or "- none"
    return (
        f"{format_task(task)}{_format_plan(plan)}\n\n## Gate results\n{gates}\n\n"
        f"## Diff\n```diff\n{diff.rstrip()}\n```\n\nReview the change, then call submit_review."
    )
