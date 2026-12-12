"""Forgeline dashboard: every run, one run in detail, and experiment results.

Started by ``forgeline dash``. Reads the run store at $FORGELINE_DB and run artifacts (transcripts, diffs)
under $FORGELINE_RUNS; either falls back to the config's path.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from forgeline.bench.report import SWEEP_THRESHOLDS, load_frame, paired_vs_baseline, summarize, threshold_sweep
from forgeline.config import load_config
from forgeline.store import RunStore

RESULT_CHARS = 2000
# dataviz reference palette, slots 1-2, each pair validated against its own surface (light / dark mode)
THEMES = {
    "light": {"series": ("#257de0", "#f47230"), "ink": "#191919", "surface": "#ffffff"},
    "dark": {"series": ("#338ced", "#e76624"), "ink": "#efefef", "surface": "#0e1117"},
}
TABLE_COLUMNS = [
    "run_id", "task_id", "experiment", "rep", "status", "decision", "attempts", "cost_usd", "wall_time_s",
    "risk_score", "holdout_passed", "prod_pass_rate", "pr_url", "started_at",
]  # fmt: skip


def store_paths() -> tuple[Path, Path]:
    db, runs = os.environ.get("FORGELINE_DB"), os.environ.get("FORGELINE_RUNS")
    if not (db and runs):
        cfg = load_config(Path("forgeline.toml") if Path("forgeline.toml").is_file() else None)
        db, runs = db or str(cfg.db_path), runs or str(cfg.runs_dir)
    return Path(db), Path(runs)


def theme() -> dict:
    kind = getattr(getattr(st.context, "theme", None), "type", None)
    return THEMES["dark" if kind == "dark" else "light"]


def truncate(text: str, limit: int = RESULT_CHARS) -> str:
    return text if len(text) <= limit else f"{text[:limit]}\n… ({len(text) - limit} more characters)"


def _money(x: object) -> str:
    return "—" if pd.isna(x) else f"${float(x):,.2f}"


# --------------------------------------------------------------------------- Runs


def runs_page(done: pd.DataFrame, runs: pd.DataFrame) -> None:
    kpi = st.columns(4)
    kpi[0].metric("Runs", f"{len(done)}")
    kpi[1].metric("Success rate", f"{done.success.mean():.0%}" if len(done) else "—")
    kpi[2].metric("Total cost", _money(done.cost_usd.sum()))
    kpi[3].metric("Auto-merges", f"{int((done.decision == 'auto_merge').sum())}")
    if running := int(runs.finished_at.isna().sum()):
        st.caption(f"{running} run(s) still running or interrupted")

    filters = st.columns(3)
    exps = filters[0].multiselect("Experiment", sorted(runs.experiment.dropna().unique()))
    decisions = filters[1].multiselect("Decision", sorted(runs.decision.dropna().unique()))
    task = filters[2].text_input("Task id contains")
    view = runs
    if exps:
        view = view[view.experiment.isin(exps)]
    if decisions:
        view = view[view.decision.isin(decisions)]
    if task:
        view = view[view.task_id.str.contains(task, case=False, regex=False)]
    st.dataframe(
        view[TABLE_COLUMNS],
        hide_index=True,
        width="stretch",
        column_config={
            "cost_usd": st.column_config.NumberColumn("cost", format="$%.2f"),
            "wall_time_s": st.column_config.NumberColumn("wall time", format="%.0f s"),
            "risk_score": st.column_config.NumberColumn("risk", format="%.2f"),
            "prod_pass_rate": st.column_config.NumberColumn("prod pass", format="%.2f"),
        },
    )


# --------------------------------------------------------------------------- Run detail


def _transcript(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "content" in event:
            st.markdown(
                f"**Turn {event.get('turn')}** · {event.get('role', '')} · stop: {event.get('stop_reason', '')}"
            )
            for block in event["content"]:
                kind = block.get("type")
                if kind == "text":
                    st.markdown(block.get("text", ""))
                elif kind == "tool_use":
                    st.markdown(f"Tool call `{block.get('name')}`")
                    st.json(block.get("input", {}), expanded=False)
                elif kind == "thinking":
                    st.caption("Thinking block (not shown)")
        for result in event.get("tool_results", []):
            content = result.get("content", "")
            if isinstance(content, list):
                content = "\n".join(str(part.get("text", part)) for part in content)
            st.caption("Tool result (error)" if result.get("is_error") else "Tool result")
            st.code(truncate(str(content)), language="text")


def detail_page(store: RunStore, runs: pd.DataFrame, runs_dir: Path) -> None:
    labels = {
        r.run_id: f"{r.task_id} · {r.experiment} rep {r.rep} · {r.status} · {r.run_id}" for r in runs.itertuples()
    }
    run_id = st.selectbox("Run", list(labels), format_func=labels.get)
    row = runs.set_index("run_id").loc[run_id]
    st.subheader(f"{row.task_id} · {row.experiment} rep {row.rep}")
    st.caption(
        f"status {row.status} · decision {row.decision} · attempts {row.attempts} · cost {_money(row.cost_usd)}"
        + (f" · {row.pr_url}" if isinstance(row.pr_url, str) else "")
    )

    st.markdown("#### Stages")
    stages = pd.DataFrame(store.stage_events(run_id))
    if stages.empty:
        st.caption("No stage events")
    else:
        st.dataframe(stages[["at", "stage", "attempt", "status"]], hide_index=True, width="stretch")

    st.markdown("#### Agent calls by role")
    calls = pd.DataFrame(store.agent_calls(run_id))
    if calls.empty:
        st.caption("No agent calls")
    else:
        by_role = calls.groupby("role", sort=False).agg(
            turns=("turn", "count"),
            input_tokens=("input_tokens", "sum"),
            output_tokens=("output_tokens", "sum"),
            cache_read_tokens=("cache_read_tokens", "sum"),
            cost_usd=("cost_usd", "sum"),
        )
        st.dataframe(
            by_role, width="stretch", column_config={"cost_usd": st.column_config.NumberColumn(format="$%.3f")}
        )

    st.markdown("#### Gates")
    gates = store.gate_results(run_id)
    if not gates:
        st.caption("No gate results")
    for g in gates:
        status = "✅ PASS" if g["passed"] else "❌ FAIL"
        with st.expander(f"{status} · attempt {g['attempt']} · {g['gate']} — {g['summary']}"):
            if g["feedback"]:
                st.code(g["feedback"], language="text")
            else:
                st.caption("No feedback")
            if g["data"]:
                st.json(g["data"], expanded=False)

    st.markdown("#### Risk")
    if isinstance(row.risk_json, str):
        risk = json.loads(row.risk_json)
        st.markdown(f"Score **{risk['score']:.2f}** · tier **{risk['tier']}**")
        for reason in risk.get("reasons", []):
            st.markdown(f"- {reason}")
    else:
        st.caption("No risk assessment (the run stopped before scoring)")

    st.markdown("#### Transcript")
    files = sorted((runs_dir / run_id / "transcripts").glob("*.jsonl"))
    if files:
        chosen = st.selectbox("Agent and attempt", files, format_func=lambda p: p.stem)
        _transcript(chosen)
    else:
        st.caption("No transcripts")

    st.markdown("#### Diff")
    diff = runs_dir / run_id / "artifacts" / "diff.patch"
    if diff.is_file() and diff.stat().st_size:
        st.code(diff.read_text(encoding="utf-8"), language="diff")
    else:
        st.caption("No diff")


# --------------------------------------------------------------------------- Experiments


def _success_chart(summary: pd.DataFrame, t: dict) -> alt.Chart:
    data = summary.reset_index()
    data["label_x"] = data[["success_rate", "success_ci_high"]].max(axis=1)
    data["label"] = data.success_rate.map(lambda v: f"{v:.0%}")
    y = alt.Y("experiment:N", sort=None, title=None)
    tooltip = [
        alt.Tooltip("experiment:N"),
        alt.Tooltip("n:Q", title="runs"),
        alt.Tooltip("success_rate:Q", format=".0%", title="success"),
        alt.Tooltip("success_ci_low:Q", format=".0%", title="95% CI low"),
        alt.Tooltip("success_ci_high:Q", format=".0%", title="95% CI high"),
    ]
    x = alt.X("success_rate:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%"), title="Success rate")
    bars = alt.Chart(data).mark_bar(size=18, cornerRadiusEnd=4, color=t["series"][0]).encode(x=x, y=y, tooltip=tooltip)
    ci = (
        alt.Chart(data)
        .mark_rule(strokeWidth=1.5, color=t["ink"])
        .encode(x="success_ci_low:Q", x2="success_ci_high:Q", y=y)
    )
    text = alt.Chart(data).mark_text(align="left", dx=6, color=t["ink"]).encode(x="label_x:Q", y=y, text="label:N")
    return (bars + ci + text).properties(title="Success rate by experiment (line: 95% CI)")


def _sweep_chart(sweep: pd.DataFrame, t: dict) -> alt.Chart:
    long = sweep.rename(columns={"auto_rate": "Auto-merge rate", "precision": "Precision"}).melt(
        "threshold", var_name="metric", value_name="value"
    )
    color = alt.Color("metric:N", scale=alt.Scale(domain=["Auto-merge rate", "Precision"], range=list(t["series"])),
                      legend=alt.Legend(orient="top", title=None))  # fmt: skip
    x = alt.X("threshold:Q", title="Risk threshold", scale=alt.Scale(domain=[0, 1]))
    y = alt.Y("value:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title=None)
    tooltip = [alt.Tooltip("threshold:Q", format=".2f"), alt.Tooltip("metric:N"), alt.Tooltip("value:Q", format=".0%")]
    lines = alt.Chart(long).mark_line(strokeWidth=2).encode(x=x, y=y, color=color)
    points = alt.Chart(long).mark_circle(size=64, opacity=0).encode(x=x, y=y, color=color, tooltip=tooltip)
    ends = long.dropna().groupby("metric").tail(1)
    labels = alt.Chart(ends).mark_text(align="left", dx=8, color=t["ink"]).encode(x=x, y=y, text="metric:N")
    return (lines + points + labels).properties(title="Auto-merge rate and precision by risk threshold")


def _cost_chart(summary: pd.DataFrame, t: dict) -> alt.Chart:
    data = summary.reset_index().dropna(subset=["median_cost_usd"])
    x = alt.X("median_cost_usd:Q", axis=alt.Axis(format="$.2f"), title="Median cost per run")
    y = alt.Y("success_rate:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title="Success rate")
    tooltip = [alt.Tooltip("experiment:N"), alt.Tooltip("median_cost_usd:Q", format="$.2f", title="median cost"),
               alt.Tooltip("success_rate:Q", format=".0%", title="success")]  # fmt: skip
    dots = alt.Chart(data).mark_circle(size=100, opacity=1, color=t["series"][0], stroke=t["surface"], strokeWidth=2)
    text = alt.Chart(data).mark_text(align="left", dx=9, color=t["ink"]).encode(x=x, y=y, text="experiment:N")
    return (dots.encode(x=x, y=y, tooltip=tooltip) + text).properties(
        title="Cost per run and success rate by experiment"
    )


def experiments_page(done: pd.DataFrame) -> None:
    summary = summarize(done)
    pct = st.column_config.NumberColumn(format="percent")
    st.dataframe(
        summary,
        width="stretch",
        column_config={
            **{c: pct for c in summary.columns if c.endswith("_rate") or c.startswith("success_ci")},
            "auto_merge_precision": pct,
            "median_cost_usd": st.column_config.NumberColumn(format="$%.2f"),
            "cost_per_success_usd": st.column_config.NumberColumn(format="$%.2f"),
            "median_wall_s": st.column_config.NumberColumn(format="%.0f s"),
        },
    )
    t = theme()
    st.altair_chart(_success_chart(summary, t), theme="streamlit", width="stretch")
    st.altair_chart(_sweep_chart(threshold_sweep(done, SWEEP_THRESHOLDS), t), theme="streamlit", width="stretch")
    st.altair_chart(_cost_chart(summary, t), theme="streamlit", width="stretch")
    paired = paired_vs_baseline(done)
    st.markdown("#### Ablations against E0 (paired by task, exact McNemar)")
    if paired.empty:
        st.caption("No ablation runs paired with E0 yet")
    else:
        st.dataframe(paired, width="stretch", column_config={"diff": st.column_config.NumberColumn(format="%+.2f")})


# --------------------------------------------------------------------------- page


def main() -> None:
    st.set_page_config(page_title="Forgeline", layout="wide")
    st.title("Forgeline")
    db, runs_dir = store_paths()
    if not db.is_file():  # never create a database just by looking
        st.info(f"No runs yet: no run store at {db}. Start one with `forgeline run` or `forgeline bench`.")
        return
    store = RunStore(db)
    runs = pd.DataFrame(store.runs())
    if runs.empty:
        st.info("No runs yet. Start one with `forgeline run` or `forgeline bench`.")
        return
    runs = runs.iloc[::-1].reset_index(drop=True)  # newest first
    done = load_frame(store)
    page = st.sidebar.radio("View", ["Runs", "Run detail", "Experiments"])
    if page == "Runs":
        runs_page(done, runs)
    elif page == "Run detail":
        detail_page(store, runs, runs_dir)
    elif done.empty:
        st.info("No finished runs yet")
    else:
        experiments_page(done)


main()
