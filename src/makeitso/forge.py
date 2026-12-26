"""Pull requests on GitHub through gh. The code host is GitHub even when the backlog is Jira."""
from __future__ import annotations

from typing import List, Optional
from urllib.parse import quote

from makeitso.backlog import BacklogError
from makeitso.backlog.github import Api, current_repo, dig, gh_api, nodes

FEEDBACK_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      comments(last: 50) { pageInfo { hasPreviousPage } nodes { author { login __typename } body url } }
      reviews(last: 30) { pageInfo { hasPreviousPage } nodes { author { login __typename } state body url } }
      reviewThreads(first: 100) { pageInfo { hasNextPage } nodes { isResolved isOutdated path line
        comments(first: 20) { pageInfo { hasNextPage } nodes { author { login __typename } body url } } } }
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { pageInfo { hasNextPage } nodes {
        __typename
        ... on CheckRun { name conclusion detailsUrl }
        ... on StatusContext { context state targetUrl }
      } } } } } }
    }
  }
}
"""
FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}


class GitHubPRs:
    def __init__(self, repo: Optional[str] = None, api: Api = gh_api, repo_lookup=current_repo):
        self._repo = repo
        self._api = api
        self._lookup = repo_lookup

    @property
    def repo(self) -> str:
        if self._repo is None:
            self._repo = self._lookup()
        return self._repo

    def _head_repo(self, origin: Optional[str]) -> str:
        """Repository the branch is pushed to: the PR's own, or a fork when origin is one.

        An origin with another name can also be an old name of the same repo, so GitHub is asked.
        """
        if not origin or origin.lower() == self.repo.lower():
            return self.repo
        try:
            return (self._api("GET", f"repos/{origin}", None) or {}).get("full_name") or self.repo
        except BacklogError as exc:
            if exc.status == 404:  # not on GitHub
                return self.repo
            raise

    def find(self, branch: str, origin: Optional[str] = None) -> Optional[dict]:
        """The open PR of a branch. origin: owner/name of the remote it is pushed to, when it may be a fork."""
        owner = self._head_repo(origin).split("/")[0]
        head = quote(f"{owner}:{branch}", safe=":/")
        pulls = self._api("GET", f"repos/{self.repo}/pulls?state=open&head={head}", None) or []
        return _pr(pulls[0]) if pulls else None

    def find_merged(self, branch: str, origin: Optional[str] = None) -> Optional[dict]:
        """The merged PR of a branch, if it has one."""
        owner = self._head_repo(origin).split("/")[0]
        head = quote(f"{owner}:{branch}", safe=":/")
        pulls = self._api("GET", f"repos/{self.repo}/pulls?state=closed&head={head}", None) or []
        done = [p for p in pulls if p.get("merged_at")]
        return _pr(done[0]) if done else None

    def is_fork(self, origin: Optional[str]) -> bool:
        """Whether branches are pushed to another repository than the PR's."""
        return self._head_repo(origin).lower() != self.repo.lower()

    def create(self, title: str, branch: str, base: str, body: str, origin: Optional[str] = None,
               draft: bool = False) -> dict:
        data = {"title": title, "head": branch, "base": base, "body": body}
        if draft:
            data["draft"] = True
        head = self._head_repo(origin)
        if head.lower() != self.repo.lower():
            owner, name = head.split("/", 1)
            data["head"] = f"{owner}:{branch}"
            data["head_repo"] = name  # GitHub needs it when both repos have the same owner
        return _pr(self._api("POST", f"repos/{self.repo}/pulls", data))

    def assign_author(self, number: int) -> Optional[str]:
        """Assign the PR to the authenticated user. Returns the login, or None when GitHub did not keep it."""
        login = (self._api("GET", "user", None) or {}).get("login")
        if not login:
            return None
        raw = self._api("POST", f"repos/{self.repo}/issues/{number}/assignees", {"assignees": [login]}) or {}
        kept = [a.get("login") for a in raw.get("assignees") or []]
        return login if login in kept else None  # no push access: GitHub drops the assignee silently

    def update(self, number: int, body: str, title: Optional[str] = None, base: Optional[str] = None) -> dict:
        data = {"body": body}
        if title:
            data["title"] = title
        if base:
            data["base"] = base
        return _pr(self._api("PATCH", f"repos/{self.repo}/pulls/{number}", data))

    def feedback(self, number: int) -> dict:
        """What still asks for attention: human comments, open threads, failed checks."""
        owner, name = self.repo.split("/", 1)
        data = self._api("POST", "graphql", {"query": FEEDBACK_QUERY,
                                             "variables": {"owner": owner, "name": name, "number": number}})
        pr = dig(data, "data", "repository", "pullRequest")
        if pr is None:
            raise BacklogError(f"pull request #{number} not found in {self.repo}")
        missing = [label for label, key in (("comments", "comments"), ("reviews", "reviews"), ("threads", "reviewThreads"))
                   if _cut(pr, key)]
        comments = [{"author": c["author"]["login"], "body": _body(c), "url": c["url"]}
                    for c in nodes(pr, "comments") if _human(c)]
        reviews = [{"author": r["author"]["login"], "state": r["state"].lower(), "body": _body(r),
                    "url": r["url"]}
                   for r in nodes(pr, "reviews") if _human(r) and (_body(r) or r["state"] == "CHANGES_REQUESTED")]
        threads = []
        for t in nodes(pr, "reviewThreads"):
            notes = [c for c in nodes(t, "comments") if _human(c)]
            if t["isResolved"] or not notes:
                continue
            if _cut(t, "comments"):
                missing.append(f"comments of {t['path']}:{t['line']}")
            threads.append({"path": t["path"], "line": t["line"], "outdated": t["isOutdated"],
                            "comments": [{"author": c["author"]["login"], "body": _body(c)} for c in notes],
                            "url": notes[0]["url"]})
        checks = []
        for node in nodes(pr, "commits"):
            if _cut(node, "commit", "statusCheckRollup", "contexts"):
                missing.append("checks")
            for c in nodes(node, "commit", "statusCheckRollup", "contexts"):
                if c["__typename"] == "CheckRun" and c.get("conclusion") in FAILED:
                    checks.append({"name": c["name"], "url": c.get("detailsUrl") or ""})
                elif c["__typename"] == "StatusContext" and c.get("state") in FAILED:
                    checks.append({"name": c["context"], "url": c.get("targetUrl") or ""})
        out = {"pr": number, "failed_checks": checks, "threads": threads, "reviews": reviews,
               "comments": comments}
        if missing:
            out["warning"] = (f"too long to read whole, missing some: {', '.join(missing)}; "
                              "open the pull request for the rest")
        return out


def _pr(raw: dict) -> dict:
    return {"number": raw["number"], "url": raw["html_url"], "body": raw.get("body") or "",
            "title": raw.get("title", ""), "base": (raw.get("base") or {}).get("ref"),
            "draft": bool(raw.get("draft"))}


def _cut(data: dict, *keys: str) -> bool:
    """Whether a list has more than the page that was read."""
    info = dig(data, *keys, "pageInfo") or {}
    return bool(info.get("hasNextPage") or info.get("hasPreviousPage"))


def _body(node: dict) -> str:
    return (node.get("body") or "").strip()


def _human(node: dict) -> bool:
    author = node.get("author") or {}
    login = author.get("login") or ""
    return bool(login) and author.get("__typename") != "Bot" and not login.endswith("[bot]")
