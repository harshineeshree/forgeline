"""Agent and gate commands as host subprocesses, started in the workspace.

Not a security boundary: code the agent writes runs with the user's privileges. What this layer
guarantees is narrower: every command starts in the workspace, is killed at its timeout, and sees
an allowlisted environment, so API keys and tokens held in environment variables are not passed on.
Credentials stored in files the user can read (the gh CLI's token, a git credential store) remain
readable by code the agent runs. The bash tool's command allowlist and the editor's path checks are
the other two layers.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Self

from forgeline.sandbox.base import ExecResult

# What interpreters, git and the OS need to start, on Windows and POSIX. Nothing else passes.
ENV_ALLOWLIST = frozenset(
    {
        "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
        "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "USER", "USERNAME", "LOGNAME",
    }
)  # fmt: skip


def agent_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_ALLOWLIST}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class LocalSandbox:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def exec(self, argv: list[str], timeout_s: int) -> ExecResult:
        if argv and argv[0] == "python":
            argv = [sys.executable, *argv[1:]]
        elif argv and argv[0] == "pytest":
            argv = [sys.executable, "-m", "pytest", *argv[1:]]
        env = agent_env()
        try:
            proc = subprocess.run(
                argv,
                check=False,
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as e:
            return ExecResult(124, _text(e.stdout), _text(e.stderr), True)
        except FileNotFoundError:
            return ExecResult(127, "", f"command not found: {argv[0]}", False)
        return ExecResult(proc.returncode, proc.stdout, proc.stderr, False)

    def close(self) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
