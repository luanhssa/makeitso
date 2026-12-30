import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from makeitso import __version__, hooks, phases, task, verify
from makeitso.store import Store
from tests.fake_github import FakeGitHub
from tests.home import isolate_home

ROOT = Path(__file__).resolve().parents[1]
TREE = "a" * 40
OTHER = "b" * 40
CONFIG = {"version": 1, "backlog": {"type": "github"}, "verify": {"command": "bash scripts/check.sh"}}


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = isolate_home(self)
        (self.root / ".git").mkdir()  # find_config stops at the repo root
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "makeitso.json").write_text(json.dumps(CONFIG), encoding="utf-8")
        self.gh = FakeGitHub()
        self.gh.add_issue(12, "Barra de vida")
        self.store = Store(self.root, self.gh.adapter())
        self.tree = self.base = TREE
        self.merged = False

    def start(self, risk="medium"):
        self.store.start("#12", risk)

    def change(self, fn):
        self.store.save(fn(self.store.load()))

    def hook(self, event, session="s1", **payload):
        self.gh.calls.clear()
        out = hooks.run(event, {"cwd": str(self.root), "session_id": session, **payload},
                        tree_fn=lambda _root: self.tree, base_fn=lambda _root: self.base,
                        merged_fn=lambda _root, _pr, _base: self.merged)
        self.assertEqual(self.gh.calls, [], "hooks must not touch the network")
        return out


class SessionStartTest(HookCase):
    def test_no_config_no_output(self):
        with tempfile.TemporaryDirectory() as other:
            (Path(other) / ".git").mkdir()
            self.assertIsNone(hooks.run("session-start", {"cwd": other}))

    def test_no_task(self):
        text = self.hook("session-start")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("no current task", text)
        self.assertIn("makeitso ship", text)

    def test_task_context(self):
        self.start()
        self.change(lambda s: task.add_step(s, "um", [], None))
        out = self.hook("session-start")["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "SessionStart")
        self.assertIn('task acme/game#12 "Barra de vida", phase intake, evidence reaches brief.',
                      out["additionalContext"])
        self.assertIn("Next phase: plan; missing: brief; design approved by the user.", out["additionalContext"])


class PostToolUseTest(HookCase):
    """Sessions that started above the repo get the context at their first Bash call inside it."""

    def test_context_once_per_session(self):
        self.start()
        out = self.hook("post-tool-use", tool_name="Bash")["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PostToolUse")
        self.assertIn('task acme/game#12 "Barra de vida"', out["additionalContext"])
        self.assertIsNone(self.hook("post-tool-use", tool_name="Bash"))
        self.assertIsNotNone(self.hook("post-tool-use", session="s2", tool_name="Bash"))

    def test_file_tools_from_a_folder_above_the_repo(self):
        self.start()
        file = {"file_path": str(self.root / "src" / "a.py")}
        with tempfile.TemporaryDirectory() as above:
            out = self.hook("post-tool-use", cwd=above, tool_name="Read", tool_input=file)
            text = out["hookSpecificOutput"]["additionalContext"]
            self.assertIn(f"makeitso works in {self.root.resolve().as_posix()};", text)
            self.assertIn("task acme/game#12", text)
            self.assertIsNone(self.hook("post-tool-use", cwd=above, tool_name="Edit", tool_input=file))
            self.assertIsNone(self.hook("post-tool-use", "s2", cwd=above, tool_name="Read",
                                        tool_input={"file_path": str(Path(above) / "x")}))
            # A session inside another repo that only reads a file of this one.
            (Path(above) / ".git").mkdir()
            self.assertIsNone(self.hook("post-tool-use", "s3", cwd=above, tool_name="Read", tool_input=file))

    def test_silent_after_session_start(self):
        self.hook("session-start")
        self.assertIsNone(self.hook("post-tool-use", tool_name="Bash"))

    def test_marks_are_pruned(self):
        for i in range(hooks.KEEP_MARKS + 3):
            self.hook("post-tool-use", session=f"s{i}", tool_name="Bash")
        self.assertEqual(len(list((self.home / "sessions").iterdir())), hooks.KEEP_MARKS)

    def test_odd_session_id_is_not_a_path(self):
        self.assertIsNotNone(self.hook("post-tool-use", session="../x", tool_name="Bash"))
        self.assertFalse((self.home / "sessions").exists())


class StopTest(HookCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.change(lambda s: task.add_step(task.add_step(s, "um", [], None), "dois", [], None))
        self.change(lambda s: phases.enter(s, "implement", TREE)[0])

    def test_nothing_to_say(self):
        self.assertIsNone(self.hook("stop"))

    def test_open_steps_once_per_session(self):
        self.change(lambda s: task.mark_step(s, 1, True))
        out = self.hook("stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn("steps 2 are still open", out["reason"])
        self.assertIn("never ran", out["reason"])
        self.assertIsNone(self.hook("stop"))                 # same situation: released
        self.assertIsNotNone(self.hook("stop", session="s2"))  # another session hears it once

    def test_stop_hook_active_releases(self):
        self.change(lambda s: task.mark_step(s, 1, True))
        self.assertIsNone(self.hook("stop", stop_hook_active=True))

    def test_stale_verify(self):
        self.change(lambda s: phases.record_verify(task.mark_step(task.mark_step(s, 1, True), 2, True), TREE, True))
        self.assertIsNone(self.hook("stop"))
        self.tree = OTHER
        self.assertIn("code changed after the last", self.hook("stop")["reason"])
        self.assertIsNone(self.hook("stop"))
        self.change(lambda s: phases.record_verify(s, OTHER, True))
        self.tree = "c" * 40
        self.assertIsNotNone(self.hook("stop"))  # new verify, new edit: new reminder

    def test_red_verify_once(self):
        self.change(lambda s: phases.record_verify(task.mark_step(task.mark_step(s, 1, True), 2, True), TREE, False))
        self.assertIn("failed on this code", self.hook("stop")["reason"])
        self.assertIsNone(self.hook("stop"))
        self.change(lambda s: phases.record_verify(s, TREE, False))  # failed again on the same code
        self.assertIsNone(self.hook("stop"))
        self.tree = OTHER
        self.assertIn("code changed after the last", self.hook("stop")["reason"])
        self.change(lambda s: phases.record_verify(s, OTHER, False))
        self.assertIn("failed on this code", self.hook("stop")["reason"])

    def test_no_git_no_verify_reminders(self):
        self.change(lambda s: task.mark_step(task.mark_step(s, 1, True), 2, True))
        self.tree = None
        self.assertIsNone(self.hook("stop"))


class StopGateTest(HookCase):
    def test_open_gate_once_per_code(self):
        self.start("low")
        self.change(lambda s: phases.record_review(phases.record_verify(s, TREE, True), TREE, "approved"))
        with mock.patch.object(hooks, "_open_gates", return_value=["visual"]):
            self.assertIn("gates not passed on this code: visual", self.hook("stop")["reason"])
            self.assertIsNone(self.hook("stop"))
            self.assertIn("missing: gates not passed on the current code: visual",
                          self.hook("session-start")["hookSpecificOutput"]["additionalContext"])


class StopLowRiskTest(HookCase):
    """Low risk with no steps: the phase does not say that work started, the code does."""

    def test_changed_code_without_verify(self):
        self.start("low")
        self.assertIsNone(self.hook("stop"))  # nothing changed yet
        self.tree = OTHER
        self.assertIn("`makeitso verify` never ran", self.hook("stop")["reason"])
        self.assertIsNone(self.hook("stop"))
        self.change(lambda s: phases.record_verify(s, OTHER, True))
        self.assertIsNone(self.hook("stop", session="s2"))

    def test_unknown_base_is_silent(self):
        self.start("low")
        self.tree, self.base = OTHER, None
        self.assertIsNone(self.hook("stop"))

    def test_other_risks_are_still_planning(self):
        self.start("medium")
        self.tree = OTHER
        self.assertIsNone(self.hook("stop"))


class DeliveredTest(HookCase):
    """The pull request of the current task was merged."""

    def setUp(self):
        super().setUp()
        self.start("low")
        self.branch("feat/barra")
        self.change(self.shipped)
        self.merged = True

    def shipped(self, s, number=7):
        s = phases.record_review(phases.record_verify(s, TREE, True), TREE, "approved")
        s = phases.enter(s, "ship", TREE)[0]

        def fn(st):
            st["task"]["branch"] = "feat/barra"
            st["pr"] = {"number": number, "base": "main", "sha": TREE, "at": task.now()}
        return task.change(s, fn)

    def branch(self, name):
        (self.root / ".git" / "HEAD").write_text(f"ref: refs/heads/{name}\n", encoding="utf-8")

    def forget(self):
        path = self.store.task_dir() / "delivered.json"
        if path.exists():
            path.unlink()

    def text(self, session="s1"):
        return self.hook("session-start", session)["hookSpecificOutput"]["additionalContext"]

    def test_open_pr_keeps_the_task(self):
        self.merged = False
        self.assertIn("task acme/game#12", self.text())
        self.assertNotIn("merged", self.text())

    def test_detaches_on_the_delivered_branch_and_on_the_base(self):
        for name in ("feat/barra", "main"):
            with self.subTest(name):
                self.store.start("#12", None)
                self.forget()
                self.branch(name)
                text = self.text()
                self.assertIn("pull request #7 of acme/game#12 was merged", text)
                self.assertIn("`makeitso task start acme/game#12`", text)
                self.assertIsNone(self.store.cached())
                self.assertIn("no current task in this repo", self.text())

    def test_other_events(self):
        self.assertIn("was merged", self.hook("post-tool-use", tool_name="Bash")["hookSpecificOutput"]["additionalContext"])
        self.store.start("#12", None)
        self.forget()
        self.assertIsNone(self.hook("stop", "s2"))
        self.assertIsNone(self.store.cached())

    def test_task_started_again_stays(self):
        self.text()
        self.store.start("#12", None)
        text = self.text("s2")
        self.assertIn("task acme/game#12", text)
        self.assertIn("run `makeitso task clear`", text)
        self.change(lambda s: self.shipped(s, 8))  # delivered again, by another pull request
        self.assertIn("pull request #8 of acme/game#12 was merged", self.text("s3"))

    def kept(self):
        text = self.text()
        self.assertIn("Pull request #7 of this task was merged. If nothing is left", text)
        self.assertIsNotNone(self.store.cached())

    def test_another_branch_is_kept(self):
        self.branch("feat/barra-2")
        self.kept()

    def test_code_after_the_delivery_is_kept(self):
        self.tree = OTHER
        self.kept()

    def test_open_step_is_kept(self):
        self.change(lambda s: task.add_step(s, "dois", [], None))
        self.kept()

    def test_going_back_is_kept(self):
        self.change(lambda s: phases.enter(s, "implement", TREE)[0])
        self.kept()

    def test_unsent_change_is_kept(self):
        self.gh.down = True
        with contextlib.redirect_stderr(io.StringIO()):
            self.change(lambda s: task.set_risk(s, "medium"))
        self.kept()


class PreToolUseTest(HookCase):
    def bash(self, command, **kw):
        return self.hook("pre-tool-use", tool_name="Bash", tool_input={"command": command}, **kw)

    def test_gh_pr_create_denied_once(self):
        self.start()
        out = self.bash('git push && gh pr create --title "x"')["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("makeitso ship", out["permissionDecisionReason"])
        self.assertIn("makeitso task stack", out["permissionDecisionReason"])
        self.assertIsNone(self.bash('gh pr create --title "x"'))

    def test_other_commands_pass(self):
        self.start()
        for cmd in ("gh pr view 3", "git status", "ghx pr create"):
            with self.subTest(cmd):
                self.assertIsNone(self.bash(cmd))
        self.assertIsNone(self.hook("pre-tool-use", tool_name="Edit", tool_input={}))

    def test_what_counts_as_opening_a_pr(self):
        for cmd in ("gh pr create", "git push && gh pr create --fill", "git push; gh  pr  create", "cd x\ngh pr create",
                    "url=$(gh pr create --fill)", 'url="$(gh pr create --title "x")"', "GH_TOKEN=x gh pr create",
                    "gh pr \\\n  create", "if true; then gh pr create; fi", "(gh pr create)",
                    "cat > b.md <<'EOF'\ntext\nEOF\ngh pr create --body-file b.md",
                    "cat <<EOF | gh pr create -F -\ntext\nEOF"):
            with self.subTest(cmd):
                self.assertEqual(hooks.pr_actions(cmd), {"create"})
                self.assertEqual(hooks.pr_actions(cmd.replace("create", "merge")), {"merge"})
        for cmd in ("echo gh pr create", 'echo "gh pr create"', "git commit -m 'docs: gh pr create'",
                    'git commit -m "say when\ngh pr create runs"', "grep -rn 'gh pr create' .", "# gh pr create",
                    "git commit -F - <<'EOF'\nfix\n\ngh pr create is turned back\nEOF",
                    'git commit -m "$(cat <<\'EOF\'\ngh pr create\nEOF\n)"', "gh pr created", "gh pr view"):
            with self.subTest(cmd):
                self.assertEqual(hooks.pr_actions(cmd), set())
                self.assertEqual(hooks.pr_actions(cmd.replace("create", "merge")), set())

    def test_gh_pr_merge_denied_once(self):
        self.start()
        out = self.bash("gh pr merge 7 --squash")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("gh pr checks", out["permissionDecisionReason"])
        self.assertNotIn("Gates", out["permissionDecisionReason"])
        self.assertIsNone(self.bash("gh pr merge 7 --squash"))
        self.assertIsNotNone(self.bash("gh pr merge 8", session="s2"))

    def test_gh_pr_merge_names_the_open_gates(self):
        self.start()
        with mock.patch("makeitso.ship.open_gates", return_value=["visual", "qa"]):
            out = self.bash("gh pr merge 7")["hookSpecificOutput"]
        self.assertIn("not passed on this code: visual, qa.", out["permissionDecisionReason"])

    def test_gh_pr_merge_without_a_task(self):
        # Often run from the main clone, where no task is current.
        self.assertIsNotNone(self.bash("gh pr merge 7"))
        self.assertIsNone(self.bash("gh pr merge 7"))

    def test_create_and_merge_in_one_command(self):
        self.start()
        reason = self.bash("gh pr create --fill && gh pr merge")["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("makeitso ship", reason)
        self.assertIn("gh pr checks", reason)

    def test_no_task_no_create_reminder(self):
        self.assertIsNone(self.bash("gh pr create"))


class HookCommandTest(unittest.TestCase):
    """The real entry point: always exit 0, JSON or nothing on stdout."""

    def run_hook(self, event, stdin, cwd):
        return subprocess.run([sys.executable, "-I", str(ROOT / "src" / "run.py"), "hook", event],
                              input=stdin, capture_output=True, text=True, cwd=cwd)

    def test_no_config_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            out = self.run_hook("stop", json.dumps({"cwd": tmp}), tmp)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))

    def test_bad_input_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = self.run_hook("session-start", "not json", tmp)
        self.assertEqual((out.returncode, out.stdout), (0, ""))


class PluginHooksFileTest(unittest.TestCase):
    def test_events_match_cli(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        names = {"SessionStart": "session-start", "Stop": "stop", "PreToolUse": "pre-tool-use",
                 "PostToolUse": "post-tool-use"}
        self.assertEqual(set(data["hooks"]), set(names))
        for event, groups in data["hooks"].items():
            hook = groups[0]["hooks"][0]
            self.assertEqual(hook["command"], f'"${{CLAUDE_PLUGIN_ROOT}}/bin/makeitso-hook" {names[event]}')
            # The script is bash. Without this, Windows with no Git Bash would hand the line to PowerShell.
            self.assertEqual(hook["shell"], "bash")
        self.assertEqual(data["hooks"]["PostToolUse"][0]["matcher"], "Bash|Read|Edit|Write")


def _bash():
    if os.name == "nt":
        return verify._git_bash()
    return shutil.which("bash")


@unittest.skipUnless(_bash(), "bash not found")
class GateTest(unittest.TestCase):
    """bin/makeitso-hook skips Python when there is nothing to do."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        isolate_home(self)
        (self.root / ".git").mkdir()
        (self.root / "sub").mkdir()

    def gate(self, event, payload, cwd, python=None, **extra):
        env = dict(os.environ, MAKEITSO_PYTHON=python or sys.executable, **extra)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([_bash(), str(ROOT / "bin" / "makeitso-hook"), event], input=text,
                              capture_output=True, text=True, encoding="utf-8", cwd=str(cwd), env=env)

    def opt_in(self):
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "makeitso.json").write_text(json.dumps(CONFIG), encoding="utf-8")

    def test_no_config(self):
        out = self.gate("session-start", {}, self.root / "sub")
        self.assertEqual((out.returncode, out.stdout), (0, ""))

    def test_config_found_from_subfolder(self):
        self.opt_in()
        out = self.gate("session-start", {"cwd": str(self.root / "sub")}, self.root / "sub")
        self.assertEqual(out.returncode, 0)
        self.assertIn("no current task", json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_without_path_conversion(self):
        self.opt_in()
        out = self.gate("session-start", {"cwd": str(self.root)}, self.root, MSYS_NO_PATHCONV="1")
        self.assertIn("no current task", out.stdout)

    def test_cwd_from_payload(self):
        # The session started above the repo; the payload says where it is now.
        self.opt_in()
        with tempfile.TemporaryDirectory() as above:
            out = self.gate("session-start", {"cwd": str(self.root / "sub")}, above)
        self.assertIn("no current task", json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_worktree_uses_main_clone_config(self):
        self.opt_in()
        gitdir = self.root / ".git" / "worktrees" / "wt"
        gitdir.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as wt:
            (Path(wt) / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")
            out = self.gate("session-start", {"cwd": wt}, wt)
            self.assertIn("no current task", out.stdout)
            (Path(wt) / ".git").write_text("gitdir: /elsewhere/.git/worktrees/wt\n", encoding="utf-8")
            self.assertEqual(self.gate("session-start", {"cwd": wt}, wt).stdout, "")

    def test_outside_any_repo_ends(self):
        # No .git up to the filesystem or drive root (C: on Windows) must not loop forever.
        with tempfile.TemporaryDirectory() as outside:
            out = subprocess.run([_bash(), str(ROOT / "bin" / "makeitso-hook"), "session-start"],
                                 input=json.dumps({"cwd": outside}), capture_output=True, text=True,
                                 cwd=outside, timeout=20)
        self.assertEqual((out.returncode, out.stdout), (0, ""))

    def test_missing_cwd_falls_back_to_pwd(self):
        self.opt_in()
        out = self.gate("session-start", {"cwd": str(self.root / "gone")}, self.root / "sub")
        self.assertIn("no current task", out.stdout)

    def test_post_tool_use_skips_python_once_marked(self):
        self.opt_in()
        payload = {"cwd": str(self.root), "session_id": "s1", "tool_name": "Bash"}
        self.assertIn("PostToolUse", self.gate("post-tool-use", payload, self.root).stdout)
        # A fake python that leaves a trace proves the gate did not start Python again.
        trace = self.root / "trace"
        fake = self.root / "fakepy"
        script = ["#!/usr/bin/env bash", f"touch '{trace.as_posix()}'", "exit 1", ""]
        fake.write_bytes("\n".join(script).encode("utf-8"))  # no CRLF on Windows
        fake.chmod(0o755)
        out = self.gate("post-tool-use", payload, self.root, python=fake.as_posix())
        self.assertEqual((out.returncode, out.stdout), (0, ""))
        self.assertFalse(trace.exists())

    def test_same_keys_in_the_tool_input(self):
        self.opt_in()
        with tempfile.TemporaryDirectory() as other:
            tool = {"tool_input": {"cwd": other, "session_id": "s9", "command": '"cwd": "/tmp"'}}
            inside = {"session_id": "s1", "cwd": str(self.root), **tool}
            self.assertIn("PostToolUse", self.gate("post-tool-use", inside, other).stdout)
            outside = {"session_id": "s2", "cwd": other, "tool_input": {"cwd": str(self.root)}}
            self.assertEqual(self.gate("post-tool-use", outside, other).stdout, "")

    def test_file_tools_from_a_folder_above_the_repo(self):
        self.opt_in()
        file = {"file_path": str(self.root / "sub" / "new" / "a.py"), "content": 'x "file_path": "/tmp/x"'}
        with tempfile.TemporaryDirectory() as above:
            payload = {"session_id": "s1", "cwd": above, "tool_name": "Write", "tool_input": file}
            self.assertIn("makeitso works in", self.gate("post-tool-use", payload, above).stdout)
            self.assertEqual(self.gate("post-tool-use", payload, above).stdout, "")  # once
            payload["session_id"] = "s2"
            self.assertEqual(self.gate("stop", payload, above).stdout, "")
            (Path(above) / ".git").mkdir()  # the session is in another repo
            self.assertEqual(self.gate("post-tool-use", payload, above).stdout, "")

    def test_cwd_with_accents(self):
        self.opt_in()
        sub = self.root / "ação"
        sub.mkdir()
        with tempfile.TemporaryDirectory() as above:
            payload = {"cwd": str(sub)}
            for raw in (json.dumps(payload, ensure_ascii=False), json.dumps(payload)):
                with self.subTest(raw):
                    out = self.gate("session-start", raw, above)
                    self.assertIn("no current task", out.stdout)

    def test_pr_create_with_escaped_space(self):
        self.opt_in()
        gh = FakeGitHub()
        gh.add_issue(12, "Barra de vida")
        Store(self.root, gh.adapter()).start("#12", "low")
        for i, command in enumerate(("gh pr create", "gh pr\tcreate", "gh\npr\ncreate")):
            with self.subTest(command):
                payload = {"cwd": str(self.root), "session_id": f"s{i}", "tool_name": "Bash",
                           "tool_input": {"command": command}}
                self.assertIn("makeitso ship", self.gate("pre-tool-use", payload, self.root).stdout)

    def test_pre_tool_use_filter(self):
        self.opt_in()
        payload = {"cwd": str(self.root), "tool_name": "Bash", "tool_input": {"command": "git status"}}
        self.assertEqual(self.gate("pre-tool-use", payload, self.root).stdout, "")
        payload["tool_input"]["command"] = "gh pr merge 7"
        self.assertIn("gh pr checks", self.gate("pre-tool-use", payload, self.root).stdout)


class ShimTest(unittest.TestCase):
    """MAKEITSO_PYTHON: a path with spaces, or a command with arguments."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "my python (x86)"
        self.folder.mkdir()

    def version(self, argv, python, **extra):
        out = subprocess.run([*argv, "--version"], capture_output=True, text=True,
                             env=dict(os.environ, MAKEITSO_PYTHON=python, **extra))
        self.assertEqual((out.returncode, out.stdout.strip()), (0, f"makeitso {__version__}"), out.stderr)

    @unittest.skipUnless(_bash(), "bash not found")
    def test_bash(self):
        shim = [_bash(), str(ROOT / "bin" / "makeitso")]
        script = self.folder / "py"
        script.write_bytes(f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n'.encode("utf-8"))
        script.chmod(0o755)
        self.version(shim, script.as_posix())
        if " " not in sys.executable:
            self.version(shim, f"{Path(sys.executable).as_posix()} -B")

    @unittest.skipUnless(_bash(), "bash not found")
    def test_bash_without_path_conversion(self):
        # Git Bash turns /c/... into C:/... for Windows programs, unless this variable is set.
        self.version([_bash(), str(ROOT / "bin" / "makeitso")], Path(sys.executable).as_posix(), MSYS_NO_PATHCONV="1")

    @unittest.skipIf(os.name == "nt", "fakes a Windows Python")
    @unittest.skipUnless(_bash(), "bash not found")
    def test_bash_converts_only_for_windows_python(self):
        tools = self.folder / "tools"
        tools.mkdir()
        fakes = {"cygpath": 'echo "C:$2"', "nt": '[ "$1" = -c ] && printf nt || echo "$2"',
                 "posix": '[ "$1" = -c ] && printf posix || echo "$2"'}
        for name, body in fakes.items():
            (tools / name).write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
            (tools / name).chmod(0o755)
        run_py = f"{ROOT.as_posix()}/src/run.py"
        for name, want in (("nt", "C:" + run_py), ("posix", run_py)):
            with self.subTest(name):
                env = dict(os.environ, MAKEITSO_PYTHON=str(tools / name), PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
                out = subprocess.run([_bash(), str(ROOT / "bin" / "makeitso")], capture_output=True, text=True, env=env)
                self.assertEqual(out.stdout.strip(), want, out.stderr)

    @unittest.skipUnless(os.name == "nt", "cmd shim")
    def test_cmd(self):
        shim = [str(ROOT / "bin" / "makeitso.cmd")]
        script = self.folder / "py.cmd"
        script.write_text(f'@"{sys.executable}" %*\n', encoding="utf-8")
        self.version(shim, str(script))
        self.version(shim, f'"{script}"')
        if " " not in sys.executable:
            self.version(shim, f"{sys.executable} -B")


if __name__ == "__main__":
    unittest.main()
