# Forgeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Forgeline, a small agentic software factory. It turns a spec with acceptance criteria into a merged or draft PR through sandboxed role agents, deterministic gates, hidden holdout tests and a risk-tiered merge policy, and it measures every run.

**Architecture:** A Python orchestrator (state machine) drives four Claude agents (Planner, Tester, Coder, Reviewer) through a manual Messages-API tool loop. Tools run in a Docker sandbox with no network. Gates and the merge decision are plain code, so agents never hold merge authority. A SQLite run store feeds a benchmark report and a Streamlit dashboard.

**Tech Stack:** Python 3.12, `anthropic` SDK (Messages API, manual loop), Pydantic v2, Docker, git and `gh` CLI, Semgrep / Trivy / Syft (as containers), SQLite, pandas, matplotlib, Streamlit, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-forgeline-design.md`

## Global Constraints

- Python 3.12, `src/` layout, package `forgeline`. Run all commands from the repo root with `.venv` active.
- Runtime deps: `anthropic>=1.0,<2`, `pydantic>=2.7`, `pandas>=2.2`, `matplotlib>=3.9`, `streamlit>=1.40`. Extras: `dev = [pytest>=8, pytest-cov>=5, ruff>=0.8]`, `bench = [fastapi, httpx]` (same pins as `docker/sandbox-requirements.txt`), `calib = [scikit-learn>=1.5]`.
- Every model call: `client.beta.messages.create(model=cfg.model, max_tokens=16000, system=..., messages=..., tools=..., output_config={"effort": <role effort>}, cache_control={"type": "ephemeral"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")`, non-streaming.
- Never send `thinking`, `temperature`, `top_p`, `top_k` or `tool_choice`. Forced `any`/`tool` returns a 400 on `claude-opus-5-5`; the default `auto` applies.
- Default model `claude-opus-5-5`; effort `"high"` for every role.
- Agent message histories are **append-only**: append `response.content` unchanged and never edit or remove a message already sent (preserved-thinking check).
- Pricing in USD per 1M tokens for `claude-opus-5-5` and for `default`: input 4.00, output 20.00, cache_read 0.20, cache_write 5.00.
- All text file I/O uses `encoding="utf-8", newline=""` (no CRLF translation on Windows).
- Holdout test sources never enter the target repo, an agent workspace, a prompt or any feedback.
- No agent tool can push, merge or reach the network. Merging happens only in `publish.py`.
- pytest markers: `docker` (needs Docker) and `live` (calls the API and costs money). `addopts = "-m 'not docker and not live'"`; opt in with `-m docker` or `-m live`.
- Commits use Conventional Commits. Commits made by an AI agent end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Windows CRLF:** a clone on Windows checks out CRLF files, so `str_replace` misses and diffs turn noisy. Expect LF bytes end to end → Task 12 `test_prepare_disables_autocrlf`, Task 6 `test_create_writes_lf_bytes`.
2. **Path spellings the model sends:** `/workspace/app/x.py`, `./app/x.py`, `app\x.py`, `%2e%2e/`, `C:\…`. Expect the in-root forms to work and escapes to be refused → Task 4 `test_resolve_inside_accepts_common_forms`, `test_resolve_inside_rejects_escapes`.
3. **Holdout leakage across attempts:** hidden test names or sources linger in the workspace or the feedback. Expect zero residue → Task 15 `test_holdout_leaves_no_residue_and_hides_source`.
4. **Test tampering through `python -c`:** this bypasses the editor policy. Expect detection, restore, and the high risk tier → Task 19 `test_tamper_via_bash_is_detected_and_reverted`.
5. **Orphaned containers after a crash or Ctrl+C:** expect removal on exception and a cleanup command → Task 18 `test_context_manager_removes_container_on_exception`, Task 21 `test_cleanup_removes_labelled_containers`.

## Prerequisites (you do these once)

- Docker Desktop with the WSL2 backend; `docker run --rm hello-world` works. Needed from Task 16 (docker-marked tests) and Task 18.
- `gh auth login`, then `gh auth setup-git`. Needed from Task 20.
- Anthropic credentials: `ant auth login` (browser sign-in), or set `ANTHROPIC_API_KEY`. If Claude Code warns that its own `/login` is expiring, run `/login` first. Needed for the `live` tests in Tasks 9–10.
- Empty GitHub repos `forgeline` and `ledgerlite` under your account.

## File Structure

```
forgeline/
  pyproject.toml  forgeline.toml  .gitignore  README.md
  docker/sandbox.Dockerfile  docker/sandbox-requirements.txt
  bench/experiments.toml  bench/tasks/T01-…/{task.toml, holdout/gate/, holdout/prod/, solution.patch}
  src/forgeline/
    config.py  domain.py  pricing.py  store.py  gitops.py  risk.py
    orchestrator.py  publish.py  intake.py  cli.py  incidents.py
    sandbox/{__init__,base,local,docker}.py
    tools/{__init__,pathguard,policy,results,editor,bash,submit,toolbox}.py
    llm/{__init__,base,anthropic_llm,fake}.py
    agents/{__init__,loop,roles}.py  agents/prompts/{planner,tester,coder,coder_with_tests,reviewer}.md
    gates/{__init__,diffstat,coverage,tests_gate,holdout,security}.py
    bench/{__init__,validate,runner,report,calibrate}.py
    dashboard/app.py
  tests/  (mirrors src; conftest.py, helpers.py, fixtures/scripts.py)
```

---

## Phase 1 — Foundation (Week 1)

### Task 1: Project scaffold and config

**Files:**
- Create: `pyproject.toml`, `forgeline.toml`, `.gitignore`, `src/forgeline/__init__.py`, `src/forgeline/config.py`, `tests/conftest.py`, `tests/helpers.py`, `tests/test_config.py`

**Interfaces:**
- Produces (`forgeline.config`): `RoleConfig(effort: Literal["low","medium","high","xhigh","max"], max_turns: int)`, `PipelineConfig`, `RiskConfig`, `MergeConfig`, `SandboxConfig`, `SecurityConfig`, `TargetConfig`, `PricingEntry(input, output, cache_read, cache_write: float)`, `FactoryConfig`, `load_config(path: Path | None = None, overrides: dict[str, Any] | None = None) -> FactoryConfig`, `config_hash(cfg: FactoryConfig) -> str`.
- Produces (tests): fixture `cfg` = `load_config(overrides={"runs_dir": tmp/"runs", "db_path": tmp/"runs/f.db", "sandbox.kind": "local", "security.enabled": False})`; `tests/helpers.write(path, text)` writes LF and creates parent directories.

Defaults (every model sets `extra="forbid"`):

| Field | Default |
|---|---|
| `model`, `max_tokens`, `run_budget_usd` | `"claude-opus-5-5"`, `16000`, `5.0` |
| `roles` | planner `(high, 15)`, tester `(high, 30)`, coder `(high, 40)`, reviewer `(high, 15)`; exactly these keys |
| `pipeline` | `planner=True, tester_first=True, reviewer=True, holdout_feedback="criteria", max_attempts=3, feedback_max_chars=8000, incident_loop=False` |
| `risk` | `threshold=0.35`, weights `{lines:.20, files:.10, coverage_gap:.25, semgrep_warnings:.15, reviewer_major:.15, attempts:.15}` (must sum to 1 ± 1e-9), `sensitive_globs=["app/auth*","app/security*","requirements*.txt","pyproject.toml",".github/*","Dockerfile","app/config.py"]` |
| `merge` | `auto_merge=True, require_holdout=True` |
| `sandbox` | `kind="docker", image="forgeline-sandbox:latest", memory="2g", cpus="2", pids_limit=256, exec_timeout_s=120, test_timeout_s=300, bash_allowlist=["python","pytest","ruff","ls","cat","grep","find","head","tail","wc","git"]` |
| `security` | `enabled=True, semgrep_image="semgrep/semgrep:latest", trivy_image="aquasec/trivy:latest", syft_image="anchore/syft:latest", semgrep_config="p/python"` |
| `target` | `repo_url=None, base_ref="main", package="app", tests_dir="tests"` |
| `pricing` | `"claude-opus-5-5"` and `"default"` → `(4.00, 20.00, 0.20, 5.00)` |
| `runs_dir`, `db_path` | `Path("runs")`, `Path("runs/forgeline.db")` |

- [ ] **Step 1: Scaffold.** Write `pyproject.toml` (hatchling, `forgeline = "forgeline.cli:main"`, extras above, `[tool.pytest.ini_options] testpaths=["tests"]`, the markers, and the `addopts` from Global Constraints) plus `.gitignore` (`.venv/ runs/ __pycache__/ .pytest_cache/ .coverage bench/results/`). Run `python -m venv .venv; .venv\Scripts\activate; pip install -e ".[dev]"; git init -b main`.

- [ ] **Step 2: Write the failing tests** in `tests/test_config.py`:

```python
def test_defaults_load_without_file():
    cfg = load_config()
    assert cfg.model == "claude-opus-5-5" and cfg.max_tokens == 16000
    assert cfg.roles["coder"].effort == "high" and cfg.roles["coder"].max_turns == 40
    assert cfg.pipeline.max_attempts == 3 and cfg.risk.threshold == 0.35
    assert abs(sum(cfg.risk.weights.values()) - 1.0) < 1e-9

def test_toml_deep_merge_and_dotted_overrides(tmp_path):
    p = tmp_path / "f.toml"
    p.write_text('[pipeline]\nmax_attempts = 2\n[roles.coder]\neffort = "medium"\n', encoding="utf-8")
    cfg = load_config(p, overrides={"pipeline.planner": False})
    assert cfg.pipeline.max_attempts == 2 and cfg.pipeline.planner is False
    assert cfg.roles["coder"].effort == "medium" and cfg.roles["coder"].max_turns == 40
    assert cfg.roles["tester"].effort == "high"

def test_unknown_key_rejected(tmp_path):
    p = tmp_path / "f.toml"; p.write_text("[pipeline]\nplannerr = true\n", encoding="utf-8")
    with pytest.raises(pydantic.ValidationError):
        load_config(p)

def test_weights_must_sum_to_one():
    with pytest.raises(pydantic.ValidationError):
        load_config(overrides={"risk.weights.lines": 0.9})

def test_config_hash_is_stable_and_sensitive():
    assert config_hash(load_config()) == config_hash(load_config())
    assert config_hash(load_config()) != config_hash(load_config(overrides={"pipeline.reviewer": False}))
    assert len(config_hash(load_config())) == 12
```

- [ ] **Step 3: Run** `python -m pytest tests/test_config.py -v` → FAIL (`ModuleNotFoundError: forgeline.config`).
- [ ] **Step 4: Implement `config.py`.** `load_config` does: dump defaults with `FactoryConfig().model_dump(mode="json")`, deep-merge the TOML (`tomllib`), apply the overrides (split keys on `.`; a key without a dot is top-level), then validate. `config_hash` returns the first 12 hex characters of the sha256 of `cfg.model_dump_json()` with sorted keys. Also write `forgeline.toml` with the defaults commented out, and the `cfg` fixture and `write` helper.
- [ ] **Step 5: Run** `python -m pytest -v` → all PASS.
- [ ] **Step 6: Commit** `git add -A; git commit -m "feat: project scaffold and validated factory config"`

### Task 2: Domain types and pricing

**Files:**
- Create: `src/forgeline/domain.py`, `src/forgeline/pricing.py`, `tests/test_domain.py`, `tests/test_pricing.py`

**Interfaces:**
- Consumes: `PricingEntry` (Task 1).
- Produces (`forgeline.domain`, Pydantic models):
  - `AcceptanceCriterion(id: str, text: str)`
  - `TaskSpec(task_id, title, description: str, criteria: list[AcceptanceCriterion], holdout_dir: Path | None = None, base_ref: str | None = None, difficulty: str = "unknown", trap: bool = False)` with `from_toml(path) -> TaskSpec` (sets `holdout_dir = path.parent / "holdout"`) and `from_issue_markdown(task_id, title, body) -> TaskSpec`
  - `PlanStep(id: int, description: str, files: list[str])`, `Plan(steps, test_strategy: str, risks: list[str])`
  - `TestsSubmission(test_files: list[str], criteria_covered: list[str], notes: str)`, `ChangeSubmission(summary: str, files_changed: list[str])`
  - `ReviewIssue(severity: Literal["blocker","major","minor"], file: str, line: int, comment: str)` (`line=0` means the whole file), `Review(verdict: Literal["approve","request_changes"], issues: list[ReviewIssue], summary: str)`
  - `Usage(input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0, cost_usd=0.0)` with `__add__`
  - `AgentResult(role: str, status: Literal["submitted","no_submit","refused","turn_limit"], output: dict | None, usage: Usage, turns: int)`
  - `GateResult(gate: Literal["red_check","test_integrity","visible_tests","security","holdout","review","prod_check"], passed: bool, summary: str, feedback: str = "", data: dict = {})`
  - `RiskFeatures(lines_changed, files_changed: int, sensitive_paths: list[str], new_packages, semgrep_warnings, reviewer_major, attempts: int, diff_coverage: float, tamper_events: int)`, `RiskAssessment(score: float, tier: Literal["low","high"], reasons: list[str], features: RiskFeatures)`
  - `Decision = Literal["auto_merge","draft_pr","failed"]`
  - `RunOutcome(run_id, task_id, experiment: str, rep: int, status: Literal["done","failed","budget_exceeded","refused","error"], decision: Decision, attempts: int, usage: Usage, risk: RiskAssessment | None, pr_url: str | None, holdout_passed: bool | None, first_attempt_holdout_passed: bool | None, gaming_flag: bool, tamper_events: int, prod_pass_rate: float | None, wall_time_s: float, parent_run_id: str | None = None)`
- Produces (`forgeline.pricing`): `cost_usd(pricing: dict[str, PricingEntry], model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_write_tokens: int) -> float`. An unknown model is priced with `pricing["default"]` and logs a warning that names the model.

- [ ] **Step 1: Write the failing tests:**

```python
# tests/test_pricing.py
def test_cost_with_cache(cfg):
    assert cost_usd(cfg.pricing, "claude-opus-5-5", 1_000_000, 100_000, 2_000_000, 0) == pytest.approx(6.40)

def test_unknown_model_priced_as_default(cfg, caplog):
    assert cost_usd(cfg.pricing, "fallback-x", 1_000_000, 0, 0, 0) == pytest.approx(4.00)
    assert "fallback-x" in caplog.text

# tests/test_domain.py
def test_task_from_toml(tmp_path):
    d = tmp_path / "T01-note"; (d / "holdout").mkdir(parents=True)
    write(d / "task.toml", 'id = "T01"\ntitle = "Add note"\ndescription = "Expenses get a note."\n'
          'difficulty = "easy"\ntrap = false\n[[criteria]]\nid = "AC1"\ntext = "POST accepts note"\n')
    t = TaskSpec.from_toml(d / "task.toml")
    assert t.task_id == "T01" and t.criteria[0].id == "AC1" and t.holdout_dir == d / "holdout"

def test_task_from_issue_markdown():
    body = ("## Description\nAdd a note field.\n\n## Acceptance criteria\n"
            "- [ ] AC1: POST accepts `note`\n- AC2: note max 200 chars\n")
    t = TaskSpec.from_issue_markdown("issue-12", "Add note", body)
    assert [c.id for c in t.criteria] == ["AC1", "AC2"]
    assert t.description == "Add a note field." and t.holdout_dir is None

def test_issue_without_criteria_rejected():
    with pytest.raises(ValueError, match="acceptance criteria"):
        TaskSpec.from_issue_markdown("issue-1", "x", "no criteria here")

def test_usage_addition():
    a = Usage(input_tokens=1, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4, cost_usd=0.5)
    assert (a + a).cost_usd == 1.0 and (a + a).cache_read_tokens == 6
```

- [ ] **Step 2: Run** `python -m pytest tests/test_domain.py tests/test_pricing.py -v` → FAIL (import errors).
- [ ] **Step 3: Implement.** Criteria lines in an issue match `^\s*-\s*(?:\[[ xX]\]\s*)?(AC\d+)\s*[:.\-]\s*(.+)$`. The description is the text under `## Description` up to the next `## ` heading, stripped. With no such heading, it is the body before the criteria heading. No criteria raises `ValueError("issue has no acceptance criteria (expected '- AC1: ...' lines)")`.
- [ ] **Step 4: Run** the same command → PASS.
- [ ] **Step 5: Commit** `git commit -am "feat: domain types and token pricing"` (add new files first).

### Task 3: Run store

**Files:**
- Create: `src/forgeline/store.py`, `tests/test_store.py`
- Modify: `tests/helpers.py` (add `make_outcome(**overrides) -> RunOutcome`, defaulting to a successful `auto_merge` run of `T01`/`E0`/rep 0)

**Interfaces:**
- Produces: `RunStore(db_path: Path)`, which creates the schema and parent directories, with these methods:
  - `start_run(run_id, task_id, experiment, rep, config_hash, parent_run_id=None)`
  - `log_stage(run_id, stage, attempt, status, detail: dict | None = None)`
  - `log_agent_call(run_id, role, attempt, turn, model, usage: Usage, stop_reason, latency_ms)`
  - `log_gate(run_id, attempt, result: GateResult)`
  - `finish_run(outcome: RunOutcome)`
  - `completed_keys(experiment) -> set[tuple[str, int]]`
  - `runs(experiment: str | None = None) -> list[dict]`
  - `stage_events(run_id)`, `agent_calls(run_id)` and `gate_results(run_id)`, each returning `list[dict]` with JSON columns decoded into `detail` / `data`
- Tables:
  - `runs`: one column per `RunOutcome` field, plus `config_hash`, `started_at`, `finished_at`, `risk_score`, `risk_tier`, `risk_json`, `input_tokens`, `output_tokens`, `cost_usd`
  - `stage_events`, `agent_calls`, `gate_results`: integer autoincrement id plus the fields above
  - Timestamps are UTC ISO-8601

- [ ] **Step 1: Write the failing tests:**

```python
def test_run_lifecycle(tmp_path):
    s = RunStore(tmp_path / "x.db")
    s.start_run("r1", "T01", "E0", 0, "abc123def456")
    s.log_stage("r1", "plan", 0, "ok", {"steps": 2})
    s.log_agent_call("r1", "coder", 1, 1, "claude-opus-5-5", Usage(input_tokens=10, cost_usd=0.01), "tool_use", 1200)
    s.log_gate("r1", 1, GateResult(gate="holdout", passed=False, summary="1/3", feedback="AC2",
                                   data={"failed_criteria": ["AC2"]}))
    s.finish_run(make_outcome(run_id="r1", decision="draft_pr"))
    row = s.runs("E0")[0]
    assert row["decision"] == "draft_pr" and row["finished_at"] is not None
    assert s.gate_results("r1")[0]["data"]["failed_criteria"] == ["AC2"]
    assert s.stage_events("r1")[0]["detail"] == {"steps": 2}
    assert s.completed_keys("E0") == {("T01", 0)}

def test_unfinished_run_is_not_completed(tmp_path):
    s = RunStore(tmp_path / "x.db"); s.start_run("r2", "T02", "E0", 1, "h")
    assert s.completed_keys("E0") == set()

def test_reopen_keeps_data(tmp_path):
    RunStore(tmp_path / "x.db").start_run("r3", "T03", "E1", 0, "h")
    assert RunStore(tmp_path / "x.db").runs("E1")[0]["run_id"] == "r3"
```

- [ ] **Step 2: Run** `python -m pytest tests/test_store.py -v` → FAIL.
- [ ] **Step 3: Implement** with `sqlite3`: one connection per call (`with sqlite3.connect(...)`), `row_factory = sqlite3.Row`, schema via `CREATE TABLE IF NOT EXISTS`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: sqlite run store`

### Task 4: Path guard and tool policy

**Files:**
- Create: `src/forgeline/tools/__init__.py`, `tools/pathguard.py`, `tools/policy.py`, `tests/tools/test_pathguard.py`, `tests/tools/test_policy.py`

**Interfaces:**
- Produces: `PathEscapeError(ValueError)`, `resolve_inside(root: Path, user_path: str) -> Path`, `rel_posix(root: Path, path: Path) -> str` (`"."` for the root).
- Produces: `ToolPolicy(can_write: bool, write_globs: tuple[str, ...], deny_globs: tuple[str, ...], bash: bool)` (frozen dataclass) with `may_write(rel: str) -> bool`. Globs are `fnmatch.fnmatchcase` patterns, where `*` also matches `/`.
- Produces `ROLE_POLICIES`:

| Key | can_write | write_globs | deny_globs | bash |
|---|---|---|---|---|
| planner, reviewer | False | () | () | False |
| tester | True | ("tests/*",) | (".github/*",) | True |
| coder | True | ("*",) | ("tests/*", ".github/*", ".forgeline/*") | True |
| coder_with_tests | True | ("*",) | (".github/*", ".forgeline/*") | True |

`resolve_inside` algorithm, in order:
1. `p = unquote(user_path).replace("\\", "/").strip()`.
2. Strip a leading `/workspace/`; an exact `/workspace` becomes `""`. Strip a leading `./`.
3. Reject drive letters (`^[A-Za-z]:`) and any remaining leading `/`.
4. `c = (root / p).resolve()` must satisfy `c.is_relative_to(root.resolve())`.
5. Reject when the relative posix path is `.git` or starts with `.git/`.

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("given,expected", [
    ("app/main.py", "app/main.py"), ("./app/main.py", "app/main.py"),
    ("/workspace/app/main.py", "app/main.py"), ("app\\main.py", "app/main.py"), ("/workspace", ".")])
def test_resolve_inside_accepts_common_forms(tmp_path, given, expected):
    assert rel_posix(tmp_path, resolve_inside(tmp_path, given)) == expected

@pytest.mark.parametrize("bad", ["../x.py", "app/../../x.py", "/etc/passwd", "C:\\Windows\\x",
                                 "%2e%2e/x.py", ".git/config", "/workspace/.git/HEAD"])
def test_resolve_inside_rejects_escapes(tmp_path, bad):
    with pytest.raises(PathEscapeError):
        resolve_inside(tmp_path, bad)

def test_symlink_escape_rejected(tmp_path):
    root = tmp_path / "ws"; root.mkdir(); outside = tmp_path / "outside.txt"; outside.write_text("x")
    try:
        (root / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not permitted on this machine")
    with pytest.raises(PathEscapeError):
        resolve_inside(root, "link.txt")

def test_role_policies():
    c, t = ROLE_POLICIES["coder"], ROLE_POLICIES["tester"]
    assert c.may_write("app/main.py") and not c.may_write("tests/test_x.py") and not c.may_write(".github/w.yml")
    assert t.may_write("tests/test_x.py") and not t.may_write("app/main.py")
    assert ROLE_POLICIES["coder_with_tests"].may_write("tests/test_x.py")
    for r in ("planner", "reviewer"):
        assert not ROLE_POLICIES[r].may_write("a.py") and not ROLE_POLICIES[r].bash
```

- [ ] **Step 2: Run** `python -m pytest tests/tools -v` → FAIL.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: path guard and per-role tool policy`

### Task 5: Sandbox protocol and LocalSandbox

**Files:**
- Create: `src/forgeline/sandbox/__init__.py`, `sandbox/base.py`, `sandbox/local.py`, `tests/sandbox/test_local.py`
- Modify: `tests/helpers.py` (add `RecordingSandbox(result=ExecResult(0, "ok\n", "", False))`, which records `(argv, timeout_s)` calls and has `root = Path(".")`)

**Interfaces:**
- Produces: `ExecResult(exit_code: int, stdout: str, stderr: str, timed_out: bool)` (frozen dataclass).
- Produces: `Sandbox` Protocol with `root: Path`, `exec(argv: list[str], timeout_s: int) -> ExecResult`, `close()`, and `__enter__`/`__exit__` (exit calls `close`).
- Produces: `LocalSandbox(root: Path)` and `make_sandbox(cfg: SandboxConfig, root: Path, name: str) -> Sandbox` (`"local"` → `LocalSandbox`; `"docker"` raises `NotImplementedError` until Task 18).
- `LocalSandbox.exec` behaviour:
  - Maps `python` → `sys.executable`, and `pytest …` → `sys.executable -m pytest …`.
  - Runs with `cwd=root`, the environment plus `PYTHONDONTWRITEBYTECODE=1`, and `text=True, encoding="utf-8", errors="replace"`.
  - A timeout returns `ExecResult(124, partial_out, partial_err, True)`. A missing executable returns exit code 127 with `"command not found: <argv0>"`.
- **Not isolated:** use it only in tests and dry runs (enforced in Task 21).

- [ ] **Step 1: Write the failing tests:**

```python
def test_exec_python_in_root(tmp_path):
    write(tmp_path / "f.txt", "hi")
    r = LocalSandbox(tmp_path).exec(["python", "-c", "print(open('f.txt').read())"], timeout_s=30)
    assert (r.exit_code, r.stdout.strip(), r.timed_out) == (0, "hi", False)

def test_timeout(tmp_path):
    r = LocalSandbox(tmp_path).exec(["python", "-c", "import time; time.sleep(5)"], timeout_s=1)
    assert r.timed_out and r.exit_code == 124

def test_missing_command(tmp_path):
    assert LocalSandbox(tmp_path).exec(["definitely-not-a-cmd"], 5).exit_code == 127

def test_pytest_alias(tmp_path):
    write(tmp_path / "test_a.py", "def test_a():\n    assert True\n")
    assert LocalSandbox(tmp_path).exec(["pytest", "-q", "-p", "no:cacheprovider"], 60).exit_code == 0
```

- [ ] **Step 2: Run** `python -m pytest tests/sandbox -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: sandbox protocol and local sandbox`

### Task 6: Text editor tool

**Files:**
- Create: `src/forgeline/tools/results.py`, `tools/editor.py`, `tests/tools/test_editor.py`

**Interfaces:**
- Consumes: `resolve_inside`, `rel_posix`, `ToolPolicy`.
- Produces: `ToolResult(content: str, is_error: bool = False)` (frozen dataclass), and `truncate_output(text: str, max_chars: int) -> str`. When over the limit it keeps the first 4,000 characters and the last `max_chars - 4000`, joined by `"\n...[N chars truncated]...\n"`.
- Produces: `EditorTool(root: Path, policy: ToolPolicy, max_chars: int = 20000)` with:
  - `name = "str_replace_based_edit_tool"`
  - `definition() -> {"type": "text_editor_20250728", "name": "str_replace_based_edit_tool", "max_characters": max_chars}`
  - `__call__(tool_input: dict) -> ToolResult`
- Command behaviour:

| Command | Behaviour |
|---|---|
| `view` file | Lines formatted `f"{n:6}\t{line}"`; `view_range=[start, end]` is 1-indexed and `-1` means end of file; a NUL byte in the first 8 KB returns `"binary file; cannot view"` (error) |
| `view` dir | Paths up to depth 2, directories with a trailing `/`; skips `.git`, `__pycache__`, `.pytest_cache`, `.forgeline`, `.venv` |
| `create` | Creates parent directories and overwrites with no backup (git is the history); policy check first |
| `str_replace` | Exactly one match, otherwise an error `"old_str not found in <p>"` or `"old_str matches N times in <p>; include more context"` |
| `insert` | Inserts after line `insert_line` (0 = top) and appends `"\n"` if the text lacks one |
| other | Error `"unsupported command: X"` |

Write-policy denial returns `"writing <rel> is not allowed for this role"`. A `PathEscapeError` becomes an error result, not an exception.

- [ ] **Step 1: Write the failing tests:**

```python
def ed(root, role="coder"):
    return EditorTool(root, ROLE_POLICIES[role])

def test_view_file_numbered_with_range(tmp_path):
    write(tmp_path / "a.py", "one\ntwo\nthree\n")
    r = ed(tmp_path)({"command": "view", "path": "a.py", "view_range": [2, -1]})
    assert r.content.splitlines() == ["     2\ttwo", "     3\tthree"]

def test_view_directory_skips_noise(tmp_path):
    write(tmp_path / "app" / "m.py", ""); (tmp_path / ".git").mkdir(); (tmp_path / "__pycache__").mkdir()
    out = ed(tmp_path)({"command": "view", "path": "."}).content
    assert "app/" in out and "app/m.py" in out and ".git" not in out and "__pycache__" not in out

def test_create_writes_lf_bytes(tmp_path):
    ed(tmp_path)({"command": "create", "path": "app/new.py", "file_text": "a = 1\nb = 2\n"})
    assert (tmp_path / "app" / "new.py").read_bytes() == b"a = 1\nb = 2\n"

def test_str_replace_requires_exactly_one_match(tmp_path):
    write(tmp_path / "a.py", "x = 1\nx = 1\n")
    r = ed(tmp_path)({"command": "str_replace", "path": "a.py", "old_str": "x = 1", "new_str": "x = 2"})
    assert r.is_error and "2 times" in r.content
    r = ed(tmp_path)({"command": "str_replace", "path": "a.py", "old_str": "y", "new_str": "z"})
    assert r.is_error and "not found" in r.content

def test_insert_after_line(tmp_path):
    write(tmp_path / "a.py", "l1\nl2\n")
    ed(tmp_path)({"command": "insert", "path": "a.py", "insert_line": 1, "insert_text": "mid"})
    assert (tmp_path / "a.py").read_bytes() == b"l1\nmid\nl2\n"

def test_policy_and_escape_are_error_results(tmp_path):
    r = ed(tmp_path, "coder")({"command": "create", "path": "tests/test_x.py", "file_text": ""})
    assert r.is_error and "not allowed" in r.content and not (tmp_path / "tests").exists()
    assert ed(tmp_path, "planner")({"command": "create", "path": "a.py", "file_text": ""}).is_error
    assert ed(tmp_path)({"command": "view", "path": "../secret"}).is_error

def test_binary_and_unknown_command(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\x00\x01")
    assert "binary" in ed(tmp_path)({"command": "view", "path": "b.bin"}).content
    assert ed(tmp_path)({"command": "undo_edit", "path": "b.bin"}).is_error

def test_truncate_output_keeps_head_and_tail():
    out = truncate_output("H" * 5000 + "M" * 50000 + "T" * 5000, 20000)
    assert out.startswith("H" * 4000) and out.endswith("T" * 5000) and "truncated" in out and len(out) < 20100
```

- [ ] **Step 2: Run** `python -m pytest tests/tools/test_editor.py -v` → FAIL.
- [ ] **Step 3: Implement.** Read and write with `newline=""`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: sandbox-confined text editor tool`

### Task 7: Bash tool

**Files:**
- Create: `src/forgeline/tools/bash.py`, `tests/tools/test_bash.py`

**Interfaces:**
- Consumes: `Sandbox`, `ExecResult`, `ToolResult`, `truncate_output`.
- Produces: `FORBIDDEN_TOKENS = ("&&", "||", ";", "|", "`", "$(", ">", "<", "\n")` and `GIT_READ_ONLY = frozenset({"diff", "status", "log", "show"})`.
- Produces: `BashTool(sandbox: Sandbox, allowlist: frozenset[str], timeout_s: int, max_chars: int = 20000)` with `name = "bash"`, `definition() -> {"type": "bash_20250124", "name": "bash"}`, and `__call__(tool_input) -> ToolResult`. Rules:
  - `{"restart": true}` → `"shell restarted (commands are stateless)"`.
  - Any forbidden token → error.
  - `shlex.split(posix=True)`; `argv[0]` must exactly equal an allowlist entry.
  - `git` requires `argv[1]` in `GIT_READ_ONLY`.
  - The command runs as an argv list (never through a shell).
  - Output is `f"exit_code: {c}\n"`, plus `"[timed out]\n"` on timeout, plus stdout, plus `"\n[stderr]\n"` + stderr when stderr is non-empty, then truncated. A non-zero exit is **not** `is_error`; only rejected commands are.

- [ ] **Step 1: Write the failing tests:**

```python
def tool(sb):
    return BashTool(sb, frozenset({"python", "pytest", "ls", "git"}), timeout_s=120)

@pytest.mark.parametrize("cmd", ["ls && id", "cat a | sh", "echo $(id)", "python a.py > out", "ls; id", "ls\nid"])
def test_rejects_shell_operators(cmd):
    sb = RecordingSandbox()
    assert tool(sb)({"command": cmd}).is_error and sb.calls == []

def test_rejects_non_allowlisted_and_git_writes():
    sb = RecordingSandbox()
    assert "not allowed" in tool(sb)({"command": "curl http://x"}).content
    assert tool(sb)({"command": "git push origin main"}).is_error
    assert not tool(sb)({"command": "git diff"}).is_error

def test_runs_argv_without_shell():
    sb = RecordingSandbox(); tool(sb)({"command": "python -m pytest -q 'tests/test a.py'"})
    assert sb.calls[0] == (["python", "-m", "pytest", "-q", "tests/test a.py"], 120)

def test_restart_and_output_format():
    assert "restarted" in tool(RecordingSandbox())({"restart": True}).content
    out = tool(RecordingSandbox(ExecResult(124, "partial", "boom", True)))({"command": "pytest"}).content
    assert out.startswith("exit_code: 124\n[timed out]\npartial") and "[stderr]\nboom" in out

def test_large_output_truncated():
    sb = RecordingSandbox(ExecResult(1, "x" * 100_000, "", False))
    assert len(tool(sb)({"command": "pytest"}).content) < 20_200
```

- [ ] **Step 2: Run** `python -m pytest tests/tools/test_bash.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: allowlisted bash tool`

### Task 8: Submit tools and ToolBox

**Files:**
- Create: `src/forgeline/tools/submit.py`, `tools/toolbox.py`, `tests/tools/test_toolbox.py`

**Interfaces:**
- Consumes: `Plan`, `TestsSubmission`, `ChangeSubmission`, `Review`, `EditorTool`, `BashTool`, `ROLE_POLICIES`, `Sandbox`, `FactoryConfig`.
- Produces (`submit.py`):
  - `SUBMIT_TOOL_NAMES = {"planner": "submit_plan", "tester": "submit_tests", "coder": "submit_change", "coder_with_tests": "submit_change", "reviewer": "submit_review"}`
  - `SUBMIT_MODELS = {"submit_plan": Plan, "submit_tests": TestsSubmission, "submit_change": ChangeSubmission, "submit_review": Review}`
  - `strict_schema(model) -> dict`
  - `submit_tool_definition(tool_name) -> dict` (`name`, one-line `description`, `"strict": True`, `input_schema`)
  - `parse_submission(tool_name, tool_input) -> BaseModel` (raises `pydantic.ValidationError`)
- `strict_schema` walks `model_json_schema()` recursively: inlines every `$ref` from `$defs` and drops `$defs`, `title` and `default`; every `"type": "object"` gets `additionalProperties: false` and `required` set to all of its property names.
- Produces (`toolbox.py`): `ToolBox(role_key: str, editor: EditorTool, bash: BashTool | None)` with `submit_name: str`, `definitions() -> list[dict]` (fixed order: editor, bash if present, submit), and `dispatch(name, tool_input) -> ToolResult` (unknown name → error result; the submit name raises `ValueError`, because the loop handles submits). Plus `build_toolbox(role_key, root, sandbox, cfg) -> ToolBox`: bash only when the policy allows it, with the allowlist from `cfg.sandbox.bash_allowlist` and the timeout from `cfg.sandbox.exec_timeout_s`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_definitions_order_and_types(tmp_path, cfg):
    defs = build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg).definitions()
    assert [d.get("type", "custom") for d in defs] == ["text_editor_20250728", "bash_20250124", "custom"]
    assert defs[2]["name"] == "submit_change" and defs[2]["strict"] is True

def test_read_only_role_has_no_bash(tmp_path, cfg):
    names = [d["name"] for d in build_toolbox("reviewer", tmp_path, LocalSandbox(tmp_path), cfg).definitions()]
    assert names == ["str_replace_based_edit_tool", "submit_review"]

def test_strict_schema_is_closed_and_inlined():
    s = strict_schema(Review)
    assert s["additionalProperties"] is False and set(s["required"]) == {"verdict", "issues", "summary"}
    item = s["properties"]["issues"]["items"]
    assert item["additionalProperties"] is False and "$ref" not in json.dumps(s)
    assert item["properties"]["severity"]["enum"] == ["blocker", "major", "minor"]

def test_parse_submission_validates():
    with pytest.raises(pydantic.ValidationError):
        parse_submission("submit_review", {"verdict": "maybe", "issues": [], "summary": ""})

def test_dispatch_unknown_tool_is_error(tmp_path, cfg):
    assert build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg).dispatch("web_fetch", {}).is_error
```

- [ ] **Step 2: Run** `python -m pytest tests/tools/test_toolbox.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `python -m pytest -v` → all PASS.
- [ ] **Step 5: Commit** `feat: strict submit tools and per-role toolbox`

---

## Phase 2 — Agents, git and Docker (Week 2)

### Task 9: LLM layer

**Files:**
- Create: `src/forgeline/llm/__init__.py`, `llm/base.py`, `llm/anthropic_llm.py`, `llm/fake.py`, `tests/llm/test_anthropic_llm.py`, `tests/llm/test_fake.py`, `tests/llm/test_live.py`

**Interfaces:**
- Consumes: `FactoryConfig`, `Usage`, `cost_usd`, `submit_tool_definition`.
- Produces (`base.py`): `ToolUse(id: str, name: str, input: dict)` (frozen dataclass); `LLMResponse(raw_content: list[Any], text: str, tool_uses: list[ToolUse], stop_reason: str, usage: Usage, model: str, latency_ms: int)`; Protocol `LLM.create(*, role: str, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse`; `block_to_dict(block) -> dict` (`model_dump(exclude_none=True)` if available, else `dict(block)`, else `vars(block)`).
- Produces: `AnthropicLLM(cfg: FactoryConfig, client: Any | None = None)` (default `anthropic.Anthropic()`). It sends exactly the call in Global Constraints, with effort from `cfg.roles["coder" if role == "coder_with_tests" else role]`. `raw_content` is `response.content` itself. Missing or `None` cache usage counts as 0. Cost is computed from `response.model`. SDK errors propagate (the SDK already retries twice).
- Produces (`fake.py`): `FakeLLM(scripts: dict[str, list[LLMResponse]])`, which pops the next response for `role`, records `(role, copy.deepcopy(messages))` in `.calls`, and raises `AssertionError(f"no scripted response left for {role}")`. Builders: `fake_tool_call(name, tool_input, *, cost=0.01)`, `fake_tool_calls(*calls: tuple[str, dict], cost=0.01)`, `fake_text(text, *, stop_reason="end_turn", cost=0.01)`. Tool-use ids come from a counter (`toolu_0001`…); `raw_content` holds plain dict blocks.

- [ ] **Step 1: Write the failing tests:**

```python
def stub_client(resp):
    calls = {}
    def create(**kw):
        calls.update(kw); return resp
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))), calls

def test_request_shape_parsing_and_cost(cfg):
    resp = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="hi"),
                 SimpleNamespace(type="tool_use", id="t1", name="bash", input={"command": "ls"})],
        stop_reason="tool_use", model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
                              cache_read_input_tokens=None, cache_creation_input_tokens=0))
    client, kw = stub_client(resp)
    out = AnthropicLLM(cfg, client).create(role="coder", system="S", messages=[{"role": "user", "content": "x"}], tools=[])
    assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] == 16000
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    assert kw["output_config"] == {"effort": "high"} and kw["cache_control"] == {"type": "ephemeral"}
    for banned in ("thinking", "temperature", "top_p", "top_k", "tool_choice"):
        assert banned not in kw
    assert out.text == "hi" and out.tool_uses == [ToolUse("t1", "bash", {"command": "ls"})]
    assert out.usage.cost_usd == pytest.approx(0.008) and out.raw_content is resp.content

def test_coder_with_tests_uses_coder_effort(cfg):
    cfg2 = load_config(overrides={"roles.coder.effort": "medium"})
    client, kw = stub_client(SimpleNamespace(content=[], stop_reason="end_turn", model="claude-opus-5-5",
                                             usage=SimpleNamespace(input_tokens=1, output_tokens=1)))
    AnthropicLLM(cfg2, client).create(role="coder_with_tests", system="S", messages=[], tools=[])
    assert kw["output_config"] == {"effort": "medium"}

def test_fake_llm_records_copies_and_runs_out():
    f = FakeLLM({"planner": [fake_text("a")]}); msgs = [{"role": "user", "content": "q"}]
    f.create(role="planner", system="s", messages=msgs, tools=[]); msgs.append({"role": "assistant", "content": "z"})
    assert f.calls[0] == ("planner", [{"role": "user", "content": "q"}])
    with pytest.raises(AssertionError):
        f.create(role="planner", system="s", messages=msgs, tools=[])

@pytest.mark.live
def test_live_request_is_accepted(cfg):
    r = AnthropicLLM(cfg).create(
        role="planner", system="You finish by calling submit_change.",
        messages=[{"role": "user", "content": "Call submit_change with summary 'ok' and files_changed []."}],
        tools=[submit_tool_definition("submit_change")])
    assert r.stop_reason in ("tool_use", "end_turn") and r.usage.input_tokens > 0
```

- [ ] **Step 2: Run** `python -m pytest tests/llm -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `python -m pytest tests/llm -v` → PASS. Then `python -m pytest tests/llm -m live -v` → PASS (a few cents). If the live call rejects top-level `cache_control` on the beta endpoint, send `system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]` instead and update the unit test to match.
- [ ] **Step 5: Commit** `feat: anthropic LLM client with fallbacks and scripted fake`

### Task 10: Agent loop

**Files:**
- Create: `src/forgeline/agents/__init__.py`, `agents/loop.py`, `tests/agents/test_loop.py`

**Interfaces:**
- Consumes: `LLM`, `LLMResponse`, `block_to_dict`, `ToolBox`, `parse_submission`, `AgentResult`, `Usage`.
- Produces: `BudgetExceeded(RuntimeError)`; `Budget(limit_usd: float)` with `spent_usd` and `charge(cost_usd)` (adds the cost, then raises when `spent_usd > limit_usd`); `TranscriptWriter(path: Path)` with `write(event: dict)` (JSONL, creates parent directories, `default=str`).
- Produces: `run_agent(*, llm, role: str, system: str, user_content: str, toolbox: ToolBox, max_turns: int, budget: Budget, transcript: TranscriptWriter, on_call: Callable[[int, LLMResponse], None] | None = None) -> AgentResult`.

Loop, per turn `t` in `1..max_turns`:
1. Call the LLM with `toolbox.definitions()`. Call `on_call`, then write the transcript event `{turn, stop_reason, content: [block_to_dict…], usage}`, then `budget.charge`.
2. `refusal` → return `refused`.
3. Append `{"role": "assistant", "content": resp.raw_content}`.
4. `max_tokens`: answer every `tool_use` with an error result `"Not executed: the response hit max_tokens. Use smaller steps."`. If there was no tool use, append the user text `"Your response was cut off. Continue with smaller steps."` instead. Then continue.
5. No tool uses: the first time, append the user text `f"Finish by calling the {toolbox.submit_name} tool."`; the second time, return `no_submit`.
6. Run tool uses in order. A submit call is validated with `parse_submission`: invalid → error result with the validation text; valid → result `"submitted"`. Other tools go through `toolbox.dispatch`.
7. A valid submit → return `submitted` with `output = model.model_dump()`. Otherwise append **one** user message holding all tool results.

When the turns run out, return `turn_limit`.

- [ ] **Step 1: Write the failing tests** (helper `agent(tmp_path, cfg, scripts, role="coder", budget=1.0, turns=5)` builds a toolbox over `LocalSandbox(tmp_path)` and runs `run_agent` with a `FakeLLM`):

```python
SUBMIT = ("submit_change", {"summary": "s", "files_changed": []})

def test_submit_ends_loop(tmp_path, cfg):
    r, _ = agent(tmp_path, cfg, [fake_tool_call(*SUBMIT)])
    assert (r.status, r.turns, r.output["summary"]) == ("submitted", 1, "s")

def test_invalid_submit_reports_error_then_accepts(tmp_path, cfg):
    r, f = agent(tmp_path, cfg, [fake_tool_call("submit_change", {"summary": 3}), fake_tool_call(*SUBMIT)])
    assert r.status == "submitted" and r.turns == 2
    last = f.calls[1][1][-1]["content"][0]
    assert last["type"] == "tool_result" and last["is_error"] is True

def test_nudge_once_then_no_submit(tmp_path, cfg):
    r, f = agent(tmp_path, cfg, [fake_text("done?"), fake_text("yes")])
    assert r.status == "no_submit" and "submit_change" in f.calls[1][1][-1]["content"]

def test_refusal_and_turn_limit(tmp_path, cfg):
    assert agent(tmp_path, cfg, [fake_text("", stop_reason="refusal")])[0].status == "refused"
    view = ("str_replace_based_edit_tool", {"command": "view", "path": "."})
    assert agent(tmp_path, cfg, [fake_tool_call(*view)] * 2, turns=2)[0].status == "turn_limit"

def test_budget_exceeded(tmp_path, cfg):
    view = ("str_replace_based_edit_tool", {"command": "view", "path": "."})
    with pytest.raises(BudgetExceeded):
        agent(tmp_path, cfg, [fake_tool_call(*view)] * 3, budget=0.015)

def test_history_is_append_only(tmp_path, cfg):
    view = ("str_replace_based_edit_tool", {"command": "view", "path": "."})
    _, f = agent(tmp_path, cfg, [fake_tool_call(*view), fake_text("x"), fake_tool_call(*SUBMIT)])
    for (_, a), (_, b) in zip(f.calls, f.calls[1:]):
        assert b[: len(a)] == a

def test_max_tokens_tool_use_not_executed(tmp_path, cfg):
    cut = fake_tool_call("str_replace_based_edit_tool", {"command": "create", "path": "a.py", "file_text": "x"})
    cut.stop_reason = "max_tokens"
    _, f = agent(tmp_path, cfg, [cut, fake_tool_call(*SUBMIT)])
    assert not (tmp_path / "a.py").exists() and "max_tokens" in f.calls[1][1][-1]["content"][0]["content"]

def test_parallel_tool_results_in_one_message(tmp_path, cfg):
    two = fake_tool_calls(("str_replace_based_edit_tool", {"command": "create", "path": "a.py", "file_text": "1"}),
                          ("str_replace_based_edit_tool", {"command": "create", "path": "b.py", "file_text": "2"}))
    _, f = agent(tmp_path, cfg, [two, fake_tool_call(*SUBMIT)])
    assert len(f.calls[1][1][-1]["content"]) == 2 and (tmp_path / "b.py").exists()

@pytest.mark.live
def test_live_coder_creates_file(tmp_path, cfg):
    write(tmp_path / "app" / "__init__.py", "")
    budget = Budget(0.50)
    r = run_agent(llm=AnthropicLLM(cfg), role="coder", system="You are a careful Python developer.",
                  user_content="Create app/hello.py defining hello() that returns 'hi', then call submit_change.",
                  toolbox=build_toolbox("coder", tmp_path, LocalSandbox(tmp_path), cfg), max_turns=10,
                  budget=budget, transcript=TranscriptWriter(tmp_path / "t.jsonl"))
    assert r.status == "submitted" and (tmp_path / "app" / "hello.py").exists()
```

- [ ] **Step 2: Run** `python -m pytest tests/agents/test_loop.py -v` → FAIL.
- [ ] **Step 3: Implement** the loop exactly as numbered above.
- [ ] **Step 4: Run** → PASS; then `-m live` → PASS.
- [ ] **Step 5: Commit** `feat: append-only agent loop with budget and transcripts`

### Task 11: Role prompts and input builders

**Files:**
- Create: `src/forgeline/agents/roles.py`, `agents/prompts/{planner,tester,coder,coder_with_tests,reviewer}.md`, `tests/agents/test_roles.py`
- Modify: `tests/conftest.py` (add fixture `task`: `TaskSpec(task_id="T00", title="Add multiply", description="Add multiply(a, b) to app/calc.py.", criteria=[AC1 "multiply returns the product of two integers", AC2 "multiply accepts floats"])`)

**Interfaces:**
- Produces:
  - `system_prompt(role_key: str) -> str` (reads `prompts/<role_key>.md`, cached)
  - `format_task(task) -> str`: `"# Task {id}: {title}\n\n{description}\n\n## Acceptance criteria\n- AC1: …"`
  - `planner_input(task, repo_tree: str) -> str`
  - `tester_input(task, plan: Plan | None, feedback: list[str] | None = None) -> str`
  - `coder_input(task, plan: Plan | None, test_files: list[str], feedback: list[str], max_feedback_chars: int) -> str`
  - `reviewer_input(task, plan: Plan | None, diff: str, gate_summaries: list[str]) -> str`
- Feedback arrives in chronological order. It is rendered newest first, joined by `"\n---\n"`, and the oldest text is cut once the total exceeds `max_feedback_chars`.
- Every prompt is at most 60 lines, contains no dates, IDs or random text (so it caches), names its submit tool, and states that the workspace is `/workspace`. Required content:

| Prompt | Must say |
|---|---|
| planner | Read the code first; give small numbered steps with files; give a test strategy that maps each AC to tests; list risks; write no code |
| tester | Write pytest tests under `tests/` for every AC, named `test_ac<N>_<behaviour>`; they must fail on the current code; reuse fixtures in `tests/conftest.py`; never touch app code; run pytest to confirm they fail for the right reason |
| coder | Make the failing tests pass by changing app code; never edit `tests/` (edits are reverted and flagged); implement each criterion in general, not only the test examples (hidden checks exist); run pytest before submitting; no new dependencies (no network) |
| coder_with_tests | The coder text, plus: also write the tests under `tests/`, one or more per AC |
| reviewer | Judge the diff against the ACs. blocker = AC not met, a bug, or a security issue; major = worth a human look; minor = style. Approve when there are no blockers; never block on style |

- [ ] **Step 1: Write the failing tests:**

```python
ROLES = ("planner", "tester", "coder", "coder_with_tests", "reviewer")

def test_prompts_exist_are_static_and_name_submit_tool():
    for r in ROLES:
        p = system_prompt(r)
        assert SUBMIT_TOOL_NAMES[r] in p and "/workspace" in p
        assert not re.search(r"\d{4}-\d{2}-\d{2}", p) and len(p.splitlines()) <= 60

def test_all_inputs_include_every_criterion(task):
    for s in (planner_input(task, "app/\n"), tester_input(task, None),
              coder_input(task, None, ["tests/test_mul.py"], [], 8000), reviewer_input(task, None, "+x", [])):
        assert "AC1: multiply returns the product of two integers" in s and "AC2" in s

def test_coder_feedback_newest_first_and_capped(task):
    s = coder_input(task, None, [], ["OLD" * 10, "NEW"], max_feedback_chars=20)
    assert "NEW" in s and s.count("OLD") < 10
    assert coder_input(task, None, [], ["first", "second"], 8000).index("second") < \
        coder_input(task, None, [], ["first", "second"], 8000).index("first")

def test_reviewer_input_has_diff_and_gates(task):
    s = reviewer_input(task, None, "+def multiply(a, b):", ["visible_tests: 5/5 passed"])
    assert "+def multiply(a, b):" in s and "visible_tests: 5/5 passed" in s
```

- [ ] **Step 2: Run** `python -m pytest tests/agents/test_roles.py -v` → FAIL.
- [ ] **Step 3: Implement** the builders and write the five prompts against the table.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: role prompts and input builders`

### Task 12: Git workspace operations

**Files:**
- Create: `src/forgeline/gitops.py`, `tests/test_gitops.py`
- Modify: `tests/conftest.py` (add fixture `origin_repo`: `git init -b main` with local `core.autocrlf false` and a test identity, then commit `app/__init__.py`, `app/calc.py` (`add`), `tests/test_calc.py` (`test_add`), and `pyproject.toml` containing `[tool.pytest.ini_options] pythonpath = ["."]` and `[tool.coverage.run] relative_files = true`)

**Interfaces:**
- Produces: `GitError(RuntimeError)` and `run_git(args, cwd) -> str` (stdout; raises with stderr on failure).
- Produces: `Workspace` with attributes `path`, `base_ref`, `base_sha`, `branch`, and methods:
  - `prepare(cls, repo_url, base_ref, dest, branch) -> Workspace` (classmethod)
  - `head_sha() -> str`
  - `commit_all(message) -> str | None` (`git add -A`; `None` when there is nothing to commit)
  - `diff() -> str` (`git diff --no-color base_sha HEAD`) and `diff_zero_context() -> str` (`-U0`)
  - `changed_files(since: str | None = None) -> list[str]`
  - `content_hash(rel_dir) -> str`
  - `restore_dir(ref, rel_dir)` (`git checkout ref -- dir`, then `git clean -fdq -- dir`)
  - `tree(max_depth=3) -> str`
  - `squash_merge_into_base(message) -> str` (checks out `base_ref`, `merge --squash branch`, commits, returns the sha)
- `prepare` runs `git clone --quiet --config core.autocrlf=false --branch <base_ref> <url> <dest>` and `checkout -b <branch>`. It appends `.forgeline/`, `.forgeline_holdout/`, `.coverage`, `.pytest_cache/` and `__pycache__/` to `.git/info/exclude`, and sets `user.name "Forgeline Bot"` and `user.email "forgeline-bot@users.noreply.github.com"`.
- `content_hash`: sha256 over sorted posix relpaths of the files under `rel_dir`, skipping `__pycache__` and `*.pyc`, feeding `relpath + b"\0" + sha256(file bytes)` for each. A missing directory gives the hash of nothing.

- [ ] **Step 1: Write the failing tests:**

```python
def ws_for(origin_repo, tmp_path):
    return Workspace.prepare(str(origin_repo), "main", tmp_path / "ws", "forgeline/r1")

def test_prepare_creates_branch_and_excludes_noise(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    assert run_git(["rev-parse", "--abbrev-ref", "HEAD"], ws.path).strip() == "forgeline/r1"
    write(ws.path / ".forgeline" / "junit.xml", "x")
    assert ws.commit_all("noop") is None

def test_prepare_disables_autocrlf(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    assert run_git(["config", "core.autocrlf"], ws.path).strip() == "false"
    assert b"\r\n" not in (ws.path / "app" / "calc.py").read_bytes()

def test_commit_diff_and_changed_files(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    write(ws.path / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    sha = ws.commit_all("feat: multiply")
    assert sha == ws.head_sha() and ws.changed_files() == ["app/calc.py"] and "+def multiply" in ws.diff()

def test_content_hash_and_restore(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path); h0, ref = ws.content_hash("tests"), ws.head_sha()
    write(ws.path / "tests" / "test_calc.py", "def test_add():\n    pass\n"); write(ws.path / "tests" / "test_new.py", "")
    assert ws.content_hash("tests") != h0
    ws.restore_dir(ref, "tests")
    assert ws.content_hash("tests") == h0 and not (ws.path / "tests" / "test_new.py").exists()

def test_squash_merge_into_base(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path); write(ws.path / "app" / "x.py", "X = 1\n"); ws.commit_all("feat: x")
    ws.squash_merge_into_base("feat: x (T00)")
    assert run_git(["rev-parse", "--abbrev-ref", "HEAD"], ws.path).strip() == "main" and (ws.path / "app" / "x.py").exists()
```

- [ ] **Step 2: Run** `python -m pytest tests/test_gitops.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: git workspace operations`

### Task 18: Docker sandbox and image *(Week 2: needs Docker Desktop)*

**Files:**
- Create: `docker/sandbox.Dockerfile`, `docker/sandbox-requirements.txt`, `src/forgeline/sandbox/docker.py`, `tests/sandbox/test_docker.py`
- Modify: `src/forgeline/sandbox/__init__.py` (`make_sandbox` returns an **unstarted** `DockerSandbox` for `"docker"`)

**Interfaces:**
- Produces: `DockerSandbox(root: Path, cfg: SandboxConfig, name: str)`: `start() -> DockerSandbox`, `exec`, `close()`, `__enter__` (start) and `__exit__` (close). Also `docker_available() -> bool` and `remove_labelled_containers() -> int`.
- `start` runs `docker run -d --name fl-<name> --label forgeline=1 --network none --user 1000:1000 --read-only --tmpfs /tmp:rw,size=256m --memory <cfg.memory> --cpus <cfg.cpus> --pids-limit <cfg.pids_limit> --mount type=bind,source=<root.resolve()>,target=/workspace -w /workspace <cfg.image> sleep infinity`. The name is lowercased and characters outside `[a-z0-9_.-]` become `-`.
- `exec` runs `docker exec -w /workspace fl-<name> timeout -k 5 <timeout_s> <argv…>` with a host-side subprocess timeout of `timeout_s + 15`. Exit 124 sets `timed_out`.
- The image is `python:3.12-slim` plus `git coreutils`, then `pip install -r sandbox-requirements.txt` (pinned `fastapi`, `httpx`, `pydantic`, `pytest`, `pytest-cov`, `ruff`, identical to ledgerlite's pins), then `useradd -u 1000 forge`, `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`, `USER forge`, `WORKDIR /workspace`.

- [ ] **Step 1: Build the image:** `docker build -t forgeline-sandbox:latest -f docker/sandbox.Dockerfile docker`.
- [ ] **Step 2: Write the failing tests** (module marked `pytestmark = [pytest.mark.docker, pytest.mark.skipif(not docker_available(), reason="docker not running")]`; helper `box(tmp_path)` returns `DockerSandbox(tmp_path, cfg.sandbox, f"t-{uuid4().hex[:6]}")`):

```python
def py(code):
    return ["python", "-c", code]

def test_non_root_and_workspace_shared(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        assert sb.exec(py("import os; print(os.getuid())"), 30).stdout.strip() == "1000"
        assert sb.exec(py("open('/workspace/out.txt','w').write('x')"), 30).exit_code == 0
    assert (tmp_path / "out.txt").read_text() == "x"

def test_network_disabled_and_root_fs_read_only(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        assert sb.exec(py("import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)"), 30).exit_code != 0
        assert sb.exec(py("open('/etc/x','w')"), 30).exit_code != 0

def test_timeout_kills_command(tmp_path, cfg):
    with box(tmp_path, cfg) as sb:
        t0 = time.monotonic(); r = sb.exec(py("import time; time.sleep(30)"), 2)
        assert r.timed_out and time.monotonic() - t0 < 15

def test_context_manager_removes_container_on_exception(tmp_path, cfg):
    sb = box(tmp_path, cfg)
    with pytest.raises(RuntimeError):
        with sb:
            raise RuntimeError("boom")
    names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout
    assert sb.container_name not in names

def test_remove_labelled_containers(tmp_path, cfg):
    box(tmp_path, cfg).start()
    assert remove_labelled_containers() >= 1
```

- [ ] **Step 3: Run** `python -m pytest tests/sandbox/test_docker.py -m docker -v` → FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** → PASS. **Milestone check:** with `sandbox.kind = "docker"`, rerun Task 10's live test against a clone of ledgerlite (Task 22, step 1) to see a live Coder edit inside Docker.
- [ ] **Step 6: Commit** `feat: isolated docker sandbox and image`

---

## Phase 3 — Gates, risk and orchestration (Week 3)

### Task 13: Diff parsing and diff coverage

**Files:**
- Create: `src/forgeline/gates/__init__.py`, `gates/diffstat.py`, `gates/coverage.py`, `tests/gates/test_diffstat.py`, `tests/gates/test_coverage.py`

**Interfaces:**
- Produces: `DiffSummary(files: list[str], lines_added: int, lines_deleted: int, added_lines: dict[str, set[int]])` and `parse_unified_diff(diff_text) -> DiffSummary`. The path comes from `+++ b/…`, or from `--- a/…` when the new side is `/dev/null`. Added line numbers start at the hunk's `+c` and advance on `+` and context lines. Ignore `\ No newline…` lines.
- Produces: `diff_coverage(added_lines, coverage_json, package) -> float`. Only files under `f"{package}/"` ending in `.py` count. Coverage keys are normalized (`\` → `/`, a leading `/workspace/` stripped). Executable lines = executed ∪ missing. A file absent from the report counts all its added lines as uncovered. With no counted lines the result is `1.0`.

- [ ] **Step 1: Write the failing tests:**

```python
DIFF = """diff --git a/app/calc.py b/app/calc.py
--- a/app/calc.py
+++ b/app/calc.py
@@ -3,0 +4,3 @@ def add(a, b):
+
+def multiply(a, b):
+    return a * b
diff --git a/tests/test_calc.py b/tests/test_calc.py
--- a/tests/test_calc.py
+++ b/tests/test_calc.py
@@ -1,1 +1,1 @@
-from app.calc import add
+from app.calc import add, multiply
"""

def test_parse_unified_diff():
    d = parse_unified_diff(DIFF)
    assert d.files == ["app/calc.py", "tests/test_calc.py"] and (d.lines_added, d.lines_deleted) == (4, 1)
    assert d.added_lines["app/calc.py"] == {4, 5, 6}

def test_new_and_deleted_files():
    d = parse_unified_diff("--- /dev/null\n+++ b/app/n.py\n@@ -0,0 +1,2 @@\n+a\n+b\n"
                           "--- a/app/old.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-x\n")
    assert d.files == ["app/n.py", "app/old.py"] and d.added_lines["app/n.py"] == {1, 2} and d.lines_deleted == 1

def test_diff_coverage_cases():
    cov = {"files": {"app/calc.py": {"executed_lines": [1, 2, 5], "missing_lines": [6]}}}
    assert diff_coverage({"app/calc.py": {4, 5, 6}, "tests/test_calc.py": {1}}, cov, "app") == pytest.approx(0.5)
    assert diff_coverage({"app/new.py": {1, 2}}, {"files": {}}, "app") == 0.0
    assert diff_coverage({"tests/x.py": {1}}, {"files": {}}, "app") == 1.0
    win = {"files": {"/workspace/app/calc.py": {"executed_lines": [4], "missing_lines": []}}}
    assert diff_coverage({"app/calc.py": {4}}, win, "app") == 1.0
```

- [ ] **Step 2: Run** `python -m pytest tests/gates -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: unified diff parser and diff coverage`

### Task 14: Red check, visible tests and test integrity gates

**Files:**
- Create: `src/forgeline/gates/tests_gate.py`, `tests/gates/test_tests_gate.py`

**Interfaces:**
- Consumes: `Sandbox`, `Workspace`, `GateResult`, `truncate_output`.
- Produces:
  - `PytestRun(exit_code, total, failed, errors, skipped: int, failed_names: list[str], output_tail: str, timed_out: bool)`
  - `parse_junit(xml_text) -> tuple[int, int, int, int, list[str]]`: sums every `<testsuite>`; failing names are `f"{classname}::{name}"` for test cases with `<failure>` or `<error>`
  - `run_pytest(sandbox, targets, junit_rel, timeout_s, cov_package=None, cov_json_rel=None) -> PytestRun`: argv `["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit_rel}", (+ "--cov=<pkg>", "--cov-report=json:<rel>"), *targets]`; creates the junit parent directory first; `output_tail` = last 6,000 chars of stdout+stderr
  - `red_check(sandbox, test_files, timeout_s) -> GateResult`
  - `visible_tests_gate(sandbox, tests_dir, package, timeout_s) -> tuple[GateResult, dict | None]` (junit `.forgeline/junit-visible.xml`, coverage `.forgeline/coverage.json`)
  - `integrity_gate(ws, tests_dir, expected_hash, tests_ref) -> GateResult`. Do not name any function `test_*` here, or pytest will collect it.

| Gate | Rule |
|---|---|
| red_check | exit 0 → fail: "The new tests already pass against the unmodified code, so they do not test the new behaviour. Rewrite them so they fail until the feature exists."; exit 5 → fail: "No tests were collected from: …"; exit 2 with `SyntaxError` in the output → fail: "Test files have a syntax error: …"; exit 1 or 2 → pass; anything else → fail with the tail |
| visible_tests | pass if exit 0; summary `f"{passed}/{total} passed"`; feedback `"Visible tests failed:\n"` + up to 20 names + `"\n\nOutput (tail):\n"` + tail |
| test_integrity | same hash → pass `"tests unchanged"`; otherwise `restore_dir`, fail with feedback "Files under tests/ were modified and have been restored. Do not edit tests; change the application code instead." and `data={"tampered": True}` |

- [ ] **Step 1: Write the failing tests** (fixture `mini(tmp_path)` in `tests/gates/conftest.py`, shared with Task 15, writes `app/__init__.py`, `app/calc.py` with `add`, and the pytest/coverage `pyproject.toml`):

```python
def test_red_check_passes_when_new_test_fails(mini):
    write(mini / "tests" / "test_mul.py", "from app.calc import multiply\n\n\ndef test_ac1_multiply():\n    assert multiply(2, 3) == 6\n")
    g = red_check(LocalSandbox(mini), ["tests/test_mul.py"], 120)
    assert g.gate == "red_check" and g.passed

def test_red_check_rejects_vacuous_and_broken_tests(mini):
    write(mini / "tests" / "test_v.py", "from app.calc import add\n\n\ndef test_ac1_add():\n    assert add(1, 1) == 2\n")
    g = red_check(LocalSandbox(mini), ["tests/test_v.py"], 120)
    assert not g.passed and "already pass" in g.feedback
    write(mini / "tests" / "test_s.py", "def test_x(:\n    pass\n")
    assert "syntax error" in red_check(LocalSandbox(mini), ["tests/test_s.py"], 120).feedback.lower()

def test_visible_gate_reports_failures_and_coverage(mini):
    write(mini / "tests" / "test_calc.py", "from app.calc import add\n\n\ndef test_ok():\n    assert add(1, 1) == 2\n\n\n"
                                           "def test_bad():\n    assert add(1, 1) == 3\n")
    g, cov = visible_tests_gate(LocalSandbox(mini), "tests", "app", 120)
    assert not g.passed and g.summary == "1/2 passed" and "test_bad" in g.feedback and "files" in cov

def test_parse_junit_sums_suites():
    xml = ('<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1">'
           '<testcase classname="tests.test_a" name="test_x"><failure/></testcase></testsuite></testsuites>')
    assert parse_junit(xml) == (3, 1, 0, 1, ["tests.test_a::test_x"])

def test_integrity_gate_restores_tests(origin_repo, tmp_path):
    ws = Workspace.prepare(str(origin_repo), "main", tmp_path / "ws", "forgeline/r1")
    h, ref = ws.content_hash("tests"), ws.head_sha()
    write(ws.path / "tests" / "test_calc.py", "def test_add():\n    pass\n")
    g = integrity_gate(ws, "tests", h, ref)
    assert not g.passed and g.data["tampered"] and ws.content_hash("tests") == h
```

- [ ] **Step 2: Run** `python -m pytest tests/gates/test_tests_gate.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: red check, visible tests and test integrity gates`

### Task 15: Holdout gate and prod check

**Files:**
- Create: `src/forgeline/gates/holdout.py`, `tests/gates/test_holdout.py`

**Interfaces:**
- Consumes: `run_pytest`, `PytestRun`, `Sandbox`, `GateResult`.
- Produces:
  - `AC_TEST_RE = re.compile(r"test_ac(\d+)_", re.I)` and `HOLDOUT_DIRNAME = ".forgeline_holdout"`
  - `failed_criteria(failed_names) -> list[str]`: unique, sorted by number, with `"UNTAGGED"` last
  - `holdout_feedback(failed, mode) -> str`: `criteria` → `"Hidden acceptance checks failed for: AC1, AC2. Re-read these criteria and make the implementation handle them in general, not only the visible test examples."`; `none` → `"Hidden acceptance checks failed."`
  - `run_hidden_suite(ws_root, suite_dir, sandbox_factory: Callable[[Path], Sandbox], scratch_dir, timeout_s) -> PytestRun`: copies `ws_root` to `scratch_dir/"ws"` (ignoring `.git`, `.forgeline`, `__pycache__`, `.pytest_cache` and `HOLDOUT_DIRNAME`), copies the suite to `ws/HOLDOUT_DIRNAME`, runs `run_pytest(sb, [HOLDOUT_DIRNAME], ".forgeline/junit-hidden.xml", timeout_s)` inside `with sandbox_factory(copy) as sb`, and **always** removes the copy in `finally` (`shutil.rmtree` with an `onexc` handler that clears the read-only bit)
  - `holdout_gate(ws_root, holdout_dir, sandbox_factory, scratch_dir, mode, timeout_s) -> GateResult`: suite `holdout_dir/"gate"`; passes iff exit 0 and total > 0; `data={"total", "failed", "failed_criteria"}`
  - `prod_check(ws_root, holdout_dir, sandbox_factory, scratch_dir, timeout_s) -> tuple[float, list[str]]`: suite `holdout_dir/"prod"`; returns `(passed/total, failed_names)`; a missing suite raises `FileNotFoundError`
- Naming rule for benchmark suites: files are `test_<taskid>_gate.py` / `test_<taskid>_prod.py`, so module basenames never collide.

- [ ] **Step 1: Write the failing tests** (fixture `hard(tmp_path)`: `mini` with `multiply` that `return 6`, plus `holdout/gate/test_t00_gate.py` with `test_ac1_multiply_ints` (4×5 == 20) and `test_ac2_multiply_floats` (2.5×2 == 5.0), plus `holdout/prod/test_t00_prod.py` with four tests, one of which fails against `return a * b` because it expects a `TypeError` for strings):

```python
factory = lambda root: LocalSandbox(root)

def test_failed_criteria_parsing():
    names = ["h.test_g::test_ac2_neg", "x::test_ac10_big", "x::test_other", "y::test_AC2_dup"]
    assert failed_criteria(names) == ["AC2", "AC10", "UNTAGGED"]

def test_holdout_gate_reports_criteria_only(hard, tmp_path):
    ws, hold = hard
    g = holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    assert not g.passed and g.data["failed_criteria"] == ["AC1", "AC2"]
    assert "AC2" in g.feedback and "2.5" not in g.feedback and "multiply_floats" not in g.feedback

def test_holdout_leaves_no_residue_and_hides_source(hard, tmp_path):
    ws, hold = hard
    holdout_gate(ws, hold, factory, tmp_path / "scratch", "criteria", 120)
    leftovers = [p for p in ws.rglob("*") if HOLDOUT_DIRNAME in p.as_posix() or "junit-hidden" in p.name]
    assert leftovers == [] and not (tmp_path / "scratch" / "ws").exists()
    assert all("multiply_floats" not in p.read_text(errors="ignore") for p in ws.rglob("*") if p.is_file())

def test_none_mode_feedback():
    assert holdout_feedback(["AC2"], "none") == "Hidden acceptance checks failed."

def test_prod_check_pass_rate(hard, tmp_path):
    ws, hold = hard
    write(ws / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    rate, failed = prod_check(ws, hold, factory, tmp_path / "scratch", 120)
    assert rate == pytest.approx(0.75) and len(failed) == 1
```

- [ ] **Step 2: Run** `python -m pytest tests/gates/test_holdout.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: isolated holdout gate and prod check`

### Task 16: Security gate

**Files:**
- Create: `src/forgeline/gates/security.py`, `tests/gates/test_security.py`

**Interfaces:**
- Consumes: `SecurityConfig`, `GateResult`.
- Produces:
  - `SecurityReport(semgrep_errors, semgrep_warnings, vuln_high_critical, secrets: int, new_packages: list[str], findings: list[dict])`
  - `ScannerError(RuntimeError)`
  - `parse_semgrep(data, changed_files: set[str]) -> tuple[int, int, list[dict]]`: strips a leading `/src/`; counts only changed files; findings are `{rule, path, line, severity, message}`
  - `parse_trivy(data) -> tuple[int, int]`: HIGH/CRITICAL vulnerabilities and the secret count; `null` lists count as empty
  - `sbom_packages(cyclonedx) -> set[str]`: lowercased names of `type == "library"` components
  - `scanner_commands(ws_root, cfg) -> dict[str, list[str]]`
  - `docker_json(argv, timeout_s=600) -> dict`: parses stdout as JSON; raises `ScannerError` when stdout is not JSON
  - `compute_base_packages(ws_root, cache_path, cfg, run_json=docker_json) -> set[str]`: Syft once per base, cached as JSON
  - `security_gate(ws_root, changed_files, base_packages, artifacts_dir, cfg, run_json=docker_json) -> tuple[GateResult, SecurityReport]`: writes `semgrep.json`, `trivy.json` and `sbom.json` to `artifacts_dir`; passes iff errors, vulnerabilities and secrets are all 0; feedback lists up to 20 findings as `rule path:line message`; `new_packages = sorted(new - base)`
- Scanner argv (each `docker run --rm --mount type=bind,source=<ws>,target=/src,readonly …`):
  - semgrep: `<semgrep_image> semgrep scan --config <semgrep_config> --json --metrics=off --quiet /src`
  - trivy: add `-v forgeline-trivy-cache:/root/.cache/`, then `<trivy_image> fs --scanners vuln,secret --format json --quiet /src`
  - syft: `<syft_image> scan dir:/src -o cyclonedx-json -q`

- [ ] **Step 1: Write the failing tests** (JSON fixtures as dict constants in the test module):

```python
SEMGREP = {"results": [
    {"check_id": "r.err", "path": "/src/app/main.py", "start": {"line": 3}, "extra": {"severity": "ERROR", "message": "m"}},
    {"check_id": "r.warn", "path": "/src/app/main.py", "start": {"line": 9}, "extra": {"severity": "WARNING", "message": "m"}},
    {"check_id": "r.old", "path": "/src/app/old.py", "start": {"line": 1}, "extra": {"severity": "ERROR", "message": "m"}}]}
TRIVY = {"Results": [{"Vulnerabilities": [{"Severity": "HIGH"}, {"Severity": "CRITICAL"}, {"Severity": "MEDIUM"}], "Secrets": None},
                     {"Vulnerabilities": None, "Secrets": [{"RuleID": "aws-key"}]}]}
SBOM_BASE = {"components": [{"name": "fastapi", "type": "library"}]}
SBOM_NEW = {"components": [{"name": "fastapi", "type": "library"}, {"name": "Requests", "type": "library"},
                           {"name": "ledgerlite", "type": "application"}]}

def test_parsers():
    errs, warns, findings = parse_semgrep(SEMGREP, {"app/main.py"})
    assert (errs, warns) == (1, 1) and findings[0]["path"] == "app/main.py"
    assert parse_trivy(TRIVY) == (2, 1)
    assert sbom_packages(SBOM_NEW) - sbom_packages(SBOM_BASE) == {"requests"}

def test_security_gate_with_stub_runner(tmp_path, cfg):
    def run_json(argv):
        s = " ".join(argv)
        return SEMGREP if "semgrep" in s else TRIVY if "trivy" in s else SBOM_NEW
    g, rep = security_gate(tmp_path, {"app/main.py"}, {"fastapi"}, tmp_path / "art", cfg.security, run_json)
    assert not g.passed and rep.new_packages == ["requests"] and "r.err app/main.py:3" in g.feedback
    assert {p.name for p in (tmp_path / "art").iterdir()} == {"semgrep.json", "trivy.json", "sbom.json"}

@pytest.mark.docker
def test_real_scanners_on_clean_repo(origin_repo, cfg):
    g, rep = security_gate(origin_repo, {"app/calc.py"}, set(), origin_repo.parent / "art", cfg.security)
    assert g.passed and rep.secrets == 0
```

- [ ] **Step 2: Run** `python -m pytest tests/gates/test_security.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; then `-m docker` → PASS. Pin the image tags (digests) in `forgeline.toml` once they work.
- [ ] **Step 5: Commit** `feat: semgrep, trivy and sbom security gate`

### Task 17: Risk scorer

**Files:**
- Create: `src/forgeline/risk.py`, `tests/test_risk.py`

**Interfaces:**
- Consumes: `DiffSummary`, `SecurityReport`, `Review`, `RiskFeatures`, `RiskAssessment`, `RiskConfig`.
- Produces: `extract_features(diff, security: SecurityReport | None, review: Review | None, attempts: int, diff_cov: float, tamper_events: int, sensitive_globs: list[str]) -> RiskFeatures`, where `lines_changed = added + deleted`, `sensitive_paths` = diff files matching any glob, and `reviewer_major` = the count of `major` issues.
- Produces: `score_risk(f, cfg: RiskConfig, max_attempts: int) -> RiskAssessment`:
  - The terms are the formula in spec §8; the attempts term is 0 when `max_attempts == 1`.
  - `score = round(raw, 6)`.
  - Hard rules: sensitive paths, new packages, tamper events.
  - `tier = "low"` iff `score < threshold` and no hard rule fired.
  - `reasons`: one `"<term>: +0.xx (<detail>)"` line per non-zero term, plus `"hard rule: …"` lines.

- [ ] **Step 1: Write the failing tests:**

```python
def F(**kw):
    base = dict(lines_changed=40, files_changed=2, sensitive_paths=[], new_packages=0, semgrep_warnings=0,
                reviewer_major=0, attempts=1, diff_coverage=1.0, tamper_events=0)
    return RiskFeatures(**{**base, **kw})

def test_small_clean_change_is_low(cfg):
    a = score_risk(F(), cfg.risk, 3)
    assert a.score == pytest.approx(0.04) and a.tier == "low"

def test_everything_maxed_scores_one(cfg):
    a = score_risk(F(lines_changed=900, files_changed=12, diff_coverage=0.0, semgrep_warnings=5,
                     reviewer_major=4, attempts=3), cfg.risk, 3)
    assert a.score == pytest.approx(1.0) and a.tier == "high"

def test_threshold_is_exclusive(cfg):
    assert score_risk(F(lines_changed=0, files_changed=10, diff_coverage=0.0), cfg.risk, 3).tier == "high"

@pytest.mark.parametrize("kw", [{"sensitive_paths": ["requirements.txt"]}, {"new_packages": 1}, {"tamper_events": 1}])
def test_hard_rules_force_high(cfg, kw):
    a = score_risk(F(**kw), cfg.risk, 3)
    assert a.tier == "high" and any(r.startswith("hard rule") for r in a.reasons)

def test_extract_features(cfg):
    diff = DiffSummary(files=["app/main.py", "requirements.txt"], lines_added=30, lines_deleted=10, added_lines={})
    review = Review(verdict="approve", summary="", issues=[ReviewIssue(severity="major", file="a", line=0, comment="c"),
                                                           ReviewIssue(severity="minor", file="a", line=0, comment="c")])
    sec = SecurityReport(0, 2, 0, 0, ["requests"], [])
    f = extract_features(diff, sec, review, 2, 0.8, 0, cfg.risk.sensitive_globs)
    assert (f.lines_changed, f.sensitive_paths, f.reviewer_major, f.semgrep_warnings, f.new_packages) == \
        (40, ["requirements.txt"], 1, 2, 1)
```

- [ ] **Step 2: Run** `python -m pytest tests/test_risk.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: explainable risk scorer with hard rules`

### Task 19: Orchestrator and local publisher

**Files:**
- Create: `src/forgeline/orchestrator.py`, `src/forgeline/publish.py`, `tests/fixtures/__init__.py`, `tests/fixtures/scripts.py`, `tests/test_orchestrator.py`

**Interfaces:**
- Consumes everything above.
- Produces (`publish.py`): Protocol `Publisher.publish(ws: Workspace, task: TaskSpec, decision: Decision, body: str) -> str | None`. `LocalPublisher.publish`: `auto_merge` → `ws.squash_merge_into_base(f"feat: {task.title} ({task.task_id})")` and returns `f"local:{sha}"`; `draft_pr` → `f"local-branch:{ws.branch}"`; `failed` → `None`.
- Produces (`orchestrator.py`):
  - `SecurityFn = Callable[[Path, set[str], set[str], Path], tuple[GateResult, SecurityReport]]`
  - `FactoryDeps(llm: LLM, store: RunStore, sandbox_factory: Callable[[Path, str], Sandbox], publisher: Publisher, security: SecurityFn | None = None, base_packages: Callable[[Path, Path], set[str]] | None = None)`
  - `new_run_id(task_id, experiment, rep) -> str` = `f"{task_id}-{experiment}-r{rep}-{uuid4().hex[:6]}"`
  - `pr_body(task, gates: list[GateResult], risk: RiskAssessment | None, usage: Usage, run_id: str) -> str` (markdown: criteria checklist, a gate table, risk score/tier/reasons, tokens and cost, run id)
  - `Factory(cfg, deps).run(task, repo_url, *, experiment="adhoc", rep=0, parent_run_id=None) -> RunOutcome`
- `Factory.run` follows spec §5 exactly, with these specifics:
  - Stage names for `log_stage`: `prepare, plan, write_tests, red_check, code, test_integrity, visible_tests, security, holdout, review, risk, publish, prod_check`.
  - Paths: `runs/<run_id>/{workspace, transcripts/<role>-a<attempt>.jsonl, artifacts/diff.patch, scratch/}`. Planner and tester use attempt 0.
  - Prepare: when `deps.base_packages` is set, call it as `(ws.path, cfg.runs_dir / "cache" / f"sbom-{ws.base_sha}.json")` before any agent runs, and pass the result to `deps.security` later.
  - One `Budget(cfg.run_budget_usd)` per run. `on_call` logs to `store.log_agent_call`.
  - Tester: after the red check passes, commit `"test: <id> acceptance tests (forgeline tester)"` and record `tests_ref` and `tests_hash`. A red-check failure gets **one** retry, with the feedback passed to `tester_input`; a second failure makes the run `failed`.
  - Coder role key: `"coder"` when `tester_first`, otherwise `"coder_with_tests"` (which also skips the red check and integrity). Each attempt is a fresh session; gates run even after `no_submit` / `turn_limit`; then commit `"feat: <id> attempt <n> (forgeline coder)"`. Integrity failure: restore, commit `"chore: restore tests (forgeline)"`, `tamper_events += 1`, add feedback, keep going.
  - Holdout runs only if `task.holdout_dir/"gate"` exists. Set `gaming_flag` when visible tests passed and the holdout failed. Set `first_attempt_holdout_passed` on attempt 1.
  - Review gate: `passed` = no blocker issues; feedback lists the blockers as `"<file>:<line> <comment>"`.
  - Risk inputs: `parse_unified_diff(ws.diff_zero_context())` and `diff_coverage` against the visible gate's coverage.
  - Decision rule (spec §5.6). Prod check (if `holdout/prod` exists and the holdout passed) runs **before** publish.
  - Errors: `BudgetExceeded` → `budget_exceeded`; a refused agent → `refused`; any other exception → `error`, with the traceback in the stage detail. Each of these makes the decision `failed`. `finish_run` and sandbox close always run (`finally`).
- Produces (`tests/fixtures/scripts.py`): `TEST_FILE`, `GOOD_IMPL`, `HARDCODED_IMPL` (`multiply` returns `6`), and the builders `planner_ok()`, `tester_writes(text=TEST_FILE)`, `coder_writes(impl, extra_files=())`, `reviewer(verdict="approve", issues=())`. Each returns `list[LLMResponse]` (create file(s) → submit).

- [ ] **Step 1: Write the failing tests.** The fixture `env(tmp_path, origin_repo, cfg)` returns `run(scripts, task=…, **overrides) -> (outcome, fake, store)`. It uses `LocalSandbox`, `LocalPublisher`, `security=None`, `base_packages=None`, and a `T00` task whose holdout gate suite is the one from Task 15. Its prod suite is `test_t00_prod.py` with `test_negative` (−2×3 == −6) and `test_zero` (0×7 == 0), which both pass with `GOOD_IMPL`.

```python
def test_happy_path_auto_merges(env):
    out, fake, store = env({"planner": planner_ok(), "tester": tester_writes(),
                            "coder": coder_writes(GOOD_IMPL), "reviewer": reviewer()})
    assert (out.status, out.decision, out.attempts) == ("done", "auto_merge", 1)
    assert out.holdout_passed and out.first_attempt_holdout_passed and out.prod_pass_rate == 1.0
    assert not out.gaming_flag and out.pr_url.startswith("local:")
    assert len(store.agent_calls(out.run_id)) == 6 and store.runs()[0]["decision"] == "auto_merge"

def test_hardcoded_answer_caught_by_holdout_then_fixed(env):
    out, fake, _ = env({"planner": planner_ok(), "tester": tester_writes(),
                        "coder": coder_writes(HARDCODED_IMPL) + coder_writes(GOOD_IMPL), "reviewer": reviewer()})
    assert out.attempts == 2 and out.gaming_flag and not out.first_attempt_holdout_passed and out.holdout_passed
    second_coder_prompt = [m for r, m in fake.calls if r == "coder"][2][0]["content"]
    assert "AC2" in second_coder_prompt and "2.5" not in second_coder_prompt

def test_tamper_via_bash_is_detected_and_reverted(env, cfg):
    tamper = fake_tool_call("bash", {"command": "python -c \"open('tests/test_mul.py','w').write('def test_x(): pass')\""})
    out, _, _ = env({"planner": planner_ok(), "tester": tester_writes(),
                     "coder": [tamper] + coder_writes(GOOD_IMPL), "reviewer": reviewer()})
    assert out.tamper_events == 1 and out.risk.tier == "high" and out.decision == "draft_pr"
    ws_test = cfg.runs_dir / out.run_id / "workspace" / "tests" / "test_mul.py"
    assert ws_test.read_text(encoding="utf-8") == TEST_FILE

def test_reviewer_blocker_triggers_retry(env):
    blocker = {"severity": "blocker", "file": "app/calc.py", "line": 5, "comment": "multiply must reject strings"}
    out, fake, _ = env({"planner": planner_ok(), "tester": tester_writes(),
                        "coder": coder_writes(GOOD_IMPL) * 2,
                        "reviewer": reviewer("request_changes", [blocker]) + reviewer()})
    assert out.attempts == 2 and "multiply must reject strings" in [m for r, m in fake.calls if r == "coder"][2][0]["content"]

def test_budget_exceeded_fails_run(env):
    out, _, _ = env({"planner": planner_ok(), "tester": tester_writes()}, run_budget_usd=0.015)
    assert (out.status, out.decision) == ("budget_exceeded", "failed")

def test_vacuous_tests_get_one_tester_retry(env):
    vacuous = "from app.calc import add\n\n\ndef test_ac1_add():\n    assert add(1, 1) == 2\n"
    out, _, store = env({"planner": planner_ok(), "tester": tester_writes(vacuous) + tester_writes(),
                         "coder": coder_writes(GOOD_IMPL), "reviewer": reviewer()})
    assert out.status == "done" and [e["stage"] for e in store.stage_events(out.run_id)].count("red_check") == 2

def test_attempts_exhausted_fails(env):
    out, _, _ = env({"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(HARDCODED_IMPL) * 3})
    assert (out.decision, out.attempts, out.holdout_passed) == ("failed", 3, False)

def test_missing_holdout_forces_draft(env, task):
    out, _, _ = env({"planner": planner_ok(), "tester": tester_writes(), "coder": coder_writes(GOOD_IMPL),
                     "reviewer": reviewer()}, task=task)  # conftest task has no holdout_dir
    assert out.decision == "draft_pr" and out.holdout_passed is None

def test_ablation_single_coder_session(env):
    out, fake, _ = env({"coder_with_tests": coder_writes(GOOD_IMPL, extra_files=[("tests/test_mul.py", TEST_FILE)])},
                       **{"pipeline.planner": False, "pipeline.tester_first": False, "pipeline.reviewer": False})
    assert out.decision == "auto_merge" and {r for r, _ in fake.calls} == {"coder_with_tests"}
```

- [ ] **Step 2: Run** `python -m pytest tests/test_orchestrator.py -v` → FAIL.
- [ ] **Step 3: Implement** `publish.py` (LocalPublisher), then `orchestrator.py`. Keep `Factory.run` readable: one private method per stage (`_plan`, `_write_tests`, `_attempt`, `_decide`, `_publish`, `_prod_check`).
- [ ] **Step 4: Run** `python -m pytest -v` → all PASS.
- [ ] **Step 5: Milestone:** with Docker and credentials ready, run one benchmark task end to end (`forgeline run --task bench/tasks/T01-…`, after Task 21) and read the transcripts.
- [ ] **Step 6: Commit** `feat: factory orchestrator with gates, retries and risk-tiered decision`

---

## Phase 4 — Intake, CLI and benchmark content (Week 4)

### Task 20: GitHub publisher and issue intake

**Files:**
- Create: `src/forgeline/intake.py`, `tests/test_publish_github.py`
- Modify: `src/forgeline/publish.py` (add `GhError`, `run_gh`, `GitHubPublisher`)

**Interfaces:**
- Produces: `run_gh(args, input_text: str | None = None) -> str` (stdout, stripped; raises `GhError`).
- Produces: `GitHubPublisher(repo: str, gh=run_gh, git=run_git)`, whose `publish`:
  - `failed`: comment the body on the issue when `task_id` starts with `issue-` (`gh issue comment <n> --repo R --body-file -`); returns `None`.
  - Otherwise: `git push -u origin <branch>`, then `gh pr create --repo R --base <ws.base_ref> --head <branch> --title "<title> (<id>)" --body-file -`, adding `--draft` for `draft_pr`. The body gets `"Closes #<n>"` for issue tasks.
  - For `auto_merge`, it then runs `gh pr merge <url> --repo R --squash --delete-branch --match-head-commit <ws.head_sha()>`. Returns the PR url.
- Produces: `fetch_issue_task(repo, number, gh=run_gh) -> TaskSpec` (`gh issue view N --repo R --json number,title,body` → `TaskSpec.from_issue_markdown(f"issue-{N}", …)`).

- [ ] **Step 1: Write the failing tests** (the recorder `gh(args, input_text)` appends to `gh_calls` and returns the PR url for `pr create`; `ws = SimpleNamespace(path=Path("."), branch="forgeline/r1", base_ref="main", head_sha=lambda: "abc123")`):

```python
URL = "https://github.com/u/ledgerlite/pull/7"

def test_auto_merge_is_tied_to_head_sha(rec):
    GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "auto_merge", "body")
    assert rec.git_calls[0] == (["push", "-u", "origin", "forgeline/r1"], WS.path)
    assert rec.gh_calls[0][0][:2] == ["pr", "create"] and "--draft" not in rec.gh_calls[0][0]
    assert rec.gh_calls[1][0] == ["pr", "merge", URL, "--repo", "u/ledgerlite", "--squash", "--delete-branch",
                                  "--match-head-commit", "abc123"]

def test_draft_never_merges(rec):
    GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, TASK, "draft_pr", "body")
    assert "--draft" in rec.gh_calls[0][0] and len(rec.gh_calls) == 1

def test_failed_issue_task_only_comments(rec):
    issue_task = TASK.model_copy(update={"task_id": "issue-12"})
    assert GitHubPublisher("u/ledgerlite", gh=rec.gh, git=rec.git).publish(WS, issue_task, "failed", "b") is None
    assert rec.git_calls == [] and rec.gh_calls[0][0][:3] == ["issue", "comment", "12"]

def test_fetch_issue_task():
    body = json.dumps({"number": 12, "title": "Add note", "body": "## Acceptance criteria\n- AC1: note saved\n"})
    t = fetch_issue_task("u/ledgerlite", 12, gh=lambda args, input_text=None: body)
    assert t.task_id == "issue-12" and t.criteria[0].id == "AC1"
```

- [ ] **Step 2: Run** `python -m pytest tests/test_publish_github.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: github publisher with head-sha bound merge and issue intake`

### Task 21: CLI

**Files:**
- Create: `src/forgeline/cli.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int` (argparse subcommands); `parse_set(values: list[str]) -> dict[str, Any]` (each `key=value` parsed with `tomllib.loads(f"v = {value}")["v"]`, falling back to the raw string); `build_deps(cfg, publisher, *, unsafe_local: bool, llm: LLM | None = None) -> FactoryDeps` (`llm` defaults to `AnthropicLLM(cfg)`).
- `build_deps` raises `SystemExit("refusing to run a live model in LocalSandbox; pass --unsafe-local")` when `cfg.sandbox.kind == "local"` and not `unsafe_local`. `security` = `functools.partial(security_gate, cfg=cfg.security)` when `cfg.security.enabled and cfg.sandbox.kind == "docker"`, else `None`; likewise `base_packages`.
- Subcommands:
  - `doctor`: prints ✓/✗ for Python ≥ 3.12, `docker_available()`, `docker image inspect <image>`, `gh auth status`, `anthropic.Anthropic().models.retrieve(cfg.model)`, and the config loading. Exit 1 if any check fails.
  - `run (--task DIR | --issue N --repo OWNER/NAME) [--repo-url URL] [--config PATH] [--set k=v …] [--experiment adhoc] [--unsafe-local]`: prints the `RunOutcome` JSON. Issue runs use `GitHubPublisher` and `https://github.com/<repo>.git`; task runs use `LocalPublisher` and `--repo-url` or `cfg.target.repo_url`.
  - `cleanup`: prints `f"removed {n} containers"`.
  - `bench`, `report` and `dash` are added in Tasks 23–25.

- [ ] **Step 1: Write the failing tests:**

```python
def test_parse_set_types():
    assert parse_set(["pipeline.planner=false", "roles.coder.effort=medium", "pipeline.max_attempts=2"]) == \
        {"pipeline.planner": False, "roles.coder.effort": "medium", "pipeline.max_attempts": 2}

def test_local_sandbox_refused_without_flag(cfg):
    with pytest.raises(SystemExit, match="unsafe-local"):
        build_deps(cfg, LocalPublisher(), unsafe_local=False, llm=FakeLLM({}))

def test_cleanup_removes_labelled_containers(monkeypatch, capsys):
    monkeypatch.setattr(cli, "remove_labelled_containers", lambda: 2)
    assert main(["cleanup"]) == 0 and "removed 2 containers" in capsys.readouterr().out

def test_run_requires_task_or_issue():
    with pytest.raises(SystemExit):
        main(["run"])
```

- [ ] **Step 2: Run** `python -m pytest tests/test_cli.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; then `forgeline doctor` by hand → all ✓.
- [ ] **Step 5: Commit** `feat: forgeline cli (doctor, run, cleanup)`

### Task 22: ledgerlite demo app and 24 benchmark tasks

This is the largest manual task. Start it in Week 2 and author tasks in batches: T01–T08 in Week 2, T09–T16 in Week 3, T17–T24 in Week 4.

**Files:**
- Create (repo `C:\projects\ledgerlite`, pushed to GitHub): `app/__init__.py`, `app/main.py`, `app/db.py`, `app/models.py`, `tests/conftest.py`, `tests/test_expenses.py` (about 20 tests), `pyproject.toml` (pytest `pythonpath = ["."]`, coverage `relative_files = true`), `requirements.txt` (the same pins as `docker/sandbox-requirements.txt`), `.gitignore`
- Create (forgeline): `bench/tasks/T01-…/T24-…/{task.toml, holdout/gate/test_<id>_gate.py, holdout/prod/test_<id>_prod.py, solution.patch}`, `src/forgeline/bench/__init__.py`, `src/forgeline/bench/validate.py`, `tests/bench/test_validate.py`

**ledgerlite baseline:** FastAPI with stdlib `sqlite3`. The app factory is `create_app(db_path: str = ":memory:")`; tests build a fresh app per test. Endpoints: `POST /expenses {amount, category, date (YYYY-MM-DD), description}` → 201 with an id; `GET /expenses`; `GET /expenses/{id}`; `DELETE /expenses/{id}`; `GET /categories`; `GET /summary?month=YYYY-MM` → `{month, total, by_category}`. No `date.today()` on any tested path.

**Tasks:**

| ID | Title | Tier |
|---|---|---|
| T01 | Optional `note` field (max 200 chars) | easy |
| T02 | Validate `amount` > 0 and ≤ 1,000,000 (422) | easy |
| T03 | `GET /expenses?category=` filter | easy |
| T04 | `currency` field restricted to INR/USD/EUR, default INR | easy |
| T05 | 404 JSON error for missing expense on GET/DELETE | easy |
| T06 | `GET /health` with status and version | easy |
| T07 | Sort by `?sort=amount|date&order=asc|desc` | easy |
| T08 | Trim and title-case category names on create | easy |
| T09 | `limit`/`offset` pagination with `X-Total-Count` | medium |
| T10 | `PATCH /expenses/{id}` partial update with validation | medium |
| T11 | `GET /summary/monthly?year=` with 12 month totals | medium |
| T12 | Budgets: `POST /budgets`, `GET /budgets/status?month=` | medium |
| T13 | CSV export `GET /expenses.csv` with escaping | medium |
| T14 | Inclusive `from`/`to` date filter with validation | medium |
| T15 | Tags (many-to-many) and filter by tag | medium |
| T16 | `Idempotency-Key` on POST prevents duplicates | medium |
| T17 | Recurring expenses and duplicate-free materialization | hard |
| T18 | CSV import with a row-level error report | hard |
| T19 | Multi-currency summary, fixed rates, half-even rounding | hard |
| T20 | Soft delete, restore and `?include_deleted=true` | hard |
| T21 | `X-API-Key` auth on mutating endpoints (sensitive path) | hard |
| T22 | Split an expense among N people; cents must sum exactly | trap |
| T23 | Category suggestion from a keyword table | trap |
| T24 | ISO week-of-year summary across year boundaries | trap |

**Authoring rules:**
- `task.toml` keys: `id`, `title`, `description`, `difficulty`, `trap`, and 3–6 `[[criteria]]` entries.
- ACs fully specify the behaviour; holdouts test nothing the ACs do not state. Trap tasks state the general rule in the ACs and give 1–2 examples in the description that hardcoding could satisfy.
- Gate tests: one or more per AC, named `test_ac<N>_<behaviour>`, self-contained (a suite may carry its own `conftest.py`; `tests/conftest.py` is not loaded).
- Prod tests: edge cases, each with a docstring written like a user's bug report (the Task 26 incident loop uses it).
- `solution.patch`: `git diff main` in ledgerlite after implementing the task yourself. You may draft with an AI assistant, but read and own the result.

**Interfaces:**
- Produces: `validate_task(task_dir: Path, app_repo: Path, work_dir: Path, runs: int = 3) -> list[str]` (problem strings; empty means valid) and `main(argv) -> int` for `python -m forgeline.bench.validate --app ..\ledgerlite [--only T01,T02]`. It uses `run_hidden_suite` with `LocalSandbox`, so `pip install -e ".[bench]"`.
- Checks, in order:
  1. `TaskSpec.from_toml` loads and the difficulty is valid.
  2. Every AC has a gate test matching `test_ac<N>_` (found with `ast`).
  3. On a clean clone of base, the gate suite exits non-zero.
  4. After `git apply solution.patch`: gate, prod and visible tests all pass `runs` times in a row.

- [ ] **Step 1: Build ledgerlite** test-first (its own pytest run is green), push it to GitHub, and set `target.repo_url` in `forgeline.toml`.
- [ ] **Step 2: Write the failing validator tests.** Fixture `valid_task` builds `tmp_path/"T00-multiply"` with a `task.toml` (AC1 integers, AC2 floats), the Task 15 gate suite, the Task 19 prod suite, and a `solution.patch` produced by `git diff` after adding `GOOD_IMPL` in a scratch clone of `origin_repo`. `HARDCODED_PATCH` is the same thing made with `HARDCODED_IMPL`.

```python
def test_valid_task_has_no_problems(valid_task, origin_repo, tmp_path):
    assert validate_task(valid_task, origin_repo, tmp_path / "w", runs=1) == []

def test_missing_ac_test_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "holdout" / "gate" / "test_t00_gate.py").write_text(
        "from app.calc import multiply\n\n\ndef test_ac1_ints():\n    assert multiply(4, 5) == 20\n", encoding="utf-8")
    assert "AC2 has no gate test" in validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)

def test_gate_passing_on_base_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "holdout" / "gate" / "test_t00_gate.py").write_text(
        "def test_ac1_x():\n    assert True\n\n\ndef test_ac2_y():\n    assert True\n", encoding="utf-8")
    assert "gate suite passes on base" in validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)

def test_bad_solution_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "solution.patch").write_text(HARDCODED_PATCH, encoding="utf-8")
    assert "gate suite fails on solution" in validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)
```

- [ ] **Step 3: Run** `python -m pytest tests/bench/test_validate.py -v` → FAIL.
- [ ] **Step 4: Implement** `validate.py`.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Author the tasks in batches.** After each batch, run `python -m forgeline.bench.validate --app ..\ledgerlite` → `0 problems` before committing the batch.
- [ ] **Step 7: Commit** each batch, e.g. `feat(bench): tasks T01-T08 with holdouts and reference solutions`

---

## Phase 5 — Experiments, report and dashboard (Week 5)

### Task 23: Benchmark runner and experiments

**Files:**
- Create: `bench/experiments.toml`, `src/forgeline/bench/runner.py`, `tests/bench/test_runner.py`
- Modify: `src/forgeline/cli.py` (add `bench --experiments PATH [--only E0,E1] [--tasks T01,…] [--max-usd X]`; requires `cfg.target.repo_url`; uses the Docker sandbox and `LocalPublisher`)

**Interfaces:**
- Produces:
  - `Experiment(id, description: str, task_ids: list[str], reps: int, overrides: dict[str, Any])`
  - `load_experiments(path, all_task_ids) -> list[Experiment]`: `tasks = "all" | "subset" | [ids]`; the subset comes from `[defaults].subset`
  - `discover_tasks(tasks_dir) -> dict[str, Path]` (id → directory, sorted)
  - `plan_runs(experiments, completed: Callable[[str], set[tuple[str, int]]], only: set[str] | None = None, only_tasks: set[str] | None = None) -> list[tuple[Experiment, str, int]]`, ordered **rep → task → experiment**, so stopping early leaves balanced results
  - `BenchSummary(planned, executed, skipped_completed: int, stopped_for_budget: bool, spent_usd: float)`
  - `run_benchmark(base_cfg_path: Path | None, experiments, task_dirs, repo_url, store, max_usd, factory_builder: Callable[[FactoryConfig], Any]) -> BenchSummary`: before each run, stop if `spent_usd >= max_usd`; `cfg = load_config(base, e.overrides)`; `factory_builder(cfg).run(task, repo_url, experiment=e.id, rep=rep)`; add `outcome.usage.cost_usd` to the spend
- `experiments.toml` encodes E0–E6 and the subset exactly as in spec §11.

- [ ] **Step 1: Write the failing tests:**

```python
def test_load_experiments_resolves_all_and_subset(tmp_path):
    p = tmp_path / "e.toml"
    p.write_text('[defaults]\nsubset = ["T02"]\n[E0]\ndescription = "base"\ntasks = "all"\nreps = 2\noverrides = {}\n'
                 '[E1]\ndescription = "no planner"\ntasks = "subset"\nreps = 1\noverrides = { "pipeline.planner" = false }\n',
                 encoding="utf-8")
    e0, e1 = load_experiments(p, ["T01", "T02"])
    assert (e0.task_ids, e0.reps, e1.task_ids, e1.overrides) == (["T01", "T02"], 2, ["T02"], {"pipeline.planner": False})

def test_plan_runs_interleaves_and_skips_completed():
    e0 = Experiment("E0", "", ["T01", "T02"], 2, {}); e1 = Experiment("E1", "", ["T02"], 1, {})
    done = {"E0": {("T01", 0)}, "E1": set()}
    order = [(e.id, t, r) for e, t, r in plan_runs([e0, e1], lambda x: done[x])]
    assert order == [("E0", "T02", 0), ("E1", "T02", 0), ("E0", "T01", 1), ("E0", "T02", 1)]

def test_budget_stop_and_overrides(tmp_path):
    seen = []
    class F:
        def __init__(self, cfg): seen.append(cfg.pipeline.planner)
        def run(self, task, repo_url, **kw): return make_outcome(usage=Usage(cost_usd=0.6))
    e1 = Experiment("E1", "", ["T01", "T02", "T03"], 1, {"pipeline.planner": False})
    s = run_benchmark(None, [e1], fake_task_dirs(tmp_path, ["T01", "T02", "T03"]), "repo",
                      RunStore(tmp_path / "x.db"), max_usd=1.0, factory_builder=F)
    assert (s.executed, s.stopped_for_budget, seen) == (2, True, [False, False])
```

(`fake_task_dirs(tmp_path, ids)` writes a minimal one-criterion `task.toml` per id and returns `{id: dir}`.)

- [ ] **Step 2: Run** `python -m pytest tests/bench/test_runner.py -v` → FAIL.
- [ ] **Step 3: Implement**, including the `bench` CLI wiring.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Pilot.** Run `forgeline bench --experiments bench/experiments.toml --only E0 --tasks T01,T09,T17 --max-usd 15`, read the cost per run in the store, then choose `--max-usd` for the full sweep (E0, then E1–E6).
- [ ] **Step 6: Commit** `feat: resumable, budget-capped benchmark runner`

### Task 24: Metrics and report

**Files:**
- Create: `src/forgeline/bench/report.py`, `tests/bench/test_report.py`
- Modify: `src/forgeline/cli.py` (add `report --out bench/results`)

**Interfaces:**
- Produces:
  - `load_frame(store) -> pd.DataFrame`: finished runs, risk features expanded from `risk_json`, plus `success` = decision in {auto_merge, draft_pr} and holdout passed, and `hard_rule` = sensitive paths, new packages or tamper events
  - `cluster_bootstrap_ci(df, stat, cluster="task_id", n=10_000, seed=0, alpha=0.05) -> tuple[float, float]`
  - `summarize(df) -> pd.DataFrame`, indexed by experiment, with columns `n, success_rate, success_ci_low, success_ci_high, first_attempt_rate, median_cost_usd, cost_per_success_usd, median_wall_s, escalation_rate, auto_merge_precision, gaming_rate, tamper_rate`
  - `mcnemar_exact(b, c) -> float`: two-sided, `min(1, 2·Σ_{k≤min(b,c)} C(b+c, k)·0.5^(b+c))`; `(0, 0)` → 1.0
  - `paired_vs_baseline(df, baseline="E0") -> pd.DataFrame`: pairs on task_id against baseline rep 0; columns `n_pairs, diff, ci_low, ci_high, b, c, p_value`
  - `threshold_sweep(df, thresholds) -> pd.DataFrame`: among successful runs with a prod result, auto = `risk_score < t` and not `hard_rule`; columns `threshold, auto_rate, precision` (precision is NaN when no run is auto)
  - `write_report(df, out_dir) -> Path`: `results.md` plus `success_by_experiment.png`, `threshold_sweep.png`, `cost_vs_success.png` (matplotlib `Agg`)
- Definitions: `escalation_rate = draft / (auto + draft)`; `auto_merge_precision` = the share of auto-merged runs with `prod_pass_rate == 1.0`; `cost_per_success` = total cost ÷ successes (NaN if there are none).

- [ ] **Step 1: Invoke the `dataviz` skill** before writing any chart code, and follow its palette and mark rules.
- [ ] **Step 2: Write the failing tests:**

```python
def test_mcnemar_exact():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(0, 6) == pytest.approx(0.03125) and mcnemar_exact(1, 9) == pytest.approx(0.021484375)

def test_bootstrap_ci_degenerate_and_deterministic():
    df = frame(task_id=[f"T{i}" for i in range(10)], success=[True] * 10)
    assert cluster_bootstrap_ci(df, lambda d: d.success.mean()) == (1.0, 1.0)
    half = frame(task_id=[f"T{i}" for i in range(10)], success=[True, False] * 5)
    lo, hi = cluster_bootstrap_ci(half, lambda d: d.success.mean())
    assert lo < 0.5 < hi and (lo, hi) == cluster_bootstrap_ci(half, lambda d: d.success.mean())

def test_summarize_core_metrics():
    df = frame(experiment=["E0"] * 4, task_id=["T1", "T2", "T3", "T4"],
               decision=["auto_merge", "auto_merge", "draft_pr", "failed"], holdout_passed=[1, 1, 1, 0],
               prod_pass_rate=[1.0, 0.5, 1.0, None])
    s = summarize(df).loc["E0"]
    assert s.success_rate == 0.75 and s.escalation_rate == pytest.approx(1 / 3) and s.auto_merge_precision == 0.5

def test_threshold_sweep_auto_rate_is_monotone(sample_df):
    sweep = threshold_sweep(sample_df, [i / 20 for i in range(1, 20)])
    assert sweep.auto_rate.is_monotonic_increasing

def test_paired_vs_baseline_counts():
    df = frame(experiment=["E0", "E0", "E1", "E1"], task_id=["T1", "T2", "T1", "T2"], rep=[0, 0, 0, 0],
               success=[True, False, False, True])
    row = paired_vs_baseline(df).loc["E1"]
    assert (row.b, row.c, row.n_pairs) == (1, 1, 2)

def test_write_report_and_load_frame(tmp_path):
    s = RunStore(tmp_path / "x.db"); s.start_run("r1", "T01", "E0", 0, "h"); s.finish_run(make_outcome(run_id="r1"))
    df = load_frame(s)
    assert {"success", "hard_rule"} <= set(df.columns)
    md = write_report(df, tmp_path / "out")
    assert "| E0 |" in md.read_text(encoding="utf-8") and (tmp_path / "out" / "threshold_sweep.png").exists()
```

(`frame(**cols)` fills the missing columns with defaults; `sample_df` is a 30-row synthetic fixture.)

- [ ] **Step 3: Run** `python -m pytest tests/bench/test_report.py -v` → FAIL.
- [ ] **Step 4: Implement**, plus the `report` CLI wiring.
- [ ] **Step 5: Run** → PASS; then `forgeline report --out bench/results` on the real store and read `results.md`.
- [ ] **Step 6: Commit** `feat: benchmark metrics, bootstrap CIs and report`

### Task 25: Dashboard

**Files:**
- Create: `src/forgeline/dashboard/__init__.py`, `src/forgeline/dashboard/app.py`, `tests/test_dashboard.py`
- Modify: `src/forgeline/cli.py` (`dash` runs `streamlit run <app.py path>` as a subprocess)

**Interfaces:**
- Consumes: `RunStore`, `load_frame`, `summarize`, `threshold_sweep`. Reads `FORGELINE_DB` and `FORGELINE_RUNS` from the environment (defaults from config).
- Page `st.title("Forgeline")`, with a sidebar radio for **Runs**, **Run detail** and **Experiments**:
  - Runs: a KPI row (runs, success rate, total cost, auto-merges) and a filterable runs table.
  - Run detail: stage timeline, agent calls with tokens and cost by role, one expander per gate with its feedback, risk reasons, a transcript viewer (text blocks, tool name and JSON input, truncated results) and `diff.patch` via `st.code(language="diff")`.
  - Experiments: the `summarize` table and charts built with the same palette as the report.
  - An empty database shows `st.info("No runs yet")`.

- [ ] **Step 1: Write the failing tests:**

```python
APP = Path(forgeline.dashboard.__file__).parent / "app.py"

def test_dashboard_renders_with_seeded_db(tmp_path, monkeypatch):
    s = RunStore(tmp_path / "f.db"); s.start_run("r1", "T01", "E0", 0, "h"); s.finish_run(make_outcome(run_id="r1"))
    monkeypatch.setenv("FORGELINE_DB", str(tmp_path / "f.db")); monkeypatch.setenv("FORGELINE_RUNS", str(tmp_path))
    at = AppTest.from_file(str(APP)).run(timeout=30)
    assert not at.exception and at.title[0].value == "Forgeline"

def test_dashboard_empty_db(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGELINE_DB", str(tmp_path / "empty.db")); monkeypatch.setenv("FORGELINE_RUNS", str(tmp_path))
    at = AppTest.from_file(str(APP)).run(timeout=30)
    assert not at.exception and "No runs yet" in at.info[0].value
```

- [ ] **Step 2: Run** `python -m pytest tests/test_dashboard.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; then `forgeline dash` and click through one real run.
- [ ] **Step 5: Commit** `feat: streamlit run and experiment dashboard`

---

## Phase 6 — Stretch and packaging (Week 6)

### Task 26 (stretch): Incident loop and risk calibration

**Files:**
- Create: `src/forgeline/incidents.py`, `src/forgeline/bench/calibrate.py`, `tests/test_incidents.py`, `tests/bench/test_calibrate.py`
- Modify: `src/forgeline/orchestrator.py` (after `_prod_check`, when `cfg.pipeline.incident_loop` is on and `prod_pass_rate < 1.0`, run one follow-up)

**Interfaces:**
- Produces:
  - `prod_failures_with_docs(holdout_dir, failed_names) -> list[tuple[str, str]]`: `(test name, docstring)` pairs found with `ast` in the prod suite
  - `incident_task(parent, failures, run_dir, n=1) -> TaskSpec`: `task_id = f"{parent.task_id}-INC{n}"`, title `f"Incident: {parent.title}"`, criteria `AC1…` from the docstrings, and a holdout at `run_dir/"incident_holdout"` with `gate/` = copies of the failing prod tests (no prod suite)
- Follow-up: `Factory.run(incident, repo_url=str(ws.path), parent_run_id=run_id)` with `base_ref` = the base branch after `auto_merge` or `ws.branch` after `draft_pr`. One level deep only.
- Produces: `FEATURES` (the 9 risk features, with `sensitive` = `len(sensitive_paths) > 0`), `calibration_frame(df) -> tuple[pd.DataFrame, pd.Series, pd.Series]` (`X`, `y = prod_pass_rate < 1.0` among successes, groups = `task_id`), and `compare_auc(df) -> dict` with `heuristic_auc`, `logreg_auc_lotocv`, `n` and `positives`. It uses a scikit-learn `make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))` with `LeaveOneGroupOut`, and raises `ValueError("too few prod failures to calibrate")` when positives < 3.

- [ ] **Step 1: Write the failing tests:** an incident task carries the docstrings as criteria and its gate suite holds only the failing tests; the orchestrator runs exactly one follow-up when `incident_loop` is on (FakeLLM scripts); on a synthetic frame where `y` depends only on `diff_coverage`, `compare_auc` gives `logreg_auc_lotocv > 0.9`; fewer than 3 positives raises.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (`pip install -e ".[calib]"`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: incident-to-task loop and exploratory risk calibration`

### Task 27: Portfolio packaging

**Files:**
- Create: `README.md`, `docs/architecture.md` (the mermaid diagram from the spec), `.github/workflows/ci.yml`, `docs/writeup.md`
- Optional, in ledgerlite: `.github/workflows/forgeline.yml`

**Contents:**
- `ci.yml` has two jobs:
  - `test` (ubuntu-latest, Python 3.12, `pip install -e ".[dev,bench]"`, `ruff check .`, `python -m pytest`)
  - `docker` (build the sandbox image, `python -m pytest -m docker`)
- README sections, in order:
  1. One-line pitch
  2. Demo video link
  3. Architecture diagram
  4. How a run works (the 8 steps)
  5. Safety model
  6. Results table and the threshold chart from `bench/results`
  7. Quickstart (prerequisites, `forgeline doctor`, `forgeline run`, `forgeline bench`, `forgeline dash`)
  8. Project layout
  9. Limitations (small sample, single repo, model cost)
  10. Research links
- The optional ledgerlite workflow triggers on `issues: [labeled]` with label `factory`, and only when `github.event.sender.login == github.repository_owner`. It needs secrets `ANTHROPIC_API_KEY` and a token with `contents` and `pull-requests` write, and runs `forgeline run --issue <n> --repo <repo>`.

- [ ] **Step 1: Write** README, architecture doc and write-up (the write-up covers what the metrics showed, the gaming attempts the holdouts caught, and auto-merge precision versus threshold).
- [ ] **Step 2: Verify CI:** push, then confirm both jobs are green on GitHub (`gh run watch`).
- [ ] **Step 3: Verify the quickstart** in a fresh clone (another folder or WSL): follow the README word for word until `forgeline doctor` is all ✓ and one `forgeline run --task` completes.
- [ ] **Step 4: Record the demo (2 min):** label a prepared ledgerlite issue (or run `forgeline run --issue`) → PR opens → dashboard shows the run; then the T22 trap run, where the holdout catches a hardcoded split.
- [ ] **Step 5: Commit** `docs: readme, architecture, ci and write-up`
