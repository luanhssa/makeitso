"""A gh command for test_flow: answers the API calls of one task from a JSON file, as the real gh would.

Run as: python fake_gh.py <state.json> <gh arguments>. Runs alone, without the makeitso package.
"""
import json
import re
import sys
from pathlib import Path

REPO = "acme/game"


def answer(state: dict, method: str, path: str, body: dict):
    if path == "graphql":
        n = body["variables"]["number"]
        return {"data": {"repository": {"issue": {
            "title": "Barra de ação", "body": "Mostrar a vida.", "state": "OPEN",
            "url": f"https://github.com/{REPO}/issues/{n}", "labels": {"nodes": []}, "parent": None,
            "subIssues": {"nodes": []}}}}}
    if path == "user":
        return {"login": "luan"}
    path = path[len(f"repos/{REPO}/"):]
    if re.match(r"issues/\d+/comments\?", path):
        return state["comments"]
    if re.match(r"issues/\d+/comments$", path):
        state["comments"].append({"id": len(state["comments"]) + 1, "body": body["body"]})
        return state["comments"][-1]
    if re.match(r"issues/comments/\d+$", path):
        comment = state["comments"][int(path.rsplit("/", 1)[1]) - 1]
        comment.update(body or {})
        return comment
    if re.match(r"issues/\d+/assignees$", path):
        return {"assignees": [{"login": name} for name in body["assignees"]]}
    if path.startswith("pulls?"):
        return state["pulls"] if "state=open" in path else []
    if path == "pulls":
        number = 100 + len(state["pulls"])
        state["pulls"].append({"number": number, "html_url": f"https://github.com/{REPO}/pull/{number}",
                               "title": body["title"], "body": body["body"], "draft": body.get("draft", False),
                               "base": {"ref": body["base"]}, "head": {"ref": body["head"]}})
        return state["pulls"][-1]
    raise SystemExit(f"fake gh: unexpected call {method} {path}")


def main(file: Path, args: list) -> None:
    if args[:2] == ["repo", "view"]:
        print(REPO)
        return
    method, path = args[2], args[3]  # api -X <method> <path> [--input -]
    body = json.loads(sys.stdin.buffer.read().decode("utf-8")) if "--input" in args else None
    state = json.loads(file.read_text(encoding="utf-8"))
    out = answer(state, method, path, body)
    file.write_text(json.dumps(state), encoding="utf-8")
    sys.stdout.buffer.write(json.dumps(out).encode("utf-8"))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
