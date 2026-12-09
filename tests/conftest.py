import pytest

from forgeline.config import load_config
from forgeline.domain import AcceptanceCriterion, TaskSpec


@pytest.fixture
def cfg(tmp_path):
    return load_config(
        overrides={
            "runs_dir": tmp_path / "runs",
            "db_path": tmp_path / "runs" / "f.db",
            "sandbox.kind": "local",
            "security.enabled": False,
        }
    )


@pytest.fixture
def task():
    return TaskSpec(
        task_id="T00",
        title="Add multiply",
        description="Add multiply(a, b) to app/calc.py.",
        criteria=[
            AcceptanceCriterion(id="AC1", text="multiply returns the product of two integers"),
            AcceptanceCriterion(id="AC2", text="multiply accepts floats"),
        ],
    )
