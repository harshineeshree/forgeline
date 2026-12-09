"""Where agent commands run."""

from __future__ import annotations

from pathlib import Path

from forgeline.config import SandboxConfig
from forgeline.sandbox.base import ExecResult, Sandbox
from forgeline.sandbox.docker import DockerSandbox
from forgeline.sandbox.local import LocalSandbox

__all__ = ["DockerSandbox", "ExecResult", "LocalSandbox", "Sandbox", "make_sandbox"]


def make_sandbox(cfg: SandboxConfig, root: Path, name: str) -> Sandbox:
    """An unstarted sandbox for ``root``; use it as a context manager (entering starts it)."""
    if cfg.kind == "local":
        return LocalSandbox(root)
    return DockerSandbox(root, cfg, name)
