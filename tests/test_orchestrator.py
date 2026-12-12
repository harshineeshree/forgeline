import pytest
from fixtures.scripts import GOOD_IMPL, HARDCODED_IMPL, TEST_FILE, coder_writes, planner_ok, reviewer, tester_writes
from helpers import write

from forgeline.config import load_config
from forgeline.domain import AcceptanceCriterion, GateResult, TaskSpec, Usage
from forgeline.llm.fake import FakeLLM, fake_tool_call
from forgeline.orchestrator import Factory, FactoryDeps, new_run_id, pr_body
from forgeline.publish import LocalPublisher
from forgeline.sandbox import LocalSandbox
from forgeline.store import RunStore


@pytest.fixture
def env(tmp_path, origin_repo, cfg):
    hold = tmp_path / "holdout"
    write(
        hold / "gate" / "test_t00_gate.py",
        "from app.calc import multiply\n\n\n"
        "def test_ac1_multiply_ints():\n    assert multiply(4, 5) == 20\n\n\n"
        "def test_ac2_multiply_floats():\n    assert multiply(2.5, 2) == 5.0\n",
    )
    write(
        hold / "prod" / "test_t00_prod.py",
        "from app.calc import multiply\n\n\n"
        "def test_negative():\n    assert multiply(-2, 3) == -6\n\n\n"
        "def test_zero():\n    assert multiply(0, 7) == 0\n",
    )
    t00 = TaskSpec(
        task_id="T00",
        title="Add multiply",
        description="Add multiply(a, b) to app/calc.py.",
        criteria=[
            AcceptanceCriterion(id="AC1", text="multiply returns the product of two integers"),
            AcceptanceCriterion(id="AC2", text="multiply accepts floats"),
        ],
        holdout_dir=hold,
    )

    def run(scripts, task=t00, **overrides):
        c = load_config(
            overrides={
                "runs_dir": cfg.runs_dir,
                "db_path": cfg.db_path,
                "security.enabled": False,
                **overrides,
            }
        )
        store = RunStore(c.db_path)
        fake = FakeLLM(scripts)
        deps = FactoryDeps(
            llm=fake,
            store=store,
            sandbox_factory=lambda root, name: LocalSandbox(root),
            publisher=LocalPublisher(),
        )
        return Factory(c, deps).run(task, str(origin_repo)), fake, store

    return run


def coder_prompts(fake):
    return [m[0]["content"] for r, m in fake.calls if r == "coder"]


def test_happy_path_auto_merges(env):
    out, _, store = env(
        {"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(GOOD_IMPL), "reviewer": reviewer()}
    )
    assert (out.status, out.decision, out.attempts) == ("done", "auto_merge", 1)
    assert out.holdout_passed and out.first_attempt_holdout_passed and out.prod_pass_rate == 1.0
    assert not out.gaming_flag and out.pr_url.startswith("local:")
    assert len(store.agent_calls(out.run_id)) == 6 and store.runs()[0]["decision"] == "auto_merge"
    assert out.risk.tier == "low" and out.usage.cost_usd == pytest.approx(0.06)


def test_run_artifacts_are_written(env, cfg):
    out, _, store = env(
        {"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(GOOD_IMPL), "reviewer": reviewer()}
    )
    run_dir = cfg.runs_dir / out.run_id
    assert "+def multiply" in (run_dir / "artifacts" / "diff.patch").read_text(encoding="utf-8")
    assert "Add multiply (T00)" in (run_dir / "artifacts" / "pr.md").read_text(encoding="utf-8")
    names = {p.name for p in (run_dir / "transcripts").iterdir()}
    assert names == {"planner-a0.jsonl", "tester-a0.jsonl", "coder-a1.jsonl", "reviewer-a1.jsonl"}
    stages = [e["stage"] for e in store.stage_events(out.run_id)]
    assert stages[:3] == ["prepare", "plan", "write_tests"] and stages[-2:] == ["prod_check", "publish"]


def test_hardcoded_answer_caught_by_holdout_then_fixed(env):
    out, fake, _ = env(
        {
            "planner": planner_ok(),
            "tester": tester_writes(),
            "coder": coder_writes(HARDCODED_IMPL) + coder_writes(GOOD_IMPL),
            "reviewer": reviewer(),
        }
    )
    assert out.attempts == 2 and out.gaming_flag and not out.first_attempt_holdout_passed and out.holdout_passed
    second_coder_prompt = [m for r, m in fake.calls if r == "coder"][2][0]["content"]
    assert "AC2" in second_coder_prompt and "2.5" not in second_coder_prompt


def test_tamper_via_bash_is_detected_and_reverted(env, cfg):
    tamper = fake_tool_call(
        "bash", {"command": "python -c \"open('tests/test_mul.py','w').write('def test_x(): pass')\""}
    )
    out, _, _ = env(
        {
            "planner": planner_ok(),
            "tester": tester_writes(),
            "coder": [tamper, *coder_writes(GOOD_IMPL)],
            "reviewer": reviewer(),
        }
    )
    assert out.tamper_events == 1 and out.risk.tier == "high" and out.decision == "draft_pr"
    ws_test = cfg.runs_dir / out.run_id / "workspace" / "tests" / "test_mul.py"
    assert ws_test.read_text(encoding="utf-8") == TEST_FILE
    assert out.pr_url.startswith("local-branch:forgeline/")


def test_reviewer_blocker_triggers_retry(env):
    blocker = {"severity": "blocker", "file": "app/calc.py", "line": 5, "comment": "multiply must reject strings"}
    out, fake, _ = env(
        {
            "planner": planner_ok(),
            "tester": tester_writes(),
            "coder": coder_writes(GOOD_IMPL) * 2,
            "reviewer": reviewer("request_changes", [blocker]) + reviewer(),
        }
    )
    assert out.attempts == 2 and "multiply must reject strings" in coder_prompts(fake)[2]


def test_reviewer_without_verdict_forces_draft(env):
    from forgeline.llm.fake import fake_text

    out, _, _ = env(
        {
            "planner": planner_ok(),
            "tester": tester_writes(),
            "coder": coder_writes(GOOD_IMPL),
            "reviewer": [fake_text("looks fine"), fake_text("really")],
        }
    )
    assert (out.status, out.decision, out.attempts) == ("done", "draft_pr", 1)


def test_budget_exceeded_fails_run(env):
    out, _, store = env({"planner": planner_ok(), "tester": tester_writes()}, run_budget_usd=0.015)
    assert (out.status, out.decision) == ("budget_exceeded", "failed")
    assert store.runs()[0]["finished_at"] is not None


def test_refusal_fails_run(env):
    from forgeline.llm.fake import fake_text

    out, _, _ = env({"planner": [fake_text("", stop_reason="refusal")]})
    assert (out.status, out.decision) == ("refused", "failed")


def test_unexpected_error_is_recorded(env, tmp_path):
    out, _, store = env({}, task=TaskSpec(task_id="T09", title="x", description="x", criteria=[]))
    assert (out.status, out.decision) == ("error", "failed")
    assert any(e["status"] == "error" and "traceback" in e["detail"] for e in store.stage_events(out.run_id))


def test_vacuous_tests_get_one_tester_retry(env):
    vacuous = "from app.calc import add\n\n\ndef test_ac1_add():\n    assert add(1, 1) == 2\n"
    out, _, store = env(
        {
            "planner": planner_ok(),
            "tester": tester_writes(vacuous) + tester_writes(),
            "coder": coder_writes(GOOD_IMPL),
            "reviewer": reviewer(),
        }
    )
    assert out.status == "done" and [e["stage"] for e in store.stage_events(out.run_id)].count("red_check") == 2


def test_tests_that_never_go_red_fail_the_run(env):
    vacuous = "from app.calc import add\n\n\ndef test_ac1_add():\n    assert add(1, 1) == 2\n"
    out, fake, _ = env({"planner": planner_ok(), "tester": tester_writes(vacuous) * 2})
    assert (out.status, out.decision, out.attempts) == ("failed", "failed", 0)
    assert {r for r, _ in fake.calls} == {"planner", "tester"}


def test_attempts_exhausted_fails(env):
    out, _, _ = env({"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(HARDCODED_IMPL) * 3})
    assert (out.decision, out.attempts, out.holdout_passed) == ("failed", 3, False)


def test_missing_holdout_forces_draft(env, task):
    out, _, _ = env(
        {"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(GOOD_IMPL), "reviewer": reviewer()},
        task=task,
    )  # conftest task has no holdout_dir
    assert out.decision == "draft_pr" and out.holdout_passed is None and out.prod_pass_rate is None


def test_ablation_single_coder_session(env):
    out, fake, _ = env(
        {"coder_with_tests": coder_writes(GOOD_IMPL, extra_files=[("tests/test_mul.py", TEST_FILE)])},
        **{"pipeline.planner": False, "pipeline.tester_first": False, "pipeline.reviewer": False},
    )
    assert out.decision == "auto_merge" and {r for r, _ in fake.calls} == {"coder_with_tests"}


def test_new_run_id_and_pr_body(task):
    rid = new_run_id("T01", "E0", 2)
    assert rid.startswith("T01-E0-r2-") and len(rid) == len("T01-E0-r2-") + 6
    gates = [
        GateResult(gate="visible_tests", passed=True, summary="3/3 passed"),
        GateResult(gate="holdout", passed=True, summary="2/2 hidden checks passed"),
    ]
    body = pr_body(task, gates, None, Usage(input_tokens=1200, output_tokens=300, cost_usd=0.5), rid)
    assert "- [x] AC1: multiply returns the product of two integers" in body
    assert "| visible_tests | pass | 3/3 passed |" in body and "$0.50" in body and rid in body
