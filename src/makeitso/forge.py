"""Pull requests on GitHub through gh. The code host is GitHub even when the backlog is Jira."""
from __future__ import annotations

from typing import List, Optional

from makeitso.backlog import BacklogError
from makeitso.backlog.github import Api, current_repo, gh_api

FEEDBACK_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      comments(last: 50) { nodes { author { login __typename } body url } }
      reviews(last: 30) { nodes { author { login __typename } state body url } }
      reviewThreads(first: 100) { nodes { isResolved isOutdated path line
        comments(first: 20) { nodes { author { login __typename } body url } } } }
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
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

    def find(self, branch: str) -> Optional[dict]:
        owner = self.repo.split("/")[0]
        pulls = self._api("GET", f"repos/{self.repo}/pulls?state=open&head={owner}:{branch}", None) or []
        return _pr(pulls[0]) if pulls else None

    def create(self, title: str, branch: str, base: str, body: str) -> dict:
        return _pr(self._api("POST", f"repos/{self.repo}/pulls",
                             {"title": title, "head": branch, "base": base, "body": body}))

    def update(self, number: int, body: str, title: Optional[str] = None) -> dict:
        data = {"body": body}
        if title:
            data["title"] = title
        return _pr(self._api("PATCH", f"repos/{self.repo}/pulls/{number}", data))

    def feedback(self, number: int) -> dict:
        """What still asks for attention: human comments, open threads, failed checks."""
        owner, name = self.repo.split("/", 1)
        data = self._api("POST", "graphql", {"query": FEEDBACK_QUERY,
                                             "variables": {"owner": owner, "name": name, "number": number}})
        pr = ((data or {}).get("data") or {}).get("repository", {}).get("pullRequest")
        if pr is None:
            raise BacklogError(f"pull request #{number} not found in {self.repo}")
        comments = [{"author": c["author"]["login"], "body": c["body"].strip(), "url": c["url"]}
                    for c in pr["comments"]["nodes"] if _human(c)]
        reviews = [{"author": r["author"]["login"], "state": r["state"].lower(), "body": r["body"].strip(),
                    "url": r["url"]}
                   for r in pr["reviews"]["nodes"] if _human(r) and (r["body"].strip() or r["state"] == "CHANGES_REQUESTED")]
        threads = []
        for t in pr["reviewThreads"]["nodes"]:
            notes = [c for c in t["comments"]["nodes"] if _human(c)]
            if t["isResolved"] or not notes:
                continue
            threads.append({"path": t["path"], "line": t["line"], "outdated": t["isOutdated"],
                            "comments": [{"author": c["author"]["login"], "body": c["body"].strip()} for c in notes],
                            "url": notes[0]["url"]})
        checks = []
        for node in pr["commits"]["nodes"]:
            rollup = node["commit"].get("statusCheckRollup") or {}
            for c in (rollup.get("contexts") or {}).get("nodes", []):
                if c["__typename"] == "CheckRun" and c.get("conclusion") in FAILED:
                    checks.append({"name": c["name"], "url": c.get("detailsUrl") or ""})
                elif c["__typename"] == "StatusContext" and c.get("state") in FAILED:
                    checks.append({"name": c["context"], "url": c.get("targetUrl") or ""})
        return {"pr": number, "failed_checks": checks, "threads": threads, "reviews": reviews,
                "comments": comments}


def _pr(raw: dict) -> dict:
    return {"number": raw["number"], "url": raw["html_url"], "body": raw.get("body") or "",
            "title": raw.get("title", "")}


def _human(node: dict) -> bool:
    author = node.get("author") or {}
    login = author.get("login") or ""
    return bool(login) and author.get("__typename") != "Bot" and not login.endswith("[bot]")


def summary(fb: dict) -> List[str]:
    """Counts for one line of ship output."""
    parts = []
    for key, label in (("failed_checks", "failed checks"), ("threads", "open threads"),
                       ("reviews", "reviews"), ("comments", "comments")):
        if fb[key]:
            parts.append(f"{len(fb[key])} {label}")
    return parts
