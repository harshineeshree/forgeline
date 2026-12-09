import pytest
from helpers import write

from forgeline.config import SandboxConfig
from forgeline.sandbox import LocalSandbox, make_sandbox


def test_exec_python_in_root(tmp_path):
    write(tmp_path / "f.txt", "hi")
    r = LocalSandbox(tmp_path).exec(["python", "-c", "print(open('f.txt').read())"], timeout_s=30)
    assert (r.exit_code, r.stdout.strip(), r.timed_out) == (0, "hi", False)


def test_timeout(tmp_path):
    r = LocalSandbox(tmp_path).exec(["python", "-c", "import time; time.sleep(5)"], timeout_s=1)
    assert r.timed_out and r.exit_code == 124


def test_missing_command(tmp_path):
    r = LocalSandbox(tmp_path).exec(["definitely-not-a-cmd"], 5)
    assert r.exit_code == 127 and "command not found: definitely-not-a-cmd" in r.stderr


def test_pytest_alias(tmp_path):
    write(tmp_path / "test_a.py", "def test_a():\n    assert True\n")
    assert LocalSandbox(tmp_path).exec(["pytest", "-q", "-p", "no:cacheprovider"], 60).exit_code == 0


def test_context_manager_and_factory(tmp_path):
    with make_sandbox(SandboxConfig(kind="local"), tmp_path, "r1") as sb:
        assert isinstance(sb, LocalSandbox) and sb.root == tmp_path
    with pytest.raises(NotImplementedError):
        make_sandbox(SandboxConfig(kind="docker"), tmp_path, "r1")
