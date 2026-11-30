import json
import unittest
from pathlib import Path

from makeitso import toon

DATA = Path(__file__).resolve().parent / "data" / "toon"


class ReferenceTest(unittest.TestCase):
    """Each tests/data/toon/<name>.json must encode to <name>.toon exactly."""

    def test_reference_files(self):
        cases = sorted(DATA.glob("*.json"))
        self.assertGreaterEqual(len(cases), 3)
        for src in cases:
            with self.subTest(src.stem):
                data = json.loads(src.read_text(encoding="utf-8"))
                expected = src.with_suffix(".toon").read_bytes().decode("utf-8")
                self.assertEqual(toon.dumps(data) + "\n", expected)


class EncodeTest(unittest.TestCase):
    def test_root_values(self):
        self.assertEqual(toon.dumps([1, "a"]), "[2]: 1,a")
        self.assertEqual(toon.dumps([]), "[0]:")
        self.assertEqual(toon.dumps("x"), "x")
        self.assertEqual(toon.dumps({}), "")

    def test_table_needs_same_keys_and_primitive_values(self):
        self.assertEqual(toon.dumps({"a": [{"x": 1}, {"y": 2}]}), "a[2]:\n  - x: 1\n  - y: 2")
        self.assertEqual(toon.dumps({"a": [{"x": [1]}]}), "a[1]:\n  - x[1]: 1")

    def test_floats(self):
        self.assertEqual(toon.dumps([0.1, -0.0, float("nan"), 1e20]), "[4]: 0.1,0,null,1e+20")

    def test_control_chars_are_quoted(self):
        self.assertEqual(toon.dumps("a\tb"), '"a\\tb"')
        self.assertEqual(toon.dumps("a\x01b"), '"a\x01b"')

    def test_unknown_type(self):
        with self.assertRaises(TypeError):
            toon.dumps({"a": {1, 2}})

    def test_smaller_than_json(self):
        data = json.loads((DATA / "task.json").read_text(encoding="utf-8"))
        compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        self.assertLess(len(toon.dumps(data)), len(compact))


if __name__ == "__main__":
    unittest.main()
