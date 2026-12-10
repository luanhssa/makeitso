"""Claude Code hooks. They only remind: each reminder fires once and then lets the agent go on.

Hooks never touch the network (they read the local cache) and never fail the session: any error
means no output. Without .claude/makeitso.json in the repo they return at once.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from makeitso import config, git, phases
from makeitso.store import Store

EVENTS = ("session-start", "stop", "pre-tool-use", "post-tool-use")
KEEP_SESSIONS = 5
KEEP_MARKS = 20
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]+$")
# gh pr create where a command starts, after words that only introduce one (then, sudo, VAR=x).
GH_PR_CREATE = re.compile(
    r"(?:^|[;&|({`])\s*(?:(?:if|then|else|do|time|command|exec|sudo|env|!|[A-Za-z_]\w*=\S*)\s+)*gh\s+pr\s+create\b", re.M)
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1(.*?)\n.*?^[ \t]*\2[ \t]*$", re.S | re.M)
QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*\"""", re.S)

RULES = (
    "Rules: record progress with `makeitso task ...` (steps, findings, bugs, phase); "
    "run `makeitso verify` before review; open the pull request with `makeitso ship`; "
    "`makeitso next` says what is missing."
)


TreeFn = Callable[[Path], Optional[str]]


def run(event: str, payload: dict, tree_fn: Optional[TreeFn] = None, base_fn: Optional[TreeFn] = None) -> Optional[dict]:
    """Return the JSON Claude Code expects on stdout, or None for no output.

    tree_fn gives the tree of the working copy, base_fn the one where the branch started; tests replace them.
    """
    cwd = Path(payload.get("cwd") or ".")
    found = config.find(cwd)
    if found is None and event == "post-tool-use" and not config.in_repo(cwd):
        # Read, Edit and Write do not move a session that started above the repos: the file says where the work is.
        file = (payload.get("tool_input") or {}).get("file_path")
        found = config.find(Path(file).parent) if file else None
    if found is None:
        return None
    path, root = found
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        cfg = {}
    store = Store(root, backlog=None, config=cfg if isinstance(cfg, dict) else {})  # cache only
    if tree_fn is None:
        tree_fn = lambda top: git.tree_or_none(top, store.config.get("ignore_dirty", []))
    if base_fn is None:
        base_fn = lambda top: git.base_tree(top, store.config.get("base_branch"))
    if event == "session-start":
        _mark_session(store, payload)
        return _context("SessionStart", store, tree_fn)
    if event == "post-tool-use":
        if not _mark_session(store, payload):
            return None
        return _context("PostToolUse", store, tree_fn)
    if event == "stop":
        return _stop(store, payload, tree_fn, base_fn)
    if event == "pre-tool-use":
        return _pre_tool_use(store, payload)
    return None


def _context(event_name: str, store: Store, tree_fn) -> dict:
    """Task context for the agent: at session start, or at the first tool call inside the repo."""
    state = store.cached()
    if state is None:
        text = "makeitso: no current task in this repo. Start one with `makeitso task start <issue>`.\n" + RULES
    else:
        info = phases.next_info(state, tree_fn(store.root))
        lines = [f"makeitso: task {info['ref']} \"{state['task']['title']}\", phase {info['phase']}, "
                 f"evidence reaches {info['reached']}."]
        if "next" in info:
            lack = "; ".join(info["missing"]) or "nothing"
            lines.append(f"Next phase: {info['next']}; missing: {lack}.")
        lines += [f"Warning: {w}." for w in info["warnings"]]
        lines.append(RULES)
        text = "\n".join(lines)
    if event_name == "PostToolUse":  # the session may be in a folder above the repo
        text = f"makeitso works in {store.root.as_posix()}; run its commands there.\n" + text
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}


def _mark_session(store: Store, payload: dict) -> bool:
    """Remember that this session got the task context. False when it already had it.

    The bash gate checks the same file, so later tool calls skip Python.
    """
    session = str(payload.get("session_id") or "")
    if not SESSION_ID.match(session):
        return True
    folder = store.dir / "sessions"
    mark = folder / session
    if mark.exists():
        return False
    try:
        store.ensure_dir()
        folder.mkdir(exist_ok=True)
        mark.write_text("", encoding="utf-8")
        marks = sorted(folder.iterdir(), key=lambda f: f.stat().st_mtime)
        for old in marks[:-KEEP_MARKS]:
            old.unlink()
    except OSError:
        pass
    return True


def stop_reminders(state: dict, tree: Optional[str],
                   base: Callable[[], Optional[str]] = lambda: None) -> List[Tuple[str, str]]:
    """(signature, message) pairs. The signature changes only when the situation does.

    base gives the tree where the branch started; it is called only when needed.
    """
    out = []
    pos = phases.PHASES.index(state["phase"])
    v = state.get("verify")
    if tree and pos >= phases.PHASES.index("implement"):
        if v is None and state["steps"] and any(s["done"] for s in state["steps"]):
            out.append(("no-verify", "steps are done but `makeitso verify` never ran"))
        elif v is not None and v["sha"] != tree:
            out.append((f"stale-verify:{v['sha']}", "the code changed after the last `makeitso verify`"))
    if tree and v is not None and not v["ok"] and v["sha"] == tree:
        out.append((f"red-verify:{tree}", "the last `makeitso verify` failed on this code"))
    if tree and v is None and not state["steps"] and state["task"]["risk"] == "low":
        # Low risk may have no steps, and then the phase does not move: look at the code itself.
        start = base()
        if start and start != tree:
            out.append(("no-verify", "the code changed and `makeitso verify` never ran"))
    if state["phase"] == "implement":
        open_steps = [s["id"] for s in state["steps"] if not s["done"]]
        done = len(state["steps"]) - len(open_steps)
        if open_steps and done:
            ids = ",".join(map(str, open_steps))
            out.append((f"open-steps:{ids}", f"steps {ids} are still open; mark finished ones with "
                                              "`makeitso task step done <id>`"))
    return out


def _stop(store: Store, payload: dict, tree_fn, base_fn) -> Optional[dict]:
    if payload.get("stop_hook_active"):
        return None
    state = store.cached()
    if state is None:
        return None
    pending = _unwarned(store, payload, stop_reminders(state, tree_fn(store.root), lambda: base_fn(store.root)))
    if not pending:
        return None
    reason = "makeitso reminder: " + "; ".join(pending) + ". Fix it, or stop again if this is intended."
    return {"decision": "block", "reason": reason}


def opens_pr(command: str) -> bool:
    """Whether a shell command runs gh pr create, rather than only citing it in a text (echo, commit message)."""
    command = command.replace("\\\r\n", " ").replace("\\\n", " ")
    command = HEREDOC.sub(r"\3", command)
    # A double-quoted text can still run something: url="$(gh pr create)".
    command = QUOTED.sub(lambda m: m.group(0) if m.group(0)[0] == '"' and "$(" in m.group(0) else '""', command)
    return bool(GH_PR_CREATE.search(command))


def _pre_tool_use(store: Store, payload: dict) -> Optional[dict]:
    if payload.get("tool_name") != "Bash":
        return None
    command = str((payload.get("tool_input") or {}).get("command", ""))
    if not opens_pr(command) or store.cached() is None:
        return None
    if not _unwarned(store, payload, [("gh-pr-create", "")]):
        return None
    reason = ("makeitso: open the pull request with `makeitso ship`, which writes what is missing in the "
              "PR body. To use gh pr create anyway, run the same command again.")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _unwarned(store: Store, payload: dict, reminders: List[Tuple[str, str]]) -> List[str]:
    """Messages not yet given in this session; remembers them as given."""
    if not reminders:
        return []
    session = str(payload.get("session_id") or "unknown")
    path = store.task_dir() / "hooks.json"
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    given = seen.get(session, [])
    fresh = [(sig, msg) for sig, msg in reminders if sig not in given]
    if not fresh:
        return []
    seen.pop(session, None)
    seen[session] = given + [sig for sig, _ in fresh]
    seen = dict(list(seen.items())[-KEEP_SESSIONS:])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(seen), encoding="utf-8")
    return [msg for _, msg in fresh]
