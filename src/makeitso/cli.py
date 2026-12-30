"""Command line: makeitso <command>."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from makeitso import __version__, backlog, config, forge, git, hooks, i18n, phases, ship, task, toon, verify
from makeitso.backlog import BacklogError
from makeitso.store import ConflictError, NoTaskError, Store

MIN_PYTHON = (3, 9)
FORMATS = ("toon", "json")
FORMAT_ENV = "MAKEITSO_FORMAT"
NO_GATE = "none"
NAMED = 5  # folders an error names before "and N more"

# Exit codes
OK, FAIL, USAGE, CONFLICT, UNREACHABLE = 0, 1, 2, 3, 4


def main(argv: Optional[List[str]] = None, store_factory=None, prs_factory=None, repo_factory=None) -> int:
    if sys.version_info < MIN_PYTHON:
        print("makeitso: needs Python 3.9 or newer", file=sys.stderr)
        return 127
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = _parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return USAGE
    args.store_factory = store_factory or _store
    args.prs_factory = prs_factory or forge.GitHubPRs
    args.repo_factory = repo_factory or git.Repo
    try:
        return args.func(args)
    except (NoTaskError, task.TaskError) as exc:
        return _err(exc, FAIL)
    except ConflictError as exc:
        return _err(exc, CONFLICT)
    except BacklogError as exc:
        return _err(exc, UNREACHABLE)
    except (_UsageError, ship.ShipError) as exc:
        return _err(exc, USAGE)
    except git.GitError as exc:
        return _err(exc, FAIL)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="makeitso", description="Task workflow for Claude Code.")
    p.add_argument("--version", action="version", version=f"makeitso {__version__}")
    sub = p.add_subparsers(metavar="<command>")

    cfg = sub.add_parser("config", help="project config")
    cfg_sub = cfg.add_subparsers(metavar="<action>")
    chk = cfg_sub.add_parser("check", help="validate .claude/makeitso.json")
    chk.add_argument("--file", type=Path, help="config file (default: found from the current folder)")
    chk.set_defaults(func=_config_check)

    iss = sub.add_parser("issue", help="read the backlog")
    iss_sub = iss.add_subparsers(metavar="<action>")
    ish = iss_sub.add_parser("show", help="issue with parent, children and related issues")
    ish.add_argument("ref", help="#12, owner/repo#12, issue URL or Jira key APP-123")
    ish.add_argument("--body", action="store_true", help="include the issue body")
    _format_arg(ish)
    ish.set_defaults(func=_issue_show)

    show = sub.add_parser("show", help="print the current task state")
    _format_arg(show)
    show.set_defaults(func=_show)

    nx = sub.add_parser("next", help="phase reached by the evidence and what the next one lacks")
    _format_arg(nx)
    nx.set_defaults(func=_next)

    st = sub.add_parser("status", help="short summary for the user, in the project language")
    st.set_defaults(func=_status)

    vf = sub.add_parser("verify", help="run the project's verify command and record the result")
    vf.add_argument("filter", nargs="?", help="passed to the command; a filtered run is not recorded")
    vf.add_argument("--force", action="store_true", help="run even when this code already has a green verify")
    vf.set_defaults(func=_verify)

    sh = sub.add_parser("ship", help="push, open or update the pull request, say what is missing")
    sh.add_argument("--title", help="PR title, e.g. 'feat: health bar' (default: issue title)")
    sh.add_argument("--body-file", type=Path, help="PR content written by the agent; makeitso adds its section")
    _format_arg(sh)
    sh.set_defaults(func=_ship)

    pr = sub.add_parser("pr", help="the task's pull request")
    prs = pr.add_subparsers(metavar="<action>")
    fb = prs.add_parser("feedback", help="human comments, open threads and failed checks")
    fb.add_argument("number", nargs="?", type=int, help="default: the PR of the current branch")
    _format_arg(fb)
    fb.set_defaults(func=_pr_feedback)

    t = sub.add_parser("task", help="change the current task state")
    ts = t.add_subparsers(metavar="<action>")

    s = ts.add_parser("gate", help="record a project gate result for the current code")
    s.add_argument("name")
    s.add_argument("result", choices=["pass", "fail", "unchecked"])
    s.add_argument("--note", help="what was checked; required for fail (the defect) and unchecked (what, and why not)")
    s.set_defaults(func=_task_gate)

    s = ts.add_parser("phase", help="move to a phase (forward without its conditions records a skip)")
    s.add_argument("phase", choices=task.PHASES)
    s.set_defaults(func=_task_phase)

    s = ts.add_parser("review", help="record the review verdict for the current code")
    s.add_argument("verdict", choices=["approved", "changes"])
    s.add_argument("--independent", action="store_true", help="makeitso:reviewer took part")
    s.set_defaults(func=_task_review)

    s = ts.add_parser("start", help="start or resume the task of an issue")
    s.add_argument("ref", help="#12, owner/repo#12, issue URL or Jira key APP-123")
    s.add_argument("--risk", choices=["low", "medium", "high"])
    s.add_argument("--title", help="issue title; required to start a Jira task (makeitso does not read Jira)")
    s.set_defaults(func=_task_start)

    s = ts.add_parser("risk", help="set the task risk")
    s.add_argument("risk", choices=["low", "medium", "high"])
    s.add_argument("--second-look", metavar="WHY", help="medium task that needs an independent review, and why")
    s.set_defaults(func=lambda a: _change(a, lambda st: task.set_risk(st, a.risk, a.second_look), f"risk {a.risk}" + (
        ", with an independent review" if a.second_look else "")))

    s = ts.add_parser("brief", help="set the brief")
    s.add_argument("--goal", required=True)
    s.add_argument("--criterion", action="append", default=[], help="done when (repeat)")
    s.add_argument("--out", action="append", default=[], help="out of scope (repeat)")
    s.set_defaults(func=lambda a: _change(a, lambda st: task.set_brief(st, a.goal, a.criterion, a.out), "brief set"))

    s = ts.add_parser("design", help="what gets better and how, or --approve once the user said yes")
    for name, text in (("before", "how it is today"), ("after", "how it will be"), ("who", "who notices"),
                       ("see", "how to see it"), ("proof", "what is measured or checked"), ("approach", "the way chosen")):
        s.add_argument("--" + name, help=text)
    s.add_argument("--dropped", action="append", help="option left out, and why (repeat)")
    s.add_argument("--by-agent", action="append", help="decision taken by the agent, and why (repeat)")
    s.add_argument("--by-user", action="append", help="decision taken by the user (repeat)")
    s.add_argument("--visual", choices=task.VISUALS, help="before and after the user asked for (default: none)")
    s.add_argument("--approve", action="store_true", help="the user approved the design; takes no other option")
    s.set_defaults(func=_task_design)

    opn = ts.add_parser("open", help="assumptions, questions and known weaknesses that must not get lost")
    ops = opn.add_subparsers(metavar="<action>")
    s = ops.add_parser("add")
    s.add_argument("text")
    s.add_argument("--kind", choices=task.KINDS, required=True)
    s.set_defaults(func=_open_add)
    s = ops.add_parser("settle", help="say what happens to it")
    s.add_argument("id", type=int)
    to = s.add_mutually_exclusive_group(required=True)
    to.add_argument("--step", type=int, help="this step of the plan deals with it")
    to.add_argument("--asked", action="store_true", help="it was put to the user")
    to.add_argument("--accepted", action="store_true", help="it stays as it is, on purpose")
    s.set_defaults(func=_open_settle)

    s = ts.add_parser("evidence", help="record what was seen for an acceptance criterion")
    s.add_argument("criterion", type=int, help="position in the brief, from 1")
    s.add_argument("result", choices=task.EVIDENCE_RESULTS)
    s.add_argument("--note", required=True, help="what was seen (screen, output, log, test), or why it could not be checked")
    s.set_defaults(func=_task_evidence)

    s = ts.add_parser("attempt", help="count a try at something judged by eye or by trial")
    s.add_argument("item", help="what is being made; same words every time")
    s.add_argument("--method", required=True, help="how it was made; same words while the method is the same")
    s.add_argument("--result", choices=task.ATTEMPT_RESULTS, required=True,
                   help="refused by the user, same (no better), better, or accepted by the user")
    s.set_defaults(func=_task_attempt)

    s = ts.add_parser("stack", help="split the task into stacked PRs, bottom branch first")
    s.add_argument("branches", nargs="*", metavar="branch")
    s.add_argument("--clear", action="store_true", help="ship the task as one PR again")
    s.set_defaults(func=_task_stack)

    step = ts.add_parser("step", help="plan steps")
    ss = step.add_subparsers(metavar="<action>")
    s = ss.add_parser("add")
    s.add_argument("title")
    s.add_argument("--files", default="", help="comma separated")
    s.add_argument("--check", help="verify filter for this step")
    s.add_argument("--branch", help="branch of the stack this step goes in")
    s.set_defaults(func=_step_add)
    s = ss.add_parser("edit", help="change what is given, keep the rest")
    s.add_argument("id", type=int)
    s.add_argument("--title")
    s.add_argument("--files", help="comma separated; empty removes them")
    s.add_argument("--check", help="verify filter for this step; empty removes it")
    s.add_argument("--branch", help="branch of the stack this step goes in; empty removes it")
    s.set_defaults(func=_step_edit)
    s = ss.add_parser("remove", help="drop a step that is no longer part of the plan")
    s.add_argument("id", type=int)
    s.set_defaults(func=lambda a: _change(a, lambda st: task.remove_step(st, a.id), f"step {a.id} removed"))
    for name, done in (("done", True), ("undo", False)):
        s = ss.add_parser(name)
        s.add_argument("id", type=int)
        s.set_defaults(func=lambda a, d=done: _change(a, lambda st: task.mark_step(st, a.id, d),
                                                      f"step {a.id} {'done' if d else 'open'}"))

    fnd = ts.add_parser("finding", help="review findings")
    fs = fnd.add_subparsers(metavar="<action>")
    s = fs.add_parser("add")
    s.add_argument("text")
    s.add_argument("--severity", choices=["blocker", "major", "minor"], required=True)
    s.add_argument("--file")
    _origin_args(s)
    s.set_defaults(func=lambda a: _add_defect(a, "findings", lambda st, gate: task.add_finding(
        st, a.text, a.severity, a.file, a.by, gate)))
    s = fs.add_parser("resolve")
    s.add_argument("id", type=int)
    s.set_defaults(func=lambda a: _change(a, lambda st: task.resolve_finding(st, a.id), f"finding {a.id} resolved"))

    bug = ts.add_parser("bug", help="bugs found while testing")
    bs = bug.add_subparsers(metavar="<action>")
    s = bs.add_parser("add")
    s.add_argument("text")
    s.add_argument("--severity", choices=["blocker", "major", "minor"])
    _origin_args(s)
    s.set_defaults(func=lambda a: _add_defect(a, "bugs", lambda st, gate: task.add_bug(
        st, a.text, a.severity, a.by, gate)))
    s = bs.add_parser("close")
    s.add_argument("id", type=int)
    s.set_defaults(func=lambda a: _change(a, lambda st: task.close_bug(st, a.id), f"bug {a.id} closed"))

    s = ts.add_parser("clear", help="detach this checkout from a delivered task (the state is kept)")
    s.set_defaults(func=_task_clear)

    s = ts.add_parser("drop-local", help="discard a local change that could not be sent")
    s.set_defaults(func=_drop_local)

    hk = sub.add_parser("hook", help="run a Claude Code hook (reads the event JSON on stdin)")
    hk.add_argument("event", choices=hooks.EVENTS)
    hk.set_defaults(func=_hook)
    return p


def _format_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--format", choices=FORMATS, help=f"output format (default: ${FORMAT_ENV} or toon)")


def _origin_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--by", choices=task.ORIGINS, help="who found it")
    p.add_argument("--gate", help=f"with --by user: the gate that passed and missed it ({NO_GATE}: no gate looks at this)")


class _UsageError(Exception):
    pass


class _NoConfigError(_UsageError):
    """No .claude/makeitso.json applies to the current folder."""


def _err(exc: Exception, code: int) -> int:
    print(f"makeitso: {exc}", file=sys.stderr)
    return code


def _no_config(start: Path) -> str:
    msg = f"no {config.CONFIG_PATH.as_posix()} in this {'repo' if config.in_repo(start) else 'folder'}"
    ref = git.remote_ref_with(start, config.CONFIG_PATH.as_posix())
    if ref:
        msg += f"; it exists on {ref}: update this checkout or create a worktree from {ref}"
    below = config.below(start)
    if below:
        more = f" and {len(below) - NAMED} more" if len(below) > NAMED else ""
        msg += f"; run it from a repo that has one: {', '.join(p.as_posix() for p in below[:NAMED])}{more}"
    return msg


def _store(start: Path) -> Store:
    found = config.find(start)
    if found is None:
        raise _NoConfigError(_no_config(start))
    path, root = found
    cfg, errors = config.check(path)
    if errors:
        raise _UsageError(f"config invalid, run makeitso config check: {errors[0]}")
    return Store(root, backlog.from_config(cfg), cfg)


def _config_check(args: argparse.Namespace) -> int:
    path = args.file or config.find_config(Path.cwd())
    if path is None:
        print(_no_config(Path.cwd()), file=sys.stderr)
        return USAGE
    _, errors = config.check(path)
    if errors:
        print(f"config invalid: {path}", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return FAIL
    print(f"config ok: {path}")
    return OK


def _issue_show(args) -> int:
    try:
        source = args.store_factory(Path.cwd()).backlog
    except _NoConfigError:
        source = backlog.from_ref(args.ref)  # a full reference needs no config to be read
        if source is None:
            raise
    info = source.issue(args.ref)
    if not args.body:
        info.pop("body", None)
    _print(info, args.format)
    return OK


def _show(args) -> int:
    _print(args.store_factory(Path.cwd()).read(), args.format)
    return OK


def _next(args) -> int:
    store = args.store_factory(Path.cwd())
    state, tree = store.read(), _tree_or_none(store)
    info = phases.next_info(state, tree, _open_gates(store, state, tree))
    info["warnings"] += ship.gate_warnings(store.config, state, store.root, tree, _base_fn(store))
    _print(info, args.format)
    return OK


def _status(args) -> int:
    store = args.store_factory(Path.cwd())
    state, tree = store.read(), _tree_or_none(store)
    print("\n".join(phases.summary(state, tree, i18n.language(store.config), _open_gates(store, state, tree))))
    return OK


def _verify(args) -> int:
    store = args.store_factory(Path.cwd())
    state = store.load()
    cfg = store.config.get("verify")
    if not cfg:
        raise _UsageError("no verify command in the config")
    tree = None if args.filter else _tree(store)
    last = state.get("verify")
    if tree and not args.force and last and last["ok"] and last["sha"] == tree:
        print(f"verify: pass already recorded for tree {tree[:7]} at {last['at']}; --force runs it again")
        return OK
    log = store.task_dir() / "verify.log"
    res = verify.run(cfg["command"], args.filter, store.root, cfg.get("timeout_s", 900), log)
    if not res.ok:
        print("\n".join(res.tail))
    status = "pass" if res.ok else f"FAIL ({res.note or f'exit {res.code}'})"
    if args.filter:
        print(f"verify {args.filter}: {status} (filtered run, not recorded)")
        return OK if res.ok else FAIL
    before, tree = tree, _tree(store)  # the command may write files (formatter, lockfile): record what it left
    tests = verify.count_tests(cfg["count"], log) if res.ok and "count" in cfg else None
    base_tests = None if tests is None else store.test_count(_base_fn(store)())
    state = store.save(_follow(store, phases.record_verify(state, tree, res.ok, _branch(store), tests, base_tests), tree))
    ran = "" if tests is None else f" ({tests} tests)"
    print(f"verify: {status}{ran}, recorded for tree {tree[:7]}; full log: {log}")
    if tests is not None:
        store.remember_test_count(tree, tests)
    elif res.ok and "count" in cfg:
        print("warning: verify.count found no number in the output", file=sys.stderr)
    if tree != before:
        files = git.changed_between(store.root, before, tree)
        more = f" and {len(files) - 3} more" if len(files) > 3 else ""
        print(f"warning: files changed while verify ran ({', '.join(files[:3])}{more}); recorded with them. "
              "Build output that changes every run goes in .gitignore or ignore_dirty", file=sys.stderr)
    for w in phases.warnings(state, tree):
        print(f"warning: {w}", file=sys.stderr)
    return OK if res.ok else FAIL


def _task_phase(args) -> int:
    store = args.store_factory(Path.cwd())
    state, tree = store.load(), _tree_or_none(store)
    state, gaps = phases.enter(state, args.phase, tree, _open_gates(store, state, tree))
    store.save(state)
    print(f"phase {args.phase}")
    if gaps:
        print(f"warning: entered {args.phase} without: {'; '.join(phases.describe(m) for m in gaps)}"
              " (skip recorded)", file=sys.stderr)
    return OK


def _task_review(args) -> int:
    store = args.store_factory(Path.cwd())
    tree = _tree(store)
    state = store.save(_follow(store, phases.record_review(store.load(), tree, args.verdict, _branch(store),
                                                           args.independent), tree))
    print(f"review {args.verdict} recorded for tree {tree[:7]}")
    for w in phases.warnings(state, tree):
        print(f"warning: {w}", file=sys.stderr)
    return OK


def _ship(args) -> int:
    store = args.store_factory(Path.cwd())
    body = None
    if args.body_file:
        try:
            body = args.body_file.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise _UsageError(f"cannot read {args.body_file}: {exc.strerror}") from None
    report = ship.ship(store, args.prs_factory(), args.repo_factory(store.root), args.title, body)
    _print(report, args.format)
    return OK


def _pr_feedback(args) -> int:
    prs = args.prs_factory()
    number = args.number
    if number is None:
        store = args.store_factory(Path.cwd())
        repo = args.repo_factory(store.root)
        found = prs.find(repo.branch(), repo.origin())
        if found is None:
            raise _UsageError("no open pull request for this branch")
        number = found["number"]
    _print(prs.feedback(number), args.format)
    return OK


def _task_gate(args) -> int:
    store = args.store_factory(Path.cwd())
    names = [g["name"] for g in store.config.get("gates", [])]
    gate = next((g for g in store.config.get("gates", []) if g["name"] == args.name), None)
    if gate is None:
        raise _UsageError(f"no gate {args.name} in the config" + (f" (gates: {', '.join(names)})" if names else ""))
    if args.result != "pass" and not (args.note or "").strip():
        raise _UsageError(f"{args.result} needs --note: say " +
                          ("what is wrong" if args.result == "fail" else "what could not be checked, and why"))
    tree = _tree(store)
    files = git.files_hash(store.root, tree, gate["paths"])
    store.save(_follow(store, ship.record_gate(store.load(), args.name, tree, args.result == "pass", args.note, files,
                                                unchecked=args.result == "unchecked"), tree))
    print(f"gate {args.name} {args.result} recorded for tree {tree[:7]}; it counts while the files in its paths stay "
          "the same")
    return OK


def _tree(store) -> str:
    try:
        return git.tree(store.root, store.config.get("ignore_dirty", []))
    except git.GitError as exc:
        raise _UsageError(f"needs a git repository: {exc}") from None


def _tree_or_none(store) -> Optional[str]:
    return git.tree_or_none(store.root, store.config.get("ignore_dirty", []))


def _task_start(args) -> int:
    store = args.store_factory(Path.cwd())
    state, created = store.start(args.ref, args.risk, args.title)
    verb = "started" if created else "resumed"
    print(f"{verb} {state['task']['ref']}: phase {state['phase']}, risk {state['task']['risk']}")
    current = store.current()
    if current != store.backlog.normalize(args.ref):
        print(f"warning: the branch name points to {current}, which stays the current task here; "
              "switch to the branch of this issue to work on it", file=sys.stderr)
    hint = store.backlog.hint("start", state["task"]["ref"]) if created else None
    if hint:
        print(f"next: {hint}")
    return OK


def _change(args, fn, message: str) -> int:
    store = args.store_factory(Path.cwd())
    store.save(_follow(store, fn(store.load())))
    print(message)
    return OK


def _follow(store, state: dict, tree: Optional[str] = None) -> dict:
    """Recorded phase follows the evidence (phases.follow)."""
    tree = tree or _tree_or_none(store)
    return phases.follow(state, tree, _open_gates(store, state, tree))


def _open_gates(store, state: dict, tree: Optional[str]) -> List[str]:
    return ship.open_gates(store.config, state, store.root, tree, _base_fn(store))


def _base_fn(store):
    return lambda: git.base_tree(store.root, store.config.get("base_branch"))


def _add(args, key: str, fn) -> int:
    store = args.store_factory(Path.cwd())
    state = store.save(_follow(store, fn(store.load())))
    print(f"{key[:-1]} {state[key][-1]['id']} added")
    return OK


def _task_design(args) -> int:
    given = [n for n in (*task.DESIGN_TEXTS, "dropped", "by_agent", "by_user", "visual") if getattr(args, n) is not None]
    if args.approve:
        if given:
            raise _UsageError("--approve takes no other option: set the design first, show it to the user, then approve it")
        return _change(args, task.approve_design, "design approved")
    lack = ["--" + n for n in task.DESIGN_TEXTS if getattr(args, n) is None]
    if lack:
        raise _UsageError(f"the design needs {', '.join(lack)}")
    design = {n: getattr(args, n) for n in task.DESIGN_TEXTS}
    design["dropped"] = args.dropped or []
    design["decisions"] = [{"text": t, "by": by} for by, texts in (("agent", args.by_agent), ("user", args.by_user))
                           for t in texts or []]
    design["visual"] = args.visual or "none"
    return _change(args, lambda st: task.set_design(st, design), "design set, not approved yet")


def _open_add(args) -> int:
    store = args.store_factory(Path.cwd())
    state = store.save(task.add_open(store.load(), args.text, args.kind))
    print(f"open item {state['open'][-1]['id']} added; settle it before ship")
    return OK


def _open_settle(args) -> int:
    to = f"step {args.step}" if args.step is not None else "asked" if args.asked else "accepted"
    return _change(args, lambda st: task.settle_open(st, args.id, to), f"open item {args.id}: {to}")


def _task_evidence(args) -> int:
    store = args.store_factory(Path.cwd())
    tree = _tree(store)
    state = store.save(_follow(store, task.add_evidence(store.load(), args.criterion, args.result, args.note, tree), tree))
    print(f"criterion {args.criterion} {args.result}: {state['brief']['criteria'][args.criterion - 1]}")
    return OK


def _task_attempt(args) -> int:
    store = args.store_factory(Path.cwd())
    state = store.save(task.add_attempt(store.load(), args.item, args.method, args.result))
    entry = state["attempts"][-1]
    print(f"attempt {entry['tries']} at {args.item} with {args.method}: {args.result}")
    for w in phases.attempt_warnings(state):
        print(f"warning: {w}", file=sys.stderr)
    return OK


def _add_defect(args, key: str, fn) -> int:
    """Add a finding or a bug. One the user found after a gate passed reopens that gate."""
    gate = None if args.gate == NO_GATE else args.gate
    if args.gate and args.by != "user":
        raise _UsageError("--gate goes with --by user")
    store = args.store_factory(Path.cwd())
    state = store.load()
    if args.by == "user" and not args.gate:
        passed = [g["name"] for g in state["gates"] if g["ok"]]
        if passed:
            raise _UsageError(f"gates passed before the user found this ({', '.join(passed)}): add --gate with the one "
                              f"that should have caught it, or --gate {NO_GATE}")
    if gate and not any(g["name"] == gate for g in state["gates"]):
        raise _UsageError(f"gate {gate} has no result in this task, so it missed nothing: use --gate {NO_GATE}")
    was_ok = any(g["name"] == gate and g["ok"] for g in state["gates"])
    state = fn(state, gate)
    if was_ok:
        state = ship.reopen_gate(state, gate, args.text)
    state = store.save(_follow(store, state))
    print(f"{key[:-1]} {state[key][-1]['id']} added")
    if was_ok:
        print(f"gate {gate} reopened: it passed and missed this. Which item of its checklist would have caught it? "
              "Add that item to the project's file for the role")
    return OK


def _step_add(args) -> int:
    return _add(args, "steps", lambda st: task.add_step(st, args.title, _file_list(args.files), args.check,
                                                        args.branch))


def _step_edit(args) -> int:
    if args.title is None and args.files is None and args.check is None and args.branch is None:
        raise _UsageError("nothing to change: pass --title, --files, --check or --branch")
    files = None if args.files is None else _file_list(args.files)
    return _change(args, lambda st: task.edit_step(st, args.id, args.title, files, args.check, args.branch),
                   f"step {args.id} changed")


def _task_stack(args) -> int:
    if args.clear == bool(args.branches):
        raise _UsageError("pass the branches, bottom first, or --clear")
    message = "stack cleared: the task ships as one PR" if args.clear else \
        "stack: " + " -> ".join(args.branches) + f" ({args.branches[0]} targets the base branch)"
    return _change(args, lambda st: task.set_stack(st, args.branches), message)


def _branch(store) -> Optional[str]:
    """Branch checked out, for the verify and review records; None when detached or not in git."""
    return config.branch(store.root)


def _file_list(text: str) -> List[str]:
    return [f.strip() for f in text.split(",") if f.strip()]


def _task_clear(args) -> int:
    ref = args.store_factory(Path.cwd()).clear()
    print(f"cleared: this checkout has no current task; makeitso task start {ref} brings it back")
    return OK


def _hook(args) -> int:
    """Always exits 0: a reminder must never break the session."""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        out = hooks.run(args.event, payload if isinstance(payload, dict) else {})
    except Exception:  # noqa: BLE001
        if os.environ.get("MAKEITSO_DEBUG"):
            import traceback
            traceback.print_exc()
        return OK
    if out is not None:
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return OK


def _drop_local(args) -> int:
    args.store_factory(Path.cwd()).drop_local()
    print("local change dropped")
    return OK


def _print(data, fmt: Optional[str]) -> None:
    fmt = fmt or os.environ.get(FORMAT_ENV, "").strip().lower() or "toon"
    if fmt not in FORMATS:
        raise _UsageError(f"{FORMAT_ENV} must be toon or json, got {fmt!r}")
    if fmt == "json":
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(toon.dumps(data) + "\n")
