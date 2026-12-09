"""Anthropic's text editor tool (``text_editor_20250728``), executed against the workspace on the host."""

from __future__ import annotations

from pathlib import Path

from forgeline.tools.pathguard import PathEscapeError, rel_posix, resolve_inside
from forgeline.tools.policy import ToolPolicy
from forgeline.tools.results import ToolResult, truncate_output

_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".forgeline", ".venv"}
_BINARY_SNIFF_BYTES = 8192


class EditorTool:
    name = "str_replace_based_edit_tool"

    def __init__(self, root: Path, policy: ToolPolicy, max_chars: int = 20000) -> None:
        self.root = Path(root)
        self.policy = policy
        self.max_chars = max_chars

    def definition(self) -> dict:
        return {"type": "text_editor_20250728", "name": self.name, "max_characters": self.max_chars}

    def __call__(self, tool_input: dict) -> ToolResult:
        command = tool_input.get("command")
        try:
            path = resolve_inside(self.root, str(tool_input.get("path", "")))
        except PathEscapeError as e:
            return ToolResult(str(e), is_error=True)
        rel = rel_posix(self.root, path)
        if command == "view":
            return self._view(path, rel, tool_input.get("view_range"))
        if command in ("create", "str_replace", "insert"):
            if not self.policy.may_write(rel):
                return ToolResult(f"writing {rel} is not allowed for this role", is_error=True)
            if command == "create":
                return self._create(path, rel, str(tool_input.get("file_text", "")))
            if command == "str_replace":
                return self._str_replace(
                    path, rel, str(tool_input.get("old_str", "")), str(tool_input.get("new_str", ""))
                )
            return self._insert(path, rel, tool_input.get("insert_line"), str(tool_input.get("insert_text", "")))
        return ToolResult(f"unsupported command: {command}", is_error=True)

    # --- commands -------------------------------------------------------

    def _view(self, path: Path, rel: str, view_range: list[int] | None) -> ToolResult:
        if path.is_dir():
            return ToolResult(truncate_output(self._listing(path), self.max_chars))
        if not path.is_file():
            return ToolResult(f"no such file or directory: {rel}", is_error=True)
        with open(path, "rb") as f:
            if b"\x00" in f.read(_BINARY_SNIFF_BYTES):
                return ToolResult(f"{rel} is a binary file; cannot view", is_error=True)
        lines = _read(path).splitlines()
        start, end = 1, len(lines)
        if view_range is not None:
            if len(view_range) != 2:
                return ToolResult("view_range must be [start, end]", is_error=True)
            start, end = int(view_range[0]), int(view_range[1])
            if end == -1:
                end = len(lines)
            if start < 1 or end < start or start > max(len(lines), 1):
                return ToolResult(f"invalid view_range {view_range} for {rel} ({len(lines)} lines)", is_error=True)
        numbered = "\n".join(f"{n:6}\t{lines[n - 1]}" for n in range(start, min(end, len(lines)) + 1))
        return ToolResult(truncate_output(numbered, self.max_chars))

    def _listing(self, directory: Path) -> str:
        root = self.root.resolve()
        out: list[str] = []

        def add(d: Path, depth: int) -> None:
            for child in sorted(d.iterdir(), key=lambda p: p.name):
                if child.name in _SKIP_DIRS:
                    continue
                rel = child.relative_to(root).as_posix()
                if child.is_dir():
                    out.append(rel + "/")
                    if depth < 2:
                        add(child, depth + 1)
                else:
                    out.append(rel)

        add(directory, 1)
        return "\n".join(out) if out else "(empty directory)"

    def _create(self, path: Path, rel: str, text: str) -> ToolResult:
        if path.is_dir():
            return ToolResult(f"{rel} is a directory", is_error=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, text)
        return ToolResult(f"created {rel}")

    def _str_replace(self, path: Path, rel: str, old: str, new: str) -> ToolResult:
        if not path.is_file():
            return ToolResult(f"no such file: {rel}", is_error=True)
        text = _read(path)
        count = text.count(old) if old else 0
        if count == 0:
            return ToolResult(f"old_str not found in {rel}", is_error=True)
        if count > 1:
            return ToolResult(f"old_str matches {count} times in {rel}; include more context", is_error=True)
        _write(path, text.replace(old, new, 1))
        return ToolResult(f"edited {rel}")

    def _insert(self, path: Path, rel: str, insert_line: object, text: str) -> ToolResult:
        if not path.is_file():
            return ToolResult(f"no such file: {rel}", is_error=True)
        lines = _read(path).splitlines(keepends=True)
        if not isinstance(insert_line, int) or not 0 <= insert_line <= len(lines):
            return ToolResult(
                f"insert_line must be between 0 and {len(lines)} for {rel}, got {insert_line!r}", is_error=True
            )
        if lines and insert_line == len(lines) and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        if not text.endswith("\n"):
            text += "\n"
        lines.insert(insert_line, text)
        _write(path, "".join(lines))
        return ToolResult(f"inserted text into {rel} after line {insert_line}")


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
