"""Where task state lives: a comment on the issue, with a local cache.

The comment is the source of truth, so any machine can pick a task up.
The cache lives in a folder of the user, outside the checkout, so every worktree
of a repo sees it (MAKEITSO_HOME, default ~/.claude/makeitso):
- <backlog>/<namespace>/<key>/cache.json: comment id, a hash of the body last
  seen, the state, and whether a local change still has to reach the issue
  (github/<owner>/<repo>/<n>, jira/<site>/<KEY>). For a backlog that keeps no
  state (Jira) this file is the state;
- checkouts/<hash of its path>.json: the task the checkout started last;
- repos/<hash of its git folder>/<ref>.json: a task the repo knows, so a worktree
  finds its task by the key in its branch name.
One small file for each, because sessions of every repo write here at the same time.

A .makeitso/ folder left by older versions at the checkout root is moved here
the first time the checkout is used.

Before writing, the comment is read again. If its body is not the one last
seen, someone else changed it: the write stops with a ConflictError instead of
overwriting their change.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import List, Optional, Tuple

from makeitso import config as configmod
from makeitso import i18n, task
from makeitso.backlog import Backlog, BacklogError

LEGACY_DIR = ".makeitso"
KEEP_COUNTS = 200  # test counts kept per repo, one per tree verified
GITHUB_REF = re.compile(r"^([^/#\s]+)/([^/#\s]+)#(\d+)$")
BRANCH_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_]*-\d+|\d+)(?=$|[-_.])")


def home() -> Path:
    """The user's makeitso folder, shared by every checkout."""
    env = os.environ.get("MAKEITSO_HOME")
    return Path(env) if env else Path.home() / ".claude" / "makeitso"


def branch_key(branch: Optional[str]) -> Optional[str]:
    """Issue key in a branch name: feat/52-slug -> 52, feat/APN-526-slug -> APN-526."""
    if not branch:
        return None
    m = BRANCH_KEY.match(branch.rsplit("/", 1)[-1])
    return m.group(1) if m else None


class ConflictError(Exception):
    """The state comment changed since this checkout last read it."""


class NoTaskError(Exception):
    """No current task in this checkout."""


class Store:
    def __init__(self, root: Path, backlog: Optional[Backlog], config: Optional[dict] = None,
                 home_dir: Optional[Path] = None):
        self.root = root
        self.backlog = backlog
        self.config = config or {}
        self.dir = home_dir or home()
        self._ref: Optional[str] = None  # task last started or loaded: what save writes to
        self._offline = False  # the backlog failed since the last load: do not try (or warn) again in this command
        self._migrate()

    def task_dir(self) -> Path:
        """Folder of the current task's local files (cache, verify log)."""
        return self._cache_path(self.current()).parent

    # --- current task --------------------------------------------------------

    def current(self) -> str:
        """The task of this checkout: the one whose key is in the branch name, else the last one started here."""
        key = branch_key(configmod.branch(self.root))
        if key:
            known = [k for k in map(_read_json, self._repo_dir().glob("*.json")) if k.get("ref")]
            matches = [k for k in known if _ref_key(k["ref"]).upper() == key.upper()]
            if matches:
                return max(matches, key=lambda k: k.get("at", 0))["ref"]
        ref = _read_json(self._checkout_path()).get("ref")
        if not ref:
            raise NoTaskError("no current task: run makeitso task start <issue>")
        return ref

    def _set_current(self, ref: str) -> None:
        self._remember(ref)
        _write(self._checkout_path(), json.dumps({"path": _path_id(self.root), "ref": ref}, ensure_ascii=False))

    def _remember(self, ref: str) -> None:
        """Add ref to the tasks this repo knows, as the latest one."""
        _write(self._known_path(ref), json.dumps({"ref": ref, "at": time.time_ns()}, ensure_ascii=False))

    def _checkout_path(self) -> Path:
        return self.dir / "checkouts" / f"{_short_hash(_path_id(self.root))}.json"

    def _repo_dir(self) -> Path:
        return self.dir / "repos" / _short_hash(self._repo_id())

    def test_count(self, tree: Optional[str]) -> Optional[int]:
        """Tests a green verify ran on that code, in any task of this repo on this machine."""
        n = _read_json(self._counts_path()).get(tree or "")
        return n if isinstance(n, int) else None

    def remember_test_count(self, tree: str, n: int) -> None:
        counts = _read_json(self._counts_path())
        counts.pop(tree, None)
        counts[tree] = n
        _write(self._counts_path(), json.dumps(dict(list(counts.items())[-KEEP_COUNTS:])))

    def _counts_path(self) -> Path:
        return self._repo_dir() / "test-counts"

    def _known_path(self, ref: str) -> Path:
        return self._repo_dir() / f"{_key(ref)}.json"

    def clear(self) -> str:
        """Detach this checkout from its current task, for one already delivered. Returns its ref.

        The state stays where it is: start brings the task back. Other checkouts keep their own task.
        """
        ref = self.current()
        if self._read_cache(ref).get("pending"):
            self.load()  # send it now: no command of this checkout would
            if self._read_cache(ref).get("pending"):
                raise task.TaskError(f"{ref} has a local change not sent to the issue: try again online, "
                                     "or discard it with makeitso task drop-local")
        self._ref = None
        _remove(self._checkout_path())
        key = branch_key(configmod.branch(self.root))
        if key and _ref_key(ref).upper() == key.upper():  # found by the branch name: it would be found again
            _remove(self._known_path(ref))
        return ref

    def clear_delivered(self, number: int) -> bool:
        """clear, once for each checkout and pull request: a task started again after its merge stays."""
        path = self.task_dir() / "delivered.json"
        done = _read_json(path)
        here = _short_hash(_path_id(self.root))
        if done.get(here) == number:
            return False
        _write(path, json.dumps({**done, here: number}))
        self.clear()
        return True

    def pending(self) -> bool:
        """Whether the current task has a local change that has not reached the issue."""
        return bool(self._read_cache(self.current()).get("pending"))

    def _repo_id(self) -> str:
        """Same for every worktree of a repo: its shared git folder."""
        return _path_id(configmod.common_dir(self.root) or self.root)

    # --- start, load, save ---------------------------------------------------

    def start(self, ref: str, risk: Optional[str], title: Optional[str] = None) -> Tuple[dict, bool]:
        """Create the state comment, or resume the one on the issue.

        Returns (state, created). A backlog that keeps no state starts from the local cache and needs title.
        """
        ref = self._ref = self.backlog.normalize(ref)
        if not self.backlog.keeps_state:
            return self._start_local(ref, risk, title)
        comment = self.backlog.find_state_comment(ref)
        if comment:
            self._set_current(ref)
            cache = self._read_cache(ref)
            if cache.get("pending"):  # a change made offline: send it, do not read the issue over it
                state = self.save(cache["state"])
            else:
                state = task.parse(comment.body)
                self._save_cache(ref, comment.id, comment.body, state, pending=False)
            if risk and risk != state["task"]["risk"]:
                state = self.save(task.set_risk(state, risk))
            return state, False
        info = self.backlog.issue(ref)
        state = task.new(ref, info["title"], risk or "medium", design=True)
        created = self.backlog.create_comment(ref, task.render(state, i18n.language(self.config)))
        self._set_current(ref)
        self._save_cache(ref, created.id, created.body, state, pending=False)
        return state, True

    def _start_local(self, ref: str, risk: Optional[str], title: Optional[str]) -> Tuple[dict, bool]:
        state = self._read_cache(ref).get("state")
        if state:
            self._set_current(ref)
            if title and title != state["task"]["title"]:
                state = self.save(task.change(state, lambda s: s["task"].__setitem__("title", title)))
            if risk and risk != state["task"]["risk"]:
                state = self.save(task.set_risk(state, risk))
            return state, False
        if not title:
            raise task.TaskError(f"{ref}: pass --title (makeitso does not read this backlog)")
        state = task.new(ref, title, risk or "medium", design=True)
        self._set_current(ref)
        self._save_cache(ref, None, None, state, pending=False)
        return state, True

    def cached(self) -> Optional[dict]:
        """Local copy of the current task, without touching the network. None when there is none."""
        try:
            ref = self.current()
        except NoTaskError:
            return None
        return self._read_cache(ref).get("state")

    def load(self) -> dict:
        """State of the current task, refreshed from the issue when it is reachable.

        Raises ConflictError when a local change is waiting and the issue changed too: a command that writes
        stops there. Commands that only show the state use read().
        """
        self._offline = False
        ref = self._ref = self.current()
        cache = self._read_cache(ref)
        if not self.backlog.keeps_state:
            if not cache.get("state"):
                raise NoTaskError(f"no local state for {ref}: run makeitso task start {ref} --title ...")
            return cache["state"]
        if cache.get("pending"):
            # A local change never reached the issue: push it first.
            return self.save(cache["state"])
        try:
            comment = self.backlog.get_comment(ref, cache["comment_id"]) if cache else None
            if comment is None:
                comment = self.backlog.find_state_comment(ref)
        except BacklogError as exc:
            if cache:
                self._warn_offline(exc)
                return cache["state"]
            raise
        if comment is None:
            raise NoTaskError(f"no state comment on {ref}: run makeitso task start {ref}")
        state = task.parse(comment.body)
        self._save_cache(ref, comment.id, comment.body, state, pending=False)
        return state

    def read(self) -> dict:
        """Like load, but a conflict shows the local copy with a warning instead of failing."""
        try:
            return self.load()
        except ConflictError as exc:
            _warn(f"{exc} Showing the local copy.")
            return self._read_cache(self.current())["state"]

    def _warn_offline(self, exc: Exception) -> None:
        self._offline = True
        _warn(f"backlog unreachable, using the local copy; changes stay here and are sent on the next command ({exc})")

    def save(self, state: dict) -> dict:
        """Write state to the issue. Keeps it locally as pending if that fails.

        It goes to the task that was started or loaded, even if the branch, and so the current task, is another one.
        """
        ref = self._ref or self.current()
        if not self.backlog.keeps_state:
            self._save_cache(ref, None, None, state, pending=False)
            return state
        cache = self._read_cache(ref)
        body = task.render(state, i18n.language(self.config))
        self._save_cache(ref, cache.get("comment_id"), None, state, pending=True,
                         seen=cache.get("seen"))
        if self._offline:
            return state
        try:
            remote = self.backlog.get_comment(ref, cache["comment_id"]) if cache.get("comment_id") else None
        except BacklogError as exc:
            self._warn_offline(exc)
            return state
        if remote is None:
            raise ConflictError(f"the state comment on {ref} is gone: run makeitso task start {ref}")
        if _hash(remote.body) == _hash(body):
            self._save_cache(ref, remote.id, remote.body, state, pending=False)
            return state
        if _hash(remote.body) != cache.get("seen"):
            raise ConflictError(
                f"the state on {ref} changed elsewhere since this checkout read it; "
                "local change not sent. Run makeitso task drop-local to discard it and reload."
            )
        try:
            written = self.backlog.update_comment(ref, remote.id, body)
        except BacklogError as exc:
            self._warn_offline(exc)
            return state
        self._save_cache(ref, written.id, written.body, state, pending=False)
        return state

    def drop_local(self) -> None:
        """Forget a pending local change; the next load reads the issue."""
        ref = self.current()
        cache = self._read_cache(ref)
        if cache:
            cache["pending"] = False
            cache["seen"] = None
            _write(self._cache_path(ref), json.dumps(cache, ensure_ascii=False))

    # --- cache ---------------------------------------------------------------

    def _cache_path(self, ref: str) -> Path:
        return self.dir.joinpath(*self._task_parts(ref), "cache.json")

    def _task_parts(self, ref: str) -> List[str]:
        m = GITHUB_REF.match(ref)
        if m:
            return ["github", _key(m.group(1)), _key(m.group(2)), m.group(3)]
        site = (self.config.get("backlog") or {}).get("site") or getattr(self.backlog, "site", None) or "local"
        return ["jira", _key(site), _key(ref)]

    def _read_cache(self, ref: str) -> dict:
        return _read_json(self._cache_path(ref))

    def _save_cache(self, ref, comment_id, body, state, pending, seen=None) -> None:
        self.ensure_dir()
        data = {
            "ref": ref,
            "comment_id": comment_id,
            "seen": _hash(body) if body is not None else seen,
            "pending": pending,
            "state": state,
        }
        _write(self._cache_path(ref), json.dumps(data, ensure_ascii=False))

    def ensure_dir(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)

    # --- older versions ------------------------------------------------------

    def _migrate(self) -> None:
        """Move the state an older version kept in <checkout>/.makeitso/ to the user's folder.

        Files already in the user's folder win. The old folder stays, with current renamed, as a backup.
        """
        legacy = self.root / LEGACY_DIR
        current = legacy / "current"
        if not current.is_file():
            return
        try:
            ref = current.read_text(encoding="utf-8").strip()
            for cache in legacy.glob("*/cache.json"):
                try:
                    old_ref = json.loads(cache.read_text(encoding="utf-8")).get("ref")
                except (OSError, ValueError):
                    continue
                if not old_ref:
                    continue
                dest = self._cache_path(old_ref).parent
                for f in cache.parent.iterdir():
                    if f.is_file() and not (dest / f.name).exists():
                        dest.mkdir(parents=True, exist_ok=True)
                        _write(dest / f.name, f.read_text(encoding="utf-8"))
                if old_ref != ref:
                    self._remember(old_ref)
            if ref:
                self._set_current(ref)
            os.replace(current, legacy / "current.migrated")
        except OSError as exc:
            _warn(f"could not move {legacy} to {self.dir} ({exc})")


def _ref_key(ref: str) -> str:
    """owner/repo#12 -> 12; APN-526 -> APN-526."""
    m = GITHUB_REF.match(ref)
    return m.group(3) if m else ref


def _path_id(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _key(ref: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", ref).strip("-")


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _hash(body: Optional[str]) -> Optional[str]:
    if body is None:
        return None
    return hashlib.sha256(body.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _write(path: Path, text: str) -> None:
    """Write through a temp file so a crash never leaves half a file.

    Its name is unique: hooks and agents write the same file at the same time.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(path.parent), prefix=path.name + ".",
                                      suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(text)
        _replace(tmp.name, path)
    except BaseException:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> dict:
    """The object in a local file; empty when the file is missing or broken."""
    try:
        data = json.loads(_patiently(lambda: path.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _replace(src: str, dest: Path) -> None:
    _patiently(lambda: os.replace(src, dest))


def _remove(path: Path) -> None:
    try:
        _patiently(lambda: os.unlink(path))
    except FileNotFoundError:
        pass


def _patiently(fn):
    """Run fn, trying again for a moment: Windows refuses a file another process is reading or replacing."""
    for wait in (0.01, 0.02, 0.05, 0.1, 0.2, None):
        try:
            return fn()
        except PermissionError:
            if os.name != "nt" or wait is None:
                raise
            time.sleep(wait)


def _warn(msg: str) -> None:
    import sys
    print(f"warning: {msg}", file=sys.stderr)
