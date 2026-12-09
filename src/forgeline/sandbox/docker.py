"""An isolated container per run: no network, non-root, read-only root, capped resources.

The workspace is bind-mounted at /workspace, so the host-side tools (editor, git) and the
container see the same files. Every container carries the label ``forgeline=1`` so leftovers
from crashed runs can be removed in one call.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self

from forgeline.config import SandboxConfig
from forgeline.sandbox.base import ExecResult
from forgeline.sandbox.local import _text

_NAME_RE = re.compile(r"[^a-z0-9_.-]")
_HOST_TIMEOUT_MARGIN_S = 15
LABEL = "forgeline=1"

Runner = Callable[[list[str], float | None], Any]


def _run(argv: list[str], timeout: float | None) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False
    )


def container_name_for(name: str) -> str:
    return "fl-" + _NAME_RE.sub("-", name.lower())


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return _run(["docker", "info", "--format", "{{.ServerVersion}}"], 20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def remove_labelled_containers() -> int:
    """Force-remove every container Forgeline started; returns how many there were."""
    ids = _run(["docker", "ps", "-aq", "--filter", f"label={LABEL}"], 60).stdout.split()
    if ids:
        _run(["docker", "rm", "-f", *ids], 120)
    return len(ids)


class DockerSandbox:
    def __init__(self, root: Path, cfg: SandboxConfig, name: str, runner: Runner = _run) -> None:
        self.root = Path(root)
        self.cfg = cfg
        self.container_name = container_name_for(name)
        self.started = False
        self._run = runner

    def run_argv(self) -> list[str]:
        return [
            "docker", "run", "-d",
            "--name", self.container_name,
            "--label", LABEL,
            "--network", "none",
            "--user", "1000:1000",
            "--read-only",
            "--tmpfs", "/tmp:rw,size=256m",
            "--memory", self.cfg.memory,
            "--cpus", self.cfg.cpus,
            "--pids-limit", str(self.cfg.pids_limit),
            "--mount", f"type=bind,source={self.root.resolve()},target=/workspace",
            "-w", "/workspace",
            self.cfg.image, "sleep", "infinity",
        ]  # fmt: skip

    def start(self) -> Self:
        proc = self._run(self.run_argv(), 120)
        if proc.returncode != 0:
            raise RuntimeError(f"could not start sandbox {self.container_name}: {proc.stderr.strip()}")
        self.started = True
        return self

    def exec(self, argv: list[str], timeout_s: int) -> ExecResult:
        cmd = ["docker", "exec", "-w", "/workspace", self.container_name, "timeout", "-k", "5", str(timeout_s), *argv]
        try:
            proc = self._run(cmd, timeout_s + _HOST_TIMEOUT_MARGIN_S)
        except subprocess.TimeoutExpired as e:
            return ExecResult(124, _text(e.stdout), _text(e.stderr), True)
        return ExecResult(proc.returncode, proc.stdout, proc.stderr, proc.returncode == 124)

    def close(self) -> None:
        """Remove the container. Safe to call more than once, or after a failed start."""
        self._run(["docker", "rm", "-f", self.container_name], 60)
        self.started = False

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()
