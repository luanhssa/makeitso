"""Phase entry conditions, computed from the state and the working copy.

Phases are free: any phase can be entered at any time. The conditions only say what is
missing, so `next` can point the way and `task phase` can warn and record a skip.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from makeitso import i18n, task

PHASES = task.PHASES
FAILS_WARN = 2    # verify failures in a row
CYCLES_WARN = 2   # review rounds that asked for changes

# A missing condition: (code, ids). Codes: brief, plan, steps, verify, review, findings.
Missing = Tuple[str, List[int]]


def missing(state: dict, phase: str, tree: Optional[str]) -> List[Missing]:
    """What the state lacks to enter `phase`. Empty means the phase can be entered."""
    low = state["task"]["risk"] == "low"
    out: List[Missing] = []
    if phase == "plan" and not low and "brief" not in state:
        out.append(("brief", []))
    if phase == "implement" and not low and not state["steps"]:
        out.append(("plan", []))
    if phase == "verify":
        open_steps = [s["id"] for s in state["steps"] if not s["done"]]
        if open_steps:
            out.append(("steps", open_steps))
    if phase == "review" and not verify_current(state, tree):
        out.append(("verify", []))
    if phase == "ship":
        if not review_current(state, tree):
            out.append(("review", []))
        open_findings = [f["id"] for f in state["findings"] if f["status"] == "open"]
        if open_findings:
            out.append(("findings", open_findings))
    return out


PLANNING = ("brief", "plan")


def _gaps(state: dict, phase: str, tree: Optional[str]) -> List[Missing]:
    """Like `missing`, but a recorded skip over `phase` waives its planning conditions.

    A task adopted mid-way (a branch started outside the flow) jumps over brief and plan on purpose;
    conditions about the code (steps, verify, review, findings) still count.
    """
    pos = PHASES.index(phase)
    skipped = any(PHASES.index(s["from"]) < pos <= PHASES.index(s["to"]) for s in state["skips"])
    gaps = missing(state, phase, tree)
    return [m for m in gaps if m[0] not in PLANNING] if skipped else gaps


def reached(state: dict, tree: Optional[str]) -> str:
    """The furthest phase whose conditions, and those of every phase before it, are met."""
    last = PHASES[0]
    for phase in PHASES[1:]:
        if _gaps(state, phase, tree):
            break
        last = phase
    return last


def verify_current(state: dict, tree: Optional[str]) -> bool:
    v = state.get("verify")
    return bool(v and tree and v["ok"] and v["sha"] == tree)


def review_current(state: dict, tree: Optional[str]) -> bool:
    r = state.get("review")
    return bool(r and tree and r["verdict"] == "approved" and r["sha"] == tree)


def warnings(state: dict, tree: Optional[str]) -> List[str]:
    out = []
    v = state.get("verify")
    if v and v.get("fails_in_row", 0) >= FAILS_WARN:
        out.append(f"verify failed {v['fails_in_row']} times in a row: stop and rethink the approach")
    r = state.get("review")
    if r and r.get("cycles", 0) >= CYCLES_WARN and r["verdict"] == "changes":
        out.append(f"review asked for changes {r['cycles']} times: talk to the user before another round")
    if tree is None:
        out.append("not a git repository: verify and review can't be matched to the code")
    return out


def describe(m: Missing) -> str:
    code, ids = m
    return {
        "brief": "brief",
        "plan": "plan with at least one step",
        "steps": "steps open: " + ",".join(map(str, ids)),
        "verify": "verify green on the current code",
        "review": "review approved on the current code",
        "findings": "findings open: " + ",".join(map(str, ids)),
    }[code]


def describe_pt(m: Missing) -> str:
    code, ids = m
    nums = _join_pt([str(i) for i in ids])
    return {
        "brief": "o brief",
        "plan": "um plano com pelo menos um passo",
        "steps": ("o passo " if len(ids) == 1 else "os passos ") + nums,
        "verify": "verify verde no código atual",
        "review": "revisão aprovada no código atual",
        "findings": ("o achado " if len(ids) == 1 else "os achados ") + nums,
    }[code]


def _join_pt(items: List[str]) -> str:
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " e " + items[-1]


def next_info(state: dict, tree: Optional[str]) -> dict:
    """For agents: where the task is, how far the evidence goes, and what the next phase lacks."""
    top = reached(state, tree)
    info = {"ref": state["task"]["ref"], "phase": state["phase"], "reached": top}
    if top != PHASES[-1]:
        nxt = PHASES[PHASES.index(top) + 1]
        info["next"] = nxt
        info["missing"] = [describe(m) for m in _gaps(state, nxt, tree)]
    info["warnings"] = warnings(state, tree)
    return info


def status_pt(state: dict, tree: Optional[str]) -> List[str]:
    """For the user, in Portuguese: a few short lines."""
    t = state["task"]
    lines = [
        f"{t['ref']} · {t['title']}",
        f"fase: {i18n.PHASE['pt-BR'][state['phase']]} · risco: {i18n.RISK['pt-BR'][t['risk']]}",
    ]
    if state["steps"]:
        done = sum(s["done"] for s in state["steps"])
        lines.append(f"passos: {done} de {len(state['steps'])} feitos")
    lines.append(f"verify: {_check_pt(state.get('verify'), tree, 'ok', True, 'verde', 'vermelho')}"
                 f" · revisão: {_check_pt(state.get('review'), tree, 'verdict', 'approved', 'aprovada', 'pediu ajustes')}")
    open_f = sum(f["status"] == "open" for f in state["findings"])
    open_b = sum(b["status"] == "open" for b in state["bugs"])
    if open_f or open_b:
        lines.append(f"achados abertos: {open_f} · bugs abertos: {open_b}")
    top = reached(state, tree)
    if top != PHASES[-1]:
        nxt = PHASES[PHASES.index(top) + 1]
        gaps = missing(state, nxt, tree)
        lines.append(f"próxima fase: {i18n.PHASE['pt-BR'][nxt]}, falta {_join_pt([describe_pt(m) for m in gaps])}")
    else:
        lines.append("pronta para entregar")
    return lines


def _check_pt(rec: Optional[dict], tree: Optional[str], key: str, good, yes: str, no: str) -> str:
    if not rec:
        return "não rodou"
    word = yes if rec[key] == good else no
    return word if tree and rec["sha"] == tree else f"{word}, mas o código mudou depois"


# --- changes -------------------------------------------------------------------

def enter(state: dict, phase: str, tree: Optional[str]) -> Tuple[dict, List[Missing]]:
    """Move to `phase`. Going forward without the conditions records a skip."""
    if phase not in PHASES:
        raise task.TaskError(f"no phase {phase}")
    gaps = missing(state, phase, tree) if PHASES.index(phase) > PHASES.index(state["phase"]) else []

    def fn(s):
        if gaps:
            s["skips"].append({"from": s["phase"], "to": phase, "missing": [describe(m) for m in gaps],
                               "at": task.now()})
        s["phase"] = phase
    return task.change(state, fn), gaps


def follow(state: dict, tree: Optional[str]) -> dict:
    """Move the recorded phase forward to where the work is, never back and never past a missing condition.

    The phase follows the evidence: a brief or steps mean plan, a finished step implement, every step done
    verify, a green verify on this code review, an approved review on this code ship.
    """
    steps = state["steps"]
    target = PHASES[0]
    if "brief" in state or steps:
        target = "plan"
    if any(s["done"] for s in steps):
        target = "implement"
    if steps and all(s["done"] for s in steps):
        target = "verify"
    if verify_current(state, tree):
        target = "review"
    if review_current(state, tree):
        target = "ship"
    pos = PHASES.index(state["phase"])
    best = None
    for phase in PHASES[pos + 1:PHASES.index(target) + 1]:
        if _gaps(state, phase, tree):
            break
        best = phase
    if best is None:
        return state
    return task.change(state, lambda s: s.__setitem__("phase", best))


def record_verify(state: dict, tree: str, ok: bool) -> dict:
    def fn(s):
        fails = 0 if ok else s.get("verify", {}).get("fails_in_row", 0) + 1
        s["verify"] = {"sha": tree, "ok": ok, "at": task.now(), "fails_in_row": fails}
    return task.change(state, fn)


def record_review(state: dict, tree: str, verdict: str) -> dict:
    def fn(s):
        cycles = s.get("review", {}).get("cycles", 0) + (1 if verdict == "changes" else 0)
        s["review"] = {"sha": tree, "verdict": verdict, "at": task.now(), "cycles": cycles}
    return task.change(state, fn)
