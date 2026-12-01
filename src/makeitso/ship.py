"""makeitso ship: push, open or update the pull request, and say in it what is missing.

Nothing here blocks. Missing verify, review or gates go into the PR body (in Portuguese) and
into the command output, and the task moves to the ship phase, recording the skip.
"""
from __future__ import annotations

import re
from typing import List, Optional

from makeitso import phases, task

START = "<!-- makeitso:pr -->"
END = "<!-- /makeitso:pr -->"
SECTION_RE = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)


class ShipError(Exception):
    """ship can't go on (on the base branch, detached HEAD)."""


# --- gates -------------------------------------------------------------------

def glob_regex(pattern: str) -> re.Pattern:
    """Glob with ** for any folders: game/assets/** matches every file under game/assets."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def path_matcher(patterns: List[str]):
    """True for a path that matches a pattern and no pattern starting with ! (game/** and !**/*.import)."""
    include = [glob_regex(p) for p in patterns if not p.startswith("!")]
    exclude = [glob_regex(p[1:]) for p in patterns if p.startswith("!")]
    return lambda f: any(r.match(f) for r in include) and not any(r.match(f) for r in exclude)


def pending_gates(cfg: dict, state: dict, changed: List[str], tree: str) -> List[dict]:
    """Gates whose paths this branch touches and that did not pass on this code."""
    out = []
    for gate in cfg.get("gates", []):
        match = path_matcher(gate["paths"])
        hits = [f for f in changed if match(f)]
        if not hits:
            continue
        rec = next((g for g in state["gates"] if g["name"] == gate["name"]), None)
        if rec and rec["ok"] and rec["sha"] == tree:
            continue
        why = "never ran" if rec is None else ("failed" if not rec["ok"] else "ran on other code")
        out.append({"name": gate["name"], "role": gate.get("role", ""), "files": hits, "why": why})
    return out


def record_gate(state: dict, name: str, tree: str, ok: bool, note: Optional[str]) -> dict:
    def fn(s):
        s["gates"] = [g for g in s["gates"] if g["name"] != name]
        rec = {"name": name, "sha": tree, "ok": ok}
        if note:
            rec["note"] = note
        s["gates"].append(rec)
    return task.change(state, fn)


# --- PR body -----------------------------------------------------------------

def closing_line(task_ref: str, code_repo: str, url: Optional[str] = None) -> str:
    if url:
        return f"Tarefa: [{task_ref}]({url})"  # Jira: no closing keyword
    repo, _, num = task_ref.rpartition("#")
    if repo == code_repo:
        return f"Closes #{num}"
    if "/" in repo:
        return f"Closes {task_ref}"
    return f"Tarefa: {task_ref}"  # Jira key: no closing keyword


def section(state: dict, head_tree: str, gates: List[dict], code_repo: str, url: Optional[str] = None) -> str:
    """The part of the PR body makeitso owns, in Portuguese."""
    v, r = state.get("verify"), state.get("review")
    lines = [START, "---", f"**makeitso** · {state['task']['ref']}", ""]
    lines.append("- Verify: " + _rec_pt(v, head_tree, v and v["ok"], "verde", "vermelho"))
    lines.append("- Revisão: " + _rec_pt(r, head_tree, r and r["verdict"] == "approved", "aprovada", "pediu ajustes"))
    open_f = [f for f in state["findings"] if f["status"] == "open"]
    if open_f:
        lines.append("- Achados abertos: " + "; ".join(f"{f['id']}. {f['text']}" for f in open_f))
    open_b = [b for b in state["bugs"] if b["status"] == "open"]
    if open_b:
        lines.append("- Bugs abertos: " + "; ".join(_bug_pt(b) for b in open_b))
    why_pt = {"never ran": "não rodou", "failed": "falhou", "ran on other code": "rodou em outro código"}
    for g in gates:
        lines.append(f"- Portão **{g['name']}** {why_pt[g['why']]} (mexe em {_files_pt(g['files'])})")
    if state["skips"]:
        lines.append("- Fases puladas: " + "; ".join(
            f"{task.PHASE_PT[s['from']]} → {task.PHASE_PT[s['to']]}" for s in state["skips"]))
    lines += ["", closing_line(state["task"]["ref"], code_repo, url), END]
    return "\n".join(lines)


SEVERITY_PT = {"blocker": "bloqueia", "major": "grave", "minor": "leve"}


def _bug_pt(bug: dict) -> str:
    sev = SEVERITY_PT.get(bug.get("severity", ""))
    return f"{bug['id']}. {bug['text']}" + (f" ({sev})" if sev else "")


def _rec_pt(rec, head_tree: str, good, yes: str, no: str) -> str:
    if not rec:
        return "**não rodou**"
    word = yes if good else f"**{no}**"
    return word + " no código deste PR" if rec["sha"] == head_tree else f"{word}, mas **em outro código**"


def _files_pt(files: List[str]) -> str:
    shown = ", ".join(f"`{f}`" for f in files[:3])
    return shown + (f" e mais {len(files) - 3}" if len(files) > 3 else "")


def default_body(state: dict) -> str:
    lines = []
    brief = state.get("brief")
    if brief:
        lines += ["## Objetivo", brief["goal"], ""]
        if brief.get("criteria"):
            lines += ["## Pronto quando"] + [f"- {c}" for c in brief["criteria"]] + [""]
    if state["steps"]:
        lines += ["## Passos"] + [f"- [{'x' if s['done'] else ' '}] {s['title']}" for s in state["steps"]] + [""]
    return "\n".join(lines)


def titled(title: str, ref: str, url: Optional[str]) -> str:
    """A Jira key goes in the PR title, so Jira links the PR to the issue."""
    if not url or ref.lower() in title.lower():
        return title
    return f"{title} ({ref})"


def compose(content: str, sect: str) -> str:
    """Agent content first, makeitso section last; an old section is replaced."""
    content = SECTION_RE.sub("", content).rstrip()
    return (content + "\n\n" if content else "") + sect + "\n"


# --- ship --------------------------------------------------------------------

def ship(store, prs, repo, title: Optional[str], body: Optional[str]) -> dict:
    """Push, open or update the PR, move the task to ship. Returns a report for the agent."""
    cfg = store.config
    base = cfg.get("base_branch", "main")
    state = store.load()
    branch = repo.branch()
    if branch in ("HEAD", base):
        raise ShipError(f"on {branch}: ship runs from the task branch, not {base}")
    head_tree = repo.head_tree()
    gates = pending_gates(cfg, state, repo.changed_files(base), head_tree)
    ignored = path_matcher(cfg.get("ignore_dirty", []))
    dirty = [f for f in repo.dirty_files() if not ignored(f)]

    ref = state["task"]["ref"]
    url = store.backlog.url(ref)
    repo.push(branch)
    pr = prs.find(branch)
    if pr is None:
        content = body if body is not None else default_body(state)
        sect = section(state, head_tree, gates, prs.repo, url)
        pr = prs.create(titled(title or state["task"]["title"], ref, url), branch, base, compose(content, sect))
        created = True
    else:
        content = body if body is not None else pr["body"]
        sect = section(state, head_tree, gates, prs.repo, url)
        pr = prs.update(pr["number"], compose(content, sect), titled(title, ref, url) if title else None)
        created = False

    gaps = phases.missing(state, "ship", head_tree)
    new_state, _ = phases.enter(state, "ship", head_tree) if state["phase"] != "ship" else (state, [])
    new_state = task.change(new_state, lambda s: s["task"].__setitem__("branch", branch))
    store.save(new_state)

    missing = [phases.describe(m) for m in gaps]
    if not phases.verify_current(state, head_tree):
        missing.insert(0, "verify green on the pushed code")
    missing += [f"gate {g['name']} ({g['why']})" for g in gates]
    report = {"pr": pr["number"], "url": pr["url"], "created": created, "missing": missing}
    hint = store.backlog.hint("ship", ref)
    if hint:
        report["next"] = hint
    if dirty:
        report["warning"] = "uncommitted changes are not in the PR"
    return report
