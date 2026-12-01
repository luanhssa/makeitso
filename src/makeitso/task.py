"""Task state: create, change, validate, and render as an issue comment."""
from __future__ import annotations

import copy
import json
import re
import time
from pathlib import Path
from typing import List, Optional

from makeitso.schema import validate

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schema" / "task.schema.json"
PHASES = ["intake", "brief", "plan", "implement", "verify", "review", "ship"]
MARKER = "<!-- makeitso:state v1 -->"
DATA_RE = re.compile(r"<!-- makeitso:data\n(.*?)\n-->", re.S)

PHASE_PT = {
    "intake": "entrada", "brief": "brief", "plan": "plano", "implement": "implementação",
    "verify": "verificação", "review": "revisão", "ship": "entrega",
}
RISK_PT = {"low": "baixo", "medium": "médio", "high": "alto"}


class TaskError(Exception):
    """A change the state doesn't allow (unknown id, invalid value)."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new(ref: str, title: str, risk: str) -> dict:
    state = {
        "version": 1,
        "task": {"ref": ref, "title": title, "risk": risk},
        "phase": "intake",
        "steps": [], "findings": [], "bugs": [], "gates": [], "skips": [],
        "updated_at": now(),
    }
    check(state)
    return state


def check(state: dict) -> None:
    errors = validate(state, json.loads(SCHEMA_FILE.read_text(encoding="utf-8")))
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
        s["brief"] = {"goal": goal, "criteria": criteria, "out_of_scope": out}
    return change(state, fn)


def set_risk(state: dict, risk: str) -> dict:
    return change(state, lambda s: s["task"].__setitem__("risk", risk))


def add_step(state: dict, title: str, files: List[str], check_filter: Optional[str]) -> dict:
    def fn(s):
        step = {"id": next_id(s["steps"]), "title": title, "done": False}
        if files:
            step["files"] = files
        if check_filter:
            step["check"] = check_filter
        s["steps"].append(step)
    return change(state, fn)


def mark_step(state: dict, step_id: int, done: bool) -> dict:
    return change(state, lambda s: find(s["steps"], step_id, "step").__setitem__("done", done))


def add_finding(state: dict, text: str, severity: str, file: Optional[str]) -> dict:
    def fn(s):
        item = {"id": next_id(s["findings"]), "text": text, "severity": severity, "status": "open"}
        if file:
            item["file"] = file
        s["findings"].append(item)
    return change(state, fn)


def resolve_finding(state: dict, finding_id: int) -> dict:
    return change(state, lambda s: find(s["findings"], finding_id, "finding").__setitem__("status", "resolved"))


def add_bug(state: dict, text: str, severity: Optional[str] = None) -> dict:
    def fn(s):
        item = {"id": next_id(s["bugs"]), "text": text, "status": "open"}
        if severity:
            item["severity"] = severity
        s["bugs"].append(item)
    return change(state, fn)


def close_bug(state: dict, bug_id: int) -> dict:
    return change(state, lambda s: find(s["bugs"], bug_id, "bug").__setitem__("status", "closed"))


# --- issue comment -----------------------------------------------------------

def render(state: dict) -> str:
    """Comment body: a summary in Portuguese for people, then the data hidden."""
    t = state["task"]
    lines = [
        MARKER,
        f"**makeitso** · fase: **{PHASE_PT[state['phase']]}** · risco: {RISK_PT[t['risk']]}",
        "",
    ]
    if "brief" in state:
        lines += [f"**Objetivo:** {state['brief']['goal']}", ""]
    if state["steps"]:
        lines.append("**Passos**")
        lines += [f"- [{'x' if s['done'] else ' '}] {s['id']}. {s['title']}" for s in state["steps"]]
        lines.append("")
    lines.append(f"Verify: {_verify_pt(state)} · Revisão: {_review_pt(state)}")
    open_findings = sum(f["status"] == "open" for f in state["findings"])
    open_bugs = sum(b["status"] == "open" for b in state["bugs"])
    if open_findings or open_bugs:
        lines.append(f"Achados abertos: {open_findings} · Bugs abertos: {open_bugs}")
    lines += [
        "",
        f"<sub>Atualizado em {state['updated_at'].replace('T', ' ').rstrip('Z')} UTC pelo makeitso. "
        "Mudanças feitas à mão aqui não valem: use o makeitso.</sub>",
        "",
        "<!-- makeitso:data",
        _hide(json.dumps(state, ensure_ascii=False, separators=(",", ":"))),
        "-->",
    ]
    return "\n".join(lines)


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


def _verify_pt(state: dict) -> str:
    v = state.get("verify")
    if not v:
        return "—"
    return f"{'verde' if v['ok'] else 'vermelho'} em `{v['sha'][:7]}`"


def _review_pt(state: dict) -> str:
    r = state.get("review")
    if not r:
        return "—"
    return f"{'aprovada' if r['verdict'] == 'approved' else 'pediu ajustes'} em `{r['sha'][:7]}`"
