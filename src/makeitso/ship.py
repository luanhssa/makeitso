"""makeitso ship: push, open or update the pull request, and say in it what is missing.

Nothing here blocks. Missing verify, review or gates go into the PR body (in the project language) and
into the command output, and the task moves to the ship phase, recording the skip.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Tuple

from makeitso import git, i18n, phases, task
from makeitso.backlog import BacklogError
from makeitso.globs import path_matcher

START = "<!-- makeitso:pr -->"
END = "<!-- /makeitso:pr -->"
BODY_LINES = 2  # of a PR when ship.body is minimal
SECTION_RE = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
PAST_FAILS = 3  # reasons kept per gate: the whole state goes into the agent's context
COMMENT_END_RE = re.compile(r"--!?>")  # would close the hidden comment early


class ShipError(Exception):
    """ship can't go on (on the base branch, detached HEAD)."""


# --- gates -------------------------------------------------------------------

FilesHash = Callable[[str, List[str]], str]  # (tree, globs) -> hash of the files that match


def pending_gates(cfg: dict, state: dict, changed: List[str], tree: str, files_hash: FilesHash) -> List[dict]:
    """Gates whose paths this branch touches and that did not pass on the files they look at."""
    out = []
    for gate, hits, rec in _touched(cfg, state, changed):
        if rec and rec["ok"] and _same_files(gate, rec, tree, files_hash):
            continue
        why = "never ran" if rec is None else "not checked" if rec.get("unchecked") else \
            "failed" if not rec["ok"] else "ran on other code"
        item = {"name": gate["name"], "role": gate.get("role", ""), "files": hits, "why": why}
        if why == "not checked":
            item["note"] = rec.get("note", "")
        out.append(item)
    return out


def _touched(cfg: dict, state: dict, changed: List[str]) -> Iterator[Tuple[dict, List[str], Optional[dict]]]:
    """(gate, changed files in its paths, its record) for the gates this branch touches."""
    for gate in cfg.get("gates", []):
        match = path_matcher(gate["paths"])
        hits = [f for f in changed if match(f)]
        if hits:
            yield gate, hits, next((g for g in state["gates"] if g["name"] == gate["name"]), None)


def _same_files(gate: dict, rec: dict, tree: str, files_hash: FilesHash) -> bool:
    """Whether the files in the gate's paths are the ones it ran on. A record with no hash counts for its tree only."""
    return rec["sha"] == tree or ("files" in rec and rec["files"] == files_hash(tree, gate["paths"]))


def open_gates(cfg: dict, state: dict, root: Path, tree: Optional[str],
               base: Callable[[], Optional[str]]) -> List[str]:
    """Names of the gates still pending on the working copy, uncommitted files included.

    base gives the tree where the branch started; it is called only when the config has gates.
    """
    changed = _changed(cfg, root, tree, base)
    return [g["name"] for g in pending_gates(cfg, state, changed, tree, functools.partial(git.files_hash, root))] \
        if changed else []


def _changed(cfg: dict, root: Path, tree: Optional[str], base: Callable[[], Optional[str]]) -> List[str]:
    if not cfg.get("gates") or not tree:
        return []
    start = base()
    return git.changed_between(root, start, tree) if start else []


def gate_warnings(cfg: dict, state: dict, root: Path, tree: Optional[str],
                  base: Callable[[], Optional[str]]) -> List[str]:
    """See kept_gates; for the working copy."""
    changed = _changed(cfg, root, tree, base)
    return kept_gates(cfg, state, changed, tree, functools.partial(git.files_hash, root),
                      functools.partial(git.changed_between, root)) if changed else []


def kept_gates(cfg: dict, state: dict, changed: List[str], tree: str, files_hash: FilesHash,
               changed_between: Callable[[str, str], List[str]]) -> List[str]:
    """One warning per gate still valid because its files are the same, naming what changed outside its paths."""
    out = []
    for gate, _, rec in _touched(cfg, state, changed):
        if not rec or not rec["ok"] or rec["sha"] == tree or not _same_files(gate, rec, tree, files_hash):
            continue
        try:
            others = changed_between(rec["sha"], tree)
        except git.GitError:
            others = []  # the tree it ran on is from another machine, or git already cleaned it
        named = (": " + ", ".join(others[:3]) + (f" and {len(others) - 3} more" if len(others) > 3 else "")) \
            if others else ""
        out.append(f"gate {gate['name']} still counts, but files outside its paths changed after it{named}. If one "
                   "changes what it looks at, run it again and add the file to its paths")
    return out


def record_gate(state: dict, name: str, tree: str, ok: bool, note: Optional[str], files: Optional[str] = None,
                unchecked: bool = False) -> dict:
    """unchecked: something could not be checked, and note says what and why. It is neither a pass nor a failure.

    files: hash of the files in the gate's paths (git.files_hash); the record counts while they stay the same.

    A failure stays in the record after a later pass: how many there were, and the reasons of the last ones.
    """
    def fn(s):
        last = next((g for g in s["gates"] if g["name"] == name), {})
        s["gates"] = [g for g in s["gates"] if g["name"] != name]
        rec = {"name": name, "sha": tree, "ok": ok and not unchecked}
        if unchecked:
            rec["unchecked"] = True
        if files:
            rec["files"] = files
        if note:
            rec["note"] = note
        failed = last.get("failed", 0) + _failed(rec)
        if failed:
            rec["failed"] = failed
        past = last.get("past_fails", []) + ([last["note"]] if _failed(last) and last.get("note") else [])
        if past:
            rec["past_fails"] = past[-PAST_FAILS:]
        s["gates"].append(rec)
    return task.change(state, fn)


def reopen_gate(state: dict, name: str, defect: str) -> dict:
    """The gate passed and the user found a defect it should have caught: its result becomes a failure."""
    rec = next(g for g in state["gates"] if g["name"] == name)
    return record_gate(state, name, rec["sha"], False, f"missed, found by the user: {defect}", rec.get("files"))


def _failed(rec: dict) -> bool:
    return bool(rec) and not rec["ok"] and not rec.get("unchecked")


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


def part_line(task_ref: str, code_repo: str, url: Optional[str] = None, lang: str = "en") -> str:
    """Link to the task with no closing keyword: a lower PR of a stack must not close it when merged."""
    label = i18n.t(lang, "task")
    if url:
        return f"{label}: [{task_ref}]({url})"
    repo, _, num = task_ref.rpartition("#")
    return f"{label}: #{num}" if repo == code_repo else f"{label}: {task_ref}"


def section(state: dict, head_tree: str, gates: List[dict], code_repo: str, url: Optional[str] = None,
            lang: str = "en", place: Optional[dict] = None) -> str:
    """The part of the PR body makeitso owns, in the project language.

    Only the closing line, what a gate could not check and, in a stack, the PR's place in it show on the PR page; the
    status is for agents, so it sits in an HTML comment. place: pos (from 1), prs (numbers, None when not open yet) and top branch.
    In a stack head_tree is the top's, and only the top PR closes the task.
    """
    x = lambda key, **kw: i18n.t(lang, key, **kw)
    v, r = state.get("verify"), state.get("review")
    top = place is None or place["pos"] == len(place["prs"])
    here = "p_here" if top else "p_top"
    lines = [f"makeitso · {state['task']['ref']}", ""]
    lines.append(f"- {x('verify')}: " + _rec_text(lang, v, head_tree, v and v["ok"], "green", "red", here))
    lines.append(f"- {x('review')}: " + _rec_text(lang, r, head_tree, r and r["verdict"] == "approved",
                                                   "approved", "changes", here))
    open_f = [f for f in state["findings"] if f["status"] == "open"]
    if open_f:
        lines.append(f"- {x('p_findings')}: " + "; ".join(f"{f['id']}. {f['text']}" for f in open_f))
    open_b = [b for b in state["bugs"] if b["status"] == "open"]
    if open_b:
        lines.append(f"- {x('p_bugs')}: " + "; ".join(_bug_text(lang, b) for b in open_b))
    unsettled = task.unsettled(state)
    if unsettled:
        lines.append(f"- {x('p_open')}: " + "; ".join(f"{i['id']}. {i['text']}" for i in unsettled))
    unproved = task.unproved(state)
    if unproved:
        lines.append(f"- {x('p_criteria')}: " + "; ".join(f"{n}. {state['brief']['criteria'][n - 1]}" for n in unproved))
    for g in gates:
        lines.append("- " + x("p_gate", name=g["name"], why=x("why_" + g["why"]), files=_files_text(lang, g["files"])))
    if state["skips"]:
        lines.append(f"- {x('p_skips')}: " + "; ".join(
            f"{i18n.PHASE[lang][s['from']]} → {i18n.PHASE[lang][s['to']]}" for s in state["skips"]))
    if place:
        lines.append("- " + x("p_stack_top", branch=place["top"]))
    hidden = "\n".join(lines)
    ref = state["task"]["ref"]
    shown = [closing_line(ref, code_repo, url, lang) if top else part_line(ref, code_repo, url, lang)]
    # What nobody checked is for the person who merges, so it shows on the page.
    shown += [x("p_unchecked", name=g["name"], note=task.one_line(g["note"])) for g in gates if g["why"] == "not checked"]
    shown += [x("p_not_seen", criterion=task.one_line(state["brief"]["criteria"][e["criterion"] - 1]), note=task.one_line(e["note"]))
              for e in state.get("evidence", []) if e["result"] == "unchecked"]
    if place:
        prs = " → ".join(("**{}**" if i + 1 == place["pos"] else "{}").format(f"#{n}" if n else "…")
                         for i, n in enumerate(place["prs"]))
        shown.append(x("p_stack", pos=place["pos"], n=len(place["prs"]), prs=prs))
    return "\n".join([START, *shown, "<!--", COMMENT_END_RE.sub("- ->", hidden), "-->", END])


def _bug_text(lang: str, bug: dict) -> str:
    sev = i18n.SEVERITY[lang].get(bug.get("severity", ""))
    return f"{bug['id']}. {bug['text']}" + (f" ({sev})" if sev else "")


def _rec_text(lang: str, rec, head_tree: str, good, yes: str, no: str, here: str = "p_here") -> str:
    if not rec:
        return i18n.t(lang, "p_never")
    word = i18n.t(lang, yes) if good else f"**{i18n.t(lang, no)}**"
    return i18n.t(lang, here if rec["sha"] == head_tree else "p_other", word=word)


def _files_text(lang: str, files: List[str]) -> str:
    shown = ", ".join(f"`{f}`" for f in files[:3])
    return shown + (i18n.t(lang, "files_more", n=len(files) - 3) if len(files) > 3 else "")


def default_body(state: dict, lang: str = "en", branch: Optional[str] = None, minimal: bool = False) -> str:
    """Goal, criteria and steps, or only the goal on one line when minimal. branch: only the steps of that branch of the stack (unassigned ones go on top)."""
    lines = []
    brief = state.get("brief")
    if minimal:
        return task.one_line(brief["goal"]) if brief else ""
    if brief:
        lines += [f"## {i18n.t(lang, 'b_goal')}", brief["goal"], ""]
        if brief.get("criteria"):
            lines += [f"## {i18n.t(lang, 'b_done')}"] + [f"- {c}" for c in brief["criteria"]] + [""]
    steps = state["steps"]
    if branch:
        top = task.stack(state)[-1:] == [branch]
        steps = [s for s in steps if s.get("branch") == branch or (top and not s.get("branch"))]
    if steps:
        lines += [f"## {i18n.t(lang, 'b_steps')}"] + [f"- [{'x' if s['done'] else ' '}] {s['title']}" for s in steps] + [""]
    return "\n".join(lines)


def _long_body(body: str) -> List[str]:
    lines = [ln for ln in SECTION_RE.sub("", body).splitlines() if ln.strip()]
    if len(lines) <= BODY_LINES:
        return []
    return [f"ship.body is minimal: keep the body to {BODY_LINES} lines (it has {len(lines)})"]


def compose(content: str, sect: str) -> str:
    """Agent content first, makeitso section last; an old section is replaced."""
    content = SECTION_RE.sub("", content).rstrip()
    return (content + "\n\n" if content else "") + sect + "\n"


# --- ship --------------------------------------------------------------------

def ship(store, prs, repo, title: Optional[str], body: Optional[str]) -> dict:
    """Push, open or update the PR (every PR of a stack), move the task to ship. Returns a report for the agent.

    A new PR is a draft and assigned to its author unless the config says otherwise; an open PR keeps both.
    title and body are for the PR of the branch checked out; the other PRs of a stack keep their text.
    """
    cfg = store.config
    opts = cfg.get("ship", {})
    warnings: List[str] = []
    lang = i18n.language(cfg)
    base = cfg.get("base_branch") or repo.default_branch()
    state = store.load()
    branch = repo.branch()
    if branch in ("HEAD", base):
        raise ShipError(f"on {branch}: ship runs from the task branch, not {base}")
    stack = task.stack(state)
    if stack and branch not in stack:
        raise ShipError(f"on {branch}, which is not in the task's stack ({', '.join(stack)}): "
                        "check out one of its branches or change it with task stack")
    top = stack[-1] if stack else branch
    # verify, review and gates count on the top of the stack, which holds all of it.
    head_tree = repo.branch_tree(top) if stack else repo.head_tree()
    changed = repo.changed_files(base, top) if stack else repo.changed_files(base)
    gates = pending_gates(cfg, state, changed, head_tree, repo.files_hash)
    warnings += phases.fewer_tests(state) + phases.no_reviewer(state) + phases.unapproved_design(state)
    warnings += kept_gates(cfg, state, changed, head_tree, repo.files_hash, repo.changed_between)
    minimal = opts.get("body") == "minimal"
    if minimal and body is not None:
        warnings += _long_body(body)
    ignored = path_matcher(cfg.get("ignore_dirty", []))
    dirty = [f for f in repo.dirty_files() if not ignored(f)]

    # The PR body shows the state as it will be saved, skip of this ship included.
    new_state, _ = phases.enter(state, "ship", head_tree, [g["name"] for g in gates]) if state["phase"] != "ship" else (state, [])
    new_state = task.change(new_state, lambda s: s["task"].__setitem__("branch", top))

    ref = state["task"]["ref"]
    url = store.backlog.url(ref)
    origin = repo.origin()
    names = stack or [branch]
    if stack and prs.is_fork(origin):
        raise ShipError("a stack needs its branches in the PR's repository, and origin is a fork: "
                        "push them there or ship one PR")
    found = [prs.find(b, origin) for b in names]
    # A lower PR already merged leaves the stack: the next one goes on the branch below it, or on the base.
    merged = {}
    for b, pr in zip(names[:-1], found):
        done = None if pr else prs.find_merged(b, origin)
        if done:
            merged[b] = done
    if branch in merged:
        raise ShipError(f"the PR of {branch} was merged (#{merged[branch]['number']}): ship from {top}")
    live = [b for b in names if b not in merged]
    stale = [b for b in live[:-1] if not repo.is_ancestor(b, top)]
    for b in live:
        repo.push(b)

    entries = []
    for i, (b, pr) in enumerate(zip(names, found)):
        if b in merged:
            entries.append({"branch": b, "base": None, "pr": merged[b], "created": False, "assignee": None,
                            "merged": True})
            continue
        below = live[:live.index(b)]
        b_base = below[-1] if below else base
        current = b == branch
        if pr is None:
            content = body if current and body is not None else default_body(state, lang, b if stack else None, minimal)
            name = (title if current and title else state["task"]["title"]) + (f" ({i + 1}/{len(names)})" if stack else "")
            sect = section(new_state, "" if b in stale else head_tree, gates, prs.repo, url, lang,
                           _place(stack, i, entries))
            pr, assignee = _create(prs, opts, warnings, (name, b, b_base, compose(content, sect), origin))
            entries.append({"branch": b, "base": b_base, "pr": pr, "created": True, "assignee": assignee,
                            "content": content})
        else:
            content = body if current and body is not None else pr["body"]
            entries.append({"branch": b, "base": b_base, "pr": pr, "created": False, "assignee": None,
                            "content": content})

    # Each body gets the section only now, when every PR of the stack has its number.
    for i, e in enumerate(entries):
        if e.get("merged") or (e["created"] and not stack):
            continue  # merged, or opened with its final section
        # A lower branch the top does not hold: the checks on the top say nothing about its PR.
        sect = section(new_state, "" if e["branch"] in stale else head_tree, gates, prs.repo, url, lang,
                       _place(stack, i, entries))
        new_base = e["base"] if stack and e["pr"].get("base") not in (None, e["base"]) else None
        e["pr"] = prs.update(e["pr"]["number"], compose(e["content"], sect),
                             title if e["branch"] == branch and not e["created"] else None, base=new_base)

    top_e = entries[-1]
    # What the hooks need to see, without the network, that this delivery was merged.
    shipped = {"number": top_e["pr"]["number"], "base": top_e["pr"].get("base") or top_e["base"],
               "sha": head_tree, "at": task.now()}
    new_state = task.change(new_state, lambda s: s.__setitem__("pr", shipped))
    store.save(new_state)  # only now: a push or PR that failed leaves the phase as it was

    missing = [phases.describe(m) for m in phases.missing(state, "ship", head_tree)]
    if not phases.verify_current(state, head_tree):
        missing.insert(0, f"verify green on the code of {top}, the top of the stack" if stack
                       else "verify green on the pushed code")
    missing += [f"gate {g['name']} ({g['why']}{': ' + g['note'] if g.get('note') else ''})" for g in gates]
    unsettled = task.unsettled(state)
    if unsettled:
        missing.append("open items with no destination: " + "; ".join(f"{i['id']}. {i['text']}" for i in unsettled))
    for b in stale:
        missing.append(f"bring {b} into {top} (merge or rebase): verify and review on {top} do not cover it")
    pr = top_e["pr"]
    report = {"pr": pr["number"], "url": pr["url"], "created": top_e["created"], "draft": pr.get("draft", False)}
    assignees = [e["assignee"] for e in entries if e["assignee"]]
    if assignees:
        report["assignee"] = assignees[0]
    if stack:
        report["stack"] = [{"branch": e["branch"], "pr": e["pr"]["number"], "url": e["pr"]["url"], "merged": True}
                           if e.get("merged") else
                           {"branch": e["branch"], "base": e["base"], "pr": e["pr"]["number"], "url": e["pr"]["url"],
                            "created": e["created"], "draft": e["pr"].get("draft", False)} for e in entries]
    report["missing"] = missing
    hint = store.backlog.hint("ship", ref)
    if hint:
        report["next"] = hint
    if dirty:
        warnings.append("uncommitted changes are not in the PR")
    if warnings:
        report["warning"] = "; ".join(dict.fromkeys(warnings))
    return report


def _place(stack: List[str], i: int, entries: List[dict]) -> Optional[dict]:
    """Where a PR sits in the stack, for its section; numbers not known yet are None."""
    if not stack:
        return None
    numbers = [e["pr"]["number"] for e in entries] + [None] * (len(stack) - len(entries))
    return {"pos": i + 1, "prs": numbers, "top": stack[-1]}


def _create(prs, opts: dict, warnings: List[str], args: tuple):
    """Open a PR as a draft and assign it, as the config says. Returns (pr, assignee login or None)."""
    draft = opts.get("draft", True)
    try:
        pr = prs.create(*args, draft=draft)
    except BacklogError as exc:
        if not (draft and exc.status == 422 and "draft" in str(exc).lower()):
            raise
        pr = prs.create(*args)  # draft PRs are not available on this repository's plan
        warnings.append("this repository does not allow draft PRs; opened ready for review")
    assignee = None
    if opts.get("assign_author", True):
        try:
            assignee = prs.assign_author(pr["number"])
        except BacklogError as exc:
            warnings.append(f"could not assign the PR: {exc}")
        else:
            if assignee is None:
                warnings.append("could not assign the PR: GitHub did not keep the assignee")
    return pr, assignee
