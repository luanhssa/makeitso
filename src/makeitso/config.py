"""Project config: find, load and check .claude/makeitso.json."""
from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import List, Optional, Tuple

from makeitso.schema import validate

CONFIG_PATH = Path(".claude") / "makeitso.json"
SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schema" / "config.schema.json"
INTERPRETERS = {"bash", "sh", "python", "python3", "node", "pwsh"}


def find_config(start: Path) -> Optional[Path]:
    """Walk up from start to the repo root; return the config path or None."""
    here = start.resolve()
    for folder in [here, *here.parents]:
        candidate = folder / CONFIG_PATH
        if candidate.is_file():
            return candidate
        if (folder / ".git").exists():
            return None
    return None


def load_schema() -> dict:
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

    program = _program(cfg["verify"]["command"])
    if ("/" in program or "\\" in program) and not (root / program).exists():
        errors.append(f"$.verify.command: file not found: {program}")

    if "done" in cfg and not (root / cfg["done"]).is_file():
        errors.append(f"$.done: file not found: {cfg['done']}")

    for role, rel in cfg.get("roles", {}).items():
        if not (root / rel).is_file():
            errors.append(f"$.roles.{role}: file not found: {rel}")
    return errors


def _program(command: str) -> str:
    """The file a command runs: "bash scripts/x.sh --q" -> "scripts/x.sh"."""
    try:
        parts = shlex.split(command, posix=os.name != "nt")
    except ValueError:
        return ""
    if len(parts) > 1 and parts[0] in INTERPRETERS:
        return parts[1]
    return parts[0] if parts else ""
