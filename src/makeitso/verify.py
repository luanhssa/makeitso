"""Run the project's verify command and keep its output in a log file."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import List, NamedTuple, Optional

TAIL = 40
OPERATORS = "&|;<>"


class Result(NamedTuple):
    ok: bool
    code: Optional[int]   # None when it timed out or could not start
    tail: List[str]
    note: str             # why it failed to run, or ""


def split(cmd: str) -> List[str]:
    """Words of a command line. Raises ValueError when a quote is not closed."""
    parts = shlex.split(cmd, posix=os.name != "nt")
    if os.name == "nt":  # non-posix split keeps the quotes around "C:\Program Files\x.exe"
        parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def shell_operator(cmd: str) -> str:
    """The first unquoted &&, ||, |, ;, & or redirection in cmd, or "". The command runs without a shell."""
    quote, i = "", 0
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'" and not (quote and os.name == "nt"):
            i += 1  # the next character is literal
        elif quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in OPERATORS:
            end = i
            while end < len(cmd) and cmd[end] in OPERATORS:
                end += 1
            return cmd[i:end]
        i += 1
    return ""


def command(cmd: str, extra: Optional[str]) -> List[str]:
    parts = split(cmd)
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


def count_tests(pattern: str, log: Path) -> Optional[int]:
    """Sum of the numbers in the pattern's first group over the whole output; None when nothing matches."""
    text = log.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
    found = [re.sub(r"\D", "", m.group(1) or "") for m in re.finditer(pattern, text, re.M)]  # 1,234 counts as 1234
    numbers = [int(n) for n in found if n]
    return sum(numbers) if numbers else None


def run(cmd: str, extra: Optional[str], root: Path, timeout_s: int, log: Path) -> Result:
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        argv = command(cmd, extra) if cmd.strip() else []
        note = "" if argv else "verify.command is empty"
    except ValueError as exc:
        argv, note = [], f"cannot read verify.command: {exc}"
    if not argv:
        log.write_bytes(b"")
        return Result(False, None, [], note)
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
