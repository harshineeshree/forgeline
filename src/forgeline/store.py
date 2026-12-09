"""SQLite run store: one row per run, plus stage, agent-call and gate logs."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from forgeline.domain import GateResult, RunOutcome, Usage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    experiment TEXT NOT NULL,
    rep INTEGER NOT NULL,
    config_hash TEXT,
    parent_run_id TEXT,
    started_at TEXT,
    finished_at TEXT,
    status TEXT,
    decision TEXT,
    attempts INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_write_tokens INTEGER,
    cost_usd REAL,
    wall_time_s REAL,
    risk_score REAL,
    risk_tier TEXT,
    risk_json TEXT,
    pr_url TEXT,
    holdout_passed INTEGER,
    first_attempt_holdout_passed INTEGER,
    gaming_flag INTEGER,
    tamper_events INTEGER,
    prod_pass_rate REAL
);
CREATE TABLE IF NOT EXISTS stage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    status TEXT NOT NULL,
    at TEXT NOT NULL,
    detail_json TEXT
);
CREATE TABLE IF NOT EXISTS agent_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    role TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_write_tokens INTEGER,
    cost_usd REAL,
    stop_reason TEXT,
    latency_ms INTEGER,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gate_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    gate TEXT NOT NULL,
    passed INTEGER NOT NULL,
    summary TEXT,
    feedback TEXT,
    data_json TEXT,
    at TEXT NOT NULL
);
"""

_OUTCOME_COLUMNS = (
    "task_id", "experiment", "rep", "parent_run_id", "finished_at", "status", "decision", "attempts",
    "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd", "wall_time_s",
    "risk_score", "risk_tier", "risk_json", "pr_url", "holdout_passed", "first_attempt_holdout_passed",
    "gaming_flag", "tamper_events", "prod_pass_rate",
)  # fmt: skip


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _bool(value: bool | None) -> int | None:
    return None if value is None else int(value)


class RunStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def start_run(
        self, run_id: str, task_id: str, experiment: str, rep: int, config_hash: str, parent_run_id: str | None = None
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO runs (run_id, task_id, experiment, rep, config_hash, parent_run_id, started_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'running')",
                (run_id, task_id, experiment, rep, config_hash, parent_run_id, _now()),
            )

    def log_stage(self, run_id: str, stage: str, attempt: int, status: str, detail: dict | None = None) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO stage_events (run_id, stage, attempt, status, at, detail_json) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, stage, attempt, status, _now(), json.dumps(detail or {}, default=str)),
            )

    def log_agent_call(
        self,
        run_id: str,
        role: str,
        attempt: int,
        turn: int,
        model: str,
        usage: Usage,
        stop_reason: str,
        latency_ms: int,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO agent_calls (run_id, role, attempt, turn, model, input_tokens, output_tokens, "
                "cache_read_tokens, cache_write_tokens, cost_usd, stop_reason, latency_ms, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, role, attempt, turn, model, usage.input_tokens, usage.output_tokens,
                    usage.cache_read_tokens, usage.cache_write_tokens, usage.cost_usd, stop_reason, latency_ms, _now(),
                ),
            )  # fmt: skip

    def log_gate(self, run_id: str, attempt: int, result: GateResult) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO gate_results (run_id, attempt, gate, passed, summary, feedback, data_json, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, attempt, result.gate, int(result.passed), result.summary, result.feedback,
                    json.dumps(result.data, default=str), _now(),
                ),
            )  # fmt: skip

    def finish_run(self, outcome: RunOutcome) -> None:
        risk = outcome.risk
        values: dict[str, Any] = {
            "task_id": outcome.task_id,
            "experiment": outcome.experiment,
            "rep": outcome.rep,
            "parent_run_id": outcome.parent_run_id,
            "finished_at": _now(),
            "status": outcome.status,
            "decision": outcome.decision,
            "attempts": outcome.attempts,
            "input_tokens": outcome.usage.input_tokens,
            "output_tokens": outcome.usage.output_tokens,
            "cache_read_tokens": outcome.usage.cache_read_tokens,
            "cache_write_tokens": outcome.usage.cache_write_tokens,
            "cost_usd": outcome.usage.cost_usd,
            "wall_time_s": outcome.wall_time_s,
            "risk_score": risk.score if risk else None,
            "risk_tier": risk.tier if risk else None,
            "risk_json": risk.model_dump_json() if risk else None,
            "pr_url": outcome.pr_url,
            "holdout_passed": _bool(outcome.holdout_passed),
            "first_attempt_holdout_passed": _bool(outcome.first_attempt_holdout_passed),
            "gaming_flag": int(outcome.gaming_flag),
            "tamper_events": outcome.tamper_events,
            "prod_pass_rate": outcome.prod_pass_rate,
        }
        columns = ", ".join(("run_id", *_OUTCOME_COLUMNS))
        marks = ", ".join("?" for _ in range(len(_OUTCOME_COLUMNS) + 1))
        updates = ", ".join(f"{c} = excluded.{c}" for c in _OUTCOME_COLUMNS)
        with self._connect() as con:
            con.execute(
                f"INSERT INTO runs ({columns}) VALUES ({marks}) ON CONFLICT(run_id) DO UPDATE SET {updates}",
                (outcome.run_id, *(values[c] for c in _OUTCOME_COLUMNS)),
            )

    def completed_keys(self, experiment: str) -> set[tuple[str, int]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT task_id, rep FROM runs WHERE experiment = ? AND finished_at IS NOT NULL", (experiment,)
            ).fetchall()
        return {(r["task_id"], r["rep"]) for r in rows}

    def runs(self, experiment: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM runs", ()
        if experiment is not None:
            sql, args = sql + " WHERE experiment = ?", (experiment,)
        with self._connect() as con:
            return [dict(r) for r in con.execute(sql + " ORDER BY rowid", args).fetchall()]

    def _rows(self, table: str, run_id: str, json_column: str, key: str) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(f"SELECT * FROM {table} WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d[key] = json.loads(d.pop(json_column) or "{}")
            out.append(d)
        return out

    def stage_events(self, run_id: str) -> list[dict]:
        return self._rows("stage_events", run_id, "detail_json", "detail")

    def agent_calls(self, run_id: str) -> list[dict]:
        with self._connect() as con:
            return [
                dict(r)
                for r in con.execute("SELECT * FROM agent_calls WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
            ]

    def gate_results(self, run_id: str) -> list[dict]:
        return self._rows("gate_results", run_id, "data_json", "data")
