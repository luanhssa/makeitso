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


def tree_or_none(root: Path) -> Optional[str]:
    try:
        return tree(root)
    except GitError:
        return None
