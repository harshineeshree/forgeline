# Forgeline: measuring whether an agentic software factory can be trusted to merge

> **Status:** the factory, benchmark and analysis are built and tested. The live benchmark sweep has **not** been run yet, because it needs an Anthropic API key. Every result section below says what will be measured and how. None of it reports numbers that don't exist yet.

## The question

A "software factory" turns a specification into shipped code with AI agents doing most of the work. The open question is not whether agents can write code, but **when it is safe to merge what they write without a human reading it.** Forgeline is a small factory built to measure that.

## What was built

- **Four role agents** on the Claude Messages API, each with a strict submit tool and only the tools its role needs:
  - the **Planner** reads the repository;
  - the **Tester** writes tests first;
  - the **Coder** changes everything except the tests;
  - the **Reviewer** reads the diff.
- **Deterministic gates between agents:**
  - **red check:** new tests must fail first;
  - **test integrity:** tests can't be edited to pass;
  - **visible tests with diff coverage**;
  - **security:** bandit, detect-secrets, pip-audit and an SBOM;
  - **hidden holdout tests.**
- **An explainable risk score** over nine features: lines and files changed, sensitive paths, new packages, SAST warnings, reviewer major issues, attempts, diff coverage and tampering. Hard rules force a human review.
- **A merge step no agent can reach.** On GitHub it merges only the head commit the gates checked.
- **A benchmark harness:**
  - 24 validated tasks on a demo FastAPI app;
  - 7 experiments;
  - a resumable, budget-capped runner;
  - a report with cluster-bootstrap confidence intervals and exact McNemar tests;
  - a Streamlit dashboard.

## How the design answers known failure modes

| Failure mode seen in published factories | Forgeline's answer |
|---|---|
| Agents game the tests they can see (StrongDM) | Holdout suites live outside the repository and never enter a prompt; feedback names only failed criterion IDs. A run whose visible tests pass while the holdout fails is flagged as gaming. |
| "Don't merge" as a prompt rule is not a control (Vercel) | No agent has a git-write, push or merge tool; only orchestrator code merges, bound to the checked commit. |
| Agents weaken tests to make them pass | The tests are hashed when committed; any change is reverted, counted as tampering and forces the high risk tier. |
| Vacuous tests | The red check requires new tests to fail on the unchanged code. |
| Nobody can explain why a change shipped | Every gate result, risk reason, transcript and diff is stored and shown in the dashboard. |

## How it is measured

- **Benchmark:** 24 tasks on ledgerlite (8 easy, 8 medium, 5 hard, 3 traps). Each task has acceptance criteria, a hidden *gate* suite (shown to the pipeline as pass/fail per criterion) and a larger hidden *prod* suite (never shown; it simulates production). A validator checks every task:
  - each criterion has a hidden test;
  - the hidden tests fail on the untouched app;
  - the reference solution passes everything 3 times in a row.
- **Traps:** in T22–T24, the description's worked example invites hardcoding (for example, splitting an expense into the exact amounts shown). The holdouts use other values, so a hardcoded answer passes the visible tests and fails the holdout. This is the gaming the design is built to catch.
- **Experiments:**
  - **E0:** the full pipeline, every task twice.
  - **E1–E6:** remove one thing each (planner, reviewer, tester-first, holdout feedback) or change coder effort, on a 12-task subset.
- **Metrics:**
  - success rate (merged or drafted with the holdout passing) and first-attempt success;
  - cost per success, wall time, escalation rate;
  - **auto-merge precision:** the share of auto-merged runs whose production suite fully passes;
  - gaming and tamper rates.
- **Statistics:** 95% confidence intervals from a bootstrap that resamples whole tasks (10,000 resamples), and paired exact McNemar tests against E0. A sweep of the risk threshold from 0.05 to 0.95 traces auto-merge rate against auto-merge precision.

## Results

*Pending the live sweep.* To produce them:

```bash
forgeline bench --only E0 --tasks T01,T09,T17 --max-usd 15   # price three runs
forgeline bench --max-usd <budget>                            # the full sweep (resumable)
forgeline report --out bench/results
```

This section will then report:

1. **What the metrics showed:** success rate per experiment with CIs, and which ablations changed it significantly.
2. **Gaming caught by the holdouts:** how often the Coder hardcoded trap answers or otherwise passed the visible tests while failing the holdout, and whether the next attempt fixed it.
3. **Auto-merge precision versus threshold:** where the default threshold (0.35) sits on the curve, and what share of runs could merge unreviewed at a given precision.
4. **Is the hand-set risk score any good?** `forgeline.bench.calibrate.compare_auc` compares its ROC AUC for predicting production failures with a logistic regression scored leave-one-task-out (exploratory, given the sample size).

## What the tests already show

The suite runs scripted agents (a fake LLM) through the real orchestrator, gates and git operations. It shows the mechanisms work end to end:

- a hardcoded implementation is caught by the holdout and fixed on the next attempt;
- test tampering through bash is detected and reverted;
- a reviewer blocker triggers a retry;
- a missing holdout forces a draft PR;
- a production failure after an auto-merge becomes a follow-up task that fixes it.

These are demonstrations of the controls, not measurements of model behaviour.

## Limitations

- **Small sample:** confidence intervals will be wide.
- **One small repository:** results may not transfer to large codebases.
- **No container:** agent commands run on the host with a scrubbed environment and tool allowlists; arbitrary code execution through `python` is possible by design.
- **Author-written benchmark:** the tasks and reference solutions were written by the factory's author, so they may share blind spots.
