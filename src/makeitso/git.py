"""The few git facts makeitso needs."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional


class GitError(Exception):
    """git is missing or the folder is not a repository."""


def _git(root: Path, *args: str, env: Optional[dict] = None) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=str(root), env=env, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise GitError("git not found") from None
    if out.returncode != 0:
        raise GitError(f"git {args[0]}: {out.stderr.strip().splitlines()[-1] if out.stderr.strip() else 'failed'}")
    return out.stdout.strip()


def tree(root: Path) -> str:
    """Hash of the working copy as it is now: tracked and untracked files, not ignored ones.

    Committing the same content gives the same hash, so a verify run before the commit still
    counts after it. Uses a copy of the index, so the real index is never touched.
    """
    index = Path(_git(root, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = root / index
    with tempfile.TemporaryDirectory() as tmp:
        tmp_index = Path(tmp) / "index"
        if index.exists():
            shutil.copyfile(index, tmp_index)
        env = dict(os.environ, GIT_INDEX_FILE=str(tmp_index))
        _git(root, "add", "-A", env=env)
        return _git(root, "write-tree", env=env)


def remote_ref_with(start: Path, rel: str) -> Optional[str]:
    """The remote branch (origin/HEAD, origin/main, origin/master) that has `rel`, when the checkout lacks it."""
    try:
        top = Path(_git(start, "rev-parse", "--show-toplevel"))
    except (GitError, OSError):
        return None
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        try:
            if _git(top, "ls-tree", "--name-only", ref, "--", rel):
                return _git(top, "rev-parse", "--abbrev-ref", ref) if ref == "origin/HEAD" else ref
        except GitError:
            continue
    return None


def tree_or_none(root: Path) -> Optional[str]:
    try:
        return tree(root)
    except GitError:
        return None


class Repo:
    """Git commands ship needs. Tests replace it with a fake."""

    def __init__(self, root: Path):
        self.root = root

    def branch(self) -> str:
        return _git(self.root, "rev-parse", "--abbrev-ref", "HEAD")

    def head_tree(self) -> str:
        return _git(self.root, "rev-parse", "HEAD^{tree}")

    def dirty(self) -> bool:
        return bool(_git(self.root, "status", "--porcelain", "--untracked-files=no"))

    def changed_files(self, base: str) -> list:
        """Files changed on this branch since it left base (origin/base when it exists)."""
        for ref in (f"origin/{base}", base):
            try:
                out = _git(self.root, "diff", "--name-only", f"{ref}...HEAD")
            except GitError:
                continue
            return [line for line in out.splitlines() if line]
        raise GitError(f"base branch {base} not found")

    def push(self, branch: str) -> None:
        _git(self.root, "push", "-u", "origin", branch)
