import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from makeitso import __version__

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "src" / "run.py"


def run(*args, cwd=None):
    """Run the CLI the way the shims do: isolated mode, through run.py."""
    return subprocess.run(
        [sys.executable, "-I", str(RUN), *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )


class VersionTest(unittest.TestCase):
    def test_version_flag(self):
        out = run("--version")
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout.strip(), f"makeitso {__version__}")

    def test_version_matches_plugin(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["version"], __version__)

    def test_no_command_prints_help(self):
        out = run()
        self.assertEqual(out.returncode, 2)
        self.assertIn("usage: makeitso", out.stdout)


class ConfigCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".git").mkdir()
        (self.root / ".claude").mkdir()

    def write(self, data):
        (self.root / ".claude" / "makeitso.json").write_text(json.dumps(data), encoding="utf-8")

    def test_ok(self):
        self.write({"version": 1, "backlog": {"type": "github"}, "verify": {"command": "make"}})
        out = run("config", "check", cwd=self.root)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("config ok", out.stdout)

    def test_invalid(self):
        self.write({"version": 1, "backlog": {"type": "svn"}, "verify": {"command": "make"}})
        out = run("config", "check", cwd=self.root)
        self.assertEqual(out.returncode, 1)
        self.assertIn("$.backlog.type: must be one of github, jira", out.stderr)

    def test_missing(self):
        out = run("config", "check", cwd=self.root)
        self.assertEqual(out.returncode, 2)
        self.assertIn("no .claude/makeitso.json", out.stderr)

    def test_file_flag(self):
        path = self.root / "other.json"
        path.write_text("[]", encoding="utf-8")
        out = run("config", "check", "--file", str(path))
        self.assertEqual(out.returncode, 1)
        self.assertIn("$: must be object", out.stderr)


if __name__ == "__main__":
    unittest.main()
