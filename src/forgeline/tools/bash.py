"""Anthropic's bash tool (``bash_20250124``), restricted to one allowlisted command per call.

There is no shell: the command is split with ``shlex`` and run as an argv list in the
sandbox, so pipes, redirects, chaining and substitution are refused up front instead of
being half-interpreted. Each call is stateless.
"""

from __future__ import annotations

import shlex

from forgeline.sandbox.base import Sandbox
from forgeline.tools.results import ToolResult, truncate_output

FORBIDDEN_TOKENS = ("&&", "||", ";", "|", "`", "$(", ">", "<", "\n")
GIT_READ_ONLY = frozenset({"diff", "status", "log", "show"})


class BashTool:
    name = "bash"

    def __init__(self, sandbox: Sandbox, allowlist: frozenset[str], timeout_s: int, max_chars: int = 20000) -> None:
        self.sandbox = sandbox
        self.allowlist = frozenset(allowlist)
        self.timeout_s = timeout_s
        self.max_chars = max_chars

    def definition(self) -> dict:
        return {"type": "bash_20250124", "name": self.name}

    def __call__(self, tool_input: dict) -> ToolResult:
        if tool_input.get("restart"):
            return ToolResult("shell restarted (commands are stateless)")
        command = str(tool_input.get("command", ""))
        for token in FORBIDDEN_TOKENS:
            if token in command:
                return ToolResult(
                    f"{token!r} is not allowed: run one command per call, with no pipes, redirects or chaining",
                    is_error=True,
                )
        try:
            argv = shlex.split(command, posix=True)
        except ValueError as e:
            return ToolResult(f"could not parse command: {e}", is_error=True)
        if not argv:
            return ToolResult("empty command", is_error=True)
        if argv[0] not in self.allowlist:
            allowed = ", ".join(sorted(self.allowlist))
            return ToolResult(f"command {argv[0]!r} is not allowed; allowed commands: {allowed}", is_error=True)
        if argv[0] == "git" and (len(argv) < 2 or argv[1] not in GIT_READ_ONLY):
            allowed = ", ".join(sorted(GIT_READ_ONLY))
            return ToolResult(f"only read-only git subcommands are allowed: {allowed}", is_error=True)

        r = self.sandbox.exec(argv, self.timeout_s)
        out = f"exit_code: {r.exit_code}\n"
        if r.timed_out:
            out += "[timed out]\n"
        out += r.stdout
        if r.stderr:
            out += "\n[stderr]\n" + r.stderr
        return ToolResult(truncate_output(out, self.max_chars))
