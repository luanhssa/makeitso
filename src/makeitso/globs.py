"""Globs of the config (gates, ignore_dirty): ** for any folders, a leading ! excludes."""
from __future__ import annotations

import re
from typing import List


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
