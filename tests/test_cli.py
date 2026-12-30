import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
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




class TaskCommandsTest(unittest.TestCase):
    """main() with a fake GitHub behind the store."""

    def setUp(self):
        import contextlib
        import io

        from makeitso.store import Store
        from tests.fake_github import FakeGitHub
        from tests.home import isolate_home

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gh = FakeGitHub()
        self.gh.add_issue(12, "Barra de vida")
        root = Path(tmp.name)
        isolate_home(self)
        self.factory = lambda _start: Store(root, self.gh.adapter())
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MAKEITSO_FORMAT", None)
        self._io = io
        self._redirect = contextlib

    def cli(self, *args):
        from makeitso.cli import main

        out, err = self._io.StringIO(), self._io.StringIO()
        with self._redirect.redirect_stdout(out), self._redirect.redirect_stderr(err):
            code = main(list(args), store_factory=self.factory)
        return code, out.getvalue(), err.getvalue()

    def test_flow(self):
        self.assertEqual(self.cli("task", "start", "#12", "--risk", "low")[1],
                         "started acme/game#12: phase intake, risk low\n")
        self.assertEqual(self.cli("task", "step", "add", "Sinal", "--files", "a.gd, b.gd")[1], "step 1 added\n")
        self.assertEqual(self.cli("task", "step", "done", "1")[1], "step 1 done\n")
        self.assertEqual(self.cli("task", "finding", "add", "null", "--severity", "minor")[1], "finding 1 added\n")
        self.assertEqual(self.cli("task", "bug", "add", "some")[1], "bug 1 added\n")
        self.assertEqual(self.cli("task", "bug", "add", "crash", "--severity", "blocker")[1], "bug 2 added\n")
        code, out, _ = self.cli("show", "--format", "json")
        state = json.loads(out)
        self.assertEqual(state["steps"], [{"id": 1, "title": "Sinal", "done": True, "files": ["a.gd", "b.gd"]}])
        self.assertEqual(state["bugs"][1], {"id": 2, "text": "crash", "status": "open", "severity": "blocker"})
        self.assertEqual(len(state["findings"]) + len(state["bugs"]), 3)

    def test_edit_and_remove_steps(self):
        self.cli("task", "start", "#12", "--risk", "low")
        self.cli("task", "step", "add", "um", "--files", "a.gd", "--check", "hud")
        self.cli("task", "step", "add", "dois")
        self.assertEqual(self.cli("task", "step", "edit", "1", "--title", "Um", "--files", "b.gd, c.gd")[1],
                         "step 1 changed\n")
        self.assertEqual(self.cli("task", "step", "edit", "2", "--check", "barra")[0], 0)
        steps = lambda: json.loads(self.cli("show", "--format", "json")[1])["steps"]
        self.assertEqual(steps(), [
            {"id": 1, "title": "Um", "done": False, "files": ["b.gd", "c.gd"], "check": "hud"},
            {"id": 2, "title": "dois", "done": False, "check": "barra"}])
        self.cli("task", "step", "edit", "1", "--files", "", "--check", "")
        self.assertEqual(steps()[0], {"id": 1, "title": "Um", "done": False})
        self.cli("task", "step", "done", "1")
        self.assertEqual(self.cli("task", "step", "remove", "2")[1], "step 2 removed\n")
        self.assertEqual([x["id"] for x in steps()], [1])
        self.assertEqual(json.loads(self.cli("next", "--format", "json")[1])["reached"], "verify")  # nothing open

    def test_edit_and_remove_errors(self):
        self.cli("task", "start", "#12")
        self.cli("task", "step", "add", "um")
        self.assertEqual(self.cli("task", "step", "remove", "5")[::2], (1, "makeitso: no step 5\n"))
        self.assertEqual(self.cli("task", "step", "edit", "5", "--title", "x")[0], 1)
        self.assertEqual(self.cli("task", "step", "edit", "1")[0], 2)
        self.assertEqual(self.cli("task", "step", "edit", "1", "--title", "")[0], 1)  # the schema wants a title

    DESIGN = ("--before", "abre em 4 s", "--after", "abre em 1 s", "--who", "todos", "--see", "abrir",
              "--proof", "tempo", "--approach", "uma busca", "--dropped", "cache: dado velho",
              "--by-agent", "sem pacote", "--by-user", "só no app", "--visual", "image")

    def test_design_set_and_approve(self):
        self.cli("task", "start", "#12")
        self.assertEqual(self.cli("task", "design", *self.DESIGN)[1], "design set, not approved yet\n")
        self.assertEqual(self.cli("task", "design", "--approve")[1], "design approved\n")
        self.assertEqual(json.loads(self.cli("show", "--format", "json")[1])["design"], {
            "before": "abre em 4 s", "after": "abre em 1 s", "who": "todos", "see": "abrir", "proof": "tempo",
            "approach": "uma busca", "dropped": ["cache: dado velho"],
            "decisions": [{"text": "sem pacote", "by": "agent"}, {"text": "só no app", "by": "user"}],
            "visual": "image", "approved": True})

    def test_design_names_the_missing_option(self):
        self.cli("task", "start", "#12")
        code, _, err = self.cli("task", "design", "--before", "a", "--after", "b", "--who", "c", "--see", "d",
                                "--approach", "e")
        self.assertEqual(code, 2)
        self.assertIn("--proof", err)
        self.assertNotIn("--before", err)

    def test_design_approve_takes_nothing_else(self):
        self.cli("task", "start", "#12")
        self.cli("task", "design", *self.DESIGN)
        for extra in (("--after", "x"), ("--visual", "none")):
            code, _, err = self.cli("task", "design", "--approve", *extra)
            self.assertEqual(code, 2)
            self.assertIn("--approve", err)

    def test_clear(self):
        self.assertEqual(self.cli("task", "clear")[0], 1)  # nothing to clear
        self.cli("task", "start", "#12")
        self.cli("task", "step", "add", "um")
        code, out, _ = self.cli("task", "clear")
        self.assertEqual(code, 0)
        self.assertIn("makeitso task start acme/game#12", out)
        self.assertIn("no current task", self.cli("show")[2])
        self.assertTrue(self.cli("task", "start", "#12")[1].startswith("resumed"))
        self.assertIn("um", self.cli("show")[1])

    def test_clear_does_not_lose_an_unsent_change(self):
        self.cli("task", "start", "#12")
        self.gh.down = True
        self.cli("task", "step", "add", "offline")
        code, _, err = self.cli("task", "clear")
        self.assertEqual(code, 1)
        self.assertIn("not sent", err)
        self.gh.down = False
        self.assertEqual(self.cli("task", "clear")[0], 0)
        self.assertIn("offline", next(iter(self.gh.comments.values()))["body"])

    def test_errors_have_codes(self):
        self.assertEqual(self.cli("show")[0], 1)  # no current task
        self.cli("task", "start", "#12")
        code, _, err = self.cli("task", "step", "done", "5")
        self.assertEqual((code, err), (1, "makeitso: no step 5\n"))
        self.gh.down = True
        self.assertEqual(self.cli("issue", "show", "#12")[0], 4)

    def test_reads_work_during_a_conflict(self):
        self.cli("task", "start", "#12")
        comment = next(iter(self.gh.comments.values()))
        comment["body"] = comment["body"].replace("Barra de vida", "Outra")
        self.gh.down = True
        self.cli("task", "step", "add", "local")
        self.gh.down = False
        for command in ("show", "next", "status"):
            with self.subTest(command):
                code, out, err = self.cli(command)
                self.assertEqual(code, 0)
                self.assertTrue(out)
                self.assertIn("drop-local", err)
        self.assertEqual(self.cli("task", "step", "add", "x")[0], 3)
        self.cli("task", "drop-local")
        self.assertIn("Outra", self.cli("show")[1])

    def test_issue_show(self):
        code, out, _ = self.cli("issue", "show", "#12", "--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["title"], "Barra de vida")
        self.assertNotIn("body", json.loads(out))

    def test_issue_show_without_config(self):
        from makeitso.cli import _store

        self.factory = _store
        here = Path(os.getcwd())
        self.addCleanup(os.chdir, here)
        with tempfile.TemporaryDirectory() as above:
            os.chdir(above)
            with mock.patch("makeitso.backlog.github.GitHub", self.gh.adapter):
                for ref in ("acme/game#12", "https://github.com/acme/game/issues/12"):
                    with self.subTest(ref):
                        code, out, err = self.cli("issue", "show", ref, "--format", "json")
                        self.assertEqual((code, err), (0, ""))
                        self.assertEqual(json.loads(out)["title"], "Barra de vida")
                for ref in ("#12", "APP-12"):  # these need the config to say where the issue is
                    with self.subTest(ref):
                        code, _, err = self.cli("issue", "show", ref)
                        self.assertEqual(code, 2)
                        self.assertIn("no .claude/makeitso.json in this folder", err)
            os.chdir(here)  # Windows cannot delete the current folder

    def test_no_config_names_the_repos_below(self):
        from makeitso.cli import _no_config

        with tempfile.TemporaryDirectory() as above:
            self.assertNotIn("run it from", _no_config(Path(above)))
            for i in range(7):
                (Path(above) / f"r{i}" / ".claude").mkdir(parents=True)
                (Path(above) / f"r{i}" / ".claude" / "makeitso.json").write_text("{}", encoding="utf-8")
            (Path(above) / "other").mkdir()
            msg = _no_config(Path(above))
            self.assertIn(f"run it from a repo that has one: {(Path(above).resolve() / 'r0').as_posix()}, ", msg)
            self.assertTrue(msg.endswith("/r4 and 2 more"), msg)

    def test_show_defaults_to_toon(self):
        self.cli("task", "start", "#12", "--risk", "low")
        self.cli("task", "step", "add", "Sinal, barra")
        out = self.cli("show")[1]
        self.assertIn("task:\n  ref: acme/game#12\n", out)
        self.assertIn('steps[1]{id,title,done}:\n  1,"Sinal, barra",false\n', out)

    def test_env_picks_format(self):
        self.cli("task", "start", "#12")
        os.environ["MAKEITSO_FORMAT"] = "JSON"
        self.assertEqual(json.loads(self.cli("show")[1])["phase"], "intake")
        self.assertIn("phase: intake", self.cli("show", "--format", "toon")[1])

    def test_bad_env_is_usage_error(self):
        self.cli("task", "start", "#12")
        os.environ["MAKEITSO_FORMAT"] = "yaml"
        code, _, err = self.cli("show")
        self.assertEqual(code, 2)
        self.assertIn("MAKEITSO_FORMAT must be toon or json", err)


if __name__ == "__main__":
    unittest.main()
