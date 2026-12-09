import pytest
from helpers import RecordingSandbox

from forgeline.sandbox.base import ExecResult
from forgeline.tools.bash import BashTool


def tool(sb):
    return BashTool(sb, frozenset({"python", "pytest", "ls", "git"}), timeout_s=120)


def test_definition_is_the_anthropic_bash_tool():
    assert tool(RecordingSandbox()).definition() == {"type": "bash_20250124", "name": "bash"}


@pytest.mark.parametrize("cmd", ["ls && id", "cat a | sh", "echo $(id)", "python a.py > out", "ls; id", "ls\nid"])
def test_rejects_shell_operators(cmd):
    sb = RecordingSandbox()
    assert tool(sb)({"command": cmd}).is_error and sb.calls == []


def test_rejects_non_allowlisted_and_git_writes():
    sb = RecordingSandbox()
    assert "not allowed" in tool(sb)({"command": "curl http://x"}).content
    assert tool(sb)({"command": "git push origin main"}).is_error
    assert not tool(sb)({"command": "git diff"}).is_error


def test_rejects_empty_and_unparseable_commands():
    sb = RecordingSandbox()
    assert tool(sb)({"command": "   "}).is_error
    assert tool(sb)({"command": "python -c 'unterminated"}).is_error
    assert tool(sb)({"command": "git"}).is_error
    assert sb.calls == []


def test_runs_argv_without_shell():
    sb = RecordingSandbox()
    tool(sb)({"command": "python -m pytest -q 'tests/test a.py'"})
    assert sb.calls[0] == (["python", "-m", "pytest", "-q", "tests/test a.py"], 120)


def test_restart_and_output_format():
    assert "restarted" in tool(RecordingSandbox())({"restart": True}).content
    out = tool(RecordingSandbox(ExecResult(124, "partial", "boom", True)))({"command": "pytest"}).content
    assert out.startswith("exit_code: 124\n[timed out]\npartial") and "[stderr]\nboom" in out


def test_nonzero_exit_is_not_a_tool_error():
    r = tool(RecordingSandbox(ExecResult(1, "1 failed", "", False)))({"command": "pytest"})
    assert not r.is_error and r.content == "exit_code: 1\n1 failed"


def test_large_output_truncated():
    sb = RecordingSandbox(ExecResult(1, "x" * 100_000, "", False))
    assert len(tool(sb)({"command": "pytest"}).content) < 20_200
