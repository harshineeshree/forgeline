"""A subprocess "sandbox" on the host. NOT isolated: for tests and dry runs only."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Self

from forgeline.sandbox.base import ExecResult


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
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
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
