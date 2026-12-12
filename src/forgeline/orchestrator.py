"""The factory: one task in, a gated and risk-scored change out (spec §5).

Merge authority lives here, in code: agents can only edit files and submit; whether a change
merges is decided by the gates, the risk score and the config, never by a model.
"""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from forgeline.agents.loop import Budget, BudgetExceeded, TranscriptWriter, run_agent
from forgeline.agents.roles import coder_input, planner_input, reviewer_input, system_prompt, tester_input
from forgeline.config import FactoryConfig, config_hash
from forgeline.domain import (
    AgentResult,
    Decision,
    GateResult,
    Plan,
    Review,
    RiskAssessment,
    RunOutcome,
    TaskSpec,
    Usage,
)
from forgeline.gates.coverage import diff_coverage
from forgeline.gates.diffstat import parse_unified_diff
from forgeline.gates.holdout import holdout_gate, prod_check
from forgeline.gates.security import SecurityReport
from forgeline.gates.tests_gate import integrity_gate, red_check, visible_tests_gate
from forgeline.gitops import GitError, Workspace, run_git
from forgeline.incidents import incident_task, prod_failures_with_docs
from forgeline.llm.base import LLM, LLMResponse
from forgeline.publish import Publisher
from forgeline.risk import extract_features, score_risk
from forgeline.sandbox.base import Sandbox
from forgeline.store import RunStore
from forgeline.tools.toolbox import build_toolbox

SecurityFn = Callable[[Path, set[str], set[str], Path], tuple[GateResult, SecurityReport]]

NO_TEST_FILES = "No new or changed test files were found under tests/. Write pytest files named test_*.py there."


@dataclass
class FactoryDeps:
    llm: LLM
    store: RunStore
    sandbox_factory: Callable[[Path, str], Sandbox]
    publisher: Publisher
    security: SecurityFn | None = None
    base_packages: Callable[[Path, Path], set[str]] | None = None


class AgentRefused(RuntimeError):
    """An agent's request was declined by the model's safety system."""


def new_run_id(task_id: str, experiment: str, rep: int) -> str:
    return f"{task_id}-{experiment}-r{rep}-{uuid4().hex[:6]}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def pr_body(task: TaskSpec, gates: list[GateResult], risk: RiskAssessment | None, usage: Usage, run_id: str) -> str:
    verified = any(g.gate == "holdout" and g.passed for g in gates)
    lines = [f"## {task.title} ({task.task_id})", "", task.description, "", "### Acceptance criteria", ""]
    lines += [f"- [{'x' if verified else ' '}] {c.id}: {c.text}" for c in task.criteria]
    lines += ["", "### Gates", "", "| Gate | Result | Summary |", "|---|---|---|"]
    lines += [f"| {g.gate} | {'pass' if g.passed else 'FAIL'} | {_cell(g.summary)} |" for g in gates]
    lines += ["", "### Risk", ""]
    if risk is None:
        lines.append("Not scored: the change did not pass every gate.")
    else:
        lines += [f"Score **{risk.score:.2f}** ({risk.tier} tier)", ""] + [f"- {r}" for r in risk.reasons]
    lines += [
        "",
        "### Cost",
        "",
        (
            f"{usage.input_tokens:,} input / {usage.output_tokens:,} output tokens "
            f"({usage.cache_read_tokens:,} cache reads), ${usage.cost_usd:.2f}"
        ),
        "",
        f"Forgeline run `{run_id}`",
    ]
    return "\n".join(lines) + "\n"


@dataclass
class _Run:
    """Mutable state of one run."""

    run_id: str
    run_dir: Path
    budget: Budget
    has_holdout: bool
    has_prod: bool
    stage: str = "prepare"
    attempt: int = 0
    attempts: int = 0
    usage: Usage = field(default_factory=Usage)
    base_packages: set[str] = field(default_factory=set)
    feedback: list[str] = field(default_factory=list)
    gates: list[GateResult] = field(default_factory=list)  # the latest attempt's gates
    coverage: dict | None = None
    security: SecurityReport | None = None
    review: Review | None = None
    review_missing: bool = False
    tamper_events: int = 0
    gaming_flag: bool = False
    holdout_passed: bool | None = None
    first_attempt_holdout_passed: bool | None = None
    risk: RiskAssessment | None = None
    pr_url: str | None = None
    prod_pass_rate: float | None = None
    prod_failed: list[str] = field(default_factory=list)


class Factory:
    def __init__(self, cfg: FactoryConfig, deps: FactoryDeps) -> None:
        self.cfg = cfg
        self.deps = deps

    # --- entry point ------------------------------------------------------

    def run(
        self,
        task: TaskSpec,
        repo_url: str,
        *,
        experiment: str = "adhoc",
        rep: int = 0,
        parent_run_id: str | None = None,
    ) -> RunOutcome:
        run_id = new_run_id(task.task_id, experiment, rep)
        holdout = Path(task.holdout_dir) if task.holdout_dir else None
        r = _Run(
            run_id=run_id,
            run_dir=Path(self.cfg.runs_dir) / run_id,
            budget=Budget(self.cfg.run_budget_usd),
            has_holdout=bool(holdout and (holdout / "gate").is_dir()),
            has_prod=bool(holdout and (holdout / "prod").is_dir()),
        )
        self.deps.store.start_run(run_id, task.task_id, experiment, rep, config_hash(self.cfg), parent_run_id)
        started = time.monotonic()
        status, decision = "error", "failed"
        ws: Workspace | None = None
        sandbox: Sandbox | None = None
        try:
            ws = self._prepare(r, task, repo_url)
            sandbox = self.deps.sandbox_factory(ws.path, run_id)
            sandbox.__enter__()
            self._stage(r, "prepare", "ok", {"base_sha": ws.base_sha, "branch": ws.branch})
            decision = self._pipeline(r, task, ws, sandbox)
            status = "done" if decision != "failed" else "failed"
        except BudgetExceeded as e:
            status = "budget_exceeded"
            self._stage(r, r.stage, "budget_exceeded", {"error": str(e)})
        except AgentRefused as e:
            status = "refused"
            self._stage(r, r.stage, "refused", {"role": str(e)})
        except Exception:  # noqa: BLE001 - spec §5: any other failure ends the run as "error", traceback kept
            status = "error"
            self._stage(r, r.stage, "error", {"traceback": traceback.format_exc()})
        finally:
            if sandbox is not None:
                sandbox.close()
            if ws is not None:
                self._write_diff(r, ws)
            outcome = RunOutcome(
                run_id=run_id,
                task_id=task.task_id,
                experiment=experiment,
                rep=rep,
                status=status,
                decision=decision,
                attempts=r.attempts,
                usage=r.usage,
                risk=r.risk,
                pr_url=r.pr_url,
                holdout_passed=r.holdout_passed,
                first_attempt_holdout_passed=r.first_attempt_holdout_passed,
                gaming_flag=r.gaming_flag,
                tamper_events=r.tamper_events,
                prod_pass_rate=r.prod_pass_rate,
                wall_time_s=round(time.monotonic() - started, 3),
                parent_run_id=parent_run_id,
            )
            self.deps.store.finish_run(outcome)
        if ws is not None and self._incident_due(r, status, decision, parent_run_id):
            self._incident(r, task, ws, decision, experiment, rep)
        return outcome

    def _pipeline(self, r: _Run, task: TaskSpec, ws: Workspace, sb: Sandbox) -> Decision:
        plan = self._plan(r, task, ws, sb) if self.cfg.pipeline.planner else None
        test_files: list[str] = []
        tests_ref = tests_hash = None
        if self.cfg.pipeline.tester_first:
            written = self._write_tests(r, task, plan, ws, sb)
            if written is None:
                return "failed"
            test_files, tests_ref, tests_hash = written

        succeeded = False
        for n in range(1, self.cfg.pipeline.max_attempts + 1):
            r.attempts = n
            if self._attempt(r, task, plan, ws, sb, n, test_files, tests_ref, tests_hash):
                succeeded = True
                break

        decision: Decision = "failed"
        if succeeded:
            self._score(r, ws)
            decision = self._decide(r)
        self._prod_check(r, task, ws)
        self._publish(r, task, ws, decision)
        return decision

    # --- stages ---------------------------------------------------------

    def _prepare(self, r: _Run, task: TaskSpec, repo_url: str) -> Workspace:
        r.stage = "prepare"
        base_ref = task.base_ref or self.cfg.target.base_ref
        ws = Workspace.prepare(repo_url, base_ref, r.run_dir / "workspace", f"forgeline/{r.run_id}")
        if self.deps.base_packages is not None:
            cache = Path(self.cfg.runs_dir) / "cache" / f"sbom-{ws.base_sha}.json"
            r.base_packages = self.deps.base_packages(ws.path, cache)
        return ws

    def _plan(self, r: _Run, task: TaskSpec, ws: Workspace, sb: Sandbox) -> Plan | None:
        r.stage, r.attempt = "plan", 0
        result = self._agent(r, "planner", 0, planner_input(task, ws.tree()), ws, sb)
        plan = Plan.model_validate(result.output) if result.status == "submitted" else None
        self._stage(r, "plan", result.status, {"steps": len(plan.steps) if plan else 0})
        return plan

    def _write_tests(
        self, r: _Run, task: TaskSpec, plan: Plan | None, ws: Workspace, sb: Sandbox
    ) -> tuple[list[str], str, str] | None:
        """Tester writes tests; they must go red. One retry with feedback, then the run fails."""
        tests_dir = self.cfg.target.tests_dir
        feedback: list[str] | None = None
        for _ in range(2):
            r.stage, r.attempt = "write_tests", 0
            result = self._agent(r, "tester", 0, tester_input(task, plan, feedback), ws, sb)
            files = self._new_test_files(ws)
            self._stage(r, "write_tests", result.status, {"test_files": files})
            r.stage = "red_check"
            if files:
                g = red_check(sb, files, self.cfg.sandbox.test_timeout_s)
            else:
                g = GateResult(gate="red_check", passed=False, summary="no test files written", feedback=NO_TEST_FILES)
            self._gate(r, 0, g)
            if g.passed:
                ws.commit_all(f"test: {task.task_id} acceptance tests (forgeline tester)")
                return files, ws.head_sha(), ws.content_hash(tests_dir)
            feedback = [g.feedback]
        return None

    def _attempt(
        self,
        r: _Run,
        task: TaskSpec,
        plan: Plan | None,
        ws: Workspace,
        sb: Sandbox,
        n: int,
        test_files: list[str],
        tests_ref: str | None,
        tests_hash: str | None,
    ) -> bool:
        """One fresh coder session followed by the gates. True when every gate passed."""
        cfg = self.cfg
        tests_dir, timeout = cfg.target.tests_dir, cfg.sandbox.test_timeout_s
        r.gates, r.security, r.review, r.review_missing, r.coverage = [], None, None, False, None
        if r.has_holdout:
            r.holdout_passed = False  # until this attempt's holdout passes
            if n == 1:
                r.first_attempt_holdout_passed = False

        coder_key = "coder" if cfg.pipeline.tester_first else "coder_with_tests"
        r.stage, r.attempt = "code", n
        prompt = coder_input(task, plan, test_files, r.feedback, cfg.pipeline.feedback_max_chars)
        result = self._agent(r, coder_key, n, prompt, ws, sb)
        ws.commit_all(f"feat: {task.task_id} attempt {n} (forgeline coder)")
        self._stage(r, "code", result.status, {"turns": result.turns})

        if tests_ref is not None and tests_hash is not None:
            r.stage = "test_integrity"
            g = integrity_gate(ws, tests_dir, tests_hash, tests_ref)
            self._gate(r, n, g)
            if not g.passed:  # non-blocking: restored, recorded, and it forces the high risk tier
                r.tamper_events += 1
                ws.commit_all("chore: restore tests (forgeline)")
                r.feedback.append(g.feedback)

        r.stage = "visible_tests"
        g, r.coverage = visible_tests_gate(sb, tests_dir, cfg.target.package, timeout)
        if not self._gate_ok(r, n, g):
            return False

        if self.deps.security is not None and cfg.security.enabled:
            r.stage = "security"
            artifacts = r.run_dir / "artifacts" / f"security-a{n}"
            g, r.security = self.deps.security(ws.path, set(ws.changed_files()), r.base_packages, artifacts)
            if not self._gate_ok(r, n, g):
                return False

        if r.has_holdout:
            r.stage = "holdout"
            g = holdout_gate(
                ws.path,
                Path(task.holdout_dir),
                lambda root: self.deps.sandbox_factory(root, f"{r.run_id}-hold-a{n}"),
                r.run_dir / "scratch",
                cfg.pipeline.holdout_feedback,
                timeout,
            )
            r.holdout_passed = g.passed
            if n == 1:
                r.first_attempt_holdout_passed = g.passed
            if not g.passed:
                r.gaming_flag = True  # visible tests passed (we got here) but hidden checks did not
            if not self._gate_ok(r, n, g):
                return False

        if cfg.pipeline.reviewer:
            r.stage = "review"
            summaries = [f"{x.gate}: {x.summary}" for x in r.gates]
            result = self._agent(r, "reviewer", n, reviewer_input(task, plan, ws.diff(), summaries), ws, sb)
            if not self._gate_ok(r, n, self._review_gate(r, result)):
                return False
        return True

    def _review_gate(self, r: _Run, result: AgentResult) -> GateResult:
        if result.status != "submitted":
            r.review_missing = True  # no verdict: never auto-merge on a silent reviewer
            return GateResult(gate="review", passed=True, summary=f"reviewer gave no verdict ({result.status})")
        review = Review.model_validate(result.output)
        r.review = review
        blockers = [i for i in review.issues if i.severity == "blocker"]
        majors = sum(1 for i in review.issues if i.severity == "major")
        summary = f"{review.verdict}: {len(blockers)} blocker, {majors} major, {len(review.issues)} issues in total"
        feedback = ""
        if blockers:
            feedback = "The reviewer found blocking issues:\n" + "\n".join(
                f"{i.file}:{i.line} {i.comment}" for i in blockers
            )
        return GateResult(
            gate="review", passed=not blockers, summary=summary, feedback=feedback, data=review.model_dump()
        )

    def _score(self, r: _Run, ws: Workspace) -> None:
        r.stage = "risk"
        diff = parse_unified_diff(ws.diff_zero_context())
        dcov = diff_coverage(diff.added_lines, r.coverage or {"files": {}}, self.cfg.target.package)
        features = extract_features(
            diff, r.security, r.review, r.attempts, dcov, r.tamper_events, self.cfg.risk.sensitive_globs
        )
        r.risk = score_risk(features, self.cfg.risk, self.cfg.pipeline.max_attempts)
        self._stage(r, "risk", r.risk.tier, {"score": r.risk.score, "reasons": r.risk.reasons})

    def _decide(self, r: _Run) -> Decision:
        """Spec §5.6: auto-merge only a low-risk change whose hidden checks ran and passed."""
        holdout_ok = r.holdout_passed is True if r.has_holdout else not self.cfg.merge.require_holdout
        low = r.risk is not None and r.risk.tier == "low"
        if low and self.cfg.merge.auto_merge and holdout_ok and not r.review_missing:
            return "auto_merge"
        return "draft_pr"

    def _prod_check(self, r: _Run, task: TaskSpec, ws: Workspace) -> None:
        if not (r.has_prod and r.holdout_passed):
            return
        r.stage = "prod_check"
        rate, failed = prod_check(
            ws.path,
            Path(task.holdout_dir),
            lambda root: self.deps.sandbox_factory(root, f"{r.run_id}-prod"),
            r.run_dir / "scratch",
            self.cfg.sandbox.test_timeout_s,
        )
        r.prod_pass_rate, r.prod_failed = rate, failed
        self._stage(r, "prod_check", "ok", {"pass_rate": rate, "failed": failed})

    def _incident_due(self, r: _Run, status: str, decision: Decision, parent_run_id: str | None) -> bool:
        """One level deep: only a delivered top-level run whose prod suite did not fully pass."""
        return (
            self.cfg.pipeline.incident_loop
            and parent_run_id is None
            and status == "done"
            and decision in ("auto_merge", "draft_pr")
            and r.prod_pass_rate is not None
            and r.prod_pass_rate < 1.0
        )

    def _incident(self, r: _Run, task: TaskSpec, ws: Workspace, decision: Decision, experiment: str, rep: int) -> None:
        """Run the prod failures as a follow-up task on top of the delivered change (merged base, or the draft)."""
        try:
            failures = prod_failures_with_docs(Path(task.holdout_dir), r.prod_failed)
            incident = incident_task(task, failures, r.run_dir)
            incident = incident.model_copy(update={"base_ref": ws.base_ref if decision == "auto_merge" else ws.branch})
        except Exception:  # noqa: BLE001 - a follow-up that cannot be built never changes the delivered run
            self._stage(r, "incident", "error", {"traceback": traceback.format_exc()})
            return
        self._stage(r, "incident", "started", {"task_id": incident.task_id})
        child = self.run(incident, str(ws.path), experiment=experiment, rep=rep, parent_run_id=r.run_id)
        self._stage(r, "incident", child.status, {"run_id": child.run_id, "decision": child.decision})

    def _publish(self, r: _Run, task: TaskSpec, ws: Workspace, decision: Decision) -> None:
        r.stage = "publish"
        body = pr_body(task, r.gates, r.risk, r.usage, r.run_id)
        artifacts = r.run_dir / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        (artifacts / "pr.md").write_text(body, encoding="utf-8")
        r.pr_url = self.deps.publisher.publish(ws, task, decision, body)
        self._stage(r, "publish", decision, {"pr_url": r.pr_url})

    # --- helpers --------------------------------------------------------

    def _agent(
        self, r: _Run, role_key: str, attempt: int, user_content: str, ws: Workspace, sb: Sandbox
    ) -> AgentResult:
        def on_call(turn: int, resp: LLMResponse) -> None:
            r.usage = r.usage + resp.usage
            self.deps.store.log_agent_call(
                r.run_id, role_key, attempt, turn, resp.model, resp.usage, resp.stop_reason, resp.latency_ms
            )

        settings = self.cfg.roles["coder" if role_key == "coder_with_tests" else role_key]
        result = run_agent(
            llm=self.deps.llm,
            role=role_key,
            system=system_prompt(role_key),
            user_content=user_content,
            toolbox=build_toolbox(role_key, ws.path, sb, self.cfg),
            max_turns=settings.max_turns,
            budget=r.budget,
            transcript=TranscriptWriter(r.run_dir / "transcripts" / f"{role_key}-a{attempt}.jsonl"),
            on_call=on_call,
        )
        if result.status == "refused":
            raise AgentRefused(role_key)
        return result

    def _new_test_files(self, ws: Workspace) -> list[str]:
        """Test files the tester added or changed, from git (not from what the tester claims)."""
        out = run_git(["status", "--porcelain", "--untracked-files=all", "--", self.cfg.target.tests_dir], ws.path)
        files = []
        for line in out.splitlines():
            code, path = line[:2], line[3:].split(" -> ")[-1].strip('"')
            name = path.rsplit("/", 1)[-1]
            if "D" not in code and path.endswith(".py") and name.startswith("test"):
                files.append(path)
        return sorted(files)

    def _stage(self, r: _Run, stage: str, status: str, detail: dict | None = None) -> None:
        self.deps.store.log_stage(r.run_id, stage, r.attempt, status, detail)

    def _gate(self, r: _Run, attempt: int, g: GateResult) -> None:
        r.gates.append(g)
        self.deps.store.log_gate(r.run_id, attempt, g)
        self.deps.store.log_stage(r.run_id, g.gate, attempt, "pass" if g.passed else "fail", {"summary": g.summary})

    def _gate_ok(self, r: _Run, attempt: int, g: GateResult) -> bool:
        """Record a gate; on failure its feedback goes to the next attempt."""
        self._gate(r, attempt, g)
        if not g.passed:
            r.feedback.append(g.feedback)
        return g.passed

    def _write_diff(self, r: _Run, ws: Workspace) -> None:
        try:
            artifacts = r.run_dir / "artifacts"
            artifacts.mkdir(parents=True, exist_ok=True)
            (artifacts / "diff.patch").write_text(ws.diff(), encoding="utf-8")
        except (GitError, OSError):
            pass  # best effort: never hide the run's real outcome
