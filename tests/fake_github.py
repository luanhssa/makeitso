"""In-memory GitHub for tests: answers the API calls the adapter makes."""
import re

from makeitso.backlog import BacklogError
from makeitso.backlog.github import GitHub

REPO = "acme/game"


class FakeGitHub:
    def __init__(self):
        self.issues = {}     # number -> dict
        self.comments = {}   # id -> {"id", "issue", "body"}
        self.next_id = 1000
        self.calls = []
        self.down = False

    def add_issue(self, number, title, body="", parent=None, children=()):
        self.issues[number] = {"title": title, "body": body, "parent": parent, "children": list(children)}

    def add_comment(self, number, body):
        self.next_id += 1
        self.comments[self.next_id] = {"id": self.next_id, "issue": number, "body": body}
        return self.next_id

    def adapter(self):
        return GitHub(REPO, api=self.api, repo_lookup=lambda: REPO)

    def api(self, method, path, body):
        self.calls.append((method, path))
        if self.down:
            raise BacklogError(f"gh api {path}: connection refused")
        if path == "graphql":
            return self._graphql(body["variables"])
        m = re.match(rf"repos/{REPO}/issues/(\d+)/comments(?:\?per_page=(\d+)&page=(\d+))?$", path)
        if m and method == "GET":
            per, page = int(m.group(2)), int(m.group(3))
            items = [c for c in self.comments.values() if c["issue"] == int(m.group(1))]
            return [dict(c) for c in items[(page - 1) * per: page * per]]
        if m and method == "POST":
            return dict(self.comments[self.add_comment(int(m.group(1)), body["body"])])
        m = re.match(rf"repos/{REPO}/issues/comments/(\d+)$", path)
        if m:
            cid = int(m.group(1))
            if cid not in self.comments:
                raise BacklogError(f"gh api {path}: Not Found (HTTP 404)", 404)
            if method == "PATCH":
                self.comments[cid]["body"] = body["body"]
            return dict(self.comments[cid])
        raise AssertionError(f"unexpected call {method} {path}")

    def _graphql(self, v):
        issue = self.issues.get(v["number"])
        if issue is None:
            return {"data": {"repository": {"issue": None}}}

        def node(n):
            return {"number": n, "title": self.issues[n]["title"], "state": "OPEN",
                    "repository": {"nameWithOwner": REPO}}

        return {"data": {"repository": {"issue": {
            "title": issue["title"], "body": issue["body"], "state": "OPEN",
            "url": f"https://github.com/{REPO}/issues/{v['number']}",
            "labels": {"nodes": [{"name": "bug"}]},
            "parent": node(issue["parent"]) if issue["parent"] else None,
            "subIssues": {"nodes": [node(c) for c in issue["children"]]},
        }}}}
