"""TOON encoder (Token-Oriented Object Notation): JSON data in fewer tokens.

Objects are `key: value` lines indented by two spaces. Lists of primitives go on one line
(`tags[2]: a,b`), lists of objects with the same primitive fields become a table
(`steps[2]{id,title}:` and one row per item), anything else becomes `- item` lines.
Strings are quoted only when they would read as something else.
"""
from __future__ import annotations

import math
import re
from typing import Any, List

INDENT = "  "
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
_NUMBER = re.compile(r"^-?(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)$")
_SPECIAL = set(':,"\\[]{}\n\r\t')
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def dumps(value: Any) -> str:
    """Encode JSON-compatible data as TOON, without a trailing newline."""
    lines: List[str] = []
    if isinstance(value, dict):
        _object(value, 0, lines)
    elif isinstance(value, list):
        _array("", value, 0, lines)
    else:
        lines.append(_primitive(value))
    return "\n".join(lines)


def _primitive(v: Any) -> str:
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return "null"
        if v == int(v) and abs(v) < 1e16:
            return str(int(v))
        return repr(v)
    if isinstance(v, str):
        return _string(v)
    raise TypeError(f"cannot encode {type(v).__name__} as TOON")


def _string(s: str) -> str:
    if (s == "" or s != s.strip() or s in ("true", "false", "null") or _NUMBER.match(s)
            or s.startswith("-") or (s[0] == "0" and s.isdigit()) or _SPECIAL.intersection(s)
            or any(ord(c) < 32 for c in s)):
        return '"' + "".join(_ESCAPES.get(c, c) for c in s) + '"'
    return s


def _key(k: str) -> str:
    return k if _KEY.match(k) else '"' + "".join(_ESCAPES.get(c, c) for c in k) + '"'


def _is_primitive(v: Any) -> bool:
    return not isinstance(v, (dict, list))


def _object(obj: dict, depth: int, lines: List[str]) -> None:
    pad = INDENT * depth
    for k, v in obj.items():
        key = _key(k)
        if isinstance(v, dict):
            lines.append(f"{pad}{key}:")
            _object(v, depth + 1, lines)
        elif isinstance(v, list):
            _array(key, v, depth, lines)
        else:
            lines.append(f"{pad}{key}: {_primitive(v)}")


def _table_fields(items: list):
    if not items or not all(isinstance(x, dict) and x for x in items):
        return None
    fields = list(items[0])
    for x in items:
        if set(x) != set(fields):
            return None
        if not all(_is_primitive(v) for v in x.values()):
            return None
    return fields


def _array(key: str, items: list, depth: int, lines: List[str]) -> None:
    pad = INDENT * depth
    head = f"{pad}{key}[{len(items)}]"
    if not items:
        lines.append(head + ":")
        return
    if all(_is_primitive(x) for x in items):
        lines.append(head + ": " + ",".join(_primitive(x) for x in items))
        return
    fields = _table_fields(items)
    if fields:
        lines.append(head + "{" + ",".join(_key(f) for f in fields) + "}:")
        row_pad = INDENT * (depth + 1)
        for x in items:
            lines.append(row_pad + ",".join(_primitive(x[f]) for f in fields))
        return
    lines.append(head + ":")
    for x in items:
        _item(x, depth + 1, lines)


def _item(x: Any, depth: int, lines: List[str]) -> None:
    pad = INDENT * depth
    if _is_primitive(x):
        lines.append(f"{pad}- {_primitive(x)}")
        return
    if isinstance(x, list):
        sub: List[str] = []
        _array("", x, depth, sub)
        lines.append(f"{pad}- {sub[0].lstrip()}")
        lines.extend(sub[1:])
        return
    if not x:
        lines.append(f"{pad}-")
        return
    # Object: fields one level under the hyphen, the first one on the hyphen line.
    sub = []
    _object(x, depth + 1, sub)
    lines.append(f"{pad}- {sub[0].lstrip()}")
    lines.extend(sub[1:])
