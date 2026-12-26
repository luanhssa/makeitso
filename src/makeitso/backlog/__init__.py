"""Backlog adapters. Each one reads issues and keeps the state comment."""
from __future__ import annotations

from typing import Optional


class BacklogError(Exception):
    """The backlog could not be reached or refused the request. status is the HTTP one, when there was an answer."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class Comment:
    def __init__(self, comment_id: str, body: str):
        self.id = comment_id
        self.body = body


class Backlog:
    """Interface every adapter implements."""

    # False: the backlog holds no state comment and the task state lives only in the user's makeitso folder.
    keeps_state = True

    def normalize(self, ref: str) -> str:
        """Full, stable ref from what the user typed (#12 -> owner/repo#12)."""
        raise NotImplementedError

    def issue(self, ref: str) -> dict:
        """{ref, title, body, state, url, labels, parent, children, related}."""
        raise NotImplementedError

    def find_state_comment(self, ref: str) -> Optional[Comment]:
        raise NotImplementedError

    def get_comment(self, ref: str, comment_id: str) -> Optional[Comment]:
        raise NotImplementedError

    def create_comment(self, ref: str, body: str) -> Comment:
        raise NotImplementedError

    def update_comment(self, ref: str, comment_id: str, body: str) -> Comment:
        raise NotImplementedError

    def url(self, ref: str) -> Optional[str]:
        """Web link to the issue, when the ref alone gives it."""
        return None

    def hint(self, event: str, ref: str) -> Optional[str]:
        """What the agent must do in the backlog after an event (start, ship), or None."""
        return None


def from_config(cfg: dict) -> Backlog:
    kind = cfg["backlog"]["type"]
    if kind == "github":
        from makeitso.backlog.github import GitHub
        return GitHub(cfg["backlog"].get("repo"))
    if kind == "jira":
        from makeitso.backlog.jira import Jira
        b = cfg["backlog"]
        return Jira(b["site"], b["project"], b.get("transitions"))
    raise BacklogError(f"backlog '{kind}' is not supported yet")


def from_ref(ref: str) -> Optional[Backlog]:
    """Adapter to read an issue whose ref already says where it is (owner/repo#12 or its URL), else None."""
    from makeitso.backlog import github
    return github.GitHub() if github.names_repo(ref) else None
