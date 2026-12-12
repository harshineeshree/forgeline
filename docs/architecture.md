# Forgeline architecture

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
  PC -.->|incident loop, optional| O
```

The design spec ([docs/superpowers/specs/2026-12-08-forgeline-design.md](superpowers/specs/2026-12-08-forgeline-design.md)) has the full reasoning. This page describes the code as built. It departs from the spec in one way: there is no Docker sandbox. Agent commands run as host processes with a scrubbed environment, and the security gate uses pip-installable scanners in place of Semgrep, Trivy and Syft.

## Components

| Module | Responsibility |
|---|---|
| `config` | `forgeline.toml` → validated `FactoryConfig`; per-run `--set` overrides; config hash per run |
| `domain` | Pydantic types shared by every stage (tasks, gate results, risk, run outcomes) |
| `store` | SQLite run store: runs, stage events, agent calls, gate results |
| `sandbox` | `LocalSandbox`: runs commands in the workspace with an environment allowlist and timeouts |
| `tools` | Path guard, per-role tool policy, text editor, bash allowlist, strict submit tools |
| `llm` | `LLM` protocol, `AnthropicLLM` (Claude Messages API), scripted `FakeLLM` for tests |
| `agents` | Append-only agent loop with budgets and turn limits; role prompts and input builders; JSONL transcripts |
| `gates` | Red check, test integrity, visible tests, diff coverage, security, holdout and prod check |
| `risk` | Feature extraction, weighted score, hard rules (sensitive paths, new packages, tampering) |
| `gitops` | Workspace clone, branch, commit, diff, content hash and restore |
| `publish` / `intake` | `LocalPublisher` (squash-merge in the workspace) and `GitHubPublisher` (`gh` CLI); GitHub issue → task |
| `incidents` | Failed prod tests → one follow-up task (stretch) |
| `orchestrator` | The state machine: stages, attempts, feedback routing, decision, publish, prod check |
| `cli` | `doctor`, `run`, `bench`, `report`, `dash` |
| `bench` | Task validator, resumable budget-capped runner, metrics and report, risk calibration (stretch) |
| `dashboard` | Streamlit views: runs, one run in detail, experiments |

## Where each decision is made

| Decision | Made by | Never by |
|---|---|---|
| Which files an agent may touch | `tools` policy per role | the agent's prompt |
| Whether tests are meaningful | red check (they must fail first) | the Tester |
| Whether the change works | visible tests, then hidden holdout tests | the Coder or the Reviewer |
| Whether it ships | `risk` + `orchestrator._decide` | any agent |
| What gets merged | `publish`, bound to the checked head commit | any agent (no git-write tool exists) |

## Data on disk

```
runs/
  forgeline.db                  SQLite run store
  <run_id>/
    workspace/                  the clone the agents worked in
    transcripts/<role>-a<n>.jsonl   every model turn and tool result
    artifacts/diff.patch, pr.md, security-a<n>/   gate artifacts
    scratch/                    holdout copies (deleted after each run)
```
