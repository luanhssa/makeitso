import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from makeitso import forge, globs, phases, ship, task
from makeitso.backlog import BacklogError
from makeitso.cli import main
from makeitso.store import Store
from tests.designs import approved
from tests.fake_github import REPO, FakeGitHub
from tests.home import isolate_home

HEAD = "a" * 40
CFG = {"version": 1, "backlog": {"type": "github"}, "base_branch": "main",
       "verify": {"command": "bash check.sh"},
       "gates": [{"name": "art-inspect", "paths": ["game/assets/**", "game/ui/*.tscn"], "role": "art-inspect"}]}


class FakeRepo:
    def __init__(self, branch="feat/barra", changed=(), dirty=()):
        self._branch, self.changed, self._dirty, self.pushed = branch, list(changed), list(dirty), []

    def branch(self):
        return self._branch

    def head_tree(self):
        return HEAD

    def origin(self):
        return REPO

    def default_branch(self):
        return "develop"

    def dirty_files(self):
        return self._dirty

    def changed_files(self, base, head="HEAD"):
        self.diffs = getattr(self, "diffs", []) + [(base, head)]
        return self.changed

    def branch_tree(self, branch):
        return self.trees[branch]

    def is_ancestor(self, older, newer):
        return older not in getattr(self, "behind", ())

    def files_hash(self, tree, patterns):
        return getattr(self, "hashes", {}).get(tree, tree)

    def changed_between(self, old, new):
        return self.between

    def push(self, branch):
        self.pushed.append(branch)


class FakePRs:
    def __init__(self):
        self.repo = REPO
        self.prs = {}
        self.login = "luan"  # None: GitHub drops the assignee
        self.merged = []
        self.no_drafts = False

    def find(self, branch, origin=None):
        return next((dict(p) for p in self.prs.values() if p["branch"] == branch), None)

    def create(self, title, branch, base, body, origin=None, draft=False):
        if draft and self.no_drafts:
            raise BacklogError("gh api pulls: Draft pull requests are not supported in this repository. (HTTP 422)", 422)
        n = 100 + len(self.prs)
        self.prs[n] = {"number": n, "url": f"https://github.com/{REPO}/pull/{n}", "title": title,
                       "branch": branch, "base": base, "body": body, "draft": draft, "assignees": []}
        return dict(self.prs[n])

    def find_merged(self, branch, origin=None):
        return next((dict(p) for p in self.merged if p["branch"] == branch), None)

    def is_fork(self, origin):
        return origin != REPO

    def assign_author(self, number):
        if self.login:
            self.prs[number]["assignees"].append(self.login)
        return self.login

    def update(self, number, body, title=None, base=None):
        self.prs[number]["body"] = body
        if title:
            self.prs[number]["title"] = title
        if base:
            self.prs[number]["base"] = base
        return dict(self.prs[number])


class GlobTest(unittest.TestCase):
    def test_patterns(self):
        r = globs.glob_regex
        self.assertTrue(r("game/assets/**").match("game/assets/a/b.png"))
        self.assertFalse(r("game/assets/**").match("game/assetsx/b.png"))
        self.assertTrue(r("**/*.gd").match("player.gd"))
        self.assertTrue(r("**/*.gd").match("game/x/player.gd"))
        self.assertFalse(r("game/*.gd").match("game/x/player.gd"))
        self.assertTrue(r("a?.txt").match("ab.txt"))


class GatesTest(unittest.TestCase):
    def state(self):
        return task.new(f"{REPO}#12", "Barra", "medium")

    def pending(self, cfg, state, changed, hashes=None):
        return ship.pending_gates(cfg, state, changed, HEAD, lambda tree, _paths: (hashes or {}).get(tree, tree))

    def test_pending_until_passed_on_this_code(self):
        changed = ["game/assets/hp.png", "game/player.gd"]
        g = self.pending(CFG, self.state(), changed)
        self.assertEqual(g, [{"name": "art-inspect", "role": "art-inspect", "files": ["game/assets/hp.png"],
                              "why": "never ran"}])
        s = ship.record_gate(self.state(), "art-inspect", "b" * 40, True, None)
        self.assertEqual(self.pending(CFG, s, changed)[0]["why"], "ran on other code")
        s = ship.record_gate(s, "art-inspect", HEAD, False, "cor errada")
        self.assertEqual(self.pending(CFG, s, changed)[0]["why"], "failed")
        s = ship.record_gate(s, "art-inspect", HEAD, True, None)
        self.assertEqual(self.pending(CFG, s, changed), [])
        self.assertEqual(len(s["gates"]), 1)

    def test_excluded_paths_need_no_gate(self):
        cfg = dict(CFG, gates=[{"name": "art", "paths": ["game/assets/**", "!**/*.import"]}])
        self.assertEqual(self.pending(cfg, self.state(), ["game/assets/hp.png.import"]), [])
        self.assertEqual(len(self.pending(cfg, self.state(), ["game/assets/hp.png"])), 1)

    def test_open_gates(self):
        with mock.patch.object(ship.git, "changed_between", return_value=["game/ui/hud.tscn"]) as diff:
            self.assertEqual(ship.open_gates(CFG, self.state(), Path("."), HEAD, lambda: "b" * 40), ["art-inspect"])
            passed = ship.record_gate(self.state(), "art-inspect", HEAD, True, None)
            self.assertEqual(ship.open_gates(CFG, passed, Path("."), HEAD, lambda: "b" * 40), [])
            diff.reset_mock()
            for cfg, tree, base in (({}, HEAD, "b" * 40), (CFG, None, "b" * 40), (CFG, HEAD, None)):
                self.assertEqual(ship.open_gates(cfg, self.state(), Path("."), tree, lambda: base), [])
            diff.assert_not_called()

    def test_untouched_paths_need_no_gate(self):
        self.assertEqual(self.pending(CFG, self.state(), ["game/player.gd"]), [])

    def test_same_files_keep_the_gate(self):
        changed, same = ["game/assets/hp.png"], {HEAD: "f" * 40}
        s = ship.record_gate(self.state(), "art-inspect", "b" * 40, True, None, files="f" * 40)
        self.assertEqual(self.pending(CFG, s, changed, same), [])
        self.assertEqual(self.pending(CFG, s, changed, {HEAD: "e" * 40})[0]["why"], "ran on other code")
        failed = ship.record_gate(s, "art-inspect", "b" * 40, False, None, files="f" * 40)
        self.assertEqual(self.pending(CFG, failed, changed, same)[0]["why"], "failed")

    def test_failures_stay_after_a_pass(self):
        s = self.state()
        for ok, note in ((False, "mão torta"), (True, "ok"), (False, "cor"), (False, "borda"), (False, "pose"), (True, "ok")):
            s = ship.record_gate(s, "art-inspect", HEAD, ok, note)
        self.assertEqual(s["gates"], [{"name": "art-inspect", "sha": HEAD, "ok": True, "note": "ok", "failed": 4,
                                       "past_fails": ["cor", "borda", "pose"]}])
        clean = ship.record_gate(self.state(), "art-inspect", HEAD, True, None)
        self.assertNotIn("failed", clean["gates"][0])

    def test_not_checked_is_neither_pass_nor_failure(self):
        s = ship.record_gate(self.state(), "art-inspect", HEAD, False, "cor")
        s = ship.record_gate(s, "art-inspect", HEAD, False, "cena não abre aqui", unchecked=True)
        g = self.pending(CFG, s, ["game/assets/hp.png"])
        self.assertEqual((g[0]["why"], g[0]["note"]), ("not checked", "cena não abre aqui"))
        self.assertEqual((s["gates"][0]["failed"], s["gates"][0]["past_fails"]), (1, ["cor"]))
        s = ship.record_gate(s, "art-inspect", HEAD, True, None)
        self.assertEqual((s["gates"][0]["failed"], s["gates"][0]["past_fails"]), (1, ["cor"]))
        self.assertNotIn("unchecked", s["gates"][0])

    def test_kept_gate_names_what_changed_outside(self):
        def kept(state, tree=HEAD, between=lambda _old, _new: ["a.gd", "b.gd", "c.gd", "d.gd"], files="f" * 40):
            return ship.kept_gates(CFG, state, ["game/assets/hp.png"], tree, lambda _t, _p: files, between)

        s = ship.record_gate(self.state(), "art-inspect", "b" * 40, True, None, files="f" * 40)
        self.assertIn("changed after it: a.gd, b.gd, c.gd and 1 more.", kept(s)[0])
        gone = mock.Mock(side_effect=ship.git.GitError("bad object"))
        self.assertIn("changed after it. If one", kept(s, between=gone)[0])
        self.assertEqual(kept(s, tree="b" * 40), [])  # same code
        self.assertEqual(kept(s, files="e" * 40), [])  # pending, not kept
        self.assertEqual(kept(self.state()), [])


class BodyTest(unittest.TestCase):
    def test_closing_line(self):
        self.assertEqual(ship.closing_line("acme/game#12", "acme/game"), "Closes #12")
        self.assertEqual(ship.closing_line("acme/backlog#12", "acme/game"), "Closes acme/backlog#12")
        self.assertEqual(ship.closing_line("APP-12", "acme/game"), "Task: APP-12")
        self.assertEqual(ship.closing_line("APP-12", "acme/game", "http://x/APP-12"), "Task: [APP-12](http://x/APP-12)")
        self.assertEqual(ship.closing_line("APP-12", "acme/game", lang="pt-BR"), "Tarefa: APP-12")
        self.assertEqual(ship.closing_line("acme/game#12", "acme/game", lang="pt-BR"), "Closes #12")

    def test_compose_replaces_old_section(self):
        body = ship.compose("## Problema\nx", "<!-- makeitso:pr -->\nold\n<!-- /makeitso:pr -->")
        body = ship.compose(body, "<!-- makeitso:pr -->\nnew\n<!-- /makeitso:pr -->")
        self.assertEqual(body, "## Problema\nx\n\n<!-- makeitso:pr -->\nnew\n<!-- /makeitso:pr -->\n")

    def section_args(self):
        s = task.new(f"{REPO}#12", "Barra", "medium")
        s = phases.record_verify(s, HEAD, True)
        s = phases.record_review(s, "b" * 40, "approved")
        s = task.add_finding(s, "null check", "major", None)
        s = task.add_bug(s, "barra some", "blocker")
        s = task.add_bug(s, "cor errada")
        s, _ = phases.enter(s, "ship", HEAD)
        gates = [{"name": "art-inspect", "role": "", "files": ["a", "b", "c", "d"], "why": "never ran"}]
        return s, HEAD, gates, REPO

    def test_section_in_english(self):
        text = ship.section(*self.section_args())
        self.assertIn("- Verify: green on this PR's code", text)
        self.assertIn("- Review: approved, but **on other code**", text)
        self.assertIn("- Open findings: 1. null check", text)
        self.assertIn("- Open bugs: 1. barra some (blocks); 2. cor errada", text)
        self.assertIn("- Gate **art-inspect** did not run (touches `a`, `b`, `c` and 1 more)", text)
        self.assertIn("- Skipped phases: intake → delivery", text)
        self.assertTrue(text.endswith("\n-->\n<!-- /makeitso:pr -->"))

    def test_section_shows_only_the_closing_line(self):
        s, head, gates, repo = self.section_args()
        s = task.add_finding(s, "a --> b --!> c", "minor", None)
        text = ship.section(s, head, gates, repo)
        visible = re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()
        self.assertEqual(visible, "Closes #12")
        self.assertIn("a - -> b - -> c", text)
        self.assertEqual(text.count("-->"), 3)

    def test_default_body_in_english(self):
        s = task.set_brief(task.new(f"{REPO}#12", "Barra", "low"), "Mostrar", ["a"], [])
        self.assertTrue(ship.default_body(s).startswith("## Goal\nMostrar\n\n## Done when"))
        self.assertTrue(ship.default_body(s, "pt-BR").startswith("## Objetivo\nMostrar\n\n## Pronto quando"))

    def test_section_in_portuguese(self):
        text = ship.section(*self.section_args(), lang="pt-BR")
        self.assertIn("- Verify: verde no código deste PR", text)
        self.assertIn("- Revisão: aprovada, mas **em outro código**", text)
        self.assertIn("- Achados abertos: 1. null check", text)
        self.assertIn("- Bugs abertos: 1. barra some (bloqueia); 2. cor errada", text)
        self.assertIn("- Portão **art-inspect** não rodou (mexe em `a`, `b`, `c` e mais 1)", text)
        self.assertIn("- Fases puladas: entrada → entrega", text)
        self.assertTrue(text.endswith("\n-->\n<!-- /makeitso:pr -->"))


class ShipCommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        isolate_home(self)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ["MAKEITSO_FORMAT"] = "json"
        self.gh = FakeGitHub()
        self.gh.add_issue(12, "Barra de vida")
        self.cfg = json.loads(json.dumps(CFG))
        self.cfg["language"] = "pt-BR"
        self.store = Store(self.root, self.gh.adapter(), self.cfg)
        self.prs = FakePRs()
        self.repo = FakeRepo(changed=["game/assets/hp.png"])
        self.cli("task", "start", "#12")

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args), store_factory=lambda _s: self.store, prs_factory=lambda: self.prs,
                        repo_factory=lambda _root: self.repo)
        return code, out.getvalue(), err.getvalue()

    def test_first_ship_opens_pr_with_whats_missing(self):
        self.cli("task", "brief", "--goal", "Mostrar a vida")
        self.store.save(approved(self.store.load()))
        self.cli("task", "design", "--approve")  # the command moves the phase
        code, out, _ = self.cli("ship", "--title", "feat: barra de vida")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["pr"], 100)
        self.assertTrue(report["created"])
        self.assertEqual(report["missing"], ["verify green on the pushed code", "review approved on the current code",
                                             "gate art-inspect (never ran)"])
        pr = self.prs.prs[100]
        self.assertEqual((pr["title"], pr["branch"], pr["base"]), ("feat: barra de vida", "feat/barra", "main"))
        self.assertTrue(pr["body"].startswith("## Objetivo\nMostrar a vida\n"))
        self.assertIn("- Verify: **não rodou**", pr["body"])
        self.assertEqual(self.repo.pushed, ["feat/barra"])
        state = self.store.load()
        self.assertEqual((state["phase"], state["task"]["branch"]), ("ship", "feat/barra"))
        self.assertEqual(state["skips"][0]["to"], "ship")
        self.assertIn("gates not passed on the current code: art-inspect", state["skips"][0]["missing"])
        self.assertEqual({k: state["pr"][k] for k in ("number", "base", "sha")},
                         {"number": 100, "base": "main", "sha": HEAD})
        self.assertIn("- Fases puladas: plano → entrega", pr["body"])

    def test_criteria_without_evidence(self):
        self.cli("task", "brief", "--goal", "g", "--criterion", "barra aparece", "--criterion", "controle físico")
        self.store.save(task.add_evidence(self.store.load(), 2, "unchecked", "sem controle aqui", HEAD))
        self.assertIn("criteria nobody saw working (makeitso task evidence): 1,2", json.loads(self.cli("ship")[1])["missing"])
        body = self.prs.prs[100]["body"]
        self.assertIn("- Critérios que ninguém viu funcionando: 1. barra aparece; 2. controle físico", body)
        self.assertIn("**Não conferido**: controle físico (sem controle aqui)", re.sub(r"<!--.*?-->", "", body, flags=re.S))

    def test_unsettled_open_item_is_missing(self):
        self.cli("task", "open", "add", "lento no iPhone antigo", "--kind", "weakness")
        self.assertIn("open items with no destination: 1. lento no iPhone antigo", json.loads(self.cli("ship")[1])["missing"])
        self.assertIn("- Conhecido e sem destino: 1. lento no iPhone antigo", self.prs.prs[100]["body"])
        self.cli("task", "open", "settle", "1", "--accepted")
        self.assertNotIn("open items", " ".join(json.loads(self.cli("ship")[1])["missing"]))

    def test_failed_pr_keeps_the_state(self):
        with mock.patch.object(self.prs, "create", side_effect=BacklogError("offline")):
            self.assertEqual(self.cli("ship")[0], 4)
        state = self.store.load()
        self.assertEqual((state["phase"], state["skips"]), ("intake", []))

    def test_second_ship_updates_and_keeps_agent_text(self):
        body = self.root / "pr.md"
        body.write_text("## Problema\nA vida não aparece.\n", encoding="utf-8")
        self.cli("ship", "--body-file", str(body))
        self.store.save(phases.record_verify(self.store.load(), HEAD, True))
        code, out, _ = self.cli("ship")
        report = json.loads(out)
        self.assertFalse(report["created"])
        text = self.prs.prs[100]["body"]
        self.assertTrue(text.startswith("## Problema\nA vida não aparece.\n\n<!-- makeitso:pr -->"))
        self.assertEqual(text.count("<!-- makeitso:pr -->"), 1)
        self.assertIn("- Verify: verde no código deste PR", text)
        self.assertEqual(self.prs.prs[100]["title"], "Barra de vida")

    def minimal(self, text=None):
        """Ship with ship.body minimal; returns the report and the PR body."""
        self.cfg["ship"] = {"body": "minimal"}
        args = []
        if text is not None:
            path = self.root / "pr.md"
            path.write_text(text, encoding="utf-8")
            args = ["--body-file", str(path)]
        return json.loads(self.cli("ship", *args)[1]), self.prs.prs[100]["body"]

    def test_minimal_default_body_is_the_goal(self):
        self.cli("task", "brief", "--goal", "Mostrar a vida\ndo jogador", "--criterion", "barra aparece")
        self.cli("task", "step", "add", "um")
        report, body = self.minimal()
        self.assertTrue(body.startswith("Mostrar a vida do jogador\n\n<!-- makeitso:pr -->"))
        self.assertNotIn("## ", body)
        self.assertIn("Closes #12", body)
        self.assertNotIn("ship.body", report.get("warning", ""))

    def test_minimal_warns_on_a_long_body(self):
        report, body = self.minimal("um\n\ndois\ntrês\n")
        self.assertTrue(body.startswith("um\n\ndois\ntrês\n"))  # sent as it is
        self.assertIn("ship.body is minimal: keep the body to 2 lines (it has 3)", report["warning"])
        self.assertNotIn("ship.body", self.minimal("um\n\ndois\n")[0].get("warning", ""))

    def test_minimal_ignores_the_status_section(self):
        _, body = self.minimal("um\ndois\n")
        self.assertNotIn("ship.body", self.minimal()[0].get("warning", ""))
        self.assertNotIn("ship.body", self.minimal(body)[0].get("warning", ""))

    def test_minimal_still_shows_what_nobody_checked(self):
        self.cli("task", "brief", "--goal", "g", "--criterion", "controle físico")
        self.store.save(task.add_evidence(self.store.load(), 1, "unchecked", "sem controle aqui", HEAD))
        self.assertIn("**Não conferido**: controle físico (sem controle aqui)",
                      re.sub(r"<!--.*?-->", "", self.minimal()[1], flags=re.S))

    def test_full_body_is_unchanged(self):
        self.cli("task", "brief", "--goal", "g", "--criterion", "a")
        self.cfg["ship"] = {"body": "full"}
        self.cli("ship")
        self.assertTrue(self.prs.prs[100]["body"].startswith("## Objetivo\ng\n\n## Pronto quando\n- a\n"))

    def test_ready_ship_has_nothing_missing(self):
        self.repo.changed = ["game/player.gd"]
        s = task.add_step(approved(task.set_brief(self.store.load(), "Mostrar a vida", [], [])), "um", [], None)
        s = phases.record_verify(task.mark_step(s, 1, True), HEAD, True)
        self.store.save(phases.record_review(s, HEAD, "approved"))
        report = json.loads(self.cli("ship")[1])
        self.assertEqual(report["missing"], [])
        self.assertEqual(self.store.load()["skips"], [])

    def test_ship_warns_about_a_design_without_approval(self):
        s = approved(task.set_brief(self.store.load(), "g", ["a"], []))
        s, _ = phases.enter(s, "review", HEAD)
        self.store.save(task.set_brief(s, "g", ["b"], []))
        self.assertIn("the design has no approval", json.loads(self.cli("ship")[1])["warning"])

    def test_fewer_tests_warn(self):
        s = phases.record_verify(self.store.load(), "b" * 40, True, tests=303)
        self.store.save(phases.record_verify(s, HEAD, True, tests=290))
        self.assertIn("290 tests, 303 before", json.loads(self.cli("ship")[1])["warning"])

    def test_dirty_tree_warns(self):
        self.repo._dirty = ["game/player.gd"]
        self.assertEqual(json.loads(self.cli("ship")[1])["warning"], "uncommitted changes are not in the PR")

    def test_ignore_dirty(self):
        self.cfg["ignore_dirty"] = ["**/*.import"]
        self.repo._dirty = ["game/assets/hp.png.import"]
        self.assertNotIn("warning", json.loads(self.cli("ship")[1]))
        self.repo._dirty.append("game/player.gd")
        self.assertIn("warning", json.loads(self.cli("ship")[1]))

    def test_new_pr_is_a_draft_assigned_to_the_author(self):
        report = json.loads(self.cli("ship")[1])
        self.assertEqual((report["draft"], report["assignee"]), (True, "luan"))
        self.assertEqual((self.prs.prs[100]["draft"], self.prs.prs[100]["assignees"]), (True, ["luan"]))

    def test_open_pr_keeps_draft_and_assignees(self):
        self.cli("ship")
        self.prs.prs[100].update(draft=False, assignees=["bia"])
        report = json.loads(self.cli("ship")[1])
        self.assertEqual((report["created"], report["draft"]), (False, False))
        self.assertNotIn("assignee", report)
        self.assertEqual(self.prs.prs[100]["assignees"], ["bia"])

    def test_config_turns_draft_and_assignee_off(self):
        self.cfg["ship"] = {"draft": False, "assign_author": False}
        report = json.loads(self.cli("ship")[1])
        self.assertFalse(report["draft"])
        self.assertNotIn("assignee", report)
        self.assertEqual(self.prs.prs[100]["assignees"], [])

    def test_repo_without_drafts_opens_ready_and_warns(self):
        self.prs.no_drafts = True
        code, out, _ = self.cli("ship")
        report = json.loads(out)
        self.assertEqual((code, report["draft"]), (0, False))
        self.assertIn("does not allow draft PRs", report["warning"])

    def test_failed_assignment_warns_and_keeps_the_pr(self):
        self.prs.login = None
        report = json.loads(self.cli("ship")[1])
        self.assertEqual(report["pr"], 100)
        self.assertIn("could not assign the PR", report["warning"])
        with mock.patch.object(self.prs, "assign_author", side_effect=BacklogError("gh api user: HTTP 403", 403)):
            self.cli("ship")  # open PR: no new assignment
        self.prs.prs.clear()
        with mock.patch.object(self.prs, "assign_author", side_effect=BacklogError("gh api user: HTTP 403", 403)):
            report = json.loads(self.cli("ship")[1])
        self.assertIn("could not assign the PR: gh api user: HTTP 403", report["warning"])
        self.assertEqual(self.store.load()["pr"]["number"], 100)

    def test_refuses_base_branch(self):
        self.repo._branch = "main"
        code, _, err = self.cli("ship")
        self.assertEqual(code, 2)
        self.assertIn("ship runs from the task branch", err)
        self.assertEqual(self.repo.pushed, [])

    def test_base_defaults_to_the_remote_default_branch(self):
        del self.cfg["base_branch"]
        self.cli("ship")
        self.assertEqual(self.prs.prs[100]["base"], "develop")
        self.repo._branch = "develop"
        self.assertIn("not develop", self.cli("ship")[2])

    def test_defect_of_the_user_reopens_the_gate(self):
        self.assertEqual(self.cli("task", "bug", "add", "sem som", "--by", "user")[0], 0)  # nothing passed yet
        code, _, err = self.cli("task", "bug", "add", "x", "--by", "user", "--gate", "art-inspect")
        self.assertEqual((code, "missed nothing" in err), (2, True))
        self.store.save(ship.record_gate(self.store.load(), "art-inspect", HEAD, True, "ok", files="f" * 40))
        code, _, err = self.cli("task", "bug", "add", "mão atravessa o corpo", "--by", "user")
        self.assertEqual((code, "gates passed before the user found this (art-inspect)" in err), (2, True))
        self.assertEqual(self.cli("task", "bug", "add", "outra coisa", "--by", "user", "--gate", "none")[0], 0)
        self.assertTrue(self.store.load()["gates"][0]["ok"])
        code, out, _ = self.cli("task", "bug", "add", "mão atravessa o corpo", "--by", "user", "--gate", "art-inspect")
        self.assertEqual((code, "gate art-inspect reopened" in out), (0, True))
        self.cli("task", "finding", "add", "pose dura", "--severity", "major", "--by", "user", "--gate", "art-inspect")
        state = self.store.load()
        gate = state["gates"][0]
        self.assertEqual((gate["ok"], gate["failed"], gate["files"], gate["note"]),
                         (False, 1, "f" * 40, "missed, found by the user: mão atravessa o corpo"))
        self.assertEqual([(b["by"], b.get("missed_by")) for b in state["bugs"]],
                         [("user", None), ("user", None), ("user", "art-inspect")])
        with mock.patch.object(ship.git, "tree_or_none", return_value=None):
            self.assertIn("achados pelo usuário: 4, passaram pelo portão art-inspect: 2", self.cli("status")[1])

    def test_gate_is_only_for_defects_of_the_user(self):
        self.assertEqual(self.cli("task", "bug", "add", "x", "--by", "gate", "--gate", "art-inspect")[0], 2)
        self.cli("task", "finding", "add", "y", "--severity", "minor", "--by", "reviewer")
        self.assertEqual(self.store.load()["findings"][0]["by"], "reviewer")

    def test_unchecked_gate_shows_on_the_page(self):
        self.store.save(ship.record_gate(self.store.load(), "art-inspect", HEAD, False, "controle <!--\nfísico",
                                         unchecked=True))
        report = json.loads(self.cli("ship")[1])
        self.assertIn("gate art-inspect (not checked: controle <!--\nfísico)", report["missing"])
        page = re.sub(r"<!--.*?-->", "", self.prs.prs[100]["body"], flags=re.S)
        self.assertIn("**Não conferido** (art-inspect): controle -- físico", page)

    def test_gate_kept_by_its_files(self):
        old = "b" * 40
        self.repo.hashes, self.repo.between = {HEAD: "f" * 40}, ["docs/x.md"]
        self.store.save(ship.record_gate(self.store.load(), "art-inspect", old, True, None, files="f" * 40))
        report = json.loads(self.cli("ship")[1])
        self.assertFalse([m for m in report["missing"] if "gate" in m])
        self.assertIn("docs/x.md", report["warning"])

    def test_gate_command(self):
        code, _, err = self.cli("task", "gate", "nope", "pass")
        self.assertEqual(code, 2)
        self.assertIn("gates: art-inspect", err)


class StackShipTest(unittest.TestCase):
    """A task split into two stacked PRs: feat/dados below, feat/ui on top."""
    TOP = "b" * 40
    cli = ShipCommandTest.cli

    def setUp(self):
        ShipCommandTest.setUp(self)
        self.repo._branch = "feat/ui"
        self.repo.changed = ["game/player.gd"]
        self.repo.trees = {"feat/dados": "c" * 40, "feat/ui": self.TOP}
        self.cli("task", "stack", "feat/dados", "feat/ui")

    def test_opens_each_pr_on_the_branch_below(self):
        self.cli("task", "step", "add", "Tabela de vida", "--branch", "feat/dados")
        self.cli("task", "step", "add", "Barra na tela", "--branch", "feat/ui")
        report = json.loads(self.cli("ship", "--title", "feat: barra de vida")[1])
        self.assertEqual(self.repo.pushed, ["feat/dados", "feat/ui"])
        low, top = self.prs.prs[100], self.prs.prs[101]
        self.assertEqual((low["branch"], low["base"], top["branch"], top["base"]),
                         ("feat/dados", "main", "feat/ui", "feat/dados"))
        self.assertEqual((low["title"], top["title"]), ("Barra de vida (1/2)", "feat: barra de vida (2/2)"))
        self.assertEqual([(e["branch"], e["pr"], e["base"]) for e in report["stack"]],
                         [("feat/dados", 100, "main"), ("feat/ui", 101, "feat/dados")])
        self.assertEqual((report["pr"], report["draft"]), (101, True))
        self.assertEqual((low["draft"], low["assignees"]), (True, ["luan"]))
        self.assertIn("Tarefa: #12\nStack 1/2: **#100** → #101", low["body"])
        self.assertNotIn("Closes", low["body"])
        self.assertIn("Closes #12\nStack 2/2: #100 → **#101**", top["body"])
        self.assertIn("- [ ] Tabela de vida", low["body"])
        self.assertNotIn("Barra na tela", low["body"])
        self.assertIn("valem na branch do topo, `feat/ui`", low["body"])
        state = self.store.load()
        self.assertEqual((state["pr"]["number"], state["pr"]["base"], state["pr"]["sha"], state["task"]["branch"]),
                         (101, "feat/dados", self.TOP, "feat/ui"))
        self.assertEqual(self.repo.diffs[-1], ("main", "feat/ui"))

    def test_verify_counts_on_the_top(self):
        self.store.save(phases.record_verify(self.store.load(), self.TOP, True, "feat/ui"))
        report = json.loads(self.cli("ship")[1])
        self.assertNotIn("verify green on the code of feat/ui, the top of the stack", report["missing"])
        self.assertIn("- Verify: verde no código do topo da stack", self.prs.prs[100]["body"])
        self.assertIn("- Verify: verde no código deste PR", self.prs.prs[101]["body"])
        self.store.save(phases.record_verify(self.store.load(), "d" * 40, True, "feat/dados"))
        report = json.loads(self.cli("ship")[1])
        self.assertIn("verify green on the code of feat/ui, the top of the stack", report["missing"])

    def test_ship_from_the_lower_branch_keeps_the_top_text(self):
        self.cli("ship")
        self.prs.prs[101]["body"] = "texto do topo\n\n" + self.prs.prs[101]["body"]
        self.prs.prs[101]["base"] = "main"  # opened by hand against the base
        self.repo._branch = "feat/dados"
        body = self.root / "pr.md"
        body.write_text("## Problema\nDados.\n", encoding="utf-8")
        report = json.loads(self.cli("ship", "--title", "feat: dados da vida", "--body-file", str(body))[1])
        self.assertEqual([e["created"] for e in report["stack"]], [False, False])
        low, top = self.prs.prs[100], self.prs.prs[101]
        self.assertTrue(low["body"].startswith("## Problema\nDados.\n\n<!-- makeitso:pr -->"))
        self.assertEqual(low["title"], "feat: dados da vida")
        self.assertTrue(top["body"].startswith("texto do topo\n\n<!-- makeitso:pr -->"))
        self.assertEqual(top["body"].count("<!-- makeitso:pr -->"), 1)
        self.assertEqual(top["base"], "feat/dados")
        self.assertEqual(self.store.load()["task"]["branch"], "feat/ui")

    def test_lower_branch_the_top_does_not_hold(self):
        self.store.save(phases.record_verify(self.store.load(), self.TOP, True, "feat/ui"))
        self.repo.behind = ["feat/dados"]
        report = json.loads(self.cli("ship")[1])
        self.assertIn("bring feat/dados into feat/ui (merge or rebase): verify and review on feat/ui do not cover it",
                      report["missing"])
        self.assertIn("- Verify: verde, mas **em outro código**", self.prs.prs[100]["body"])
        self.assertIn("- Verify: verde no código deste PR", self.prs.prs[101]["body"])

    def test_merged_lower_pr_leaves_the_stack(self):
        self.prs.merged = [{"number": 90, "url": "u90", "branch": "feat/dados", "base": "main", "body": ""}]
        report = json.loads(self.cli("ship")[1])
        self.assertEqual(self.repo.pushed, ["feat/ui"])
        self.assertEqual(list(self.prs.prs), [100])
        self.assertEqual(self.prs.prs[100]["base"], "main")
        self.assertEqual(report["stack"][0], {"branch": "feat/dados", "pr": 90, "url": "u90", "merged": True})
        self.assertIn("Closes #12\nStack 2/2: #90 → **#100**", self.prs.prs[100]["body"])
        self.repo._branch = "feat/dados"
        self.assertIn("was merged (#90): ship from feat/ui", self.cli("ship")[2])

    def test_refuses_a_fork(self):
        self.repo.origin = lambda: "alice/game"
        code, _, err = self.cli("ship")
        self.assertEqual(code, 2)
        self.assertIn("origin is a fork", err)
        self.assertEqual(self.repo.pushed, [])

    def test_refuses_a_branch_out_of_the_stack(self):
        self.repo._branch = "feat/outra"
        code, _, err = self.cli("ship")
        self.assertEqual(code, 2)
        self.assertIn("not in the task's stack", err)
        self.assertEqual(self.repo.pushed, [])

    def test_stack_commands(self):
        self.assertIn("is not in the stack", self.cli("task", "step", "add", "x", "--branch", "feat/zzz")[2])
        self.cli("task", "step", "add", "x", "--branch", "feat/dados")
        self.assertIn("steps still go in feat/dados", self.cli("task", "stack", "feat/a", "feat/b")[2])
        self.assertIn("at least 2", self.cli("task", "stack", "feat/a")[2])
        self.assertIn("twice", self.cli("task", "stack", "feat/a", "feat/a")[2])
        self.assertEqual(self.cli("task", "stack")[0], 2)
        self.cli("task", "step", "edit", "1", "--branch", "")
        self.assertEqual(self.cli("task", "stack", "--clear")[0], 0)
        state = self.store.load()
        self.assertNotIn("stack", state["task"])
        self.assertNotIn("branch", state["steps"][0])
        self.assertIn("has no stack", self.cli("task", "step", "edit", "1", "--branch", "feat/dados")[2])


class FeedbackTest(unittest.TestCase):
    def api(self, method, path, body):
        self.assertEqual((method, path), ("POST", "graphql"))
        human = {"login": "alice", "__typename": "User"}
        bot = {"login": "github-actions", "__typename": "Bot"}
        return {"data": {"repository": {"pullRequest": {
            "comments": {"nodes": [{"author": human, "body": "testei, ok ", "url": "u1"},
                                   {"author": {"login": "x[bot]", "__typename": "User"}, "body": "deploy", "url": "u2"}]},
            "reviews": {"nodes": [{"author": human, "state": "COMMENTED", "body": "", "url": "u3"},
                                  {"author": human, "state": "CHANGES_REQUESTED", "body": "", "url": "u4"}]},
            "reviewThreads": {"nodes": [
                {"isResolved": True, "isOutdated": False, "path": "a.gd", "line": 1,
                 "comments": {"nodes": [{"author": human, "body": "old", "url": "t1"}]}},
                {"isResolved": False, "isOutdated": False, "path": "b.gd", "line": 9,
                 "comments": {"nodes": [{"author": human, "body": "nome ruim", "url": "t2"},
                                        {"author": bot, "body": "lint", "url": "t3"}]}},
                {"isResolved": False, "isOutdated": False, "path": "c.gd", "line": 2,
                 "comments": {"nodes": [{"author": bot, "body": "lint", "url": "t4"}]}}]},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": [
                {"__typename": "CheckRun", "name": "test", "conclusion": "FAILURE", "detailsUrl": "c1"},
                {"__typename": "CheckRun", "name": "lint", "conclusion": "SUCCESS", "detailsUrl": "c2"},
                {"__typename": "StatusContext", "context": "ci/x", "state": "ERROR", "targetUrl": "c3"}]}}}}]},
        }}}}

    def test_filters_bots_resolved_and_empty(self):
        fb = forge.GitHubPRs(REPO, api=self.api).feedback(7)
        self.assertEqual(fb["comments"], [{"author": "alice", "body": "testei, ok", "url": "u1"}])
        self.assertEqual([r["url"] for r in fb["reviews"]], ["u4"])
        self.assertEqual(fb["threads"], [{"path": "b.gd", "line": 9, "outdated": False,
                                          "comments": [{"author": "alice", "body": "nome ruim"}], "url": "t2"}])
        self.assertEqual([c["name"] for c in fb["failed_checks"]], ["test", "ci/x"])
        self.assertNotIn("warning", fb)

    def test_long_pr_warns(self):
        def api(*_):
            data = self.api("POST", "graphql", None)
            pr = data["data"]["repository"]["pullRequest"]
            pr["comments"]["pageInfo"] = {"hasPreviousPage": True}
            pr["reviews"]["pageInfo"] = {"hasPreviousPage": False}
            pr["reviewThreads"]["pageInfo"] = {"hasNextPage": True}
            pr["reviewThreads"]["nodes"][1]["comments"]["pageInfo"] = {"hasNextPage": True}
            return data

        self.assertEqual(forge.GitHubPRs(REPO, api=api).feedback(7)["warning"],
                         "too long to read whole, missing some: comments, threads, comments of b.gd:9; "
                         "open the pull request for the rest")

    def test_query_asks_for_the_page_info_of_each_list(self):
        lists = forge.FEEDBACK_QUERY.count("nodes {")
        self.assertEqual(forge.FEEDBACK_QUERY.count("pageInfo {"), lists - 1)  # commits(last: 1) wants only one


    def test_null_fields(self):
        def feedback(answer):
            return forge.GitHubPRs(REPO, api=lambda *_: answer).feedback(7)

        for answer in (None, {"data": None}, {"data": {"repository": None}},
                       {"data": {"repository": {"pullRequest": None}}}):
            with self.subTest(answer), self.assertRaisesRegex(BacklogError, "#7 not found"):
                feedback(answer)
        empty = {"pr": 7, "failed_checks": [], "threads": [], "reviews": [], "comments": []}
        for pr in ({"comments": None, "reviews": None, "reviewThreads": None, "commits": None},
                   {"comments": {"nodes": None}, "reviews": {"nodes": [None]},
                    "reviewThreads": {"nodes": [{"isResolved": False, "comments": None}]},
                    "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": None}}}]}}):
            with self.subTest(pr):
                self.assertEqual(feedback({"data": {"repository": {"pullRequest": pr}}}), empty)


class PRsApiTest(unittest.TestCase):
    def test_find_create_update(self):
        calls = []

        def api(method, path, body):
            calls.append((method, path, body))
            if method == "GET":
                return []
            return {"number": 5, "html_url": "https://github.com/acme/game/pull/5", "body": body["body"], "title": "t"}

        prs = forge.GitHubPRs("acme/game", api=api)
        self.assertIsNone(prs.find("feat/x"))
        self.assertEqual(calls[0][1], "repos/acme/game/pulls?state=open&head=acme:feat/x")
        self.assertEqual(prs.create("t", "feat/x", "main", "b")["number"], 5)
        prs.update(5, "b2")
        self.assertEqual(calls[-1], ("PATCH", "repos/acme/game/pulls/5", {"body": "b2"}))
        prs.update(5, "b3", base="feat/a")
        self.assertEqual(calls[-1][2], {"body": "b3", "base": "feat/a"})

    def prs(self, origins=None):
        """GitHubPRs of acme/game; origins maps owner/name to its full_name on GitHub."""
        self.calls = []

        def api(method, path, body):
            self.calls.append((method, path, body))
            if method == "POST":
                return {"number": 5, "html_url": "u"}
            if "/pulls" in path:
                return []
            name = (origins or {}).get(path[len("repos/"):])
            if not name:
                raise BacklogError("Not Found", 404)
            return {"full_name": name}

        return forge.GitHubPRs("acme/game", api=api)

    def test_find_merged_and_fork(self):
        def api(method, path, body):
            if path.startswith("repos/alice/"):
                return {"full_name": "alice/game"}
            return [{"number": 3, "html_url": "u", "merged_at": None},
                    {"number": 4, "html_url": "u", "merged_at": "2026-01-01T00:00:00Z"}]

        prs = forge.GitHubPRs("acme/game", api=api)
        self.assertEqual(prs.find_merged("feat/x")["number"], 4)
        self.assertFalse(prs.is_fork("acme/game"))
        self.assertTrue(prs.is_fork("alice/game"))

    def test_draft_and_assign_author(self):
        calls = []

        def api(method, path, body):
            calls.append((method, path, body))
            if path == "user":
                return {"login": "luan"}
            if path.endswith("/assignees"):
                return {"assignees": [{"login": a} for a in body["assignees"] if a != "nobody"]}
            return {"number": 5, "html_url": "u", "draft": body.get("draft", False)}

        prs = forge.GitHubPRs("acme/game", api=api)
        self.assertTrue(prs.create("t", "feat/x", "main", "b", draft=True)["draft"])
        self.assertTrue(calls[-1][2]["draft"])
        self.assertEqual(prs.assign_author(5), "luan")
        self.assertEqual(calls[-1], ("POST", "repos/acme/game/issues/5/assignees", {"assignees": ["luan"]}))
        api_user = {"login": "nobody"}
        prs = forge.GitHubPRs("acme/game", api=lambda m, p, b: api_user if p == "user" else api(m, p, b))
        self.assertIsNone(prs.assign_author(5))

    def test_branch_is_url_encoded(self):
        self.prs().find("fix/a+b#1%&ção")
        self.assertEqual(self.calls[0][1],
                         "repos/acme/game/pulls?state=open&head=acme:fix/a%2Bb%231%25%26%C3%A7%C3%A3o")

    def test_fork(self):
        prs = self.prs({"alice/game": "alice/game"})
        prs.find("feat/x", "alice/game")
        self.assertEqual(self.calls[-1][1], "repos/acme/game/pulls?state=open&head=alice:feat/x")
        prs.create("t", "feat/x", "main", "b", "alice/game")
        self.assertEqual(self.calls[-1][1:], ("repos/acme/game/pulls", {
            "title": "t", "head": "alice:feat/x", "head_repo": "game", "base": "main", "body": "b"}))

    def test_origin_that_is_not_a_fork(self):
        for origin in (None, "Acme/Game", "old-acme/game", "elsewhere/mirror"):  # none, same, renamed, not on GitHub
            with self.subTest(origin):
                prs = self.prs({"old-acme/game": "acme/game"})
                prs.find("feat/x", origin)
                self.assertEqual(self.calls[-1][1], "repos/acme/game/pulls?state=open&head=acme:feat/x")
                prs.create("t", "feat/x", "main", "b", origin)
                self.assertEqual(self.calls[-1][2], {"title": "t", "head": "feat/x", "base": "main", "body": "b"})


if __name__ == "__main__":
    unittest.main()
