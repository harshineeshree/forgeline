"""forgeline command line: ``doctor``, ``run``, ``bench``, ``report`` and ``dash``."""

from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import anthropic

from forgeline.bench.runner import discover_tasks, load_experiments, run_benchmark
from forgeline.config import FactoryConfig, load_config
from forgeline.domain import TaskSpec
from forgeline.gates.security import compute_base_packages, security_gate
from forgeline.gitops import run_git
from forgeline.intake import fetch_issue_task
from forgeline.llm.anthropic_llm import AnthropicLLM
from forgeline.llm.base import LLM
from forgeline.llm.gemini_llm import GeminiLLM
from forgeline.orchestrator import Factory, FactoryDeps
from forgeline.publish import GitHubPublisher, LocalPublisher, Publisher, run_gh
from forgeline.sandbox import LocalSandbox
from forgeline.store import RunStore

DEFAULT_CONFIG = Path("forgeline.toml")
HOST_NOTICE = (
    "note: agent commands run on this machine as you, not in a container; API keys and tokens in your "
    "environment are hidden from them, but files you can read are not"
)

Check = tuple[str, Callable[[], str]]


def parse_set(values: list[str]) -> dict[str, Any]:
    """``key=value`` overrides; values are read as TOML (``false``, ``2``, ``[1, 2]``), else kept as text."""
    out: dict[str, Any] = {}
    for item in values:
        key, sep, raw = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"--set expects key=value, got {item!r}")
        try:
            out[key.strip()] = tomllib.loads(f"v = {raw}")["v"]
        except tomllib.TOMLDecodeError:
            out[key.strip()] = raw
    return out


def make_llm(cfg: FactoryConfig) -> LLM:
    """Gemini for a ``gemini-*`` model, Claude otherwise."""
    return GeminiLLM(cfg) if cfg.model.startswith("gemini") else AnthropicLLM(cfg)


def build_deps(cfg: FactoryConfig, publisher: Publisher, *, llm: LLM | None = None) -> FactoryDeps:
    enabled = cfg.security.enabled
    return FactoryDeps(
        llm=llm or make_llm(cfg),
        store=RunStore(cfg.db_path),
        sandbox_factory=lambda root, _name: LocalSandbox(root),
        publisher=publisher,
        security=functools.partial(security_gate, cfg=cfg.security) if enabled else None,
        base_packages=compute_base_packages if enabled else None,
    )


def _scanner(module: str) -> Callable[[], str]:
    def check() -> str:
        proc = subprocess.run(
            [sys.executable, "-I", "-m", module, "--version"], capture_output=True, text=True, timeout=120, check=False
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[-300:] or f"exit {proc.returncode}")
        return (proc.stdout.strip() or proc.stderr.strip()).splitlines()[0].replace("__main__.py", module)

    return check


def doctor_checks(cfg_path: Path | None) -> list[Check]:
    def python() -> str:
        v = sys.version_info
        if v < (3, 12):
            raise RuntimeError(f"{v.major}.{v.minor} found; 3.12 or newer is needed")
        return f"{v.major}.{v.minor}.{v.micro}"

    def config() -> str:
        return f"{cfg_path or 'defaults'} loads; model {load_config(cfg_path).model}"

    def gh() -> str:
        run_gh(["auth", "status"])
        return "authenticated (needed for --issue runs)"

    def api() -> str:
        cfg = load_config(cfg_path)
        if cfg.model.startswith("gemini"):
            return f"{GeminiLLM(cfg).model_info()['name'].removeprefix('models/')} reachable (Gemini)"
        return f"{anthropic.Anthropic().models.retrieve(cfg.model).id} reachable (Claude)"

    return [
        ("python", python),
        ("config", config),
        ("bandit", _scanner("bandit")),
        ("detect-secrets", _scanner("detect_secrets")),
        ("pip-audit", _scanner("pip_audit")),
        ("git", lambda: run_git(["--version"], Path.cwd()).strip()),
        ("gh", gh),
        ("model api", api),
    ]


def _first_line(e: Exception) -> str:
    text = str(e).strip()
    return text.splitlines()[0] if text else type(e).__name__


def cmd_doctor(args: argparse.Namespace) -> int:
    failed = 0
    for name, check in doctor_checks(args.config):
        try:
            print(f"ok    {name}: {check()}")
        except Exception as e:  # noqa: BLE001 - doctor reports every failing check and keeps going
            failed += 1
            print(f"FAIL  {name}: {_first_line(e)}")
    return 1 if failed else 0


def _load(args: argparse.Namespace) -> FactoryConfig:
    try:
        return load_config(args.config, parse_set(getattr(args, "set", [])))
    except (
        ValueError,
        TypeError,
    ) as e:  # pydantic's ValidationError is a ValueError; a path through a scalar is a TypeError
        raise SystemExit(f"bad configuration: {e}") from e


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _load(args)
    if args.issue is not None:
        task = fetch_issue_task(args.repo, args.issue)
        publisher: Publisher = GitHubPublisher(args.repo)
        repo_url = f"https://github.com/{args.repo}.git"
    else:
        task = TaskSpec.from_toml(args.task / "task.toml" if args.task.is_dir() else args.task)
        publisher, repo_url = LocalPublisher(), args.repo_url or cfg.target.repo_url
        if not repo_url:
            raise SystemExit("no repository to clone: pass --repo-url or set [target] repo_url")
    print(HOST_NOTICE, file=sys.stderr)
    outcome = Factory(cfg, build_deps(cfg, publisher)).run(task, repo_url, experiment=args.experiment)
    print(outcome.model_dump_json(indent=2))
    return 0 if outcome.status == "done" else 1


def _ids(text: str) -> set[str]:
    return {t.strip() for t in text.split(",") if t.strip()}


def cmd_bench(args: argparse.Namespace) -> int:
    cfg = _load(args)
    repo_url = args.repo_url or cfg.target.repo_url
    if not repo_url:
        raise SystemExit("no repository to clone: pass --repo-url or set [target] repo_url")
    tasks = discover_tasks(args.tasks_dir)
    experiments = load_experiments(args.experiments, list(tasks))
    only, only_tasks = _ids(args.only), _ids(args.tasks)
    if unknown := sorted(only - {e.id for e in experiments}) + sorted(only_tasks - set(tasks)):
        raise SystemExit(f"unknown experiment or task ids: {', '.join(unknown)}")
    print(HOST_NOTICE, file=sys.stderr)
    summary = run_benchmark(
        args.config,
        [e for e in experiments if not only or e.id in only],
        {t: d for t, d in tasks.items() if not only_tasks or t in only_tasks},
        repo_url,
        RunStore(cfg.db_path),
        args.max_usd,
        lambda c: Factory(c, build_deps(c, LocalPublisher())),
        progress=lambda line: print(line, file=sys.stderr),
    )
    print(json.dumps(asdict(summary), indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from forgeline.bench.report import load_frame, write_report  # pandas and matplotlib load only when needed

    cfg = _load(args)
    print(write_report(load_frame(RunStore(cfg.db_path)), args.out))
    return 0


DASHBOARD_APP = Path(__file__).parent / "dashboard" / "app.py"


def cmd_dash(args: argparse.Namespace) -> int:
    cfg = _load(args)
    env = {**os.environ, "FORGELINE_DB": str(cfg.db_path), "FORGELINE_RUNS": str(cfg.runs_dir)}
    argv = [sys.executable, "-m", "streamlit", "run", str(DASHBOARD_APP), "--server.port", str(args.port)]
    argv += ["--server.headless", "true", "--browser.gatherUsageStats", "false"]  # no first-run prompt, no telemetry
    argv += ["--server.address", "127.0.0.1"]  # this machine only; Streamlit listens on every interface by default
    return subprocess.run(argv, env=env, check=False).returncode


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="forgeline", description="Spec in, gated and risk-scored pull request out.")
    sub = parser.add_subparsers(dest="command", required=True)
    config_help = f"TOML config (default: ./{DEFAULT_CONFIG} when present)"

    doctor = sub.add_parser("doctor", help="check that a live run has everything it needs")
    doctor.add_argument("--config", type=Path, help=config_help)

    run = sub.add_parser("run", help="run one task through the factory and print its outcome as JSON")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--task", type=Path, help="benchmark task directory (or its task.toml)")
    source.add_argument("--issue", type=int, help="GitHub issue number; needs --repo")
    run.add_argument("--repo", help="OWNER/NAME of the issue's repository")
    run.add_argument("--repo-url", help="repository to clone for --task runs (default: [target] repo_url)")
    run.add_argument("--config", type=Path, help=config_help)
    run.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a config value")
    run.add_argument("--experiment", default="adhoc", help="label stored with the run")

    bench = sub.add_parser("bench", help="run experiments over the benchmark tasks (resumable, budget-capped)")
    bench.add_argument("--experiments", type=Path, default=Path("bench/experiments.toml"))
    bench.add_argument("--tasks-dir", type=Path, default=Path("bench/tasks"))
    bench.add_argument("--only", default="", help="comma-separated experiment ids, e.g. E0,E1")
    bench.add_argument("--tasks", default="", help="comma-separated task ids, e.g. T01,T09")
    bench.add_argument("--max-usd", type=float, required=True, help="start no new run once this much is spent")
    bench.add_argument("--repo-url", help="app repository to clone (default: [target] repo_url)")
    bench.add_argument("--config", type=Path, help=config_help)

    report = sub.add_parser("report", help="metrics, confidence intervals and charts from the run store")
    report.add_argument("--out", type=Path, default=Path("bench/results"), help="directory for results.md and charts")
    report.add_argument("--config", type=Path, help=config_help)

    dash = sub.add_parser("dash", help="open the Streamlit dashboard over the run store")
    dash.add_argument("--port", type=int, default=8501)
    dash.add_argument("--config", type=Path, help=config_help)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.config is None and DEFAULT_CONFIG.is_file():
        args.config = DEFAULT_CONFIG
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "bench":
        return cmd_bench(args)
    if args.command == "report":
        return cmd_report(args)
    if args.command == "dash":
        return cmd_dash(args)
    if args.issue is not None and not args.repo:
        parser.error("--issue needs --repo OWNER/NAME")
    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
