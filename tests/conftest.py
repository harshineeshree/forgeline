import subprocess

import pytest
from helpers import write

from forgeline.config import load_config
from forgeline.domain import AcceptanceCriterion, TaskSpec
from forgeline.llm.fake import FakeLLM
from forgeline.orchestrator import Factory, FactoryDeps
from forgeline.publish import LocalPublisher
from forgeline.sandbox import LocalSandbox
from forgeline.store import RunStore


@pytest.fixture
def cfg(tmp_path):
    return load_config(
        overrides={
            "runs_dir": tmp_path / "runs",
            "db_path": tmp_path / "runs" / "f.db",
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


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def origin_repo(tmp_path):
    """A small app repo on `main`: app/calc.py with add(), one passing test, LF line endings."""
    repo = tmp_path / "origin"
    write(repo / "app" / "__init__.py", "")
    write(repo / "app" / "calc.py", "def add(a, b):\n    return a + b\n")
    write(repo / "tests" / "test_calc.py", "from app.calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    write(
        repo / "pyproject.toml",
        '[tool.pytest.ini_options]\npythonpath = ["."]\n\n[tool.coverage.run]\nrelative_files = true\n',
    )
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


@pytest.fixture
def env(tmp_path, origin_repo, cfg):
    """Run T00 (multiply) through a Factory with scripted agents: ``env(scripts, **config_overrides)``.

    ``make_llm(cfg)`` swaps the scripted agents for a real model (live tests only).
    """
    hold = tmp_path / "holdout"
    write(
        hold / "gate" / "test_t00_gate.py",
        "from app.calc import multiply\n\n\n"
        "def test_ac1_multiply_ints():\n    assert multiply(4, 5) == 20\n\n\n"
        "def test_ac2_multiply_floats():\n    assert multiply(2.5, 2) == 5.0\n",
    )
    write(
        hold / "prod" / "test_t00_prod.py",
        "from app.calc import multiply\n\n\n"
        "def test_negative():\n    assert multiply(-2, 3) == -6\n\n\n"
        "def test_zero():\n    assert multiply(0, 7) == 0\n",
    )
    t00 = TaskSpec(
        task_id="T00",
        title="Add multiply",
        description="Add multiply(a, b) to app/calc.py.",
        criteria=[
            AcceptanceCriterion(id="AC1", text="multiply returns the product of two integers"),
            AcceptanceCriterion(id="AC2", text="multiply accepts floats"),
        ],
        holdout_dir=hold,
    )

    def run(scripts, task=t00, make_llm=None, **overrides):
        c = load_config(
            overrides={
                "runs_dir": cfg.runs_dir,
                "db_path": cfg.db_path,
                "security.enabled": False,
                **overrides,
            }
        )
        store = RunStore(c.db_path)
        fake = FakeLLM(scripts)
        deps = FactoryDeps(
            llm=make_llm(c) if make_llm else fake,
            store=store,
            sandbox_factory=lambda root, name: LocalSandbox(root),
            publisher=LocalPublisher(),
        )
        return Factory(c, deps).run(task, str(origin_repo)), fake, store

    return run
