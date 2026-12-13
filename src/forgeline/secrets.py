"""API keys: from the environment, else from a local, gitignored ``.env`` file.

The value is returned, never exported: agent commands inherit this process's environment
(through an allowlist), and a key that is never in it cannot leak that way.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(".env")


def read_secret(name: str, env_file: Path = ENV_FILE) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, raw = line.strip().partition("=")
            if sep and key.strip().removeprefix("export ").strip() == name:
                value = raw.strip().strip('"').strip("'")
                if value:
                    return value
    raise RuntimeError(f"{name} is not set: export it, or add `{name}=...` to {env_file} (gitignored)")
