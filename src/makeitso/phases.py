"""Phase entry conditions, computed from the state and the working copy.

Phases are free: any phase can be entered at any time. The conditions only say what is
missing, so `next` can point the way and `task phase` can warn and record a skip.
"""
from __future__ import annotations

from collections import Counter
from typing import List, Optional, Sequence, Tuple, Union

from makeitso import i18n, task

PHASES = task.PHASES
FAILS_WARN = 2    # verify failures in a row
CYCLES_WARN = 2   # review rounds that asked for changes
REFUSED_WARN = 2  # results the user refused, with the same method
SAME_WARN = 3     # tries in a row that did not improve the result, with the same method

# A missing condition: (code, ids). Codes: brief, design, plan, steps, verify, review, findings, gates (ids: their names),
# criteria (ids: their position in the brief).
Missing = Tuple[str, List[Union[int, str]]]


def missing(state: dict, phase: str, tree: Optional[str], gates: Sequence[str] = ()) -> List[Missing]:
    """What the state lacks to enter `phase`. Empty means the phase can be entered.

    gates: names of the project gates still open on this code (ship.open_gates).
    """
    low = state["task"]["risk"] == "low"
    out: List[Missing] = []
    if phase == "plan" and not low and "brief" not in state:
        out.append(("brief", []))
    if phase == "plan" and task.lacks_design(state):
        out.append(("design", []))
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
        if gates:
            out.append(("gates", list(gates)))
        unproved = task.unproved(state)
        if unproved:
            out.append(("criteria", unproved))
    return out


PLANNING = ("brief", "design", "plan")


def _gaps(state: dict, phase: str, tree: Optional[str], gates: Sequence[str] = ()) -> List[Missing]:
    """Like `missing`, but a recorded skip over `phase` waives its planning conditions.

    A task adopted mid-way (a branch started outside the flow) jumps over brief and plan on purpose;
    conditions about the code (steps, verify, review, findings, gates, criteria) still count.
    """
    pos = PHASES.index(phase)
    skipped = any(PHASES.index(s["from"]) < pos <= PHASES.index(s["to"]) for s in state["skips"])
    gaps = missing(state, phase, tree, gates)
    return [m for m in gaps if m[0] not in PLANNING] if skipped else gaps


def reached(state: dict, tree: Optional[str], gates: Sequence[str] = ()) -> str:
    """The furthest phase whose conditions, and those of every phase before it, are met."""
    last = PHASES[0]
    for phase in PHASES[1:]:
        if _gaps(state, phase, tree, gates):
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
    out += fewer_tests(state)
    r = state.get("review")
    if r and r.get("cycles", 0) >= CYCLES_WARN and r["verdict"] == "changes":
        out.append(f"review asked for changes {r['cycles']} times: talk to the user before another round")
    out += no_reviewer(state)
    out += unapproved_design(state)
    out += attempt_warnings(state)
    old = [str(e["criterion"]) for e in state.get("evidence", []) if e["result"] == "passed" and e["sha"] != tree]
    if tree and old:
        out.append(f"the code changed after criteria {','.join(old)} were checked: check again the ones the change can "
                   "affect")
    if tree is None:
        out.append("not a git repository: verify and review can't be matched to the code")
    return out


def no_reviewer(state: dict) -> List[str]:
    r = state.get("review")
    if not r or r.get("independent") or not task.wants_reviewer(state):
        return []
    why = state["task"].get("second_look", "high risk")
    return [f"reviewed without makeitso:reviewer, and this task needs it ({why}): call it, then record the verdict with "
            "--independent"]


def unapproved_design(state: dict) -> List[str]:
    if "design" not in state or not task.lacks_design(state):
        return []
    return ["the design has no approval, or it or the brief changed after it: show the user what changed, then "
            "makeitso task design --approve"]


def fewer_tests(state: dict) -> List[str]:
    v = state.get("verify", {})
    if "tests_before" not in v:
        return []
    return [f"verify ran {v['tests']} tests, {v['tests_before']} before: find the ones that did not run; if they were "
            "removed on purpose, say so in the PR"]


def attempt_warnings(state: dict) -> List[str]:
    out = []
    in_use = {e["item"]: e for e in state.get("attempts", [])}  # the last method of each item
    for e in in_use.values():
        if e.get("accepted"):
            continue
        why = f"refused {e['refused']} times" if e["refused"] >= REFUSED_WARN else \
            f"no better after {e['same']} tries" if e["same"] >= SAME_WARN else ""
        if why:
            out.append(f"{e['item']}: {why} with the same method ({e['method']}): stop. Say the cause, change the "
                       "method or take 2 or 3 options side by side to the user; not another touch-up")
    return out


def open_warnings(state: dict) -> List[str]:
    items = task.unsettled(state)
    if not items:
        return []
    listed = "; ".join(f"{i['id']}. {i['kind']}: {i['text']}" for i in items)
    return [f"open items with no destination ({listed}): settle each before ship with "
            "makeitso task open settle <id> --step <step>, --asked or --accepted"]


def describe(m: Missing) -> str:
    code, ids = m
    return {
        "brief": "brief",
        "design": "design approved by the user",
        "plan": "plan with at least one step",
        "steps": "steps open: " + ",".join(map(str, ids)),
        "verify": "verify green on the current code",
        "review": "review approved on the current code",
        "findings": "findings open: " + ",".join(map(str, ids)),
        "gates": "gates not passed on the current code: " + ",".join(map(str, ids)),
        "criteria": "criteria nobody saw working (makeitso task evidence): " + ",".join(map(str, ids)),
    }[code]


def describe_text(m: Missing, lang: str = "en") -> str:
    code, ids = m
    nums = _join(lang, [str(i) for i in ids])
    one = len(ids) == 1
    return {
        "brief": i18n.t(lang, "m_brief"),
        "design": i18n.t(lang, "m_design"),
        "plan": i18n.t(lang, "m_plan"),
        "steps": i18n.t(lang, "m_step" if one else "m_steps", ids=nums),
        "verify": i18n.t(lang, "m_verify"),
        "review": i18n.t(lang, "m_review"),
        "findings": i18n.t(lang, "m_finding" if one else "m_findings", ids=nums),
        "gates": i18n.t(lang, "m_gate" if one else "m_gates", ids=nums),
        "criteria": i18n.t(lang, "m_criterion" if one else "m_criteria", ids=nums),
    }[code]


def _join(lang: str, items: List[str]) -> str:
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + i18n.t(lang, "and") + items[-1]


def next_info(state: dict, tree: Optional[str], gates: Sequence[str] = ()) -> dict:
    """For agents: where the task is, how far the evidence goes, and what the next phase lacks."""
    top = reached(state, tree, gates)
    info = {"ref": state["task"]["ref"], "phase": state["phase"], "reached": top}
    if top != PHASES[-1]:
        nxt = PHASES[PHASES.index(top) + 1]
        info["next"] = nxt
        info["missing"] = [describe(m) for m in _gaps(state, nxt, tree, gates)]
    info["warnings"] = warnings(state, tree) + open_warnings(state)
    return info


def summary(state: dict, tree: Optional[str], lang: str = "en", gates: Sequence[str] = ()) -> List[str]:
    """For the user, in the project language: a few short lines."""
    t = state["task"]
    x = lambda key, **kw: i18n.t(lang, key, **kw)
    lines = [
        f"{t['ref']} · {t['title']}",
        x("s_phase_risk", phase=i18n.PHASE[lang][state["phase"]], risk=i18n.RISK[lang][t["risk"]]),
    ]
    if state["steps"]:
        done = sum(s["done"] for s in state["steps"])
        lines.append(x("s_steps", done=done, total=len(state["steps"])))
    lines.append(x("s_checks",
                   verify=_check_text(lang, state.get("verify"), tree, "ok", True, "green", "red"),
                   review=_check_text(lang, state.get("review"), tree, "verdict", "approved", "approved", "changes")))
    open_f = sum(f["status"] == "open" for f in state["findings"])
    open_b = sum(b["status"] == "open" for b in state["bugs"])
    if open_f or open_b:
        lines.append(x("s_open_counts", findings=open_f, bugs=open_b))
    failed = [(x("review").lower(), (state.get("review") or {}).get("cycles", 0))]
    failed += [(x("s_gate", name=g["name"]), g.get("failed", 0)) for g in state["gates"]]
    if any(n for _, n in failed):
        lines.append(x("s_failed", counts=", ".join(f"{name} {n}" for name, n in failed if n)))
    by_user = [d for d in state["findings"] + state["bugs"] if d.get("by") == "user"]
    if by_user:
        missed = Counter(d["missed_by"] for d in by_user if d.get("missed_by"))
        lines.append(x("s_by_user", n=len(by_user)) + "".join(
            ", " + x("s_missed", name=name, n=n) for name, n in missed.items()))
    tries = Counter()
    for e in state.get("attempts", []):
        tries[e["item"]] += e["tries"]
    if tries:
        lines.append(x("s_attempts", counts=", ".join(f"{item} {n}" for item, n in tries.items())))
    lines += [x("s_unchecked", name=g["name"], note=g.get("note", "")) for g in state["gates"] if g.get("unchecked")]
    top = reached(state, tree, gates)
    if top != PHASES[-1]:
        nxt = PHASES[PHASES.index(top) + 1]
        gaps = _gaps(state, nxt, tree, gates)
        lines.append(x("s_next", phase=i18n.PHASE[lang][nxt],
                       missing=_join(lang, [describe_text(m, lang) for m in gaps])))
    else:
        lines.append(x("s_ready"))
    return lines


def _check_text(lang: str, rec: Optional[dict], tree: Optional[str], key: str, good, yes: str, no: str) -> str:
    if not rec:
        return i18n.t(lang, "never")
    word = i18n.t(lang, yes if rec[key] == good else no)
    return word if tree and rec["sha"] == tree else i18n.t(lang, "stale", word=word)


# --- changes -------------------------------------------------------------------

def enter(state: dict, phase: str, tree: Optional[str], gates: Sequence[str] = ()) -> Tuple[dict, List[Missing]]:
    """Move to `phase`. Going forward without its conditions, or those of a phase jumped over, records a skip."""
    if phase not in PHASES:
        raise task.TaskError(f"no phase {phase}")
    path = PHASES[PHASES.index(state["phase"]) + 1:PHASES.index(phase) + 1]  # empty when going back
    gaps = [m for step in path for m in missing(state, step, tree, gates)]

    def fn(s):
        if gaps:
            s["skips"].append({"from": s["phase"], "to": phase, "missing": [describe(m) for m in gaps],
                               "at": task.now()})
        s["phase"] = phase
    return task.change(state, fn), gaps


def follow(state: dict, tree: Optional[str], gates: Sequence[str] = ()) -> dict:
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
        if _gaps(state, phase, tree, gates):
            break
        best = phase
    if best is None:
        return state
    return task.change(state, lambda s: s.__setitem__("phase", best))


def record_verify(state: dict, tree: str, ok: bool, branch: Optional[str] = None, tests: Optional[int] = None,
                  base_tests: Optional[int] = None) -> dict:
    """tests: how many a green run ran, None when unknown. base_tests: how many ran on the code the branch left from."""
    def fn(s):
        last = s.get("verify", {})
        fails = 0 if ok else last.get("fails_in_row", 0) + 1
        s["verify"] = {"sha": tree, "ok": ok, "at": task.now(), "fails_in_row": fails}
        if ok and tests is not None:
            s["verify"]["tests"] = tests
            before = max(n or 0 for n in (base_tests, last.get("tests"), last.get("tests_before")))
            if before > tests:
                s["verify"]["tests_before"] = before
        else:  # a red run says nothing about how many there are
            s["verify"].update({k: last[k] for k in ("tests", "tests_before") if k in last})
        if branch:
            s["verify"]["branch"] = branch
    return task.change(state, fn)


def record_review(state: dict, tree: str, verdict: str, branch: Optional[str] = None, independent: bool = False) -> dict:
    """independent: makeitso:reviewer took part. It stays for the reviews of the fixes that follow."""
    def fn(s):
        last = s.get("review", {})
        cycles = last.get("cycles", 0) + (1 if verdict == "changes" else 0)
        s["review"] = {"sha": tree, "verdict": verdict, "at": task.now(), "cycles": cycles}
        if independent or last.get("independent"):
            s["review"]["independent"] = True
        if branch:
            s["review"]["branch"] = branch
    return task.change(state, fn)
