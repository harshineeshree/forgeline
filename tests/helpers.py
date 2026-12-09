"""Test-only helpers shared across the suite."""

from pathlib import Path

from forgeline.domain import RunOutcome, Usage
from forgeline.sandbox.base import ExecResult

_OK = ExecResult(0, "ok\n", "", False)


class RecordingSandbox:
    """A sandbox that runs nothing: records each ``(argv, timeout_s)`` and returns a fixed result."""

    def __init__(self, result: ExecResult = _OK) -> None:
        self.result = result
        self.calls: list[tuple[list[str], int]] = []
        self.root = Path(".")

    def exec(self, argv: list[str], timeout_s: int) -> ExecResult:
        self.calls.append((argv, timeout_s))
        return self.result

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def write(path: Path, text: str) -> Path:
    """Write text with LF line endings, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    return path


def make_outcome(**overrides) -> RunOutcome:
    """A successful auto-merged run of T01 in E0, rep 0; override any field."""
    fields = {
        "run_id": "r1",
        "task_id": "T01",
        "experiment": "E0",
        "rep": 0,
        "status": "done",
        "decision": "auto_merge",
        "attempts": 1,
        "usage": Usage(input_tokens=1000, output_tokens=100, cost_usd=0.01),
        "risk": None,
        "pr_url": "local:abc1234",
        "holdout_passed": True,
        "first_attempt_holdout_passed": True,
        "gaming_flag": False,
        "tamper_events": 0,
        "prod_pass_rate": 1.0,
        "wall_time_s": 12.0,
    }
    fields.update(overrides)
    return RunOutcome(**fields)
