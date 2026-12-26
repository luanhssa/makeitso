"""makeitso ship: push, open or update the pull request, and say in it what is missing.

Nothing here blocks. Missing verify, review or gates go into the PR body (in the project language) and
into the command output, and the task moves to the ship phase, recording the skip.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, List, Optional

from makeitso import git, i18n, phases, task
from makeitso.backlog import BacklogError
from makeitso.globs import path_matcher

START = "<!-- makeitso:pr -->"
END = "<!-- /makeitso:pr -->"
SECTION_RE = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
COMMENT_END_RE = re.compile(r"--!?>")  # would close the hidden comment early


class ShipError(Exception):
    """ship can't go on (on the base branch, detached HEAD)."""


# --- gates -------------------------------------------------------------------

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


def open_gates(cfg: dict, state: dict, root: Path, tree: Optional[str],
               base: Callable[[], Optional[str]]) -> List[str]:
    """Names of the gates still pending on the working copy, uncommitted files included.

    base gives the tree where the branch started; it is called only when the config has gates.
    """
    if not cfg.get("gates") or not tree:
        return []
    start = base()
    if not start:
        return []
    return [g["name"] for g in pending_gates(cfg, state, git.changed_between(root, start, tree), tree)]


def record_gate(state: dict, name: str, tree: str, ok: bool, note: Optional[str]) -> dict:
    def fn(s):
        s["gates"] = [g for g in s["gates"] if g["name"] != name]
        rec = {"name": name, "sha": tree, "ok": ok}
        if note:
            rec["note"] = note
        s["gates"].append(rec)
    return task.change(state, fn)


# --- PR body -----------------------------------------------------------------

def closing_line(task_ref: str, code_repo: str, url: Optional[str] = None, lang: str = "en") -> str:
    label = i18n.t(lang, "task")
    if url:
        return f"{label}: [{task_ref}]({url})"  # Jira: no closing keyword
    repo, _, num = task_ref.rpartition("#")
    if repo == code_repo:
        return f"Closes #{num}"
    if "/" in repo:
        return f"Closes {task_ref}"
    return f"{label}: {task_ref}"  # Jira key: no closing keyword


def section(state: dict, head_tree: str, gates: List[dict], code_repo: str, url: Optional[str] = None,
            lang: str = "en") -> str:
    """The part of the PR body makeitso owns, in the project language.

    Only the closing line shows on the PR page; the status is for agents, so it sits in an HTML comment.
    """
    x = lambda key, **kw: i18n.t(lang, key, **kw)
    v, r = state.get("verify"), state.get("review")
    lines = [f"makeitso · {state['task']['ref']}", ""]
    lines.append(f"- {x('verify')}: " + _rec_text(lang, v, head_tree, v and v["ok"], "green", "red"))
    lines.append(f"- {x('review')}: " + _rec_text(lang, r, head_tree, r and r["verdict"] == "approved",
                                                   "approved", "changes"))
    open_f = [f for f in state["findings"] if f["status"] == "open"]
    if open_f:
        lines.append(f"- {x('p_findings')}: " + "; ".join(f"{f['id']}. {f['text']}" for f in open_f))
    open_b = [b for b in state["bugs"] if b["status"] == "open"]
    if open_b:
        lines.append(f"- {x('p_bugs')}: " + "; ".join(_bug_text(lang, b) for b in open_b))
    for g in gates:
        lines.append("- " + x("p_gate", name=g["name"], why=x("why_" + g["why"]), files=_files_text(lang, g["files"])))
    if state["skips"]:
        lines.append(f"- {x('p_skips')}: " + "; ".join(
            f"{i18n.PHASE[lang][s['from']]} → {i18n.PHASE[lang][s['to']]}" for s in state["skips"]))
    hidden = "\n".join(lines)
    return "\n".join([START, closing_line(state["task"]["ref"], code_repo, url, lang),
                      "<!--", COMMENT_END_RE.sub("- ->", hidden), "-->", END])


def _bug_text(lang: str, bug: dict) -> str:
    sev = i18n.SEVERITY[lang].get(bug.get("severity", ""))
    return f"{bug['id']}. {bug['text']}" + (f" ({sev})" if sev else "")


def _rec_text(lang: str, rec, head_tree: str, good, yes: str, no: str) -> str:
    if not rec:
        return i18n.t(lang, "p_never")
    word = i18n.t(lang, yes) if good else f"**{i18n.t(lang, no)}**"
    return i18n.t(lang, "p_here" if rec["sha"] == head_tree else "p_other", word=word)


def _files_text(lang: str, files: List[str]) -> str:
    shown = ", ".join(f"`{f}`" for f in files[:3])
    return shown + (i18n.t(lang, "files_more", n=len(files) - 3) if len(files) > 3 else "")


def default_body(state: dict, lang: str = "en") -> str:
    lines = []
    brief = state.get("brief")
    if brief:
        lines += [f"## {i18n.t(lang, 'b_goal')}", brief["goal"], ""]
        if brief.get("criteria"):
            lines += [f"## {i18n.t(lang, 'b_done')}"] + [f"- {c}" for c in brief["criteria"]] + [""]
    if state["steps"]:
        lines += [f"## {i18n.t(lang, 'b_steps')}"] + [f"- [{'x' if s['done'] else ' '}] {s['title']}" for s in state["steps"]] + [""]
    return "\n".join(lines)


def compose(content: str, sect: str) -> str:
    """Agent content first, makeitso section last; an old section is replaced."""
    content = SECTION_RE.sub("", content).rstrip()
    return (content + "\n\n" if content else "") + sect + "\n"


# --- ship --------------------------------------------------------------------

def ship(store, prs, repo, title: Optional[str], body: Optional[str]) -> dict:
    """Push, open or update the PR, move the task to ship. Returns a report for the agent.

    A new PR is a draft and assigned to its author unless the config says otherwise; an open PR keeps both.
    """
    cfg = store.config
    opts = cfg.get("ship", {})
    warnings = []
    assignee = None
    lang = i18n.language(cfg)
    base = cfg.get("base_branch") or repo.default_branch()
    state = store.load()
    branch = repo.branch()
    if branch in ("HEAD", base):
        raise ShipError(f"on {branch}: ship runs from the task branch, not {base}")
    head_tree = repo.head_tree()
    gates = pending_gates(cfg, state, repo.changed_files(base), head_tree)
    ignored = path_matcher(cfg.get("ignore_dirty", []))
    dirty = [f for f in repo.dirty_files() if not ignored(f)]

    # The PR body shows the state as it will be saved, skip of this ship included.
    new_state, _ = phases.enter(state, "ship", head_tree, [g["name"] for g in gates]) if state["phase"] != "ship" else (state, [])
    new_state = task.change(new_state, lambda s: s["task"].__setitem__("branch", branch))

    ref = state["task"]["ref"]
    url = store.backlog.url(ref)
    repo.push(branch)
    pr = prs.find(branch, repo.origin())
    if pr is None:
        content = body if body is not None else default_body(state, lang)
        sect = section(new_state, head_tree, gates, prs.repo, url, lang)
        args = (title or state["task"]["title"], branch, base, compose(content, sect), repo.origin())
        draft = opts.get("draft", True)
        try:
            pr = prs.create(*args, draft=draft)
        except BacklogError as exc:
            if not (draft and exc.status == 422 and "draft" in str(exc).lower()):
                raise
            pr = prs.create(*args)  # draft PRs are not available on this repository's plan
            warnings.append("this repository does not allow draft PRs; opened ready for review")
        created = True
        if opts.get("assign_author", True):
            try:
                assignee = prs.assign_author(pr["number"])
            except BacklogError as exc:
                warnings.append(f"could not assign the PR: {exc}")
            else:
                if assignee is None:
                    warnings.append("could not assign the PR: GitHub did not keep the assignee")
    else:
        content = body if body is not None else pr["body"]
        sect = section(new_state, head_tree, gates, prs.repo, url, lang)
        pr = prs.update(pr["number"], compose(content, sect), title)
        created = False

    # What the hooks need to see, without the network, that this delivery was merged.
    shipped = {"number": pr["number"], "base": pr.get("base") or base, "sha": head_tree, "at": task.now()}
    new_state = task.change(new_state, lambda s: s.__setitem__("pr", shipped))
    store.save(new_state)  # only now: a push or PR that failed leaves the phase as it was

    missing = [phases.describe(m) for m in phases.missing(state, "ship", head_tree)]
    if not phases.verify_current(state, head_tree):
        missing.insert(0, "verify green on the pushed code")
    missing += [f"gate {g['name']} ({g['why']})" for g in gates]
    report = {"pr": pr["number"], "url": pr["url"], "created": created, "draft": pr.get("draft", False)}
    if assignee:
        report["assignee"] = assignee
    report["missing"] = missing
    hint = store.backlog.hint("ship", ref)
    if hint:
        report["next"] = hint
    if dirty:
        warnings.append("uncommitted changes are not in the PR")
    if warnings:
        report["warning"] = "; ".join(warnings)
    return report
