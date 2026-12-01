import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from makeitso import backlog, ship, task
from makeitso.backlog import BacklogError
from makeitso.backlog.jira import Jira
from makeitso.cli import FAIL, OK, main
from makeitso.store import NoTaskError, Store
from tests.test_ship import FakePRs, FakeRepo

SITE = "acme.atlassian.net"
TRANSITIONS = {"start": "In Progress", "ship": "In Review"}


def jira(transitions=None):
    return Jira(SITE, "APP", transitions)


class RefTest(unittest.TestCase):
    def test_normalize(self):
        j = jira()
        self.assertEqual(j.normalize("APP-123"), "APP-123")
        self.assertEqual(j.normalize(" app-123 "), "APP-123")
        self.assertEqual(j.normalize("123"), "APP-123")
        self.assertEqual(j.normalize("OPS-7"), "OPS-7")
        self.assertEqual(j.normalize(f"https://{SITE}/browse/APP-123"), "APP-123")
        self.assertEqual(j.normalize(f"https://{SITE}/browse/APP-123/"), "APP-123")
        self.assertEqual(j.normalize(f"https://{SITE}/jira/software/projects/APP/boards/1?selectedIssue=APP-45"),
                         "APP-45")

    def test_rejects_github_refs(self):
        for ref in ("#12", "acme/game#12", "https://github.com/acme/game/issues/12", "APP"):
            with self.assertRaises(BacklogError):
                jira().normalize(ref)

    def test_url_and_issue(self):
        self.assertEqual(jira().url("app-9"), f"https://{SITE}/browse/APP-9")
        info = jira().issue("9")
        self.assertEqual(info["ref"], "APP-9")
        self.assertEqual(info["url"], f"https://{SITE}/browse/APP-9")
        self.assertIn("Atlassian MCP", info["note"])

    def test_hints(self):
        j = jira(TRANSITIONS)
        self.assertEqual(j.hint("start", "APP-1"), "move APP-1 to 'In Progress' with the Atlassian MCP")
        self.assertEqual(j.hint("ship", "APP-1"), "move APP-1 to 'In Review' with the Atlassian MCP; "
                                                  "comment the PR link on APP-1 with the Atlassian MCP")
        self.assertIsNone(jira().hint("start", "APP-1"))
        self.assertEqual(jira().hint("ship", "APP-1"), "comment the PR link on APP-1 with the Atlassian MCP")

    def test_from_config(self):
        b = backlog.from_config({"backlog": {"type": "jira", "site": SITE, "project": "APP",
                                             "transitions": TRANSITIONS}})
        self.assertIsInstance(b, Jira)
        self.assertEqual(b.transitions, TRANSITIONS)
        self.assertFalse(b.keeps_state)


class LocalStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def store(self):
        return Store(self.root, jira(TRANSITIONS))

    def test_start_needs_title(self):
        with self.assertRaises(task.TaskError):
            self.store().start("APP-12", "low")
        self.assertFalse((self.root / ".makeitso" / "current").exists())

    def test_start_save_load_resume(self):
        state, created = self.store().start("app-12", "low", "Barra de vida")
        self.assertTrue(created)
        self.assertEqual(state["task"], {"ref": "APP-12", "title": "Barra de vida", "risk": "low"})
        self.store().save(task.add_step(self.store().load(), "Sinal", ["a.gd"], None))
        self.assertEqual(len(self.store().load()["steps"]), 1)
        state, created = self.store().start("12", "high")
        self.assertFalse(created)
        self.assertEqual(state["task"]["risk"], "high")
        self.assertEqual(len(state["steps"]), 1)
        cache = json.loads((self.root / ".makeitso" / "APP-12" / "cache.json").read_text(encoding="utf-8"))
        self.assertIsNone(cache["comment_id"])
        self.assertFalse(cache["pending"])

    def test_resume_updates_title(self):
        self.store().start("APP-12", None, "Barra")
        state, _ = self.store().start("APP-12", None, "Barra de vida")
        self.assertEqual(state["task"]["title"], "Barra de vida")

    def test_load_without_local_state(self):
        (self.root / ".makeitso").mkdir()
        (self.root / ".makeitso" / "current").write_text("APP-3\n", encoding="utf-8")
        with self.assertRaises(NoTaskError):
            self.store().load()


class ShipTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {"version": 1, "backlog": {"type": "jira", "site": SITE, "project": "APP",
                                         "transitions": TRANSITIONS},
               "base_branch": "main", "verify": {"command": "bash check.sh"}}
        self.store = Store(Path(tmp.name), jira(TRANSITIONS), cfg)
        self.store.start("APP-12", "low", "Barra de vida")

    def test_key_in_title_and_link_in_body(self):
        prs = FakePRs()
        report = ship.ship(self.store, prs, FakeRepo(branch="feat/APP-12-barra"), "feat: barra de vida", "Corpo")
        pr = prs.prs[report["pr"]]
        self.assertEqual(pr["title"], "feat: barra de vida (APP-12)")
        self.assertIn(f"Tarefa: [APP-12](https://{SITE}/browse/APP-12)", pr["body"])
        self.assertNotIn("Closes", pr["body"])
        self.assertEqual(report["next"], "move APP-12 to 'In Review' with the Atlassian MCP; "
                                         "comment the PR link on APP-12 with the Atlassian MCP")
        self.assertEqual(self.store.load()["phase"], "ship")

    def test_key_not_repeated(self):
        prs = FakePRs()
        report = ship.ship(self.store, prs, FakeRepo(), "APP-12 feat: barra", None)
        self.assertEqual(prs.prs[report["pr"]]["title"], "APP-12 feat: barra")
        report = ship.ship(self.store, prs, FakeRepo(), "feat: barra nova", None)
        self.assertEqual(prs.prs[report["pr"]]["title"], "feat: barra nova (APP-12)")

    def test_default_title_gets_key(self):
        prs = FakePRs()
        report = ship.ship(self.store, prs, FakeRepo(), None, None)
        self.assertEqual(prs.prs[report["pr"]]["title"], "Barra de vida (APP-12)")


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.factory = lambda _cwd: Store(root, jira(TRANSITIONS))

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args), store_factory=self.factory)
        return code, out.getvalue(), err.getvalue()

    def test_start_prints_transition(self):
        code, _, err = self.cli("task", "start", "APP-12")
        self.assertEqual(code, FAIL)
        self.assertIn("pass --title", err)
        code, out, _ = self.cli("task", "start", "APP-12", "--risk", "low", "--title", "Barra")
        self.assertEqual(code, OK)
        self.assertEqual(out, "started APP-12: phase intake, risk low\n"
                              "next: move APP-12 to 'In Progress' with the Atlassian MCP\n")
        code, out, _ = self.cli("task", "start", "APP-12")
        self.assertEqual(out, "resumed APP-12: phase intake, risk low\n")

    def test_issue_show(self):
        code, out, _ = self.cli("issue", "show", "APP-12", "--body", "--format", "json")
        self.assertEqual(code, OK)
        self.assertEqual(json.loads(out)["url"], f"https://{SITE}/browse/APP-12")


if __name__ == "__main__":
    unittest.main()
