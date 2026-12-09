"""The set of tools one role gets: editor, bash (if allowed) and its submit tool."""

from __future__ import annotations

from pathlib import Path

from forgeline.config import FactoryConfig
from forgeline.sandbox.base import Sandbox
from forgeline.tools.bash import BashTool
from forgeline.tools.editor import EditorTool
from forgeline.tools.policy import ROLE_POLICIES
from forgeline.tools.results import ToolResult
from forgeline.tools.submit import SUBMIT_TOOL_NAMES, submit_tool_definition


class ToolBox:
    def __init__(self, role_key: str, editor: EditorTool, bash: BashTool | None) -> None:
        self.role_key = role_key
        self.editor = editor
        self.bash = bash
        self.submit_name = SUBMIT_TOOL_NAMES[role_key]

    def definitions(self) -> list[dict]:
        defs = [self.editor.definition()]
        if self.bash is not None:
            defs.append(self.bash.definition())
        defs.append(submit_tool_definition(self.submit_name))
        return defs

    def dispatch(self, name: str, tool_input: dict) -> ToolResult:
        if name == self.submit_name:
            raise ValueError(f"{name} is handled by the agent loop, not dispatched")
        if name == self.editor.name:
            return self.editor(tool_input)
        if self.bash is not None and name == self.bash.name:
            return self.bash(tool_input)
        return ToolResult(f"unknown tool: {name}", is_error=True)


def build_toolbox(role_key: str, root: Path, sandbox: Sandbox, cfg: FactoryConfig) -> ToolBox:
    policy = ROLE_POLICIES[role_key]
    editor = EditorTool(root, policy)
    bash = (
        BashTool(sandbox, frozenset(cfg.sandbox.bash_allowlist), timeout_s=cfg.sandbox.exec_timeout_s)
        if policy.bash
        else None
    )
    return ToolBox(role_key, editor, bash)
