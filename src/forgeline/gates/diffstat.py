"""Parse ``git diff`` output: which files changed and which new-side lines were added."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class DiffSummary:
    files: list[str] = field(default_factory=list)
    lines_added: int = 0
    lines_deleted: int = 0
    added_lines: dict[str, set[int]] = field(default_factory=dict)


def _strip_prefix(path: str) -> str:
    path = path.split("\t", 1)[0]
    return path[2:] if path[:2] in ("a/", "b/") else path


def parse_unified_diff(diff_text: str) -> DiffSummary:
    """Line counts come from the hunk headers, so an added line such as ``+++x`` is content, not a header."""
    out = DiffSummary()
    old_path: str | None = None
    current: str | None = None
    old_left = new_left = 0
    new_line = 0

    for line in diff_text.splitlines():
        if old_left > 0 or new_left > 0:  # inside a hunk
            if line.startswith("\\"):
                continue
            tag = line[:1]
            if tag == "+":
                out.lines_added += 1
                if current is not None:
                    out.added_lines.setdefault(current, set()).add(new_line)
                new_line += 1
                new_left -= 1
            elif tag == "-":
                out.lines_deleted += 1
                old_left -= 1
            else:  # context; a blank context line may have lost its leading space
                new_line += 1
                new_left -= 1
                old_left -= 1
            continue

        if line.startswith("--- "):
            old_path = _strip_prefix(line[4:])
        elif line.startswith("+++ "):
            new_path = _strip_prefix(line[4:])
            current = old_path if new_path == "/dev/null" else new_path
            if current is not None and current != "/dev/null" and current not in out.files:
                out.files.append(current)
        elif m := _HUNK_RE.match(line):
            old_left = int(m.group(2)) if m.group(2) is not None else 1
            new_line = int(m.group(3))
            new_left = int(m.group(4)) if m.group(4) is not None else 1
    return out
