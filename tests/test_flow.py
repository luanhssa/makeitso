"""A whole task through bin/makeitso and bin/makeitso-hook, with a fake gh command and a local remote.

Everything sits in a folder with a space and accents. On macOS, CI runs it with the system's bash 3.2 and Python 3.9.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = {"version": 1, "backlog": {"type": "github"}, "base_branch": "main",
          "verify": {"command": "bash scripts/check.sh"}}


@unittest.skipIf(os.name == "nt", "Windows only starts gh.exe, not a script")
@unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "needs bash and git")
class FlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve() / "Projetos" / "teste ação"
        self.plugin, self.repo, tools = base / "makeitso", base / "jogo", base / "tools"
        for part in ("bin", "src", "schema"):
            shutil.copytree(ROOT / part, self.plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
        tools.mkdir()
        self.github = base / "github.json"
        self.github.write_text(json.dumps({"comments": [], "pulls": []}), encoding="utf-8")
        gh = tools / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "tests" / "fake_gh.py"}" "{self.github}" "$@"\n',
                      encoding="utf-8")
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{tools}{os.pathsep}{os.environ['PATH']}", MAKEITSO_HOME=str(base / "casa"),
                        MAKEITSO_FORMAT="json", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.env.pop("MAKEITSO_PYTHON", None)  # the script finds python3 by itself
        self.repo.mkdir()
        self.write(".claude/makeitso.json", json.dumps(CONFIG))
        self.write("scripts/check.sh", "echo 'verificação ok'\n")
        self.git("init", "-q", "--bare", str(base / "remoto.git"))
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("remote", "add", "origin", str(base / "remoto.git"))
        self.commit("base")
        self.git("push", "-q", "origin", "main")

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_ok(self, argv, stdin=""):
        out = subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8", cwd=str(self.repo),
                             env=self.env, timeout=60)
        self.assertEqual((out.returncode, out.stderr), (0, ""), out.stdout)
        return out.stdout

    def git(self, *args):
        return self.run_ok(["git", *args])

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def cli(self, *args):
        return self.run_ok([str(self.plugin / "bin" / "makeitso"), *args])

    def hook(self, event, **payload):
        text = json.dumps({"session_id": "s1", "cwd": str(self.repo), **payload})
        out = self.run_ok([str(self.plugin / "bin" / "makeitso-hook"), event], text)
        return json.loads(out) if out else None

    def test_from_issue_to_pull_request(self):
        self.assertIn("config ok", self.cli("config", "check"))
        self.assertIn("no current task", self.hook("session-start")["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(json.loads(self.cli("issue", "show", "#12"))["title"], "Barra de ação")
        self.git("checkout", "-q", "-b", "feat/12-barra")
        self.assertIn("started acme/game#12", self.cli("task", "start", "#12", "--risk", "low"))
        self.write("jogo/ação.txt", "vida\n")
        self.commit("feat: barra")
        self.assertIn("never ran", self.hook("stop")["reason"])
        self.assertIn("verify: pass", self.cli("verify"))
        self.assertIsNone(self.hook("stop"))
        self.assertEqual(json.loads(self.cli("next"))["reached"], "review")
        self.cli("task", "review", "approved")

        create = {"tool_name": "Bash", "tool_input": {"command": "gh pr create --fill"}}
        self.assertIn("makeitso ship", self.hook("pre-tool-use", **create)["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.hook("pre-tool-use", **create))
        report = json.loads(self.cli("ship", "--title", "feat: barra de ação"))
        self.assertEqual((report["pr"], report["created"], report["missing"]), (100, True, []))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.git("rev-parse", "refs/remotes/origin/feat/12-barra"))
        pull = json.loads(self.github.read_text(encoding="utf-8"))["pulls"][0]
        self.assertEqual((pull["title"], pull["draft"]), ("feat: barra de ação", True))
        self.assertIn("Closes #12", pull["body"])

        context = self.hook("session-start", session_id="s2")["hookSpecificOutput"]["additionalContext"]
        self.assertIn('task acme/game#12 "Barra de ação", phase ship', context)
        self.write("jogo/ação.txt", "vida e escudo\n")
        self.assertIn("the code changed after", self.hook("stop", session_id="s2")["reason"])
        self.assertIn("ready to ship", self.status_after_verify())
        self.assertIn("cleared", self.cli("task", "clear"))

    def status_after_verify(self):
        self.cli("verify")
        self.cli("task", "review", "approved")
        return self.cli("status")


if __name__ == "__main__":
    unittest.main()
