import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from makeitso import git as mgit
from tests.gitrepo import GitRepoCase, git


class TreeTest(GitRepoCase):
    def test_same_content_same_tree(self):
        self.assertEqual(mgit.tree(self.repo), mgit.tree(self.repo))

    def test_matches_staging_everything(self):
        before = mgit.tree(self.repo)
        git(self.repo, "add", "-A")
        self.assertEqual(git(self.repo, "write-tree"), before)

    def test_edit_and_untracked_change_it(self):
        t0 = mgit.tree(self.repo)
        self.write("a.txt", "b\n")
        t1 = mgit.tree(self.repo)
        self.write("new/b.txt", "x\n")
        t2 = mgit.tree(self.repo)
        self.assertEqual(len({t0, t1, t2}), 3)

    def test_ignored_files_do_not_count(self):
        self.write(".gitignore", "build/\n")
        t0 = mgit.tree(self.repo)
        self.write("build/out.bin", "x")
        self.assertEqual(mgit.tree(self.repo), t0)

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x")

    def test_ignore_dirty_keeps_the_hash(self):
        self.write("art/hp.png.import", "1\n")
        self.write("art/keep.import", "1\n")
        self.commit()
        ignore = ["**/*.import", "!art/keep.import"]
        head = mgit.Repo(self.repo).head_tree()
        self.write("art/hp.png.import", "2\n")
        self.assertEqual(mgit.tree(self.repo, ignore), head)
        self.assertNotEqual(mgit.tree(self.repo), head)
        (self.repo / "art/hp.png.import").unlink()
        self.assertEqual(mgit.tree(self.repo, ignore), head)
        self.write("art/keep.import", "2\n")
        self.assertNotEqual(mgit.tree(self.repo, ignore), head)

    def test_ignore_dirty_is_for_tracked_files(self):
        self.commit()
        head = mgit.tree(self.repo, ["*.import"])
        self.write("new.import", "1\n")
        self.assertNotEqual(mgit.tree(self.repo, ["*.import"]), head)

    def test_real_index_untouched(self):
        mgit.tree(self.repo)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "?? a.txt")

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(mgit.tree_or_none(Path(tmp)))



class FilesHashTest(GitRepoCase):
    def hash(self, *patterns):
        return mgit.files_hash(self.repo, mgit.tree(self.repo), patterns)

    def test_only_matching_files_count(self):
        self.write("ui/ação.txt", "x")
        before = self.hash("ui/**", "!**/*.import")
        self.write("docs/x.md", "x")
        self.write("ui/a.import", "x")
        self.assertEqual(self.hash("ui/**", "!**/*.import"), before)
        for name, text in (("ui/ação.txt", "y"), ("ui/new.txt", "x")):
            with self.subTest(name):
                self.write(name, text)
                now = self.hash("ui/**", "!**/*.import")
                self.assertNotEqual(now, before)
                before = now
        (self.repo / "ui" / "new.txt").unlink()
        self.assertNotEqual(self.hash("ui/**", "!**/*.import"), before)


class RemoteRefTest(GitRepoCase):
    def test_config_only_on_origin(self):
        self.write(".claude/makeitso.json", "{}")
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "config")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        rel = ".claude/makeitso.json"
        self.assertEqual(mgit.remote_ref_with(self.repo, rel), "origin/main")
        self.assertIsNone(mgit.remote_ref_with(self.repo, "other.json"))

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(mgit.remote_ref_with(Path(tmp), ".claude/makeitso.json"))


class DefaultBranchTest(GitRepoCase):
    def commit(self, root):
        git(root, "add", "-A")
        git(root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x")

    def test_origin_head(self):
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release/next")
        self.assertEqual(mgit.Repo(self.repo).default_branch(), "release/next")

    def test_asks_the_remote_without_origin_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote = Path(tmp)
            git(remote, "init", "-q")
            git(remote, "symbolic-ref", "HEAD", "refs/heads/develop")
            (remote / "a.txt").write_text("a", encoding="utf-8")
            self.commit(remote)
            git(self.repo, "remote", "add", "origin", str(remote))
            self.assertEqual(mgit.Repo(self.repo).default_branch(), "develop")

    def test_falls_back_to_main_or_master(self):
        self.assertEqual(mgit.Repo(self.repo).default_branch(), "main")  # no commit, no remote
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/master")
        self.commit(self.repo)
        self.assertEqual(mgit.Repo(self.repo).default_branch(), "master")


class BaseTreeTest(GitRepoCase):
    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x")

    def test_tree_where_the_branch_started(self):
        self.assertIsNone(mgit.base_tree(self.repo))  # no commit yet
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit()
        start = mgit.tree(self.repo)
        git(self.repo, "checkout", "-q", "-b", "feat/x")
        self.assertEqual(mgit.base_tree(self.repo), start)
        self.write("b.txt", "b\n")
        self.commit()
        self.assertEqual(mgit.base_tree(self.repo), start)
        self.assertEqual(mgit.base_tree(self.repo, "feat/x"), mgit.tree(self.repo))
        self.assertIsNone(mgit.base_tree(self.repo, "nope"))

    def test_never_asks_the_remote(self):
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit()
        with mock.patch("makeitso.git.subprocess.run", side_effect=subprocess.run) as run:
            mgit.base_tree(self.repo)
        self.assertFalse([c for c in run.call_args_list if "ls-remote" in c.args[0]])


class PrMergedTest(GitRepoCase):
    SINCE = "2020-01-01T00:00:00Z"

    def base(self, *subjects):
        for text in subjects:
            git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                "commit", "-q", "--allow-empty", "-m", text)
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def merged(self, number, bases=("main",), since=SINCE):
        return mgit.pr_merged(self.repo, number, bases, since)

    def test_squash_and_merge_commits(self):
        self.base("feat: barra (#7)", "Merge pull request #12 from acme/feat/x")
        self.assertTrue(self.merged(7))
        self.assertTrue(self.merged(12))
        self.assertTrue(self.merged(7, ("feat/pai", "main")))  # the base of a stacked PR may be gone
        self.assertFalse(self.merged(1))
        self.assertFalse(self.merged(7, ("develop",)))

    def test_a_citation_is_not_a_merge(self):
        self.base("fix: follow up of #7 (#8)", "fix: x (#9)\n\nafter (#7)", "feat: y (#70)", "revert (#7) for now")
        self.assertFalse(self.merged(7))

    def test_only_after_the_delivery(self):
        self.base("feat: barra (#7)")
        self.assertFalse(self.merged(7, since="2099-01-01T00:00:00Z"))

    def test_no_repository(self):
        self.assertFalse(mgit.pr_merged(self.repo / "nope", 7, ["main"], self.SINCE))


class OriginTest(GitRepoCase):
    def test_owner_and_name(self):
        repo = mgit.Repo(self.repo)
        self.assertIsNone(repo.origin())
        git(self.repo, "remote", "add", "origin", "x")
        for url, want in (("https://github.com/acme/game.git", "acme/game"),
                          ("https://github.com/acme/my.game/", "acme/my.game"),
                          ("git@github.com:acme/game.git", "acme/game"),
                          ("work:acme/game", "acme/game"),
                          ("ssh://git@github.com:22/acme/game", "acme/game"),
                          ("/srv/git/game.git", None), ("file:///srv/acme/game", None), ("C:/git/acme/game", None), ("../acme/game", None)):
            with self.subTest(url):
                git(self.repo, "remote", "set-url", "origin", url)
                self.assertEqual(repo.origin(), want)


class DirtyFilesTest(GitRepoCase):
    def test_tracked_changes_only(self):
        self.write("b.txt", "b\n")
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "init")
        self.write("a.txt", "changed\n")
        git(self.repo, "mv", "b.txt", "c.txt")
        self.write("new.txt", "untracked\n")
        self.assertEqual(sorted(mgit.Repo(self.repo).dirty_files()), ["a.txt", "c.txt"])


class AccentedPathTest(GitRepoCase):
    NAME = "arte/ícone de ação.png"

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x")

    def test_paths_come_unquoted(self):
        git(self.repo, "config", "core.quotePath", "true")
        self.commit()
        git(self.repo, "branch", "base")
        self.write(self.NAME, "1\n")
        self.commit()
        repo = mgit.Repo(self.repo)
        self.assertEqual(repo.changed_files("base"), [self.NAME])
        before = mgit.tree(self.repo)
        self.write(self.NAME, "2 2\n")
        self.assertEqual(repo.dirty_files(), [self.NAME])
        self.assertEqual(mgit.changed_between(self.repo, before, mgit.tree(self.repo)), [self.NAME])
        self.assertEqual(mgit.tree(self.repo, ["arte/*ação*"]), before)

class StackBranchTest(GitRepoCase):
    """Another branch than the one checked out: its tree and what it changed."""
    commit = AccentedPathTest.commit

    def test_branch_tree_and_changes(self):
        self.commit()
        git(self.repo, "branch", "-M", "main")
        git(self.repo, "checkout", "-q", "-b", "feat/dados")
        self.write("dados.txt", "1\n")
        self.commit()
        git(self.repo, "checkout", "-q", "-b", "feat/ui")
        self.write("ui.txt", "1\n")
        self.commit()
        git(self.repo, "checkout", "-q", "feat/dados")
        repo = mgit.Repo(self.repo)
        self.assertEqual(repo.branch_tree("feat/ui"), git(self.repo, "rev-parse", "feat/ui^{tree}"))
        self.assertEqual(repo.changed_files("main", "feat/ui"), ["dados.txt", "ui.txt"])
        self.assertEqual(repo.changed_files("main"), ["dados.txt"])
        self.assertTrue(repo.is_ancestor("feat/dados", "feat/ui"))
        self.write("dados.txt", "2\n")
        self.commit()
        self.assertFalse(repo.is_ancestor("feat/dados", "feat/ui"))


if __name__ == "__main__":
    unittest.main()
