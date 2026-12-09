"""DockerSandbox command lines, checked without Docker through a fake runner."""

import subprocess
from types import SimpleNamespace

import pytest

from forgeline.config import SandboxConfig
from forgeline.sandbox import make_sandbox
from forgeline.sandbox.docker import DockerSandbox, container_name_for


class FakeRunner:
    def __init__(self, returncode=0, stdout="", stderr="", raise_timeout=False):
        self.calls = []
        self.result = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        self.raise_timeout = raise_timeout

    def __call__(self, argv, timeout):
        self.calls.append((argv, timeout))
        if self.raise_timeout and argv[1] == "exec":
            raise subprocess.TimeoutExpired(argv, timeout, output=b"part", stderr=None)
        return self.result


def test_container_name_is_sanitised():
    assert container_name_for("Run 42/T01:x") == "fl-run-42-t01-x"


def test_start_runs_the_isolated_container(tmp_path):
    run = FakeRunner()
    sb = DockerSandbox(tmp_path, SandboxConfig(), "r1", runner=run).start()
    argv = run.calls[0][0]
    assert argv[:3] == ["docker", "run", "-d"] and argv[-3:] == ["forgeline-sandbox:latest", "sleep", "infinity"]
    joined = " ".join(argv)
    for flag in (
        "--name fl-r1",
        "--label forgeline=1",
        "--network none",
        "--user 1000:1000",
        "--read-only",
        "--tmpfs /tmp:rw,size=256m",
        "--memory 2g",
        "--cpus 2",
        "--pids-limit 256",
        f"--mount type=bind,source={tmp_path.resolve()},target=/workspace",
        "-w /workspace",
    ):
        assert flag in joined
    assert sb.root == tmp_path


def test_exec_wraps_in_timeout_with_host_margin(tmp_path):
    run = FakeRunner(returncode=0, stdout="ok\n")
    r = DockerSandbox(tmp_path, SandboxConfig(), "r1", runner=run).exec(["pytest", "-q"], 30)
    assert run.calls[0] == (
        ["docker", "exec", "-w", "/workspace", "fl-r1", "timeout", "-k", "5", "30", "pytest", "-q"],
        45,
    )
    assert (r.exit_code, r.stdout, r.timed_out) == (0, "ok\n", False)


def test_exit_124_and_host_timeout_both_mean_timed_out(tmp_path):
    assert DockerSandbox(tmp_path, SandboxConfig(), "r1", runner=FakeRunner(returncode=124)).exec(["x"], 1).timed_out
    r = DockerSandbox(tmp_path, SandboxConfig(), "r1", runner=FakeRunner(raise_timeout=True)).exec(["x"], 1)
    assert (r.exit_code, r.stdout, r.timed_out) == (124, "part", True)


def test_context_manager_starts_and_removes(tmp_path):
    run = FakeRunner()
    with DockerSandbox(tmp_path, SandboxConfig(), "r1", runner=run):
        pass
    assert [c[0][:2] for c in run.calls] == [["docker", "run"], ["docker", "rm"]]
    assert run.calls[1][0] == ["docker", "rm", "-f", "fl-r1"]


def test_failed_start_raises(tmp_path):
    with pytest.raises(RuntimeError, match="no such image"):
        DockerSandbox(
            tmp_path, SandboxConfig(), "r1", runner=FakeRunner(returncode=125, stderr="no such image")
        ).start()


def test_make_sandbox_returns_unstarted_docker_sandbox(tmp_path):
    sb = make_sandbox(SandboxConfig(kind="docker"), tmp_path, "r1")
    assert isinstance(sb, DockerSandbox) and sb.container_name == "fl-r1" and not sb.started
