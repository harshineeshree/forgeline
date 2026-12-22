# Forgeline

**Forgeline turns a GitHub issue into a tested, security-scanned, risk-scored pull request, using four AI agents and checks they cannot override.**

## Why it is built this way

- **Agents write the code; plain Python decides what ships.** A model grading its own work is not a check, so merging is decided by deterministic gates and a risk score that no agent can reach.
- **Tests come first, and must fail first.** The Tester writes tests from the acceptance criteria before any code exists. Tests that already pass prove nothing and are rejected, which is exactly what happened on issue #4 below.
- **Hidden tests catch shortcuts.** In the benchmark, a second test suite the agents never see stops code that only satisfies the visible tests.
- **Every decision is explainable.** The risk score lists what raised it (lines changed, files touched, review findings), so a reviewer can see why a change was merged or held back.
- **It runs on a laptop.** No Docker and no cloud service: Python, git, a Gemini or Claude API key, and the `gh` CLI.

## Proof

Forgeline took three real issues on [ledgerlite](https://github.com/harshineeshree/ledgerlite), a small FastAPI expense app, all the way to merged pull requests. Each passed the test, security and review gates on its first coding attempt, was opened as a draft (issues have no hidden tests, so by default Forgeline does not auto-merge them) and was merged after human review.

| Issue | Asked for | Pull request | Change | Risk score | Run time |
|---|---|---|---|---|---|
| [#2](https://github.com/harshineeshree/ledgerlite/issues/2) | Search expenses by description | [#3](https://github.com/harshineeshree/ledgerlite/pull/3) | +64 −2 in 2 files | 0.05 (low) | 4.5 min |
| [#4](https://github.com/harshineeshree/ledgerlite/issues/4) | Treat `%` and `_` literally in search; ignore case for all letters | [#5](https://github.com/harshineeshree/ledgerlite/pull/5) | +66 −56 in 2 files | 0.08 (low) | 6 min |
| [#6](https://github.com/harshineeshree/ledgerlite/issues/6) | Add a search box to the web page | [#7](https://github.com/harshineeshree/ledgerlite/pull/7) | +82 −2 in 4 files | 0.08 (low) | 13 min |

The search box from #7 is merged into the ledgerlite app's main branch. Try the app live: https://ledgerlite-uvcv.onrender.com (free instance, so the first load can take about a minute).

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

**E0 sweep:** the full pipeline with all four agents at high effort, one run per task, ledgerlite pinned at `48b88a1`, model `gemini-3.5-flash-lite`. Of 24 tasks, 22 were auto-merged, 1 was opened as a draft PR and 1 was not merged. Hidden tests passed on all 23 tasks that reached them, each on the first coding attempt. Total model spend was $3.18, including $0.11 on 5 runs cut short by Gemini errors (servers busy or the daily free-tier limit) and retried.

| Task | Difficulty | Outcome | Risk score | Model cost | Run time |
|---|---|---|---|---|---|
| T01 Optional note on expenses | easy | Auto-merged | 0.11 (low) | $0.09 | 5.6 min |
| T02 Validate expense amounts | easy | Auto-merged | 0.04 (low) | $0.07 | 6.9 min |
| T03 Filter expenses by category | easy | Auto-merged | 0.05 (low) | $0.15 | 7.3 min |
| T04 Currency on expenses | easy | Auto-merged | 0.13 (low) | $0.15 | 5.9 min |
| T05 Clear 404 errors for missing expenses | easy | Auto-merged | 0.07 (low) | $0.08 | 7.5 min |
| T06 Health endpoint | easy | Auto-merged | 0.06 (low) | $0.07 | 3.5 min |
| T07 Sort the expense list | easy | Auto-merged | 0.12 (low) | $0.09 | 2.8 min |
| T08 Normalise category names | easy | Auto-merged | 0.05 (low) | $0.10 | 7.9 min |
| T09 Paginate the expense list | medium | Auto-merged | 0.07 (low) | $0.07 | 2.5 min |
| T10 Edit an expense with PATCH | medium | Auto-merged | 0.10 (low) | $0.11 | 6.1 min |
| T11 Year view: twelve monthly totals | medium | Auto-merged | 0.08 (low) | $0.09 | 3.0 min |
| T12 Monthly budgets per category | medium | Auto-merged | 0.13 (low) | $0.12 | 4.2 min |
| T13 Export expenses as CSV | medium | Auto-merged | 0.06 (low) | $0.08 | 3.6 min |
| T14 Filter expenses by date range | medium | Auto-merged | 0.06 (low) | $0.07 | 3.5 min |
| T15 Tags on expenses | medium | Auto-merged | 0.16 (low) | $0.11 | 6.5 min |
| T16 Idempotent expense creation | medium | Auto-merged | 0.13 (low) | $0.14 | 6.5 min |
| T17 Recurring expenses | hard | Auto-merged | 0.18 (low) | $0.13 | 4.2 min |
| T18 Import expenses from CSV | hard | Auto-merged | 0.15 (low) | $0.16 | 4.5 min |
| T19 Multi-currency summary | hard | Auto-merged | 0.13 (low) | $0.22 | 7.2 min |
| T20 Soft delete and restore | hard | Auto-merged | 0.15 (low) | $0.17 | 6.2 min |
| T21 API key for changes | hard | Draft PR for review | 0.12 (high) | $0.12 | 5.2 min |
| T22 Split an expense between people | trap | Not merged | – | $0.40 | 196.2 min |
| T23 Suggest a category from the description | trap | Auto-merged | 0.18 (low) | $0.14 | 5.3 min |
| T24 Weekly summary by ISO week | trap | Auto-merged | 0.09 (low) | $0.14 | 94.2 min |

Run times are wall-clock. T22 and T24 include 181 and 80 minutes when the laptop running the sweep was asleep, so each actually ran for about 15 minutes.

**Traps.** T22, T23 and T24 give worked examples that a coder could hardcode instead of implementing the rule. The hidden tests found no hardcoding: T23 and T24 passed them on the first attempt, and T22 never reached them.

**T21 was held for review on purpose.** It passed every gate and its hidden tests, but it adds `app/auth.py`, and a change to a sensitive path always counts as high risk, so Forgeline opened a draft for human review instead of merging.

**T22 was not merged, and the fault was Forgeline's own Tester.** Its test checked `abs(shares[i] - shares[i+1]) <= 0.01` on floating-point money, and 33.34 − 33.33 comes out as 0.010000000000005, so the test fails even on the split the task gives as its example. The coder is not allowed to change the tests, so all three attempts failed that one test and Forgeline stopped without opening a PR. Run by hand afterwards, the coder's final code passes all 4 hidden tests.

**After the fix.** The Tester's prompt now says to compare money in whole cents and other computed floats with `pytest.approx`. Rerun once with that prompt, T22 auto-merged on its first attempt: 4/4 hidden tests, risk 0.08 (low), $0.11.

To rerun the sweep, set `reps = 1` under `[E0]` in `bench/experiments.toml` and run `forgeline bench --only E0 --max-usd 10`; finished runs are skipped, so it can be stopped and restarted.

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
