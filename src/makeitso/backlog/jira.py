"""Jira: keys like APP-123, with the task state kept only in the local cache.

The script never calls Jira. The agent reads issues, moves them between statuses and links the pull
request through the Atlassian MCP; the script only names what to do (hint) and builds the links.
"""
from __future__ import annotations

import re
from typing import Optional

from makeitso.backlog import Backlog, BacklogError

KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]+-\d+$")
URL_RE = re.compile(r"^https?://[^/\s]+/(?:.*[/?&=])?(?P<key>[A-Za-z][A-Za-z0-9_]+-\d+)(?:[/?&#].*)?$")


class Jira(Backlog):
    keeps_state = False

    def __init__(self, site: str, project: str, transitions: Optional[dict] = None):
        self.site = site
        self.project = project
        self.transitions = transitions or {}

    def normalize(self, ref: str) -> str:
        ref = ref.strip().rstrip("/")
        if ref.isdigit():
            return f"{self.project}-{ref}"
        if KEY_RE.match(ref):
            return ref.upper()
        m = URL_RE.match(ref)
        if m:
            return m.group("key").upper()
        raise BacklogError(f"not a Jira issue: {ref}")

    def url(self, ref: str) -> str:
        return f"https://{self.site}/browse/{self.normalize(ref)}"

    def issue(self, ref: str) -> dict:
        key = self.normalize(ref)
        return {
            "ref": key,
            "url": self.url(key),
            "note": "makeitso does not read Jira: read this issue with the Atlassian MCP",
        }

    def hint(self, event: str, ref: str) -> Optional[str]:
        key = self.normalize(ref)
        status = self.transitions.get(event)
        move = f"move {key} to '{status}' with the Atlassian MCP" if status else ""
        if event == "ship":
            link = f"comment the PR link on {key} with the Atlassian MCP"
            return f"{move}; {link}" if move else link
        return move or None
