"""Backlog adapters. Each one reads issues and keeps the state comment."""
from __future__ import annotations

from typing import Optional


class BacklogError(Exception):
    """The backlog could not be reached or refused the request."""


class Comment:
    def __init__(self, comment_id: str, body: str):
        self.id = comment_id
        self.body = body


class Backlog:
    """Interface every adapter implements."""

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


def from_config(cfg: dict) -> Backlog:
    kind = cfg["backlog"]["type"]
    if kind == "github":
        from makeitso.backlog.github import GitHub
        return GitHub(cfg["backlog"].get("repo"))
    raise BacklogError(f"backlog '{kind}' is not supported yet")
