"""Task state and config shared by every worktree of a repo (issue #52).

The repos are built by hand with the layout git uses, so the tests need no git binary and no commit:
<main>/.git/ is the shared folder, and a worktree's .git file points to <main>/.git/worktrees/<name>/,
which holds its HEAD and a commondir file back to <main>/.git.
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from makeitso import cli, config, hooks, store, task
from makeitso.backlog.jira import Jira
from makeitso.store import NoTaskError, Store, branch_key
from tests.fake_github import FakeGitHub
from tests.home import isolate_home

SITE = "acme.atlassian.net"
JIRA_CFG = {"version": 1, "backlog": {"type": "jira", "site": SITE, "project": "APP"},
            "verify": {"command": "make"}}


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = isolate_home(self)
        self.main = self.base / "repo"
        (self.main / ".git").mkdir(parents=True)
        self.checkout(self.main, "main")

    def checkout(self, root: Path, branch: str) -> None:
        gitdir = root / ".git" if (root / ".git").is_dir() else Path(
            (root / ".git").read_text(encoding="utf-8").split(":", 1)[1].strip())
        (gitdir / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")

    def worktree(self, name: str, branch: str) -> Path:
        gitdir = self.main / ".git" / "worktrees" / name
        gitdir.mkdir(parents=True)
        (gitdir / "commondir").write_text("../..\n", encoding="utf-8")
        root = self.base / "worktrees" / name
        root.mkdir(parents=True)
        (root / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")
        self.checkout(root, branch)
        return root

    def write_config(self, root: Path, cfg: dict) -> None:
        (root / ".claude").mkdir(exist_ok=True)
        (root / ".claude" / "makeitso.json").write_text(json.dumps(cfg), encoding="utf-8")

    def jira_store(self, root: Path) -> Store:
        return Store(root, Jira(SITE, "APP"), JIRA_CFG)


class BranchKeyTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(branch_key("feat/52-estado"), "52")
        self.assertEqual(branch_key("feat/APN-526-refine"), "APN-526")
        self.assertEqual(branch_key("APN-526"), "APN-526")
        self.assertEqual(branch_key("feat/MY_APP-12-slug"), "MY_APP-12")
        self.assertIsNone(branch_key("main"))
        self.assertIsNone(branch_key("feat/estado-toon"))
        self.assertIsNone(branch_key(None))


class SharedStateTest(RepoCase):
    def test_brief_from_main_clone_is_read_in_worktree(self):
        # /makeitso:refine in the main clone, still on main.
        a = self.jira_store(self.main)
        a.start("APP-12", "medium", "Barra de vida")
        a.save(task.set_brief(a.load(), "Mostrar a vida", ["a barra aparece"], []))
        # /makeitso later, in a worktree on the task's branch.
        wt = self.worktree("barra", "feat/APP-12-barra")
        b = self.jira_store(wt)
        self.assertEqual(b.current(), "APP-12")
        self.assertEqual(b.load()["brief"]["goal"], "Mostrar a vida")
        self.assertFalse((self.main / ".makeitso").exists())
        self.assertFalse((wt / ".makeitso").exists())

    def test_github_task_found_by_branch_number(self):
        gh = FakeGitHub()
        gh.add_issue(12, "Barra de vida")
        Store(self.main, gh.adapter()).start("#12", "low")
        wt = self.worktree("barra", "feat/12-barra")
        self.assertEqual(Store(wt, gh.adapter()).current(), "acme/game#12")

    def test_branch_without_key_uses_checkout_map(self):
        wt = self.worktree("solto", "feat/barra")
        with self.assertRaises(NoTaskError):
            self.jira_store(wt).current()
        self.jira_store(wt).start("APP-12", None, "Barra")
        self.assertEqual(self.jira_store(wt).current(), "APP-12")
        with self.assertRaises(NoTaskError):  # the main clone never started it
            self.jira_store(self.main).current()

    def test_clear_is_for_one_checkout(self):
        self.jira_store(self.main).start("APP-12", None, "Barra")
        wt = self.jira_store(self.worktree("barra", "feat/APP-12-barra"))
        self.jira_store(self.main).clear()  # started on main by /makeitso:refine
        with self.assertRaises(NoTaskError):
            self.jira_store(self.main).current()
        self.assertEqual(wt.current(), "APP-12")
        wt.clear()  # found by the branch name, and still on that branch
        with self.assertRaises(NoTaskError):
            wt.current()
        self.assertFalse(wt.start("APP-12", None)[1])
        self.assertEqual(wt.current(), "APP-12")

    def test_branch_key_wins_over_checkout_map(self):
        s = self.jira_store(self.main)
        s.start("APP-12", None, "Barra")
        s.start("APP-13", None, "Cor")
        self.checkout(self.main, "feat/APP-12-barra")
        self.assertEqual(self.jira_store(self.main).current(), "APP-12")

    def github_tasks(self):
        """#60 and #52 started, and the checkout on the branch of #52."""
        gh = FakeGitHub()
        gh.add_issue(52, "Barra")
        gh.add_issue(60, "Cor")
        store = Store(self.main, gh.adapter())
        store.start("#60", "low")
        store.start("#52", "low")
        self.checkout(self.main, "feat/52-barra")
        return gh, store

    def risks(self, gh):
        return {c["issue"]: (s["task"]["ref"], s["task"]["risk"]) for c in gh.comments.values()
                for s in [task.parse(c["body"])]}

    def test_start_on_the_branch_of_another_issue(self):
        gh, _ = self.github_tasks()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["task", "start", "#60", "--risk", "high"], store_factory=lambda _: Store(self.main, gh.adapter()))
        self.assertEqual(self.risks(gh), {60: ("acme/game#60", "high"), 52: ("acme/game#52", "low")})
        self.assertIn("points to acme/game#52", err.getvalue())

    def test_branch_changed_between_load_and_save(self):
        gh, store = self.github_tasks()
        state = store.load()  # makeitso verify runs for minutes with the state loaded
        self.checkout(self.main, "feat/60-cor")
        store.save(task.set_risk(state, "high"))
        self.assertEqual(self.risks(gh), {60: ("acme/game#60", "low"), 52: ("acme/game#52", "high")})

    def test_checkouts_started_at_the_same_time(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1])\n"
                "from pathlib import Path\n"
                "from makeitso.backlog.jira import Jira\n"
                "from makeitso.store import Store\n"
                "for _ in range(10):\n"
                "    s = Store(Path(sys.argv[2]), Jira('x.y', 'APP')); s.start(sys.argv[3], None, 't')\n"
                "    assert s.current() == sys.argv[3] and s.load()\n")
        src = str(Path(store.__file__).resolve().parents[1])
        runs = []
        for i in range(6):
            root = self.worktree(f"w{i}", f"feat/sem-chave-{i}")
            runs.append((root, f"APP-{i}", subprocess.Popen(
                [sys.executable, "-c", code, src, str(root), f"APP-{i}"], stderr=subprocess.PIPE, text=True)))
        for _, ref, proc in runs:
            err = proc.communicate()[1]
            self.assertEqual(proc.returncode, 0, f"{ref}: {err}")
        for root, ref, _ in runs:
            self.assertEqual(self.jira_store(root).current(), ref)
        self.checkout(self.main, "feat/APP-3-x")  # and the repo knows them all
        self.assertEqual(self.jira_store(self.main).current(), "APP-3")

    def test_key_of_another_repo_is_ignored(self):
        other = self.base / "other"
        (other / ".git").mkdir(parents=True)
        self.checkout(other, "main")
        self.jira_store(other).start("APP-12", None, "Barra")
        wt = self.worktree("barra", "feat/APP-12-barra")
        with self.assertRaises(NoTaskError):
            self.jira_store(wt).current()


class ConfigTest(RepoCase):
    def test_worktree_uses_main_clone_config(self):
        self.write_config(self.main, JIRA_CFG)
        wt = self.worktree("barra", "feat/APP-12-barra")
        (wt / "src").mkdir()
        path, root = config.find(wt / "src")
        self.assertEqual(path, (self.main / ".claude" / "makeitso.json").resolve())
        self.assertEqual(root, wt.resolve())
        self.assertEqual(config.find_config(wt), path)

    def test_worktree_config_wins(self):
        self.write_config(self.main, JIRA_CFG)
        wt = self.worktree("barra", "feat/APP-12-barra")
        self.write_config(wt, JIRA_CFG)
        self.assertEqual(config.find(wt), ((wt / ".claude" / "makeitso.json").resolve(), wt.resolve()))

    def test_no_config_anywhere(self):
        wt = self.worktree("barra", "feat/APP-12-barra")
        self.assertIsNone(config.find(wt))

    def test_hook_runs_in_worktree_with_main_config(self):
        self.write_config(self.main, JIRA_CFG)
        self.jira_store(self.main).start("APP-12", None, "Barra de vida")
        wt = self.worktree("barra", "feat/APP-12-barra")
        out = hooks.run("session-start", {"cwd": str(wt), "session_id": "s1"}, tree_fn=lambda _r: None)
        self.assertIn('task APP-12 "Barra de vida"', out["hookSpecificOutput"]["additionalContext"])


class MigrationTest(RepoCase):
    def legacy(self, root: Path, ref: str, key: str, state: dict) -> None:
        folder = root / ".makeitso" / key
        folder.mkdir(parents=True)
        (root / ".makeitso" / "current").write_text(ref + "\n", encoding="utf-8")
        cache = {"ref": ref, "comment_id": None, "seen": None, "pending": False, "state": state}
        (folder / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
        (folder / "verify.log").write_text("ok\n", encoding="utf-8")

    def test_old_jira_state_is_moved(self):
        state = task.set_brief(task.new("APP-12", "Barra", "medium"), "Mostrar a vida", [], [])
        self.legacy(self.main, "APP-12", "APP-12", state)
        s = self.jira_store(self.main)
        self.assertEqual(s.current(), "APP-12")
        self.assertEqual(s.load()["brief"]["goal"], "Mostrar a vida")
        self.assertEqual((s.task_dir() / "verify.log").read_text(encoding="utf-8"), "ok\n")
        self.assertFalse((self.main / ".makeitso" / "current").exists())
        self.assertTrue((self.main / ".makeitso" / "current.migrated").exists())
        # Found from a worktree too, and a second Store does not migrate again.
        wt = self.worktree("barra", "feat/APP-12-barra")
        self.assertEqual(self.jira_store(wt).load()["brief"]["goal"], "Mostrar a vida")

    def test_newer_state_is_kept(self):
        s = self.jira_store(self.main)
        s.start("APP-12", None, "Nova")
        self.legacy(self.main, "APP-12", "APP-12", task.new("APP-12", "Antiga", "medium"))
        self.assertEqual(self.jira_store(self.main).load()["task"]["title"], "Nova")


if __name__ == "__main__":
    unittest.main()
