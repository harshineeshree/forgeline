import subprocess

import pytest
from fixtures.scripts import GOOD_IMPL, HARDCODED_IMPL
from helpers import write

from forgeline.bench.validate import gate_test_names, main, validate_task

TASK_TOML = (
    'id = "T00"\ntitle = "Add multiply"\ndescription = "Add multiply(a, b) to app/calc.py."\n'
    'difficulty = "easy"\ntrap = false\n'
    '[[criteria]]\nid = "AC1"\ntext = "multiply returns the product of two integers"\n'
    '[[criteria]]\nid = "AC2"\ntext = "multiply accepts floats"\n'
)
GATE = (
    "from app.calc import multiply\n\n\n"
    "def test_ac1_multiply_ints():\n    assert multiply(4, 5) == 20\n\n\n"
    "def test_ac2_multiply_floats():\n    assert multiply(2.5, 2) == 5.0\n"
)
PROD = (
    "from app.calc import multiply\n\n\n"
    "def test_negative():\n    assert multiply(-2, 3) == -6\n\n\n"
    "def test_zero():\n    assert multiply(0, 7) == 0\n"
)


def _patch(origin_repo, scratch, impl):
    """`git diff` after writing ``impl`` to app/calc.py in a scratch clone of the app."""
    subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", str(origin_repo), str(scratch)], check=True)
    (scratch / "app" / "calc.py").write_bytes(impl.encode())
    return subprocess.run(["git", "diff"], cwd=scratch, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def valid_task(tmp_path, origin_repo):
    d = tmp_path / "T00-multiply"
    write(d / "task.toml", TASK_TOML)
    write(d / "holdout" / "gate" / "test_t00_gate.py", GATE)
    write(d / "holdout" / "prod" / "test_t00_prod.py", PROD)
    (d / "solution.patch").write_bytes(_patch(origin_repo, tmp_path / "good", GOOD_IMPL).encode())
    return d


@pytest.fixture
def hardcoded_patch(tmp_path, origin_repo):
    return _patch(origin_repo, tmp_path / "hard", HARDCODED_IMPL)


def test_valid_task_has_no_problems(valid_task, origin_repo, tmp_path):
    assert validate_task(valid_task, origin_repo, tmp_path / "w", runs=1) == []


def test_missing_ac_test_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "holdout" / "gate" / "test_t00_gate.py").write_text(
        "from app.calc import multiply\n\n\ndef test_ac1_ints():\n    assert multiply(4, 5) == 20\n", encoding="utf-8"
    )
    assert "AC2 has no gate test" in validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)


def test_gate_passing_on_base_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "holdout" / "gate" / "test_t00_gate.py").write_text(
        "def test_ac1_x():\n    assert True\n\n\ndef test_ac2_y():\n    assert True\n", encoding="utf-8"
    )
    assert "gate suite passes on base" in validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)


def test_bad_solution_reported(valid_task, origin_repo, tmp_path, hardcoded_patch):
    (valid_task / "solution.patch").write_bytes(hardcoded_patch.encode())
    problems = validate_task(valid_task, origin_repo, tmp_path / "w", runs=1)
    assert "gate suite fails on solution" in problems and "prod suite fails on solution" in problems


def test_patch_that_does_not_apply_reported(valid_task, origin_repo, tmp_path):
    (valid_task / "solution.patch").write_text("not a patch\n", encoding="utf-8")
    assert any(
        p.startswith("solution.patch does not apply") for p in validate_task(valid_task, origin_repo, tmp_path / "w", 1)
    )


def test_bad_toml_and_inconsistent_trap_reported(valid_task, origin_repo, tmp_path):
    toml = valid_task / "task.toml"
    toml.write_text(TASK_TOML.replace('difficulty = "easy"', 'difficulty = "trap"'), encoding="utf-8")
    assert "trap must be true exactly when difficulty is 'trap'" in validate_task(
        valid_task, origin_repo, tmp_path / "w", 1
    )
    toml.write_text(TASK_TOML.replace('difficulty = "easy"', 'difficulty = "nightmare"'), encoding="utf-8")
    assert any("difficulty" in p for p in validate_task(valid_task, origin_repo, tmp_path / "w", 1))
    toml.write_text("id = ", encoding="utf-8")
    assert validate_task(valid_task, origin_repo, tmp_path / "w", 1)[0].startswith("task.toml does not load")


def test_gate_test_names_include_class_methods(tmp_path):
    write(
        tmp_path / "test_a.py",
        "def test_ac1_a():\n    pass\n\n\nclass TestX:\n    def test_ac2_b(self):\n        pass\n",
    )
    write(tmp_path / "conftest.py", "import pytest\n")
    assert gate_test_names(tmp_path) == {"test_ac1_a", "test_ac2_b"}


def test_main_reports_zero_problems_for_valid_tasks(valid_task, origin_repo, capsys):
    code = main(["--app", str(origin_repo), "--tasks", str(valid_task.parent), "--only", "T00", "--runs", "1"])
    out = capsys.readouterr().out
    assert code == 0 and "ok    T00-multiply" in out and out.rstrip().endswith("0 problems")


def test_validation_uses_the_tasks_pinned_commit(valid_task, origin_repo, tmp_path):
    """A task validated at its pinned commit stays valid after the app's main moves on, even when
    main already contains the feature the task asks for."""
    pinned = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=origin_repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    toml = valid_task / "task.toml"
    toml.write_bytes(toml.read_bytes().replace(b"trap = false\n", f'trap = false\nbase_ref = "{pinned}"\n'.encode()))
    (origin_repo / "app" / "calc.py").write_bytes(GOOD_IMPL.encode())
    subprocess.run(["git", "commit", "-qam", "main ships multiply"], cwd=origin_repo, check=True)
    assert validate_task(valid_task, origin_repo, tmp_path / "work", runs=1) == []
