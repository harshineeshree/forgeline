from helpers import write

from forgeline.sandbox import LocalSandbox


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


def test_context_manager(tmp_path):
    with LocalSandbox(tmp_path) as sb:
        assert sb.root == tmp_path


def test_secrets_never_reach_agent_commands(tmp_path, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "FORGELINE_ANYTHING"):
        monkeypatch.setenv(name, "s3cret")
    code = "import os, sys; print(sorted(k for k, v in os.environ.items() if v == 's3cret')); print(sys.prefix)"
    r = LocalSandbox(tmp_path).exec(["python", "-c", code], 30)
    assert r.exit_code == 0 and r.stdout.splitlines()[0] == "[]"
