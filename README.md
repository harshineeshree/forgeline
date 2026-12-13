# Forgeline

**A small agentic software factory: a task with acceptance criteria goes in; a tested, security-scanned, risk-scored pull request comes out, or a clear reason why not.**

> **Demo video:** not recorded yet. It needs a live run with a model API key.

## Architecture

```mermaid
flowchart LR
  I[Task / GitHub issue] --> O{{Orchestrator}}
  O --> P[Planner agent]
  P --> T[Tester agent]
  T --> R[Red check]
  R --> C[Coder agent]
  C --> TI[Test integrity]
  TI --> V[Visible tests + coverage]
  V --> S[Security: bandit / detect-secrets / pip-audit + SBOM]
  S --> H[Holdout gate<br/>scratch copy, hidden tests]
  H --> RV[Reviewer agent]
  RV --> K[Risk score]
  K --> D{Decision}
  D -->|low risk| AM[Auto-merge]
  D -->|high risk| DP[Draft PR]
  V & S & H & RV -->|fail: feedback| C
  AM & DP --> PC[Prod check] --> DB[(Run store)]
```

Four LLM agents (Planner, Tester, Coder, Reviewer), running on Gemini or Claude, do the work. Plain Python code decides what ships: deterministic gates, an explainable risk score, and a merge step that no agent can reach. More detail is in [docs/architecture.md](docs/architecture.md).

## How a run works

1. **Prepare:** clone the target repository at its base branch into `runs/<run_id>/workspace` and create the branch `forgeline/<run_id>`.
2. **Plan** (optional): the Planner reads the repository (read-only) and submits a step-by-step plan.
3. **Write tests** (optional, "tester-first"): the Tester writes tests for every acceptance criterion under `tests/` only. The orchestrator commits them.
4. **Red check:** the new tests must fail on the unchanged code. Tests that already pass test nothing, so the Tester gets one retry.
5. **Attempt loop** (up to 3 attempts, each a fresh Coder session that sees all earlier feedback):
   - The Coder changes the code (never `tests/`), and the orchestrator commits.
   - **Test integrity:** if `tests/` changed, it is restored and the run is marked as tampered (forcing the high risk tier).
   - **Visible tests + diff coverage** must pass.
   - **Security:** bandit (code), detect-secrets (secrets) and pip-audit (known-vulnerable dependencies) on the changed files; new dependencies must be pinned.
   - **Holdout:** hidden tests, which live outside the repository, run against a scratch copy of the workspace. Feedback names only the failed acceptance-criterion IDs.
   - **Review** (optional): a blocker fails the attempt; major issues raise the risk score.
6. **Risk + decision:** a low-risk change whose hidden tests passed is auto-merged; anything else becomes a draft PR for a human; running out of attempts ends the run as failed.
7. **Publish:** squash-merge locally (benchmark) or, through the `gh` CLI, open a PR and merge only the exact commit the gates checked (`--match-head-commit`).
8. **Prod check:** a larger hidden "production" suite runs after every run whose holdout passed, so the risk threshold can be judged afterwards. With `pipeline.incident_loop` on, its failures become one follow-up task.

## Safety model

Forgeline runs agent commands **on your machine, without a container**, as your user. The guards are:

- **Clean environment:** agent commands get only an allowlist of environment variables, so API keys and tokens set in your environment are not passed to them.
- **Least-privilege tools:** editor paths are confined to the workspace (never `.git`); bash takes an executable allowlist, runs argv without a shell and rejects shell operators; `git` allows only `diff`, `status`, `log` and `show`. Every command has a timeout.
- **No merge authority for agents:** no agent has a git-write, push or merge tool. Only orchestrator code merges, and on GitHub only the head commit the gates checked.
- **Hidden tests stay hidden and can't be switched off:** holdout suites never enter the target repository, the agent workspace or any prompt. They run with isolated pytest (`python -I`, a Forgeline-written config, conftest files only from the suite), so nothing the agent writes (a `conftest.py`, pytest settings, a planted `pytest.py`) can change their result, and a skipped hidden test counts as a failure.
- **Only the base branch is cloned:** other branches and tags of the target stay unreadable to agents.
- **Scanners can't be switched off by the code they scan:** they run in isolated mode (`python -I`) so a planted module cannot replace them, and they ignore `# nosec` and allowlist comments.
- **Budgets:** a USD ceiling per run (default $5), turn limits per role, and a required `--max-usd` for benchmark sweeps.

Because `python` is on the allowlist, an agent can run arbitrary code with your permissions, including reading any file your user can read, such as the `gh` CLI's stored token or a git credential store. Run Forgeline on a machine or account where that is acceptable.

## Results

The benchmark is 24 tasks on the demo app [ledgerlite](https://github.com/harshineeshree/ledgerlite) (8 easy, 8 medium, 5 hard and 3 traps whose description invites hardcoding), each with hidden gate and production suites and a validated reference solution. Seven experiments (E0–E6) cover the full pipeline and one-change ablations. The metrics are success rate with task-level bootstrap confidence intervals, paired McNemar tests against E0, and auto-merge precision across risk thresholds.

**No results yet:** the sweep needs a model API key. After `forgeline bench` and `forgeline report`, the results table and the threshold chart are written to `bench/results/results.md`.

## Quickstart

**Prerequisites:** Python 3.12+, git, a Gemini API key (or an Anthropic one), and the `gh` CLI (signed in) for GitHub issue runs.

```bash
git clone https://github.com/harshineeshree/forgeline.git
cd forgeline
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev,bench]"
echo "GEMINI_API_KEY=..." > .env    # gitignored; exporting GEMINI_API_KEY works too
forgeline doctor                    # checks python, config, scanners, git, gh and the model API
```

**Choosing the model:** `model` in `forgeline.toml` picks the provider. A `gemini-*` model calls the Gemini API;
anything else calls Claude (set `ANTHROPIC_API_KEY`). The default here is `gemini-3.5-flash-lite`, the cheapest;
`gemini-3.8-flash` and `gemini-3.1-pro-preview` are stronger, and Pro has no free-tier quota. The Gemini key is read from
the environment or `.env` and never exported, so commands the agents run cannot see it.

Point `[target] repo_url` in `forgeline.toml` at your copy of ledgerlite (or pass `--repo-url` on each command), then:

```bash
forgeline run --task bench/tasks/T01-note-field                        # one benchmark task
forgeline run --issue 12 --repo you/ledgerlite                         # a GitHub issue, end to end
forgeline bench --only E0 --tasks T01,T09,T17 --max-usd 15             # price a few runs first
forgeline report --out bench/results                                   # metrics, CIs and charts
forgeline dash                                                         # Streamlit dashboard
```

Every config value can be overridden per run, for example `--set pipeline.planner=false`.

## Project layout

```
src/forgeline/
  orchestrator.py   state machine: stages, retries, feedback routing, decision
  agents/           agent loop, budgets, role prompts
  tools/            path guard, per-role tool policy, editor, bash, submit tools
  gates/            red check, test integrity, visible tests, coverage, security, holdout
  risk.py           risk features, weighted score, hard rules
  sandbox/          local sandbox: scrubbed environment, timeouts
  gitops.py         workspace clone, branch, commit, diff
  publish.py        local and GitHub publishers; intake.py turns issues into tasks
  incidents.py      prod failures -> follow-up task (stretch)
  store.py          SQLite run store
  bench/            task validator, benchmark runner, report, risk calibration (stretch)
  dashboard/        Streamlit app
  cli.py            doctor, run, bench, report, dash
bench/tasks/        24 tasks: task.toml, hidden gate/prod suites, reference solution.patch
bench/experiments.toml   E0-E6
tests/              unit and integration tests (scripted fake LLM; live tests are opt-in)
```

## Limitations

- **Small sample:** 24 tasks, two repetitions for E0 and one for each ablation. Confidence intervals will be wide.
- **One repository:** every task targets ledgerlite, a small FastAPI + SQLite app, so results say little about large codebases.
- **Model cost:** every run calls a frontier model several times, and a full sweep costs real money; that is why `--max-usd` is required.
- **No container isolation:** agent commands run as host processes (see the safety model).
- **Author-written benchmark:** the tasks and reference solutions were written alongside the factory, so they may share its author's blind spots.

## Research behind the design

- StrongDM's software factory, where agents gamed visible tests: [factory.strongdm.ai](https://factory.strongdm.ai/), [StrongDM blog](https://www.strongdm.com/blog/the-strongdm-software-factory-building-software-with-ai), [Simon Willison's notes](https://simonwillison.net/2026/Feb/7/software-factory)
- Vercel's risk-tiered auto-merge, with merge authority outside the agents: [58% of PRs merge without human review](https://vercel.com/blog/58-percent-of-prs-in-our-largest-monorepo-merge-without-human-review), [Vercel software factory docs](https://vercel.com/docs/agent-resources/software-factory)
- A shared context layer plus a control plane: [Dispatches from O'Reilly: inside a software factory](https://stackoverflow.blog/2026/11/20/dispatches-from-o-reilly-inside-a-software-factory/)
- Comprehension debt and trust: [Stanford CodeX](https://law.stanford.edu/?p=557739)
- DevSecOps software factories (SBOMs, scanning): [Defense One on DoD software factories](https://defenseone.com/defense-systems/2021/10/how-devsecops-software-factories-are-closing-the-delivery-gap-for-dod/195241)
- Role-based multi-agent software development: [MetaGPT](https://arxiv.org/abs/2308.00352)
