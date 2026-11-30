"""A throwaway git repository for tests. Never commits, so no identity or signing is needed."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HAS_GIT = shutil.which("git") is not None


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, check=True).stdout.strip()


class GitRepoCase(unittest.TestCase):
    def setUp(self):
        if not HAS_GIT:
            self.skipTest("git not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git(self.repo, "init", "-q")
        self.write("a.txt", "a\n")

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
