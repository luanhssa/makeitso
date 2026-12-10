import unittest

import json

from makeitso import task
from makeitso.config import load_schema
from makeitso.schema import ANNOTATIONS, KEYWORDS, SchemaError, validate


class ValidateTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(validate(1, {"type": "integer"}), [])
        self.assertEqual(validate(True, {"type": "integer"}), ["$: must be integer"])
        self.assertEqual(validate("x", {"type": ["string", "null"]}), [])

    def test_enum_and_const(self):
        self.assertEqual(validate("a", {"enum": ["a", "b"]}), [])
        self.assertEqual(validate("c", {"enum": ["a", "b"]}), ["$: must be one of a, b"])
        self.assertEqual(validate(2, {"const": 1}), ["$: must be 1"])

    def test_booleans_are_not_numbers(self):
        self.assertEqual(validate(True, {"const": 1}), ["$: must be 1"])
        self.assertEqual(validate(1, {"const": True}), ["$: must be True"])
        self.assertEqual(validate(True, {"enum": [0, 1]}), ["$: must be one of 0, 1"])
        self.assertEqual(validate(False, {"enum": [0, 1]}), ["$: must be one of 0, 1"])
        self.assertEqual(validate(True, {"enum": [1, True]}), [])
        self.assertEqual(validate(1.0, {"const": 1}), [])

    def test_object(self):
        schema = {
            "type": "object",
            "required": ["verify"],
            "additionalProperties": False,
            "properties": {"verify": {"type": "string"}},
        }
        self.assertEqual(validate({"verify": "x"}, schema), [])
        self.assertEqual(
            validate({"verfy": "x"}, schema),
            ["$: missing required key 'verify'", "$.verfy: unknown key (did you mean 'verify'?)"],
        )

    def test_array_and_string(self):
        schema = {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": "^[a-z]+$"}}
        self.assertEqual(validate(["ok"], schema), [])
        self.assertEqual(validate([], schema), ["$: needs at least 1 item(s)"])
        self.assertEqual(validate(["Bad"], schema), ["$[0]: 'Bad' does not match ^[a-z]+$"])
        self.assertEqual(validate("", {"minLength": 1}), ["$: must not be empty"])

    def test_minimum(self):
        self.assertEqual(validate(0, {"type": "integer", "minimum": 1}), ["$: must be >= 1"])

    def test_unknown_keyword_raises(self):
        with self.assertRaises(SchemaError):
            validate({}, {"oneOf": []})

    def test_config_schema_uses_only_supported_keywords(self):
        # validate() only reaches the nodes a value touches, so walk every node.
        def walk(node):
            self.assertEqual(set(node) - KEYWORDS - ANNOTATIONS, set(), node)
            for sub in node.get("properties", {}).values():
                walk(sub)
            for key in ("items", "additionalProperties"):
                if isinstance(node.get(key), dict):
                    walk(node[key])

        walk(load_schema())
        walk(json.loads(task.SCHEMA_FILE.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
