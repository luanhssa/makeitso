"""The inspector evaluation: the cases it draws and how it scores. The model itself is not called here."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "inspector"))
import make_cases  # noqa: E402
import run  # noqa: E402


class InspectorEvalTest(unittest.TestCase):
    def test_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "cases"
            make_cases.main(folder)
            key = json.loads(Path(f"{folder}-key.json").read_text(encoding="utf-8"))
            sheets = {p.stem: p.read_bytes() for p in folder.glob("*.png")}
            self.assertEqual(set(sheets), set(key))
            self.assertEqual(len(set(sheets.values())), len(key))  # every planted defect changes the drawing
            self.assertEqual(sum(1 for d in key.values() if d), 10)
            for text in folder.glob("*.txt"):  # what the inspector gets never tells
                self.assertNotIn("defect", text.read_text(encoding="utf-8"))

    def test_scoring(self):
        answer = "1. `[defect]` frame 4: big hand.\n- **[defect] frames 1–2**: x\n[weak] frame 6: y\nVERDICT: fail"
        self.assertEqual(run.frames(answer), {1, 2, 4})
        self.assertTrue(run.right_place("frame 4: the near hand is far too big", answer))
        self.assertFalse(run.right_place("frame 6: x", answer))
        self.assertFalse(run.right_place("legs are frozen in all frames", answer))
        self.assertTrue(run.right_place("legs are frozen in all frames", "[defect] frames 1-6: the legs do not move"))


if __name__ == "__main__":
    unittest.main()
