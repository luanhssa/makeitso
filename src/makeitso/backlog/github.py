"""GitHub Issues through the gh CLI."""
from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Callable, Optional

from makeitso.backlog import Backlog, BacklogError, Comment
from makeitso.task import is_state_comment

Api = Callable[[str, str, Optional[dict]], Any]

REF_RE = re.compile(
    r"^(?:https://github\.com/(?P<u_repo>[\w.-]+/[\w.-]+)/issues/(?P<u_num>\d+)"
    r"|(?:(?P<repo>[\w.-]+/[\w.-]+))?#?(?P<num>\d+))/?$"
)
MENTION_RE = re.compile(r"(?:(?<![\w/])|(?<=\s))(?:([\w.-]+/[\w.-]+))?#(\d+)\b")
ISSUE_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      title body state url
      labels(first: 30) { nodes { name } }
      parent { number title state repository { nameWithOwner } }
      subIssues(first: 50) { nodes { number title state repository { nameWithOwner } } }
    }
  }
}
"""
PAGE = 100
HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)\s*$")  # how gh ends its error line: gh: Not Found (HTTP 404)


def gh_api(method: str, path: str, body: Optional[dict] = None) -> Any:
    """Call the GitHub API with gh. Raises BacklogError on failure."""
    args = ["gh", "api", "-X", method, path]
    if body is not None:
        args += ["--input", "-"]
    try:
        out = subprocess.run(
            args, input=json.dumps(body) if body is not None else None,
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    except FileNotFoundError:
        raise BacklogError("gh is not installed") from None
    except subprocess.TimeoutExpired:
        raise BacklogError(f"gh api {path}: timed out") from None
    if out.returncode != 0:
        lines = (out.stderr or out.stdout).strip().splitlines()
        msg = lines[-1] if lines else "failed"
        status = HTTP_STATUS.search(msg)
        raise BacklogError(f"gh api {path}: {msg}", int(status.group(1)) if status else None)
    return json.loads(out.stdout) if out.stdout.strip() else None


def dig(data: Any, *keys: str) -> Any:
    """data[k1][k2]... in a GraphQL answer, or None when a level is missing or null."""
    for key in keys:
        data = (data or {}).get(key)
    return data


def nodes(data: Any, *keys: str) -> list:
    """The nodes of a GraphQL connection, without the null ones (no access to them); empty when it is null."""
    return [n for n in dig(data, *keys, "nodes") or [] if n]


def names_repo(ref: str) -> bool:
    """Whether ref says its repository: owner/repo#12 or an issue URL, not #12."""
    m = REF_RE.match(ref.strip())
    return bool(m and (m.group("u_repo") or m.group("repo")))


def current_repo() -> str:
    try:
        out = subprocess.run(
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise BacklogError("gh could not read the current repo") from None
    if out.returncode != 0 or not out.stdout.strip():
        raise BacklogError("set backlog.repo in .claude/makeitso.json (gh found no repo here)")
    return out.stdout.strip()


class GitHub(Backlog):
    def __init__(self, repo: Optional[str] = None, api: Api = gh_api,
                 repo_lookup: Callable[[], str] = current_repo):
        self._repo = repo
        self._api = api
        self._repo_lookup = repo_lookup

    @property
    def repo(self) -> str:
        if not self._repo:
            self._repo = self._repo_lookup()
        return self._repo

    def normalize(self, ref: str) -> str:
        repo, num = self._split(ref)
        return f"{repo}#{num}"

    def _split(self, ref: str):
        m = REF_RE.match(ref.strip())
        if not m:
            raise BacklogError(f"not a GitHub issue: {ref}")
        repo = m.group("u_repo") or m.group("repo") or self.repo
        return repo, int(m.group("u_num") or m.group("num"))

    def issue(self, ref: str) -> dict:
        repo, num = self._split(ref)
        owner, name = repo.split("/")
        data = self._api("POST", "graphql", {
            "query": ISSUE_QUERY, "variables": {"owner": owner, "name": name, "number": num},
        })
        node = dig(data, "data", "repository", "issue")
        if not node:
            raise BacklogError(f"issue not found: {repo}#{num}")
        children = nodes(node, "subIssues")
        parent = node.get("parent")
        linked = {f"{repo}#{num}"}
        linked |= {_short(c) for c in children}
        if parent:
            linked.add(_short(parent))
        return {
            "ref": f"{repo}#{num}",
            "title": node["title"],
            "state": node["state"].lower(),
            "url": node["url"],
            "labels": [n["name"] for n in nodes(node, "labels")],
            "parent": _link(parent) if parent else None,
            "children": [_link(c) for c in children],
            "related": _mentions(node.get("body") or "", repo, linked),
            "body": node.get("body") or "",
        }

    def find_state_comment(self, ref: str) -> Optional[Comment]:
        repo, num = self._split(ref)
        page = 1
        while True:
            items = self._api("GET", f"repos/{repo}/issues/{num}/comments?per_page={PAGE}&page={page}", None) or []
            for c in items:
                if is_state_comment(c.get("body") or ""):
                    return Comment(str(c["id"]), c["body"])
            if len(items) < PAGE:
                return None
            page += 1

    def get_comment(self, ref: str, comment_id: str) -> Optional[Comment]:
        repo, _ = self._split(ref)
        try:
            c = self._api("GET", f"repos/{repo}/issues/comments/{comment_id}", None)
        except BacklogError as exc:
            if exc.status == 404:
                return None
            raise
        return Comment(str(c["id"]), c["body"])

    def create_comment(self, ref: str, body: str) -> Comment:
        repo, num = self._split(ref)
        c = self._api("POST", f"repos/{repo}/issues/{num}/comments", {"body": body})
        return Comment(str(c["id"]), c["body"])

    def update_comment(self, ref: str, comment_id: str, body: str) -> Comment:
        repo, _ = self._split(ref)
        c = self._api("PATCH", f"repos/{repo}/issues/comments/{comment_id}", {"body": body})
        return Comment(str(c["id"]), c["body"])


def _short(node: dict) -> str:
    return f"{node['repository']['nameWithOwner']}#{node['number']}"


def _link(node: dict) -> dict:
    return {"ref": _short(node), "title": node["title"], "state": node["state"].lower()}


def _mentions(body: str, repo: str, skip: set) -> list:
    """Issues the body mentions (#12, owner/repo#12), minus parent, children and self."""
    found = []
    for m in MENTION_RE.finditer(body):
        ref = f"{m.group(1) or repo}#{m.group(2)}"
        if ref not in skip and ref not in found:
            found.append(ref)
    return found
