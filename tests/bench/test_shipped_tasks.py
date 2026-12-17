import re
from pathlib import Path

from forgeline.bench.runner import discover_tasks
from forgeline.domain import TaskSpec

TASKS_DIR = Path(__file__).resolve().parents[2] / "bench" / "tasks"


def test_every_shipped_task_is_pinned_to_one_full_commit():
    """The tasks were validated against one ledgerlite commit; running them against a moving main would
    change the benchmark whenever the app changes."""
    refs = {tid: TaskSpec.from_toml(d / "task.toml").base_ref for tid, d in discover_tasks(TASKS_DIR).items()}
    assert len(refs) == 24
    assert len(set(refs.values())) == 1, refs
    assert re.fullmatch(r"[0-9a-f]{40}", next(iter(refs.values())) or "")
