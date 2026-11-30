"""Run the project's verify command and keep its output in a log file."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import List, NamedTuple, Optional

TAIL = 40


class Result(NamedTuple):
    ok: bool
    code: Optional[int]   # None when it timed out or could not start
    tail: List[str]
    note: str             # why it failed to run, or ""


def command(cmd: str, extra: Optional[str]) -> List[str]:
    parts = shlex.split(cmd, posix=os.name != "nt")
    if os.name == "nt":  # non-posix split keeps the quotes around "C:\Program Files\x.exe"
        parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    if extra:
        parts.append(extra)
    if os.name == "nt" and parts and parts[0] in ("bash", "sh"):
        parts[0] = _git_bash() or parts[0]
    return parts


def _git_bash() -> Optional[str]:
    """On Windows a bare "bash" can start WSL (System32 comes first). Prefer Git's bash."""
    git = shutil.which("git")
    if not git:
        return None
    base = Path(git).resolve().parent
    for cand in (base.parent / "bin" / "bash.exe", base.parent.parent / "bin" / "bash.exe", base / "bash.exe"):
        if cand.is_file():
            return str(cand)
    return None


def run(cmd: str, extra: Optional[str], root: Path, timeout_s: int, log: Path) -> Result:
    argv = command(cmd, extra)
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        out = subprocess.run(argv, cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, timeout=timeout_s)
        data, code, note = out.stdout, out.returncode, ""
    except subprocess.TimeoutExpired as exc:
        data, code, note = exc.output or b"", None, f"timed out after {timeout_s}s"
    except OSError as exc:
        data, code, note = b"", None, f"cannot run {argv[0]}: {exc.strerror or exc}"
    log.write_bytes(data)
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    tail = text.rstrip("\n").split("\n")[-TAIL:] if text.strip() else []
    return Result(code == 0, code, tail, note)
