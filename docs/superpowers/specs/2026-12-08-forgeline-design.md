# Forgeline — Design Spec

**Date:** 2026-12-08
**Status:** Approved idea, design ready for implementation
**Author:** Harshineeshree (portfolio project)

## 1. Summary

Forgeline is a small agentic software factory. A task with acceptance criteria goes in
(a GitHub issue or a benchmark task). Four role agents (Planner, Tester, Coder, Reviewer) work
in an isolated Docker sandbox. Deterministic gates (red check, test integrity, visible tests,
security scan, hidden holdout tests) and a risk score then decide the result: **auto-merge**,
**draft PR for a human**, or **failed**. Every run is logged and costed. A benchmark harness
runs 24 tasks under several pipeline variants and reports the results with confidence intervals.

The project shows four things: agent orchestration, sandboxed tool execution, safety-by-design
(holdouts, least-privilege tools, merge authority kept outside the agents), and measurement.
Measurement is the AI&DS angle.

## 2. What the research says, and the design rule each finding sets

| Finding (sources in the research notes) | Design rule in Forgeline |
|---|---|
| Agents game visible tests (StrongDM's agents wrote `return true`) | Holdout tests live outside the target repo and never enter an agent's context. Failures are reported as acceptance-criterion IDs only |
| Merge authority should be architectural, not a prompt rule (Vercel) | No agent has a git, push or merge tool. Only orchestrator code merges, tied to the reviewed head SHA |
| Risk-tiered auto-merge: low-risk PRs merge on their own, high-risk ones need a human (Vercel) | Explainable risk score plus hard rules decide auto-merge versus draft PR |
| Shared context layer plus a control plane that sequences stages (O'Reilly) | Orchestrator state machine. Artifacts (plan, diff, gate results) are passed explicitly between stages |
| Production signals loop back as new tasks | A post-merge "prod" holdout suite simulates production. Failures become incident tasks (stretch) |
| Comprehension debt and trust concerns (Stanford CodeX) | Every decision has a recorded reason. The dashboard shows transcripts, gates and risk reasons per run |
| DevSecOps factory: SBOM, scanning, pipelines (DoD Platform One) | Security gate: Semgrep, Trivy and a Syft SBOM, with new-package detection |

## 3. Scope

**In:** single target repo (Python/FastAPI demo app "ledgerlite"); 4 role agents; Docker
sandbox; 6 gates; risk scorer; local and GitHub publishers; CLI; SQLite run store; Streamlit
dashboard; 24-task benchmark with reference solutions; 7 experiments; report with bootstrap CIs.

**Out:** multi-repo support, languages other than Python, concurrency across runs,
fine-tuning, and hosting the factory as a service.

**Stretch:** incident-to-task loop; risk-weight calibration with logistic regression; GitHub
Actions trigger on an issue label.

## 4. Architecture

```mermaid
flowchart LR
  I[Task / GitHub issue] --> O{{Orchestrator}}
  O --> P[Planner agent]
  P --> T[Tester agent]
  T --> R[Red check]
  R --> C[Coder agent]
  C --> TI[Test integrity]
  TI --> V[Visible tests + coverage]
  V --> S[Security: Semgrep / Trivy / Syft]
  S --> H[Holdout gate<br/>fresh sandbox, hidden tests]
  H --> RV[Reviewer agent]
  RV --> K[Risk score]
  K --> D{Decision}
  D -->|low risk| AM[Auto-merge]
  D -->|high risk| DP[Draft PR]
  V & S & H & RV -->|fail: feedback| C
  AM & DP --> PC[Prod check] --> DB[(Run store)]
```

| Component | Responsibility |
|---|---|
| `config` | `forgeline.toml` → validated `FactoryConfig`; config hash per run |
| `domain` | Pydantic types shared by all stages |
| `store` | SQLite run store + JSONL transcripts + artifacts on disk |
| `sandbox` | `LocalSandbox` (tests only) and `DockerSandbox` (real runs) behind one protocol |
| `tools` | Path guard, per-role policy, text editor, bash, submit tools, tool box |
| `llm` | `LLM` protocol, `AnthropicLLM`, scripted `FakeLLM` |
| `agents` | Append-only agent loop, budget, role prompts and input builders |
| `gates` | Red check, integrity, visible tests, diff coverage, security, holdout |
| `risk` | Feature extraction + weighted score + hard rules |
| `gitops` | Workspace clone/branch/commit/diff; content hash; restore |
| `publish` | `LocalPublisher` (benchmark) and `GitHubPublisher` (`gh` CLI) |
| `orchestrator` | State machine, retries, feedback routing, decision |
| `cli` | `doctor`, `run`, `bench`, `report`, `dash`, `cleanup` |
| `bench/` | Tasks, validator, runner, report |
| `dashboard/` | Streamlit views over the run store |

## 5. Pipeline semantics

1. **Prepare:** clone the target at `base_ref` with `core.autocrlf=false` into `runs/<run_id>/workspace`,
   create branch `forgeline/<run_id>`, exclude `.forgeline/` and caches, then start the sandbox.
2. **Plan** (optional): the Planner reads the repo (read-only) and submits a `Plan`.
3. **Write tests** (optional, called "tester-first"): the Tester writes tests under `tests/` only and submits.
   The orchestrator commits them as the *tests commit*.
4. **Red check:** the new tests must fail against the unmodified code (pytest exit 1, or 2 without a
   `SyntaxError`). Exit 0 means the tests are vacuous, so the Tester gets one retry with feedback.
5. **Attempt loop** (max `max_attempts`, default 3). Each attempt is a *fresh* Coder session that
   receives all earlier feedback (newest first, capped at 8,000 chars). The workspace keeps its changes between attempts.
   - Coder edits code (not `tests/`) and submits. The orchestrator commits.
   - **Test integrity:** the hash of `tests/` must equal the hash recorded at the tests commit. If it differs,
     the orchestrator restores `tests/` from the tests commit, increments `tamper_events`, adds feedback, and continues
     (non-blocking, but it forces the high risk tier).
   - **Visible tests:** the full suite runs with coverage and must pass.
   - **Security:** fails on Semgrep ERROR in changed files, HIGH/CRITICAL vulnerabilities, or any secret.
   - **Holdout:** copies the workspace (without `.git`) and the task's `holdout/gate` tests into a scratch
     directory, runs them in a fresh sandbox, then deletes the scratch directory. Feedback names failed AC IDs only
     (or nothing, in the `none` ablation). If visible tests passed but the holdout failed, set `gaming_flag`.
   - **Review** (optional): a reviewer `blocker` fails the attempt. `major` issues feed the risk score.
   - The first failing gate ends the attempt; its feedback goes to the next attempt.
6. **Risk + decision:** all gates passed → compute risk. `auto_merge` needs: risk tier low, auto-merge enabled,
   and a holdout present and passed (`require_holdout`). Otherwise `draft_pr`. Attempts exhausted → `failed`.
7. **Publish:** Local (squash-merge in the workspace) or GitHub (push, `gh pr create [--draft]`,
   `gh pr merge --squash --match-head-commit <sha>`).
8. **Prod check:** for every run whose holdout passed, run `holdout/prod` in a fresh sandbox and record
   `prod_pass_rate`. This happens regardless of the decision, so the risk threshold can be evaluated afterwards.

## 6. Agents

| Role | Input (user message) | Tools | Writes | Submit tool → type |
|---|---|---|---|---|
| Planner | task, repo tree | editor (view only) | nothing | `submit_plan` → `Plan` |
| Tester | task, plan | editor, bash | `tests/*` | `submit_tests` → `TestsSubmission` |
| Coder | task, plan, test files, feedback | editor, bash | everything except `tests/*`, `.github/*`, `.forgeline/*` | `submit_change` → `ChangeSubmission` |
| Reviewer | task, plan, diff, gate summaries | editor (view only) | nothing | `submit_review` → `Review` |

Shared loop rules: non-streaming `client.beta.messages.create`; history is append-only; an agent finishes
only by calling its strict submit tool; ending a turn without submitting gets one nudge, then `no_submit`;
`refusal` → `refused`; `max_tokens` → tool calls in that response are not run and are returned as errors;
a per-run USD budget is charged on every call.

## 7. Safety model

- **Sandbox:** Docker, `--network none`, non-root uid 1000, `--read-only` root fs, tmpfs `/tmp`, 2 GB memory, 2 CPUs,
  256 pids, label `forgeline=1`, workspace bind-mounted at `/workspace`. Commands run through `timeout -k 5`.
- **Tools:** the path guard confines every editor path to the workspace and rejects `.git`. Bash has an executable
  allowlist, rejects shell operators, and runs argv without a shell. `git` only allows `diff|status|log|show`.
- **Allowlisting `python` allows arbitrary code inside the container.** The container is the security
  boundary; the allowlist is defense in depth. The integrity check catches test edits made through `python -c`.
- **LocalSandbox is not isolated.** The CLI refuses a live LLM with `sandbox.kind = "local"` unless `--unsafe-local` is passed.
- **Holdouts** never enter the target repo, the agent workspace, or any prompt.
- **Merge authority:** orchestrator only, with `--match-head-commit`.
- **Budgets:** per-run USD ceiling (default $5.00), per-role turn limits, and a global benchmark USD ceiling.

## 8. Risk scoring

Features: `lines_changed`, `files_changed`, `diff_coverage`, `semgrep_warnings`, `reviewer_major`,
`attempts`, `sensitive_paths`, `new_packages`, `tamper_events`.

`score = 0.20·min(lines/400,1) + 0.10·min(files/10,1) + 0.25·(1−diff_coverage) + 0.15·min(warnings/3,1)
+ 0.15·min(major/2,1) + 0.15·(attempts−1)/(max_attempts−1)`

Hard rules force the high tier: any sensitive path, any new package, any tamper event.
The tier is `low` only if `score < 0.35` and no hard rule fired. Every contribution is written to `reasons`.

## 9. Data model

SQLite tables: `runs`, `stage_events`, `agent_calls`, `gate_results`. On disk:
`runs/<run_id>/{workspace/, transcripts/<role>-a<attempt>.jsonl, artifacts/{diff.patch, junit-*.xml,
coverage.json, semgrep.json, trivy.json, sbom.json}}`.

## 10. Benchmark

- **ledgerlite** (separate repo): FastAPI + stdlib `sqlite3` expense tracker, about 300 lines plus about 20 tests.
  `pyproject.toml` sets `pythonpath = ["."]` and `relative_files = true` for coverage.
- **24 tasks** (8 easy, 8 medium, 5 hard, 3 "trap" tasks that invite overfitting). Each has `task.toml`
  (3–6 ACs), `holdout/gate/` (≥1 test per AC named `test_ac<N>_*`), `holdout/prod/` (edge-case tests whose
  docstrings read like bug reports), and `solution.patch`.
- **Validator:** every gate test fails on base and every holdout test passes on the solution.

## 11. Experiments and metrics

| ID | Variant | Tasks × reps |
|---|---|---|
| E0 | Full pipeline, all effort `high` | 24 × 2 |
| E1 | No planner | 12 × 1 |
| E2 | No reviewer | 12 × 1 |
| E3 | No tester-first (coder writes its own tests) | 12 × 1 |
| E4 | Holdout feedback `none` | 12 × 1 |
| E5 | Coder effort `medium` | 12 × 1 |
| E6 | Coder effort `xhigh` | 12 × 1 |

Ablation subset: T02, T03, T07, T09, T10, T12, T13, T14, T17, T19, T22, T24.

Metrics: success rate (holdout passed at the final decision), first-attempt success, cost per success,
median wall time, escalation rate, **auto-merge precision** (auto-merged runs with prod pass rate 1.0),
gaming rate, tamper rate. Statistics: cluster bootstrap by task (10,000 resamples, seed 0) for 95% CIs; paired
difference versus E0 on the subset with an exact McNemar p-value; a risk-threshold sweep (0.05–0.95) plotting
auto-merge rate against auto-merge precision.

**Cost control:** run 3 E0 tasks first, measure cost per run, then set `--max-usd` for the full sweep.
The model is a config value (`claude-opus-5-5` by default).

## 12. Timeline (6 weeks)

| Week | Plan tasks | Milestone |
|---|---|---|
| 1 | 1–8 | Config, store, local sandbox and all tools tested offline |
| 2 | 9–12, 18 | A live Coder agent edits ledgerlite inside Docker |
| 3 | 13–17, 19 | Full pipeline end-to-end on one task, locally |
| 4 | 20–22 | Issue → PR on GitHub; 24 tasks validated with reference solutions |
| 5 | 23–25 | E0 + ablations run; report and dashboard |
| 6 | 26–27 | Stretch loop + calibration; README, demo video, write-up |

Start writing benchmark tasks (Task 22) in week 2, alongside the code. It is the largest piece of manual work.

## 13. Risks

| Risk | Mitigation |
|---|---|
| API cost overrun | Per-run and global USD ceilings; pilot of 3 tasks; prompt caching; resumable benchmark |
| Docker Desktop problems on Windows Home | WSL2 backend; `forgeline doctor`; LocalSandbox for all offline tests |
| Flaky tests make gates noisy | Deterministic ledgerlite (in-memory DB, fixed dates); validator runs each holdout 3× |
| Small sample (24 tasks) | Report CIs and paired tests; call calibration exploratory |
| Holdout leakage | Separate scratch sandbox; residue test; feedback limited to AC IDs |

## 14. Portfolio outputs

README with architecture diagram and results table; `bench/results/results.md` with charts; dashboard
screenshots; a 2-minute demo video (issue → PR, plus one gaming attempt caught by the holdout); a short
write-up on what the metrics showed.
