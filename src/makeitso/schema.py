"""Small JSON Schema validator for the keywords makeitso's schemas use.

Stdlib only. Unknown keywords raise, so a schema can't silently ask for a
check this validator doesn't do.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, List

ANNOTATIONS = {"$schema", "title", "description", "default"}
KEYWORDS = {
    "type", "enum", "const", "properties", "required", "additionalProperties",
    "items", "minItems", "pattern", "minLength", "minimum",
}

TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class SchemaError(Exception):
    """The schema itself uses something this validator doesn't support."""


def validate(value: Any, schema: dict, path: str = "$") -> List[str]:
    """Return a list of "path: problem" strings; empty means valid."""
    unknown = set(schema) - KEYWORDS - ANNOTATIONS
    if unknown:
        raise SchemaError(f"{path}: unsupported keywords {sorted(unknown)}")

    if "const" in schema and not _same(value, schema["const"]):
        return [f"{path}: must be {_show(schema['const'])}"]
    if "enum" in schema and not any(_same(value, v) for v in schema["enum"]):
        return [f"{path}: must be one of {', '.join(map(str, schema['enum']))}"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(TYPES[n](value) for n in names):
            return [f"{path}: must be {' or '.join(names)}"]

    errors: List[str] = []
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required key '{key}'")
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            sub = f"{path}.{key}"
            if key in props:
                errors += validate(item, props[key], sub)
            elif extra is False:
                hint = difflib.get_close_matches(key, list(props), n=1)
                tip = f" (did you mean '{hint[0]}'?)" if hint else ""
                errors.append(f"{sub}: unknown key{tip}")
            elif isinstance(extra, dict):
                errors += validate(item, extra, sub)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if "items" in schema:
            for i, item in enumerate(value):
                errors += validate(item, schema["items"], f"{path}[{i}]")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: must not be empty")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: '{value}' does not match {schema['pattern']}")
    if TYPES["number"](value) and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{path}: must be >= {schema['minimum']}")
    return errors


def _same(a: Any, b: Any) -> bool:
    """Equal as JSON values: Python says True == 1, JSON does not."""
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _show(v: Any) -> str:
    return f"'{v}'" if isinstance(v, str) else str(v)
