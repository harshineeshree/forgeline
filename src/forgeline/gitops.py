"""The run's git workspace: a fresh clone on its own branch, with helpers the gates need."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

EXCLUDES = (".forgeline/", ".forgeline_holdout/", ".coverage", ".pytest_cache/", "__pycache__/")
BOT_NAME = "Forgeline Bot"
BOT_EMAIL = "forgeline-bot@users.noreply.github.com"
FULL_SHA = re.compile(r"[0-9a-f]{40}")


class GitError(RuntimeError):
    """A git command failed; the message carries its stderr."""


def run_git(args: list[str], cwd: Path | str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        check=False,
    )
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout


class Workspace:
    def __init__(self, path: Path, base_ref: str, base_sha: str, branch: str) -> None:
        self.path = Path(path)
        self.base_ref = base_ref
        self.base_sha = base_sha
        self.branch = branch

    @classmethod
    def prepare(cls, repo_url: str, base_ref: str, dest: Path, branch: str) -> Workspace:
        dest = Path(dest).resolve()  # git clone runs in dest.parent: a relative dest would nest inside it
        dest.parent.mkdir(parents=True, exist_ok=True)
        if FULL_SHA.fullmatch(base_ref):
            # A pinned commit (benchmark tasks): fetch only it and its history, so commits made after it
            # (features a task asks for, anything merged since) stay unreadable too.
            run_git(["init", "--quiet", str(dest)], dest.parent)
            run_git(["config", "core.autocrlf", "false"], dest)
            run_git(["remote", "add", "origin", repo_url], dest)
            run_git(["fetch", "--quiet", "--no-tags", "origin", base_ref], dest)
            run_git(["checkout", "-q", "--detach", base_ref], dest)
        else:
            # Only the base branch, no tags, no shared object store: agents may run `git log`/`git show`, and
            # other branches of the target (earlier PR branches, anything else pushed there) must stay unreadable.
            clone = [
                "clone",
                "--quiet",
                "--single-branch",
                "--no-tags",
                "--no-local",
                "--config",
                "core.autocrlf=false",
            ]
            run_git([*clone, "--branch", base_ref, repo_url, str(dest)], dest.parent)
        run_git(["checkout", "-q", "-b", branch], dest)
        exclude = dest / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with open(exclude, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n# forgeline\n" + "\n".join(EXCLUDES) + "\n")
        run_git(["config", "user.name", BOT_NAME], dest)
        run_git(["config", "user.email", BOT_EMAIL], dest)
        base_sha = run_git(["rev-parse", "HEAD"], dest).strip()
        return cls(dest, base_ref, base_sha, branch)

    def _git(self, *args: str) -> str:
        return run_git(list(args), self.path)

    def head_sha(self) -> str:
        return self._git("rev-parse", "HEAD").strip()

    def commit_all(self, message: str) -> str | None:
        """Stage everything (excluded noise stays out) and commit; ``None`` when nothing changed."""
        self._git("add", "-A")
        if not self._git("status", "--porcelain").strip():
            return None
        self._git("commit", "-q", "-m", message)
        return self.head_sha()

    def diff(self) -> str:
        return self._git("diff", "--no-color", self.base_sha, "HEAD")

    def diff_zero_context(self) -> str:
        return self._git("diff", "--no-color", "-U0", self.base_sha, "HEAD")

    def changed_files(self, since: str | None = None) -> list[str]:
        out = self._git("diff", "--name-only", since or self.base_sha, "HEAD")
        return sorted(line for line in out.splitlines() if line)

    def content_hash(self, rel_dir: str) -> str:
        """Fingerprint of every file under ``rel_dir`` (bytecode ignored); detects any test edit."""
        root = self.path / rel_dir
        h = hashlib.sha256()
        if root.is_dir():
            files = [
                p
                for p in root.rglob("*")
                if p.is_file() and "__pycache__" not in p.relative_to(self.path).parts and p.suffix != ".pyc"
            ]
            for p in sorted(files, key=lambda q: q.relative_to(self.path).as_posix()):
                h.update(p.relative_to(self.path).as_posix().encode("utf-8") + b"\0")
                h.update(hashlib.sha256(p.read_bytes()).digest())
        return h.hexdigest()

    def restore_dir(self, ref: str, rel_dir: str) -> None:
        """Make ``rel_dir`` exactly as it is at ``ref``: edits reverted, new files removed."""
        if self._git("ls-tree", "-d", ref, "--", rel_dir).strip():
            self._git("checkout", ref, "--", rel_dir)
        else:
            self._git("rm", "-r", "-q", "--ignore-unmatch", "--", rel_dir)
        self._git("clean", "-fdq", "--", rel_dir)

    def tree(self, max_depth: int = 3) -> str:
        """Tracked files, with anything deeper than ``max_depth`` folded into ``dir/...``."""
        lines: set[str] = set()
        for rel in self._git("ls-files").splitlines():
            parts = rel.split("/")
            lines.add(rel if len(parts) <= max_depth else "/".join(parts[:max_depth]) + "/...")
        return "\n".join(sorted(lines))

    def squash_merge_into_base(self, message: str) -> str:
        self._git("checkout", "-q", self.base_ref)
        self._git("merge", "--squash", self.branch)
        self._git("commit", "-q", "-m", message)
        return self.head_sha()
