"""The few git facts makeitso needs."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Sequence

from makeitso.globs import path_matcher


# owner/name at the end of https://host/owner/name.git, ssh://git@host/owner/name or git@host:owner/name.git.
# A local path (also C:/x/y) is not one.
REMOTE_URL = re.compile(r"^(?:(?:https?|ssh|git)://.+/|[^/\\:]{2,}:(?!//)(?:.*/)?)([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


class GitError(Exception):
    """git is missing or the folder is not a repository."""


def _git(root: Path, *args: str, env: Optional[dict] = None, stdin: Optional[str] = None) -> str:
    # quotePath off: paths come as they are ("ação.txt", not "a\\303\\247..."), so globs match them.
    try:
        out = subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=str(root), env=env, input=stdin, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise GitError("git not found") from None
    if out.returncode != 0:
        raise GitError(f"git {args[0]}: {out.stderr.strip().splitlines()[-1] if out.stderr.strip() else 'failed'}")
    return out.stdout.strip()


def tree(root: Path, ignore_dirty: Sequence[str] = ()) -> str:
    """Hash of the working copy as it is now: tracked and untracked files, not ignored ones.

    Committing the same content gives the same hash, so a verify run before the commit still
    counts after it. Tracked files that match ignore_dirty count as they are in the index, so a tool
    that rewrites them does not change the hash. Uses a copy of the index, so the real index is never touched.
    """
    index = Path(_git(root, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = root / index
    with tempfile.TemporaryDirectory() as tmp:
        tmp_index = Path(tmp) / "index"
        if index.exists():
            # With the date of the original: git trusts an entry older than the index without reading the
            # file, so a newer copy would hide a same-size edit made right after a git add.
            shutil.copy2(index, tmp_index)
        env = dict(os.environ, GIT_INDEX_FILE=str(tmp_index))
        kept = _index_entries(root, ignore_dirty) if ignore_dirty else ""
        _git(root, "add", "-A", env=env)
        if kept:
            _git(root, "update-index", "-z", "--index-info", env=env, stdin=kept)
        return _git(root, "write-tree", env=env)


def _index_entries(root: Path, patterns: Sequence[str]) -> str:
    """Index entries of the changed tracked files that match patterns, as update-index --index-info reads them."""
    match = path_matcher(list(patterns))
    changed = {f for f in _git(root, "ls-files", "-m", "-z", "--full-name").split("\0") if f and match(f)}
    if not changed:
        return ""
    out = []
    for entry in _git(root, "ls-files", "-s", "-z", "--full-name").split("\0"):
        info, _, path = entry.partition("\t")
        if path in changed and info.endswith(" 0"):  # other stages are a merge in progress
            out.append(entry + "\0")
    return "".join(out)


def changed_between(root: Path, old: str, new: str) -> list:
    """Files that differ between two trees."""
    return _git(root, "diff", "--name-only", old, new).splitlines()


def files_hash(root: Path, tree_sha: str, patterns: Sequence[str]) -> str:
    """Hash of the files of a tree that match the globs: names, modes and content."""
    match = path_matcher(list(patterns))
    entries = _git(root, "ls-tree", "-r", "-z", "--full-tree", tree_sha).split("\0")
    kept = [e for e in entries if e and match(e.partition("\t")[2])]
    return hashlib.sha1("\0".join(kept).encode("utf-8", "surrogatepass")).hexdigest()


def pr_merged(root: Path, number: int, bases: Sequence[str], since: str) -> bool:
    """Whether a base branch, as last fetched, has the merge or squash commit GitHub makes for a pull request.

    Reads only local refs. A rebase merge, or a squash with an edited title, leaves no number and is not seen.
    """
    subject = re.compile(rf"\(#{number}\)$|^Merge pull request #{number} from ")
    for base in dict.fromkeys(bases):
        try:
            out = _git(root, "log", "--format=%s", "--fixed-strings", f"--grep=#{number}", f"--since={since}",
                       f"refs/remotes/origin/{base}", "--")
        except (GitError, OSError):
            continue
        if any(subject.search(line) for line in out.splitlines()):
            return True
    return False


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


def tree_or_none(root: Path, ignore_dirty: Sequence[str] = ()) -> Optional[str]:
    try:
        return tree(root, ignore_dirty)
    except GitError:
        return None


def base_tree(root: Path, base: Optional[str] = None) -> Optional[str]:
    """Tree of the commit where the branch left base (default: the remote's default branch). Never uses the network."""
    repo = Repo(root)
    try:
        base = base or repo.default_branch(ask_remote=False)
        return _git(root, "rev-parse", repo.merge_base(base) + "^{tree}")
    except (GitError, OSError):
        return None


class Repo:
    """Git commands ship needs. Tests replace it with a fake."""

    def __init__(self, root: Path):
        self.root = root

    def branch(self) -> str:
        return _git(self.root, "rev-parse", "--abbrev-ref", "HEAD")

    def head_tree(self) -> str:
        return _git(self.root, "rev-parse", "HEAD^{tree}")

    def dirty_files(self) -> list:
        """Tracked files with uncommitted changes (a rename gives its new path)."""
        # v2 lines start with their kind, so the stripped output keeps every field.
        out = _git(self.root, "status", "--porcelain=v2", "--untracked-files=no")
        fields = {"1": 8, "2": 9, "u": 10}  # fields before the path
        files = []
        for line in out.splitlines():
            n = fields.get(line[:1])
            if n is not None:
                files.append(line.split(" ", n)[n].split("\t")[0])
        return files

    def branch_tree(self, branch: str) -> str:
        """Tree of a local branch's last commit."""
        return _git(self.root, "rev-parse", f"refs/heads/{branch}^{{tree}}")

    def files_hash(self, tree_sha: str, patterns: Sequence[str]) -> str:
        return files_hash(self.root, tree_sha, patterns)

    def changed_between(self, old: str, new: str) -> list:
        return changed_between(self.root, old, new)

    def is_ancestor(self, older: str, newer: str) -> bool:
        """Whether local branch newer holds every commit of local branch older."""
        try:
            _git(self.root, "merge-base", "--is-ancestor", f"refs/heads/{older}", f"refs/heads/{newer}")
        except GitError:
            return False
        return True

    def changed_files(self, base: str, head: str = "HEAD") -> list:
        """Files changed on head (default: this branch) since it left base (origin/base when it exists)."""
        for ref in (f"origin/{base}", base):
            try:
                out = _git(self.root, "diff", "--name-only", f"{ref}...{head}")
            except GitError:
                continue
            return [line for line in out.splitlines() if line]
        raise GitError(f"base branch {base} not found")

    def merge_base(self, base: str) -> str:
        """Commit where this branch left base (origin/base when it exists)."""
        for ref in (f"origin/{base}", base):
            try:
                return _git(self.root, "merge-base", ref, "HEAD")
            except GitError:
                continue
        raise GitError(f"base branch {base} not found")

    def default_branch(self, ask_remote: bool = True) -> str:
        """The remote's default branch: origin/HEAD, else asked to the remote, else main or master if they exist."""
        try:
            return _git(self.root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").split("/", 1)[1]
        except GitError:
            pass  # a repo made with git init + remote add has no origin/HEAD
        try:
            out = _git(self.root, "ls-remote", "--symref", "origin", "HEAD") if ask_remote else ""
            for line in out.splitlines():
                if line.startswith("ref: refs/heads/"):
                    return line[len("ref: refs/heads/"):].split("\t")[0]
        except GitError:
            pass
        for ref in ("refs/remotes/origin/main", "refs/remotes/origin/master", "refs/heads/main", "refs/heads/master"):
            try:
                _git(self.root, "rev-parse", "--verify", "--quiet", ref)
            except GitError:
                continue
            return ref.rsplit("/", 1)[1]
        return "main"

    def origin(self) -> Optional[str]:
        """owner/name of the remote ship pushes to, or None when its URL does not say."""
        try:
            m = REMOTE_URL.match(_git(self.root, "remote", "get-url", "origin"))
        except GitError:
            return None
        return f"{m.group(1)}/{m.group(2)}" if m else None

    def push(self, branch: str) -> None:
        _git(self.root, "push", "-u", "origin", branch)
