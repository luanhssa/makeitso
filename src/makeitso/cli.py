"""Command line: makeitso <command>."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from makeitso import __version__, config

MIN_PYTHON = (3, 9)


def main(argv: Optional[List[str]] = None) -> int:
    if sys.version_info < MIN_PYTHON:
        print("makeitso: needs Python 3.9 or newer", file=sys.stderr)
        return 127
    parser = _parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    return args.func(args)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="makeitso", description="Task workflow for Claude Code.")
    p.add_argument("--version", action="version", version=f"makeitso {__version__}")
    sub = p.add_subparsers(metavar="<command>")

    cfg = sub.add_parser("config", help="project config")
    cfg_sub = cfg.add_subparsers(metavar="<action>")
    chk = cfg_sub.add_parser("check", help="validate .claude/makeitso.json")
    chk.add_argument("--file", type=Path, help="config file (default: found from the current folder)")
    chk.set_defaults(func=_config_check)
    return p


def _config_check(args: argparse.Namespace) -> int:
    path = args.file or config.find_config(Path.cwd())
    if path is None:
        print(f"no {config.CONFIG_PATH.as_posix()} in this repo", file=sys.stderr)
        return 2
    _, errors = config.check(path)
    if errors:
        print(f"config invalid: {path}", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return 1
    print(f"config ok: {path}")
    return 0
