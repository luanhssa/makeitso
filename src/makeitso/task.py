"""Task state: create, change, validate, and render as an issue comment."""
from __future__ import annotations

import copy
import functools
import json
import re
import time
from pathlib import Path
from typing import List, Optional

from makeitso import i18n
from makeitso.schema import validate

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schema" / "task.schema.json"
PHASES = ["intake", "brief", "plan", "implement", "verify", "review", "ship"]
MARKER = "<!-- makeitso:state v1 -->"
ORIGINS = ["self", "reviewer", "gate", "user"]  # who found a finding or a bug
KINDS = ["assumption", "question", "weakness"]
ATTEMPT_RESULTS = ["refused", "same", "better", "accepted"]
EVIDENCE_RESULTS = ["passed", "failed", "unchecked"]
VISUALS = ["none", "image", "video"]
DESIGN_TEXTS = ["before", "after", "who", "see", "proof", "approach"]
DATA_RE = re.compile(r"<!-- makeitso:data\n(.*?)\n-->", re.S)

class TaskError(Exception):
    """A change the state doesn't allow (unknown id, invalid value)."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new(ref: str, title: str, risk: str, design: bool = False) -> dict:
    """design: medium and high risk need an approved design before the plan. Tasks of older versions do not."""
    state = {
        "version": 1,
        "task": {"ref": ref, "title": title, "risk": risk},
        "phase": "intake",
        "steps": [], "findings": [], "bugs": [], "gates": [], "skips": [],
        "updated_at": now(),
    }
    if design:
        state["task"]["design_required"] = True
    check(state)
    return state


@functools.lru_cache(maxsize=None)
def load_schema() -> dict:
    """The state schema, read once. Callers must not change it."""
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def check(state: dict) -> None:
    errors = validate(state, load_schema())
    if errors:
        raise TaskError("invalid state: " + "; ".join(errors))


def change(state: dict, fn) -> dict:
    """Apply fn to a copy, stamp it and validate. The input is never changed."""
    new_state = copy.deepcopy(state)
    fn(new_state)
    new_state["updated_at"] = now()
    check(new_state)
    return new_state


def next_id(items: List[dict]) -> int:
    return max((i["id"] for i in items), default=0) + 1


def find(items: List[dict], item_id: int, kind: str) -> dict:
    for item in items:
        if item["id"] == item_id:
            return item
    raise TaskError(f"no {kind} {item_id}")


# --- changes used by the CLI -------------------------------------------------

def set_brief(state: dict, goal: str, criteria: List[str], out: List[str]) -> dict:
    def fn(s):
        old = s.get("brief", {}).get("criteria", [])
        brief = {"goal": goal, "criteria": criteria, "out_of_scope": out}
        if "design" in s and brief != s.get("brief"):  # the user approved it for another request
            s["design"]["approved"] = False
        s["brief"] = brief
        if "evidence" in s:  # it follows its criterion; one that was reworded or dropped loses it
            s["evidence"] = [dict(e, criterion=criteria.index(old[e["criterion"] - 1]) + 1) for e in s["evidence"]
                             if old[e["criterion"] - 1] in criteria]
    return change(state, fn)


def set_design(state: dict, design: dict) -> dict:
    """What gets better and how. It waits for the user's approval, again after every change."""
    return change(state, lambda s: s.__setitem__("design", dict(design, approved=False)))


def approve_design(state: dict) -> dict:
    if "design" not in state:
        raise TaskError("no design to approve")
    return change(state, lambda s: s["design"].__setitem__("approved", True))


def lacks_design(state: dict) -> bool:
    """The task needs a design the user approved and does not have it. Low risk never does."""
    t = state["task"]
    return t["risk"] != "low" and "design_required" in t and not state.get("design", {}).get("approved")


def add_evidence(state: dict, criterion: int, result: str, note: str, tree: str) -> dict:
    """Record what was seen for a criterion of the brief (from 1). The last record of a criterion counts."""
    total = len(state.get("brief", {}).get("criteria", []))
    if not 1 <= criterion <= total:
        raise TaskError(f"no criterion {criterion}: the brief has {total}")

    def fn(s):
        kept = [e for e in s.get("evidence", []) if e["criterion"] != criterion]
        kept.append({"criterion": criterion, "result": result, "note": note, "sha": tree})
        s["evidence"] = sorted(kept, key=lambda e: e["criterion"])
    return change(state, fn)


def unproved(state: dict) -> List[int]:
    """Criteria nobody saw working. Low risk needs no evidence."""
    if state["task"]["risk"] == "low":
        return []
    passed = {e["criterion"] for e in state.get("evidence", []) if e["result"] == "passed"}
    return [n for n in range(1, len(state.get("brief", {}).get("criteria", [])) + 1) if n not in passed]


def add_open(state: dict, text: str, kind: str) -> dict:
    """An assumption, question or known weakness that has to survive until ship."""
    def fn(s):
        items = s.setdefault("open", [])
        items.append({"id": next_id(items), "text": text, "kind": kind})
    return change(state, fn)


def settle_open(state: dict, item_id: int, to: str) -> dict:
    """Say where an open item goes: "step <id>", "asked" (put to the user) or "accepted"."""
    def fn(s):
        if to.startswith("step "):
            find(s["steps"], int(to[len("step "):]), "step")
        find(s.get("open", []), item_id, "open item")["to"] = to
    return change(state, fn)


def unsettled(state: dict) -> List[dict]:
    return [i for i in state.get("open", []) if "to" not in i]


def add_attempt(state: dict, item: str, method: str, result: str) -> dict:
    """Count a try at item with method. result is one of ATTEMPT_RESULTS; the last entry of an item is the one in use."""
    def fn(s):
        entries = s.setdefault("attempts", [])
        entry = next((e for e in entries if e["item"] == item and e["method"] == method), None)
        if entry:
            entries.remove(entry)
        else:
            entry = {"item": item, "method": method, "tries": 0, "refused": 0, "same": 0}
        entry["tries"] += 1
        entry["refused"] += result == "refused"
        # A refused try did not improve it either.
        entry["same"] = entry["same"] + 1 if result in ("refused", "same") else 0
        entry.pop("accepted", None)
        if result == "accepted":
            entry["accepted"] = True
        entries.append(entry)
    return change(state, fn)


def set_risk(state: dict, risk: str, second_look: Optional[str] = None) -> dict:
    """second_look: why a medium task needs an independent review. A new risk without it drops the old reason."""
    def fn(s):
        s["task"]["risk"] = risk
        s["task"].pop("second_look", None)
        if second_look:
            s["task"]["second_look"] = second_look
    return change(state, fn)


def wants_reviewer(state: dict) -> bool:
    return state["task"]["risk"] == "high" or "second_look" in state["task"]


def stack(state: dict) -> List[str]:
    """Branches of the task's stacked PRs, bottom first; empty when the task ships as one PR."""
    return state["task"].get("stack", [])


def set_stack(state: dict, branches: List[str]) -> dict:
    """Split the task into stacked PRs, bottom first. An empty list ships it as one PR again."""
    if branches and len(branches) < 2:
        raise TaskError("a stack needs at least 2 branches")
    if len(set(branches)) != len(branches):
        raise TaskError("a branch appears twice in the stack")
    gone = sorted({st["branch"] for st in state["steps"] if st.get("branch") and st["branch"] not in branches})
    if gone:
        raise TaskError(f"steps still go in {', '.join(gone)}: move them with task step edit --branch first")

    def fn(s):
        if branches:
            s["task"]["stack"] = list(branches)
        else:
            s["task"].pop("stack", None)
    return change(state, fn)


def _check_branch(state: dict, branch: Optional[str]) -> None:
    if branch and branch not in stack(state):
        raise TaskError(f"{branch} is not in the stack" if stack(state) else
                        "the task has no stack: set it with task stack <branch> <branch>... first")


def add_step(state: dict, title: str, files: List[str], check_filter: Optional[str],
             branch: Optional[str] = None) -> dict:
    _check_branch(state, branch)

    def fn(s):
        step = {"id": next_id(s["steps"]), "title": title, "done": False}
        if files:
            step["files"] = files
        if check_filter:
            step["check"] = check_filter
        if branch:
            step["branch"] = branch
        s["steps"].append(step)
    return change(state, fn)


def edit_step(state: dict, step_id: int, title: Optional[str] = None, files: Optional[List[str]] = None,
              check_filter: Optional[str] = None, branch: Optional[str] = None) -> dict:
    """Change what was given (None keeps it); an empty files, check_filter or branch removes the field."""
    _check_branch(state, branch)

    def fn(s):
        step = find(s["steps"], step_id, "step")
        if title is not None:
            step["title"] = title
        for key, value in (("files", files), ("check", check_filter), ("branch", branch)):
            if value:
                step[key] = value
            elif value is not None:
                step.pop(key, None)
    return change(state, fn)


def remove_step(state: dict, step_id: int) -> dict:
    def fn(s):
        s["steps"].remove(find(s["steps"], step_id, "step"))
        for item in s.get("open", []):
            if item.get("to") == f"step {step_id}":
                del item["to"]  # nothing deals with it any more
    return change(state, fn)


def mark_step(state: dict, step_id: int, done: bool) -> dict:
    return change(state, lambda s: find(s["steps"], step_id, "step").__setitem__("done", done))


def _origin(by: Optional[str], missed_by: Optional[str]) -> dict:
    return {k: v for k, v in (("by", by), ("missed_by", missed_by)) if v}


def add_finding(state: dict, text: str, severity: str, file: Optional[str], by: Optional[str] = None,
                missed_by: Optional[str] = None) -> dict:
    def fn(s):
        item = {"id": next_id(s["findings"]), "text": text, "severity": severity, "status": "open"}
        if file:
            item["file"] = file
        item.update(_origin(by, missed_by))
        s["findings"].append(item)
    return change(state, fn)


def resolve_finding(state: dict, finding_id: int) -> dict:
    return change(state, lambda s: find(s["findings"], finding_id, "finding").__setitem__("status", "resolved"))


def add_bug(state: dict, text: str, severity: Optional[str] = None, by: Optional[str] = None,
            missed_by: Optional[str] = None) -> dict:
    def fn(s):
        item = {"id": next_id(s["bugs"]), "text": text, "status": "open"}
        if severity:
            item["severity"] = severity
        item.update(_origin(by, missed_by))
        s["bugs"].append(item)
    return change(state, fn)


def close_bug(state: dict, bug_id: int) -> dict:
    return change(state, lambda s: find(s["bugs"], bug_id, "bug").__setitem__("status", "closed"))


# --- issue comment -----------------------------------------------------------

def render(state: dict, lang: str = "en") -> str:
    """Comment body: a summary in the project language for people, then the data hidden."""
    t = state["task"]
    x = lambda key, **kw: i18n.t(lang, key, **kw)
    lines = [
        MARKER,
        x("head", phase=i18n.PHASE[lang][state["phase"]], risk=i18n.RISK[lang][t["risk"]]),
        "",
    ]
    if "brief" in state:
        lines += [f"**{x('goal')}:** {state['brief']['goal']}", ""]
    if "design" in state:
        lines += _design_lines(state["design"], lang) + [""]
    if state["steps"]:
        lines.append(f"**{x('steps')}**")
        lines += [f"- [{'x' if s['done'] else ' '}] {s['id']}. {s['title']}"
                  + (f" (`{s['branch']}`)" if s.get("branch") else "") for s in state["steps"]]
        lines.append("")
    lines.append(x("checks", verify=_verify_text(state, lang), review=_review_text(state, lang)))
    open_findings = sum(f["status"] == "open" for f in state["findings"])
    open_bugs = sum(b["status"] == "open" for b in state["bugs"])
    if open_findings or open_bugs:
        lines.append(x("open_counts", findings=open_findings, bugs=open_bugs))
    when = state["updated_at"].replace("T", " ").rstrip("Z")
    lines += [
        "",
        f"<sub>{x('footer', time=when)}</sub>",
        "",
        "<!-- makeitso:data",
        _hide(json.dumps(state, ensure_ascii=False, separators=(",", ":"))),
        "-->",
    ]
    return "\n".join(lines)


def _design_lines(design: dict, lang: str) -> List[str]:
    rows = [("d_" + key, design[key]) for key in DESIGN_TEXTS]
    rows += [("d_dropped", "; ".join(design.get("dropped", []))),
             ("d_decisions", "; ".join(d["text"] for d in design.get("decisions", [])))]
    lines = [f"- **{i18n.t(lang, key)}:** {one_line(text)}" for key, text in rows if text]
    return lines if design["approved"] else lines + ["", f"*{i18n.t(lang, 'd_waiting')}*"]


def one_line(text: str) -> str:
    """Text written by an agent, safe in a visible part: one line, and no comment mark that would hide the rest."""
    return re.sub(r"<!--|--!?>", "--", " ".join(text.split()))


def parse(body: str) -> dict:
    """Read the state back from a comment body made by render()."""
    if not is_state_comment(body):
        raise TaskError("not a makeitso state comment")
    found = DATA_RE.search(body.replace("\r\n", "\n"))
    if not found:
        raise TaskError("state comment has no data block")
    try:
        state = json.loads(found.group(1))
    except json.JSONDecodeError as exc:
        raise TaskError(f"state data is not valid JSON: {exc.msg}") from None
    check(state)
    return state


def is_state_comment(body: str) -> bool:
    return body.lstrip().startswith(MARKER)


def _hide(text: str) -> str:
    # "--" can only appear inside JSON strings, where - decodes back to "-".
    # Without it, "-->" in a value would end the HTML comment early.
    return text.replace("--", "-\\u002d")


def _verify_text(state: dict, lang: str) -> str:
    v = state.get("verify")
    if not v:
        return "—"
    return i18n.t(lang, "at", word=i18n.t(lang, "green" if v["ok"] else "red"), sha=v["sha"][:7])


def _review_text(state: dict, lang: str) -> str:
    r = state.get("review")
    if not r:
        return "—"
    word = i18n.t(lang, "approved" if r["verdict"] == "approved" else "changes")
    return i18n.t(lang, "at", word=word, sha=r["sha"][:7])
