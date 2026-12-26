"""Project config: find, load and check .claude/makeitso.json."""
from __future__ import annotations

import functools
import json
import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

from makeitso import verify
from makeitso.schema import validate

CONFIG_PATH = Path(".claude") / "makeitso.json"
SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schema" / "config.schema.json"
# Flags that can come before the script: (alone, followed by a value). With any other flag (python -m, bash -c,
# node --test) what comes next may not be a file, so it is not checked.
_SH = (r"-[abefhiklmnprtuvxBCEHPT]+|--(norc|noprofile|posix|login)", r"-[abefhiklmnprtuvxBCEHPT]*[oO]")
_PY = (r"-[bBdEiIOPqsSuvx]+|-[WX].+", r"-[WX]")
INTERPRETERS = {
    "bash": _SH, "sh": _SH, "python": _PY, "python3": _PY,
    "node": (r"--(no-warnings|enable-source-maps)", r"(?!)"),
    "pwsh": (r"(?i:-(NoProfile|NonInteractive|NoLogo|File))", r"(?i:-ExecutionPolicy)"),
}


def find_config(start: Path) -> Optional[Path]:
    """The config path that applies at start, or None. See find."""
    found = find(start)
    return found[0] if found else None


def find(start: Path) -> Optional[Tuple[Path, Path]]:
    """(config path, checkout root) for start, or None.

    Walks up from start to the checkout root. A worktree without its own config uses the one in
    the main clone, so a config the repo does not commit is set up once.
    """
    here = start.resolve()
    for folder in [here, *here.parents]:
        candidate = folder / CONFIG_PATH
        if candidate.is_file():
            return candidate, repo_root(candidate)
        if (folder / ".git").exists():
            main = main_root(folder)
            if main is not None and main != folder and (main / CONFIG_PATH).is_file():
                return main / CONFIG_PATH, folder
            return None
    return None


def in_repo(start: Path) -> bool:
    here = start.resolve()
    return any((folder / ".git").exists() for folder in [here, *here.parents])


def below(start: Path) -> List[Path]:
    """Folders right under start that have a config, for someone who is one level above the repos."""
    try:
        return sorted(f for f in start.resolve().iterdir() if (f / CONFIG_PATH).is_file())
    except OSError:
        return []


def git_dir(root: Path) -> Optional[Path]:
    """The checkout's git folder: root/.git, or the folder a worktree's .git file points to."""
    dot = root / ".git"
    if dot.is_dir():
        return dot
    try:
        line = dot.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    path = Path(line[len("gitdir:"):].strip())
    return (path if path.is_absolute() else root / path).resolve()


def common_dir(root: Path) -> Optional[Path]:
    """The git folder every worktree of the repo shares (git rev-parse --git-common-dir), without running git."""
    gd = git_dir(root)
    if gd is None:
        return None
    try:
        rel = (gd / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        # No commondir file: <main>/.git/worktrees/<name> is the usual layout, else the folder itself.
        return gd.parent.parent.resolve() if gd.parent.name == "worktrees" else gd.resolve()
    path = Path(rel)
    return (path if path.is_absolute() else gd / path).resolve()


def main_root(root: Path) -> Optional[Path]:
    """Root of the main clone that root is a worktree of (root itself in the main clone)."""
    common = common_dir(root)
    if common is None or common.name != ".git":
        return None
    return common.parent


def branch(root: Path) -> Optional[str]:
    """Branch checked out at root, read from HEAD. None when detached or unknown."""
    gd = git_dir(root)
    try:
        head = (gd / "HEAD").read_text(encoding="utf-8").strip() if gd else ""
    except OSError:
        return None
    prefix = "ref: refs/heads/"
    return head[len(prefix):] if head.startswith(prefix) else None


@functools.lru_cache(maxsize=None)
def load_schema() -> dict:
    """The config schema, read once. Callers must not change it."""
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def check(path: Path) -> Tuple[Optional[dict], List[str]]:
    """Return (config, errors). config is None when the file can't be parsed."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, [f"cannot read {path}: {exc.strerror}"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"]

    errors = validate(data, load_schema())
    if errors:
        return data, errors
    return data, _semantic(data, repo_root(path))


def repo_root(config_path: Path) -> Path:
    # .claude/makeitso.json -> the folder that holds .claude
    return config_path.resolve().parent.parent


def _semantic(cfg: dict, root: Path) -> List[str]:
    """Checks the schema can't express: cross-field rules and files on disk."""
    errors: List[str] = []
    backlog = cfg["backlog"]
    if backlog["type"] == "jira":
        for key in ("site", "project"):
            if key not in backlog:
                errors.append(f"$.backlog: jira needs '{key}'")
        if "repo" in backlog:
            errors.append("$.backlog.repo: only for github")
    elif {"site", "project", "transitions"} & set(backlog):
        errors.append("$.backlog: 'site', 'project' and 'transitions' are only for jira")

    names = [g["name"] for g in cfg.get("gates", [])]
    for name in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"$.gates: duplicate gate '{name}'")

    errors += _command_errors(cfg["verify"]["command"], root)

    if "count" in cfg["verify"]:
        try:
            if not re.compile(cfg["verify"]["count"]).groups:
                errors.append("$.verify.count: needs a group around the number, such as (\\d+)")
        except re.error as exc:
            errors.append(f"$.verify.count: invalid regex: {exc}")

    if "done" in cfg and not (root / cfg["done"]).is_file():
        errors.append(f"$.done: file not found: {cfg['done']}")

    for role, rel in cfg.get("roles", {}).items():
        if not (root / rel).is_file():
            errors.append(f"$.roles.{role}: file not found: {rel}")
    return errors


def _command_errors(command: str, root: Path) -> List[str]:
    if not command.strip():
        return ["$.verify.command: must not be empty"]
    try:
        program = _program(verify.split(command))
    except ValueError as exc:
        return [f"$.verify.command: {exc}"]
    op = verify.shell_operator(command)
    if op:
        return [f"$.verify.command: it runs without a shell, so '{op}' would be an argument; put the commands in a "
                "script, or quote it if it is an argument"]
    if ("/" in program or "\\" in program) and not (root / program).exists():
        return [f"$.verify.command: file not found: {program}"]
    return []


def _program(parts: List[str]) -> str:
    """The file a command runs: bash -e scripts/x.sh --q -> scripts/x.sh. Empty when it is not clear."""
    if len(parts) < 2 or parts[0] not in INTERPRETERS:
        return parts[0] if parts else ""
    alone, with_value = INTERPRETERS[parts[0]]
    words = iter(parts[1:])
    for word in words:
        if not word.startswith("-"):
            return word
        if re.fullmatch(with_value, word):
            next(words, None)
        elif not re.fullmatch(alone, word):
            return ""
    return ""
