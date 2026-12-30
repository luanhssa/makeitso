import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from makeitso.cli import main
from makeitso.store import Store
from tests.fake_github import FakeGitHub
from tests.home import isolate_home
from tests.gitrepo import GitRepoCase, git

CHECK = """import sys, os
print("checking", *sys.argv[1:])
for i in range(60):
    print("line", i)
sys.exit(1 if os.path.exists("flags/fail") else 0)
"""


class PhaseCommandsTest(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.home = isolate_home(self)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ["MAKEITSO_FORMAT"] = "json"
        self.write(".gitignore", "flags/\n")
        self.write("check.py", CHECK)
        self.gh = FakeGitHub()
        self.gh.add_issue(12, "Barra de vida")
        self.cfg = {"version": 1, "backlog": {"type": "github"},
                    "verify": {"command": f'"{sys.executable}" check.py', "timeout_s": 60}}
        self.factory = lambda _start: Store(self.repo, self.gh.adapter(), self.cfg)
        self.cli("task", "start", "#12", "--risk", "low")

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args), store_factory=self.factory)
        return code, out.getvalue(), err.getvalue()

    def next(self):
        return json.loads(self.cli("next")[1])

    def test_ship_waits_for_the_gate(self):
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x")
        git(self.repo, "checkout", "-q", "-b", "feat/tela")
        self.cfg["gates"] = [{"name": "visual", "paths": ["ui/**"], "role": "ui-inspect"}]
        self.cli("verify")
        self.cli("task", "review", "approved")
        self.assertEqual((self.next()["reached"], self.next()["phase"]), ("ship", "ship"))  # no screen touched
        self.cli("task", "phase", "implement")
        self.write("ui/home.txt", "tela\n")  # not committed yet
        self.cli("verify")
        self.cli("task", "review", "approved")
        info = self.next()
        self.assertEqual((info["reached"], info["phase"]), ("review", "review"))
        self.assertEqual(info["missing"], ["gates not passed on the current code: visual"])
        self.assertIn("missing gate visual passed", self.cli("status")[1])
        code, _, err = self.cli("task", "gate", "visual", "fail")
        self.assertEqual((code, "fail needs --note" in err), (2, True))
        self.cli("task", "gate", "visual", "fail", "--note", "texto cortado")
        self.assertEqual(self.next()["reached"], "review")
        self.assertEqual(self.cli("task", "gate", "visual", "unchecked")[0], 2)
        self.cli("task", "gate", "visual", "unchecked", "--note", "teclado: sem iPhone aqui")
        self.assertEqual(self.next()["reached"], "review")
        self.assertIn("gate visual not checked: teclado: sem iPhone aqui", self.cli("status")[1])
        self.cli("task", "gate", "visual", "pass")
        self.assertEqual((self.next()["reached"], self.next()["phase"]), ("ship", "ship"))
        self.assertEqual(self.next()["warnings"], [])
        self.write("docs/x.md", "docs\n")
        self.cli("verify")
        self.cli("task", "review", "approved")
        self.assertEqual(self.next()["reached"], "ship")  # the gate does not look at docs
        self.assertIn("gate visual still counts, but files outside its paths changed after it: docs/x.md",
                      self.next()["warnings"][0])
        self.write("ui/home.txt", "outra\n")
        self.cli("verify")
        self.cli("task", "review", "approved")
        self.assertEqual(self.next()["reached"], "review")  # new code, new inspection
        state = json.loads(self.cli("show", "--format", "json")[1])
        self.assertEqual((state["verify"]["branch"], state["review"]["branch"]), ("feat/tela", "feat/tela"))

    def test_open_item_warns_until_settled(self):
        self.cli("task", "open", "add", "mira erra de perto", "--kind", "weakness")
        self.assertIn("1. weakness: mira erra de perto", self.next()["warnings"][0])
        self.assertEqual(json.loads(self.cli("show")[1])["open"],
                         [{"id": 1, "text": "mira erra de perto", "kind": "weakness"}])
        self.assertEqual(self.cli("task", "open", "settle", "1", "--step", "1")[0], 1)  # no such step
        self.cli("task", "step", "add", "corrigir a mira")
        self.assertIn("open item 1: step 1", self.cli("task", "open", "settle", "1", "--step", "1")[1])
        self.assertEqual(self.next()["warnings"], [])

    def test_criteria_hold_ship_until_seen(self):
        self.cli("task", "risk", "medium")
        self.cli("task", "brief", "--goal", "g", "--criterion", "a barra aparece")
        self.cli("task", "design", "--before", "a", "--after", "b", "--who", "c", "--see", "d", "--proof", "e",
                 "--approach", "f")
        self.cli("task", "design", "--approve")
        self.cli("task", "step", "add", "um")
        self.cli("task", "step", "done", "1")
        self.cli("verify")
        self.cli("task", "review", "approved")
        self.assertEqual((self.next()["reached"], self.next()["missing"]),
                         ("review", ["criteria nobody saw working (makeitso task evidence): 1"]))
        self.assertIn("missing evidence for criterion 1", self.cli("status")[1])
        self.assertIn("criterion 1 passed: a barra aparece",
                      self.cli("task", "evidence", "1", "passed", "--note", "abri o jogo")[1])
        self.assertEqual((self.next()["reached"], self.next()["warnings"]), ("ship", []))
        self.write("a.txt", "outro\n")
        self.assertIn("the code changed after criteria 1 were checked", self.next()["warnings"][0])

    def test_second_look(self):
        out = self.cli("task", "risk", "medium", "--second-look", "de onde sai o tiro")[1]
        self.assertEqual(out, "risk medium, with an independent review\n")
        self.assertIn("reviewed without makeitso:reviewer", self.cli("task", "review", "approved")[2])
        self.assertEqual(self.cli("task", "review", "approved", "--independent")[2], "")

    def test_attempt_warns_at_the_limit(self):
        args = ("task", "attempt", "espada", "--method", "retoque", "--result", "refused")
        code, out, err = self.cli(*args)
        self.assertEqual((code, out, err), (0, "attempt 1 at espada with retoque: refused\n", ""))
        self.assertIn("warning: espada: refused 2 times", self.cli(*args)[2])
        self.assertIn("espada: refused 2 times", self.next()["warnings"][0])

    def count_tests_of(self, *files):
        """A runner that prints one line per suite and skips what is not there, still green."""
        self.cfg["verify"]["count"] = r"^Ran (\d+) tests"
        self.write("check.py", "import pathlib\n"
                   "for f in sorted(pathlib.Path('t').glob('*.txt')):\n"
                   "    print('Ran', f.read_text().strip(), 'tests in', f.name)\n")
        for name, n in files:
            self.write(f"t/{name}.txt", n)

    def test_fewer_tests_warn_until_they_are_back(self):
        self.count_tests_of(("a", "13"), ("b", "290"))
        out = self.cli("verify")
        self.assertIn("pass (303 tests)", out[1])
        self.assertEqual(out[2], "")
        self.write("t/c.txt", "2")
        self.assertEqual(self.cli("verify")[2], "")  # more is fine
        (self.repo / "t" / "a.txt").unlink()
        self.assertIn("verify ran 292 tests, 305 before", self.cli("verify")[2])
        self.write("x.txt", "another edit")
        self.assertIn("292 tests, 305 before", self.cli("verify")[2])
        self.assertIn("292 tests, 305 before", self.next()["warnings"][0])
        self.write("t/a.txt", "13")
        self.assertEqual(self.cli("verify")[2], "")
        self.assertEqual(self.next()["warnings"], [])

    def test_fewer_tests_than_the_base(self):
        # The base was verified in another task: this one starts already without a file.
        self.count_tests_of(("a", "13"), ("b", "290"))
        self.cli("verify")
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x")
        git(self.repo, "checkout", "-q", "-b", "feat/13-outra")
        self.gh.add_issue(13, "Outra")
        self.cli("task", "start", "#13", "--risk", "low")
        (self.repo / "t" / "a.txt").unlink()
        self.assertIn("verify ran 290 tests, 303 before", self.cli("verify")[2])

    def test_count_that_matches_nothing(self):
        self.cfg["verify"]["count"] = r"(\d+) passed"
        code, _, err = self.cli("verify")
        self.assertEqual((code, "verify.count found no number" in err), (0, True))
        self.assertNotIn("tests", json.loads(self.cli("show")[1])["verify"])

    def test_verify_pass_moves_evidence(self):
        self.assertEqual(self.next()["reached"], "verify")
        code, out, _ = self.cli("verify")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^verify: pass, recorded for tree [0-9a-f]{7}; full log: ")
        self.assertNotIn("line 59", out)
        self.assertEqual(self.next()["reached"], "review")
        log = next(self.home.glob("github/*/*/*/verify.log")).read_text(encoding="utf-8")
        self.assertIn("line 59", log)

    def test_green_verify_is_reused_for_the_same_code(self):
        self.cli("verify")
        self.write("flags/fail", "")  # ignored by git: same tree, so the check is not run again
        code, out, _ = self.cli("verify")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^verify: pass already recorded for tree [0-9a-f]{7} at .*; --force runs it again")
        self.assertEqual(self.cli("verify", "--force")[0], 1)

    def test_changed_code_runs_verify_again(self):
        self.cli("verify")
        self.write("a.txt", "changed\n")
        self.assertRegex(self.cli("verify")[1], r"^verify: pass, recorded for tree")

    def test_editing_code_makes_verify_stale(self):
        self.cli("verify")
        self.write("a.txt", "changed\n")
        self.assertEqual(self.next()["reached"], "verify")
        self.assertIn("green, but the code changed after", self.cli("status")[1])
        self.cfg["language"] = "pt-BR"
        self.assertIn("verde, mas o código mudou depois", self.cli("status")[1])

    def test_verify_fail_shows_tail_and_warns_on_second(self):
        self.write("flags/fail", "")
        code, out, err = self.cli("verify")
        self.assertEqual(code, 1)
        self.assertIn("line 59", out)
        self.assertNotIn("line 19\n", out)  # only the last 40 lines
        self.assertIn("FAIL (exit 1)", out)
        self.assertEqual(err, "")
        _, _, err = self.cli("verify")
        self.assertIn("warning: verify failed 2 times in a row", err)

    def test_verify_that_writes_files_is_recorded_for_what_it_left(self):
        self.write("check.py", "open('a.txt', 'w').write('formatted')\n")
        code, out, err = self.cli("verify")
        self.assertEqual((code, out[:13]), (0, "verify: pass,"))
        self.assertIn("warning: files changed while verify ran (a.txt)", err)
        self.assertEqual(self.next()["reached"], "review")
        self.assertIn("already recorded", self.cli("verify")[1])

    def test_ignore_dirty_keeps_verify_current(self):
        git(self.repo, "add", "-A")
        self.cfg["ignore_dirty"] = ["*.txt"]
        self.cli("verify")
        self.write("a.txt", "rewritten by a tool\n")
        self.assertEqual(self.next()["reached"], "review")
        self.write("check.py", CHECK + "# edit\n")
        self.assertEqual(self.next()["reached"], "verify")

    def test_filtered_verify_is_not_recorded(self):
        code, out, _ = self.cli("verify", "player")
        self.assertEqual(code, 0)
        self.assertIn("checking player", self.home.glob("github/*/*/*/verify.log").__next__().read_text())
        self.assertIn("filtered run, not recorded", out)
        self.assertNotIn("verify", json.loads(self.cli("show")[1]))

    def test_phase_skip_and_review(self):
        code, out, err = self.cli("task", "phase", "ship")
        self.assertEqual((code, out), (0, "phase ship\n"))
        self.assertIn("without: verify green on the current code; review approved on the current code (skip recorded)", err)
        self.cli("verify")
        self.assertIn("review approved recorded", self.cli("task", "review", "approved")[1])
        self.assertEqual(self.next()["reached"], "ship")
        self.assertEqual(self.cli("status")[1].splitlines()[-1], "ready to ship")
        self.cfg["language"] = "pt-BR"
        self.assertEqual(self.cli("status")[1].splitlines()[-1], "pronta para entregar")
        state = json.loads(self.cli("show")[1])
        self.assertEqual(len(state["skips"]), 1)

    def test_command_that_cannot_be_split(self):
        for command, why in (("  ", "verify.command is empty"), ('make "x', "No closing quotation")):
            with self.subTest(command):
                self.cfg["verify"]["command"] = command
                code, out, _ = self.cli("verify")
                self.assertEqual(code, 1)
                self.assertIn(why, out)

    def test_no_verify_command(self):
        del self.cfg["verify"]
        code, _, err = self.cli("verify")
        self.assertEqual((code, err), (2, "makeitso: no verify command in the config\n"))


if __name__ == "__main__":
    unittest.main()
