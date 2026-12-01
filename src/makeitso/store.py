"""Where task state lives: a comment on the issue, with a local cache.

The comment is the source of truth, so any machine can pick a task up.
The cache (.makeitso/ at the repo root, never committed) keeps:
- current: the ref of the task this checkout works on;
- <key>/cache.json: comment id, a hash of the body last seen, the state, and
  whether a local change still has to reach the issue.

Before writing, the comment is read again. If its body is not the one last
seen, someone else changed it: the write stops with a ConflictError instead of
overwriting their change.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Optional, Tuple

from makeitso import i18n, task
from makeitso.backlog import Backlog, BacklogError

DIR = ".makeitso"


class ConflictError(Exception):
    """The state comment changed since this checkout last read it."""


class NoTaskError(Exception):
    """No current task in this checkout."""


class Store:
    def __init__(self, root: Path, backlog: Backlog, config: Optional[dict] = None):
        self.root = root
        self.backlog = backlog
        self.config = config or {}
        self.dir = root / DIR

    def task_dir(self) -> Path:
        """Folder of the current task's local files (cache, verify log)."""
        return self._cache_path(self.current()).parent

    # --- current task --------------------------------------------------------

    def current(self) -> str:
        try:
            ref = (self.dir / "current").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            ref = ""
        if not ref:
            raise NoTaskError("no current task: run makeitso task start <issue>")
        return ref

    def _set_current(self, ref: str) -> None:
        self.ensure_dir()
        _write(self.dir / "current", ref + "\n")

    # --- start, load, save ---------------------------------------------------

    def start(self, ref: str, risk: Optional[str], title: Optional[str] = None) -> Tuple[dict, bool]:
        """Create the state comment, or resume the one on the issue.

        Returns (state, created). A backlog that keeps no state starts from the local cache and needs title.
        """
        ref = self.backlog.normalize(ref)
        if not self.backlog.keeps_state:
            return self._start_local(ref, risk, title)
        comment = self.backlog.find_state_comment(ref)
        if comment:
            state = task.parse(comment.body)
            self._set_current(ref)
            self._save_cache(ref, comment.id, comment.body, state, pending=False)
            if risk and risk != state["task"]["risk"]:
                state = self.save(task.set_risk(state, risk))
            return state, False
        info = self.backlog.issue(ref)
        state = task.new(ref, info["title"], risk or "medium")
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
        state = task.new(ref, title, risk or "medium")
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
        """State of the current task, refreshed from the issue when it is reachable."""
        ref = self.current()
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
                _warn(f"backlog unreachable, using the local copy ({exc})")
                return cache["state"]
            raise
        if comment is None:
            raise NoTaskError(f"no state comment on {ref}: run makeitso task start {ref}")
        state = task.parse(comment.body)
        self._save_cache(ref, comment.id, comment.body, state, pending=False)
        return state

    def save(self, state: dict) -> dict:
        """Write state to the issue. Keeps it locally as pending if that fails."""
        ref = self.current()
        if not self.backlog.keeps_state:
            self._save_cache(ref, None, None, state, pending=False)
            return state
        cache = self._read_cache(ref)
        body = task.render(state, i18n.language(self.config))
        self._save_cache(ref, cache.get("comment_id"), None, state, pending=True,
                         seen=cache.get("seen"))
        try:
            remote = self.backlog.get_comment(ref, cache["comment_id"]) if cache.get("comment_id") else None
        except BacklogError as exc:
            _warn(f"backlog unreachable, change kept locally and sent on the next command ({exc})")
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
            _warn(f"could not write to the backlog, change kept locally ({exc})")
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
        return self.dir / _key(ref) / "cache.json"

    def _read_cache(self, ref: str) -> dict:
        try:
            return json.loads(self._cache_path(ref).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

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
        self.dir.mkdir(exist_ok=True)
        ignore = self.dir / ".gitignore"
        if not ignore.exists():
            _write(ignore, "*\n")


def _key(ref: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", ref).strip("-")


def _hash(body: Optional[str]) -> Optional[str]:
    if body is None:
        return None
    return hashlib.sha256(body.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _write(path: Path, text: str) -> None:
    """Write through a temp file so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _warn(msg: str) -> None:
    import sys
    print(f"warning: {msg}", file=sys.stderr)
