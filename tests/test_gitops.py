from pathlib import Path

import pytest
from helpers import write

from forgeline.gitops import GitError, Workspace, run_git


def ws_for(origin_repo, tmp_path):
    return Workspace.prepare(str(origin_repo), "main", tmp_path / "ws", "forgeline/r1")


def test_prepare_creates_branch_and_excludes_noise(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    assert run_git(["rev-parse", "--abbrev-ref", "HEAD"], ws.path).strip() == "forgeline/r1"
    write(ws.path / ".forgeline" / "junit.xml", "x")
    assert ws.commit_all("noop") is None
    assert (ws.base_ref, ws.branch, ws.base_sha) == ("main", "forgeline/r1", ws.head_sha())


def test_prepare_disables_autocrlf(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    assert run_git(["config", "core.autocrlf"], ws.path).strip() == "false"
    assert b"\r\n" not in (ws.path / "app" / "calc.py").read_bytes()


def test_commit_diff_and_changed_files(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    write(ws.path / "app" / "calc.py", "def add(a, b):\n    return a + b\n\n\ndef multiply(a, b):\n    return a * b\n")
    sha = ws.commit_all("feat: multiply")
    assert sha == ws.head_sha() and ws.changed_files() == ["app/calc.py"] and "+def multiply" in ws.diff()
    assert "@@ -2,0 +3,4 @@" in ws.diff_zero_context()


def test_changed_files_since_a_commit(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    write(ws.path / "app" / "a.py", "A = 1\n")
    first = ws.commit_all("a")
    write(ws.path / "app" / "b.py", "B = 1\n")
    ws.commit_all("b")
    assert ws.changed_files() == ["app/a.py", "app/b.py"] and ws.changed_files(since=first) == ["app/b.py"]


def test_content_hash_and_restore(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    h0, ref = ws.content_hash("tests"), ws.head_sha()
    write(ws.path / "tests" / "test_calc.py", "def test_add():\n    pass\n")
    write(ws.path / "tests" / "test_new.py", "")
    assert ws.content_hash("tests") != h0
    ws.restore_dir(ref, "tests")
    assert ws.content_hash("tests") == h0 and not (ws.path / "tests" / "test_new.py").exists()


def test_content_hash_ignores_bytecode_and_missing_dir_is_empty(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    h0 = ws.content_hash("tests")
    write(ws.path / "tests" / "__pycache__" / "x.cpython-312.pyc", "junk")
    assert ws.content_hash("tests") == h0
    assert ws.content_hash("nope") == ws.content_hash("also_nope")


def test_restore_dir_removes_a_dir_the_ref_does_not_have(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    ref = ws.head_sha()
    write(ws.path / "extra" / "x.py", "X = 1\n")
    ws.commit_all("add extra")
    write(ws.path / "extra" / "y.py", "Y = 1\n")
    ws.restore_dir(ref, "extra")
    assert not (ws.path / "extra").exists() or not any((ws.path / "extra").iterdir())


def test_squash_merge_into_base(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    write(ws.path / "app" / "x.py", "X = 1\n")
    ws.commit_all("feat: x")
    sha = ws.squash_merge_into_base("feat: x (T00)")
    assert run_git(["rev-parse", "--abbrev-ref", "HEAD"], ws.path).strip() == "main"
    assert (ws.path / "app" / "x.py").exists() and sha == ws.head_sha()
    assert run_git(["log", "-1", "--format=%s"], ws.path).strip() == "feat: x (T00)"


def test_tree_lists_tracked_files_to_depth(origin_repo, tmp_path):
    ws = ws_for(origin_repo, tmp_path)
    write(ws.path / "app" / "a" / "b" / "deep.py", "")
    ws.commit_all("deep")
    tree = ws.tree(max_depth=2).splitlines()
    assert "app/calc.py" in tree and "app/a/..." in tree and "pyproject.toml" in tree
    assert not any("deep.py" in line for line in tree)


def test_run_git_raises_with_stderr(tmp_path):
    with pytest.raises(GitError, match="rev-parse"):
        run_git(["rev-parse", "HEAD"], tmp_path)


def test_prepare_with_a_relative_destination(origin_repo, tmp_path, monkeypatch):
    """The default runs_dir is relative ("runs"): the clone must land at dest, not dest.parent/dest."""
    monkeypatch.chdir(tmp_path)
    ws = Workspace.prepare(str(origin_repo), "main", Path("runs") / "r1" / "workspace", "forgeline/r1")
    assert ws.path == (tmp_path / "runs" / "r1" / "workspace").resolve() and ws.path.is_absolute()
    assert (ws.path / "app" / "calc.py").is_file() and not (tmp_path / "runs" / "r1" / "runs").exists()


def test_prepare_fetches_only_the_base_branch(origin_repo, tmp_path):
    """Agents may run `git log`/`git show`: other branches of the target (earlier PR branches, anything
    else pushed there) must not be readable from the workspace."""
    run_git(["checkout", "-q", "-b", "other"], origin_repo)
    write(origin_repo / "secret_solution.py", "ANSWER = 42\n")
    run_git(["add", "-A"], origin_repo)
    run_git(["commit", "-q", "-m", "a branch agents must not see"], origin_repo)
    run_git(["tag", "v-hidden"], origin_repo)
    run_git(["checkout", "-q", "main"], origin_repo)
    ws = ws_for(origin_repo, tmp_path)
    refs = run_git(["for-each-ref", "--format=%(refname)"], ws.path).split()
    assert not any("other" in r or "v-hidden" in r for r in refs)
    with pytest.raises(GitError):
        run_git(["show", "origin/other:secret_solution.py"], ws.path)
    assert "a branch agents must not see" not in run_git(["log", "--all", "--oneline"], ws.path)


def _commit(repo, rel, text, message):
    write(repo / rel, text)
    run_git(["add", "-A"], repo)
    run_git(["commit", "-q", "-m", message], repo)
    return run_git(["rev-parse", "HEAD"], repo).strip()


def test_prepare_at_a_pinned_commit_sees_only_its_history(origin_repo, tmp_path):
    """Benchmark tasks pin the full commit they were validated against; later commits on the target's
    main (features a task asks for, anything merged since) must not be readable from the workspace."""
    pinned = run_git(["rev-parse", "HEAD"], origin_repo).strip()
    later = _commit(origin_repo, "app/later.py", "LATER = True\n", "a commit after the pin")
    ws = Workspace.prepare(str(origin_repo), pinned, tmp_path / "ws", "forgeline/r1")
    assert (ws.base_ref, ws.base_sha, ws.branch) == (pinned, pinned, "forgeline/r1")
    assert run_git(["rev-parse", "--abbrev-ref", "HEAD"], ws.path).strip() == "forgeline/r1"
    assert run_git(["config", "core.autocrlf"], ws.path).strip() == "false"
    assert not (ws.path / "app" / "later.py").exists()
    with pytest.raises(GitError):
        run_git(["cat-file", "-e", later], ws.path)


def test_squash_merge_onto_a_pinned_commit(origin_repo, tmp_path):
    pinned = run_git(["rev-parse", "HEAD"], origin_repo).strip()
    _commit(origin_repo, "app/later.py", "LATER = True\n", "a commit after the pin")
    ws = Workspace.prepare(str(origin_repo), pinned, tmp_path / "ws", "forgeline/r1")
    write(ws.path / "app" / "calc.py", "def add(a, b):\n    return b + a\n")
    ws.commit_all("refactor: swap operands")
    merged = ws.squash_merge_into_base("squash")
    assert run_git(["rev-parse", f"{merged}^"], ws.path).strip() == pinned
    assert "b + a" in run_git(["show", f"{merged}:app/calc.py"], ws.path)
