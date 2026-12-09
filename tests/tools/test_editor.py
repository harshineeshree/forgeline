from helpers import write

from forgeline.tools.editor import EditorTool
from forgeline.tools.policy import ROLE_POLICIES
from forgeline.tools.results import truncate_output


def ed(root, role="coder"):
    return EditorTool(root, ROLE_POLICIES[role])


def test_definition_is_the_anthropic_text_editor(tmp_path):
    assert ed(tmp_path).definition() == {
        "type": "text_editor_20250728",
        "name": "str_replace_based_edit_tool",
        "max_characters": 20000,
    }


def test_view_file_numbered_with_range(tmp_path):
    write(tmp_path / "a.py", "one\ntwo\nthree\n")
    r = ed(tmp_path)({"command": "view", "path": "a.py", "view_range": [2, -1]})
    assert r.content.splitlines() == ["     2\ttwo", "     3\tthree"]


def test_view_directory_skips_noise(tmp_path):
    write(tmp_path / "app" / "m.py", "")
    (tmp_path / ".git").mkdir()
    (tmp_path / "__pycache__").mkdir()
    out = ed(tmp_path)({"command": "view", "path": "."}).content
    assert "app/" in out and "app/m.py" in out and ".git" not in out and "__pycache__" not in out


def test_create_writes_lf_bytes(tmp_path):
    ed(tmp_path)({"command": "create", "path": "app/new.py", "file_text": "a = 1\nb = 2\n"})
    assert (tmp_path / "app" / "new.py").read_bytes() == b"a = 1\nb = 2\n"


def test_str_replace_requires_exactly_one_match(tmp_path):
    write(tmp_path / "a.py", "x = 1\nx = 1\n")
    r = ed(tmp_path)({"command": "str_replace", "path": "a.py", "old_str": "x = 1", "new_str": "x = 2"})
    assert r.is_error and "2 times" in r.content
    r = ed(tmp_path)({"command": "str_replace", "path": "a.py", "old_str": "y", "new_str": "z"})
    assert r.is_error and "not found" in r.content


def test_str_replace_edits_once_and_keeps_lf(tmp_path):
    write(tmp_path / "a.py", "x = 1\ny = 2\n")
    r = ed(tmp_path)({"command": "str_replace", "path": "a.py", "old_str": "y = 2", "new_str": "y = 3"})
    assert not r.is_error and (tmp_path / "a.py").read_bytes() == b"x = 1\ny = 3\n"


def test_insert_after_line(tmp_path):
    write(tmp_path / "a.py", "l1\nl2\n")
    ed(tmp_path)({"command": "insert", "path": "a.py", "insert_line": 1, "insert_text": "mid"})
    assert (tmp_path / "a.py").read_bytes() == b"l1\nmid\nl2\n"


def test_policy_and_escape_are_error_results(tmp_path):
    r = ed(tmp_path, "coder")({"command": "create", "path": "tests/test_x.py", "file_text": ""})
    assert r.is_error and "not allowed" in r.content and not (tmp_path / "tests").exists()
    assert ed(tmp_path, "planner")({"command": "create", "path": "a.py", "file_text": ""}).is_error
    assert ed(tmp_path)({"command": "view", "path": "../secret"}).is_error


def test_binary_and_unknown_command(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\x00\x01")
    assert "binary" in ed(tmp_path)({"command": "view", "path": "b.bin"}).content
    assert ed(tmp_path)({"command": "undo_edit", "path": "b.bin"}).is_error


def test_truncate_output_keeps_head_and_tail():
    out = truncate_output("H" * 5000 + "M" * 50000 + "T" * 5000, 20000)
    assert out.startswith("H" * 4000) and out.endswith("T" * 5000) and "truncated" in out and len(out) < 20100
