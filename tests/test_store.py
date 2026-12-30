import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from makeitso import task
from makeitso.backlog import BacklogError
from makeitso.backlog.github import GitHub
from makeitso.store import ConflictError, NoTaskError, Store, _write
from tests.fake_github import FakeGitHub
from tests.home import isolate_home


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = isolate_home(self)
        self.gh = FakeGitHub()
        self.gh.add_issue(12, "Barra de vida", "Ver #7 e acme/engine#3.", parent=10, children=[13])
        self.gh.add_issue(10, "Épico HUD")
        self.gh.add_issue(13, "Cor da barra")
        self.gh.add_issue(7, "Antiga")

    def store(self, root=None, home=None):
        return Store(root or self.root, self.gh.adapter(), home_dir=home)

    def folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def other_machine(self):
        return self.store(self.folder(), self.folder())

    @staticmethod
    def warnings():
        return contextlib.redirect_stderr(io.StringIO())

    def state_comments(self):
        return [c for c in self.gh.comments.values() if task.is_state_comment(c["body"])]


class StartTest(StoreCase):
    def test_start_creates_comment(self):
        state, created = self.store().start("#12", "low")
        self.assertTrue(created)
        self.assertEqual(state["task"], {"ref": "acme/game#12", "title": "Barra de vida", "risk": "low",
                                         "design_required": True})
        self.assertEqual(len(self.state_comments()), 1)
        self.assertEqual(self.store().current(), "acme/game#12")
        self.assertTrue((self.home / "github" / "acme" / "game" / "12" / "cache.json").is_file())
        self.assertFalse((self.root / ".makeitso").exists())

    def test_start_resumes_on_other_machine(self):
        self.store().start("12", None)
        other = self.folder()
        state, created = self.store(other).start("https://github.com/acme/game/issues/12", None)
        self.assertFalse(created)
        self.assertEqual(state["task"]["ref"], "acme/game#12")
        self.assertEqual(len(self.state_comments()), 1)

    def test_resume_with_new_risk_writes_it(self):
        self.store().start("#12", "low")
        state, _ = self.other_machine().start("#12", "high")
        self.assertEqual(state["task"]["risk"], "high")
        self.assertIn("risk: high", self.state_comments()[0]["body"])

    def test_skips_other_comments(self):
        for i in range(150):
            self.gh.add_comment(12, f"comment {i}")
        self.store().start("#12", None)
        state, created = self.other_machine().start("#12", None)
        self.assertFalse(created)

    def test_no_current_task(self):
        with self.assertRaises(NoTaskError):
            self.store().load()


class SaveTest(StoreCase):
    def test_save_and_load(self):
        s = self.store()
        state, _ = s.start("#12", None)
        s.save(task.add_step(state, "passo", [], None))
        self.assertIn("- [ ] 1. passo", self.state_comments()[0]["body"])
        self.assertEqual(self.store().load()["steps"][0]["title"], "passo")

    def test_other_machine_sees_change(self):
        a = self.store()
        a.start("#12", None)
        b = self.other_machine()
        b.start("#12", None)
        b.save(task.add_step(b.load(), "de b", [], None))
        self.assertEqual(a.load()["steps"][0]["title"], "de b")

    def test_conflict_is_not_overwritten(self):
        a = self.store()
        a.start("#12", None)
        stale = a.load()
        b = self.other_machine()
        b.start("#12", None)
        b.save(task.add_step(b.load(), "de b", [], None))
        with self.assertRaises(ConflictError):
            a.save(task.add_step(stale, "de a", [], None))
        self.assertIn("de b", self.state_comments()[0]["body"])
        self.assertNotIn("de a", self.state_comments()[0]["body"])

    def test_drop_local_after_conflict(self):
        a = self.store()
        a.start("#12", None)
        stale = a.load()
        b = self.other_machine()
        b.start("#12", None)
        b.save(task.add_step(b.load(), "de b", [], None))
        with self.assertRaises(ConflictError):
            a.save(task.add_step(stale, "de a", [], None))
        a.drop_local()
        self.assertEqual([x["title"] for x in a.load()["steps"]], ["de b"])

    def test_offline_change_is_sent_later(self):
        s = self.store()
        state, _ = s.start("#12", None)
        self.gh.down = True
        with self.warnings():
            s.save(task.add_step(state, "offline", [], None))
            self.assertEqual(s.load()["steps"][0]["title"], "offline")  # local copy
        self.assertNotIn("offline", self.state_comments()[0]["body"])
        self.gh.down = False
        s.load()
        self.assertIn("offline", self.state_comments()[0]["body"])
        cache = json.loads(next(self.home.glob("github/*/*/*/cache.json")).read_text(encoding="utf-8"))
        self.assertFalse(cache["pending"])

    def test_offline_command_tries_and_warns_once(self):
        self.store().start("#12", None)
        self.gh.down = True
        for title in ("um", "dois"):  # nothing pending, then a change already pending
            s = self.store()
            self.gh.calls.clear()
            with self.warnings() as err:
                s.save(task.add_step(s.load(), title, [], None))
            self.assertEqual(err.getvalue().count("warning:"), 1, err.getvalue())
            self.assertIn("sent on the next command", err.getvalue())
            self.assertEqual(len(self.gh.calls), 1)
        self.gh.down = False
        self.assertEqual([x["title"] for x in self.store().load()["steps"]], ["um", "dois"])
        self.assertIn("2. dois", self.state_comments()[0]["body"])

    def test_start_sends_an_offline_change(self):
        s = self.store()
        state, _ = s.start("#12", "low")
        self.gh.down = True
        with self.warnings():
            s.save(task.add_step(state, "offline", [], None))
        self.gh.down = False
        state, created = self.store().start("#12", "high")
        self.assertFalse(created)
        self.assertEqual(([x["title"] for x in state["steps"]], state["task"]["risk"]), (["offline"], "high"))
        self.assertIn("1. offline", self.state_comments()[0]["body"])

    def test_start_with_an_offline_change_and_a_conflict(self):
        a = self.store()
        state, _ = a.start("#12", None)
        self.gh.down = True
        with self.warnings():
            a.save(task.add_step(state, "de a", [], None))
        self.gh.down = False
        b = self.other_machine()
        b.start("#12", None)
        b.save(task.add_step(b.load(), "de b", [], None))
        with self.assertRaisesRegex(ConflictError, "drop-local"):
            self.store().start("#12", None)
        self.store().drop_local()
        self.assertEqual([x["title"] for x in self.store().start("#12", None)[0]["steps"]], ["de b"])

    def test_conflict_stops_writes_but_not_reads(self):
        a = self.store()
        a.start("#12", None)
        stale = a.load()
        b = self.other_machine()
        b.start("#12", None)
        b.save(task.add_step(b.load(), "de b", [], None))
        for _ in range(2):
            with self.assertRaises(ConflictError):
                a.save(task.add_step(stale, "de a", [], None))
        with self.assertRaises(ConflictError):
            self.store().load()
        with self.warnings() as err:
            state = self.store().read()
        self.assertEqual([x["title"] for x in state["steps"]], ["de a"])
        self.assertIn("drop-local", err.getvalue())
        self.store().drop_local()
        self.assertEqual([x["title"] for x in self.store().read()["steps"]], ["de b"])

    def test_unchanged_save_does_not_write(self):
        s = self.store()
        state, _ = s.start("#12", None)
        self.gh.calls.clear()
        s.save(state)
        self.assertNotIn("PATCH", [m for m, _ in self.gh.calls])

    def test_deleted_comment(self):
        s = self.store()
        state, _ = s.start("#12", None)
        self.gh.comments.clear()
        with self.assertRaisesRegex(ConflictError, "gone"):
            s.save(task.add_step(state, "x", [], None))


class CommentStatusTest(StoreCase):
    """A comment is gone only when GitHub answers 404, whatever the id in the URL."""

    ID = "2404123456"

    def gh_fails(self, stderr):
        out = subprocess.CompletedProcess([], 1, stdout="", stderr=stderr)
        return mock.patch("makeitso.backlog.github.subprocess.run", return_value=out)

    def test_network_error_with_404_in_the_id_is_not_a_missing_comment(self):
        with self.gh_fails("error connecting to api.github.com\n"):
            with self.assertRaises(BacklogError) as caught:
                GitHub("acme/game").get_comment("#12", self.ID)
        self.assertIsNone(caught.exception.status)

    def test_http_404_is_a_missing_comment(self):
        with self.gh_fails("gh: Not Found (HTTP 404)\n"):
            self.assertIsNone(GitHub("acme/game").get_comment("#12", self.ID))

    def test_other_http_errors_propagate(self):
        with self.gh_fails("gh: Bad credentials (HTTP 401)\n"):
            with self.assertRaises(BacklogError) as caught:
                GitHub("acme/game").get_comment("#12", self.ID)
        self.assertEqual(caught.exception.status, 401)


class WriteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sub" / "cache.json"

    def test_writers_at_the_same_time(self):
        texts = [str(i) * 5000 for i in range(8)]
        with ThreadPoolExecutor(8) as pool:
            for done in [pool.submit(_write, self.path, t) for t in texts * 10]:
                done.result()
        self.assertIn(self.path.read_text(encoding="utf-8"), texts)
        self.assertEqual([f.name for f in self.path.parent.iterdir()], ["cache.json"])

    def test_failure_keeps_the_old_file_and_no_temp(self):
        _write(self.path, "old")
        with mock.patch("makeitso.store.os.replace", side_effect=OSError("disk")), self.assertRaises(OSError):
            _write(self.path, "new")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "old")
        self.assertEqual([f.name for f in self.path.parent.iterdir()], ["cache.json"])


class IssueTest(StoreCase):
    def test_issue_links(self):
        info = self.gh.adapter().issue("#12")
        self.assertEqual(info["parent"], {"ref": "acme/game#10", "title": "Épico HUD", "state": "open"})
        self.assertEqual([c["ref"] for c in info["children"]], ["acme/game#13"])
        self.assertEqual(info["related"], ["acme/game#7", "acme/engine#3"])
        self.assertEqual(info["labels"], ["bug"])

    def test_null_fields(self):
        def issue(answer):
            return GitHub("acme/game", api=lambda *_: answer).issue("#12")

        for answer in (None, {"data": None}, {"data": {"repository": None}}):
            with self.subTest(answer), self.assertRaisesRegex(BacklogError, "not found"):
                issue(answer)
        node = {"title": "x", "body": None, "state": "OPEN", "url": "u", "labels": None, "parent": None,
                "subIssues": None}
        info = issue({"data": {"repository": {"issue": node}}})
        self.assertEqual((info["labels"], info["children"], info["related"], info["body"]), ([], [], [], ""))

    def test_missing_issue(self):
        with self.assertRaisesRegex(BacklogError, "not found"):
            self.gh.adapter().issue("#99")

    def test_bad_ref(self):
        with self.assertRaisesRegex(BacklogError, "not a GitHub issue"):
            self.gh.adapter().normalize("abc")


if __name__ == "__main__":
    unittest.main()
