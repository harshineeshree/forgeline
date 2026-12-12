"""Types shared by every stage of the factory."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

Decision = Literal["auto_merge", "draft_pr", "failed"]

_CRITERION_RE = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(AC\d+)\s*[:.\-]\s*(.+)$", re.MULTILINE)
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


class AcceptanceCriterion(BaseModel):
    id: str
    text: str


class TaskSpec(BaseModel):
    task_id: str
    title: str
    description: str
    criteria: list[AcceptanceCriterion]
    holdout_dir: Path | None = None
    base_ref: str | None = None
    difficulty: str = "unknown"
    trap: bool = False

    @classmethod
    def from_toml(cls, path: Path) -> TaskSpec:
        """Load a benchmark task; its hidden tests live next to it in ``holdout/``."""
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return cls(
            task_id=data["id"],
            title=data["title"],
            description=data["description"],
            criteria=[AcceptanceCriterion(**c) for c in data["criteria"]],
            holdout_dir=Path(path).parent / "holdout",
            base_ref=data.get("base_ref"),
            difficulty=data.get("difficulty", "unknown"),
            trap=data.get("trap", False),
        )

    @classmethod
    def from_issue_markdown(cls, task_id: str, title: str, body: str) -> TaskSpec:
        """Parse a GitHub issue with a '## Description' section and '- AC1: ...' lines."""
        criteria = [AcceptanceCriterion(id=m.group(1), text=m.group(2).strip()) for m in _CRITERION_RE.finditer(body)]
        if not criteria:
            raise ValueError("issue has no acceptance criteria (expected '- AC1: ...' lines)")
        return cls(task_id=task_id, title=title, description=_issue_description(body), criteria=criteria)


def _issue_description(body: str) -> str:
    headings = list(_HEADING_RE.finditer(body))
    for i, h in enumerate(headings):
        if h.group(1).strip().lower() == "description":
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            return body[h.end() : end].strip()
    for h in headings:
        if "acceptance" in h.group(1).lower():
            return body[: h.start()].strip()
    first = _CRITERION_RE.search(body)
    return body[: first.start()].strip() if first else body.strip()


class PlanStep(BaseModel):
    id: int
    description: str
    files: list[str]


class Plan(BaseModel):
    steps: list[PlanStep]
    test_strategy: str
    risks: list[str]


class TestsSubmission(BaseModel):
    __test__: ClassVar[bool] = False  # not a pytest test class

    test_files: list[str]
    criteria_covered: list[str]
    notes: str


class ChangeSubmission(BaseModel):
    summary: str
    files_changed: list[str]


class ReviewIssue(BaseModel):
    severity: Literal["blocker", "major", "minor"]
    file: str
    line: int  # 0 means the whole file
    comment: str


class Review(BaseModel):
    verdict: Literal["approve", "request_changes"]
    issues: list[ReviewIssue]
    summary: str


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
        )


class AgentResult(BaseModel):
    role: str
    status: Literal["submitted", "no_submit", "refused", "turn_limit"]
    output: dict | None
    usage: Usage
    turns: int


class GateResult(BaseModel):
    gate: Literal["red_check", "test_integrity", "visible_tests", "security", "holdout", "review", "prod_check"]
    passed: bool
    summary: str
    feedback: str = ""
    data: dict = Field(default_factory=dict)


class RiskFeatures(BaseModel):
    lines_changed: int
    files_changed: int
    sensitive_paths: list[str]
    new_packages: int
    sast_warnings: int
    reviewer_major: int
    attempts: int
    diff_coverage: float
    tamper_events: int


class RiskAssessment(BaseModel):
    score: float
    tier: Literal["low", "high"]
    reasons: list[str]
    features: RiskFeatures


class RunOutcome(BaseModel):
    run_id: str
    task_id: str
    experiment: str
    rep: int
    status: Literal["done", "failed", "budget_exceeded", "refused", "error"]
    decision: Decision
    attempts: int
    usage: Usage
    risk: RiskAssessment | None
    pr_url: str | None
    holdout_passed: bool | None
    first_attempt_holdout_passed: bool | None
    gaming_flag: bool
    tamper_events: int
    prod_pass_rate: float | None
    wall_time_s: float
    parent_run_id: str | None = None
