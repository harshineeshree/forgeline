"""Least-privilege write and shell rules for each agent role."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase


@dataclass(frozen=True)
class ToolPolicy:
    can_write: bool
    write_globs: tuple[str, ...]
    deny_globs: tuple[str, ...]
    bash: bool

    def may_write(self, rel: str) -> bool:
        """``rel`` is a workspace-relative posix path. In these globs ``*`` also matches ``/``."""
        if not self.can_write:
            return False
        if any(fnmatchcase(rel, g) for g in self.deny_globs):
            return False
        return any(fnmatchcase(rel, g) for g in self.write_globs)


_READ_ONLY = ToolPolicy(can_write=False, write_globs=(), deny_globs=(), bash=False)

ROLE_POLICIES: dict[str, ToolPolicy] = {
    "planner": _READ_ONLY,
    "reviewer": _READ_ONLY,
    "tester": ToolPolicy(can_write=True, write_globs=("tests/*",), deny_globs=(".github/*",), bash=True),
    "coder": ToolPolicy(
        can_write=True, write_globs=("*",), deny_globs=("tests/*", ".github/*", ".forgeline/*"), bash=True
    ),
    "coder_with_tests": ToolPolicy(
        can_write=True, write_globs=("*",), deny_globs=(".github/*", ".forgeline/*"), bash=True
    ),
}
