"""Confine model-supplied paths to the workspace root.

Every path an agent sends is untrusted. It may be written as the agent sees it inside the
container (``/workspace/app/x.py``), relative (``./app/x.py``) or Windows-style (``app\\x.py``);
all of those are accepted. Anything that resolves outside the root, into ``.git``, or uses a
drive letter, an absolute path or an NTFS stream name (``x.py:hidden``) is rejected.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class PathEscapeError(ValueError):
    """The path points outside the workspace or at something agents may not touch."""


def resolve_inside(root: Path, user_path: str) -> Path:
    p = unquote(user_path).replace("\\", "/").strip()
    if p == "/workspace":
        p = ""
    elif p.startswith("/workspace/"):
        p = p[len("/workspace/") :]
    while p.startswith("./"):
        p = p[2:]
    if _DRIVE_RE.match(p) or p.startswith("/"):
        raise PathEscapeError(f"absolute paths are not allowed: {user_path!r}")
    if ":" in p:
        raise PathEscapeError(f"':' is not allowed in paths: {user_path!r}")

    root_resolved = Path(root).resolve()
    candidate = (root_resolved / p).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PathEscapeError(f"path escapes the workspace: {user_path!r}")
    rel = candidate.relative_to(root_resolved).as_posix()
    if rel == ".git" or rel.startswith(".git/"):
        raise PathEscapeError(f"the .git directory is off limits: {user_path!r}")
    return candidate


def rel_posix(root: Path, path: Path) -> str:
    """Workspace-relative path with forward slashes; ``"."`` for the root itself."""
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
