import pytest

from forgeline.tools.pathguard import PathEscapeError, rel_posix, resolve_inside


@pytest.mark.parametrize(
    "given,expected",
    [
        ("app/main.py", "app/main.py"),
        ("./app/main.py", "app/main.py"),
        ("/workspace/app/main.py", "app/main.py"),
        ("app\\main.py", "app/main.py"),
        ("/workspace", "."),
    ],
)
def test_resolve_inside_accepts_common_forms(tmp_path, given, expected):
    assert rel_posix(tmp_path, resolve_inside(tmp_path, given)) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "../x.py",
        "app/../../x.py",
        "/etc/passwd",
        "C:\\Windows\\x",
        "%2e%2e/x.py",
        ".git/config",
        "/workspace/.git/HEAD",
        "app/x.py:hidden",  # NTFS alternate data stream on a Windows host
    ],
)
def test_resolve_inside_rejects_escapes(tmp_path, bad):
    with pytest.raises(PathEscapeError):
        resolve_inside(tmp_path, bad)


def test_symlink_escape_rejected(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    try:
        (root / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not permitted on this machine")
    with pytest.raises(PathEscapeError):
        resolve_inside(root, "link.txt")
