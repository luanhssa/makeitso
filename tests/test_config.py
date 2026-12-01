import copy
import json
import tempfile
import unittest
from pathlib import Path

from makeitso import config

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = json.loads((ROOT / "examples" / "makeitso.json").read_text(encoding="utf-8"))


class RepoCase(unittest.TestCase):
    """A temp repo with .git, the example's files and a config to write."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".git").mkdir()
        (self.root / ".claude").mkdir()
        for rel in ("scripts/check.sh", "docs/roles/qa.md"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text("", encoding="utf-8")
        self.path = self.root / ".claude" / "makeitso.json"

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return config.check(self.path)[1]

    def cfg(self, **changes):
        data = copy.deepcopy(EXAMPLE)
        data.update(changes)
        return data


class CheckTest(RepoCase):
    def test_example_is_valid(self):
        self.assertEqual(self.write(EXAMPLE), [])

    def test_minimal(self):
        data = {"version": 1, "backlog": {"type": "github"}, "verify": {"command": "make test"}}
        self.assertEqual(self.write(data), [])

    def test_bom_is_accepted(self):
        self.path.write_text(json.dumps(EXAMPLE), encoding="utf-8-sig")
        self.assertEqual(config.check(self.path)[1], [])

    def test_invalid_json_reports_position(self):
        self.path.write_text('{\n  "version": 1\n  "backlog": {}\n}', encoding="utf-8")
        data, errors = config.check(self.path)
        self.assertIsNone(data)
        self.assertRegex(errors[0], r"^invalid JSON at line [23], column \d+: ")

    def test_missing_file(self):
        data, errors = config.check(self.root / "nope.json")
        self.assertIsNone(data)
        self.assertTrue(errors[0].startswith("cannot read"))

    def test_typo_gets_hint(self):
        data = self.cfg()
        data["gate"] = data.pop("gates")
        self.assertEqual(self.write(data), ["$.gate: unknown key (did you mean 'gates'?)"])

    def test_wrong_version(self):
        self.assertEqual(self.write(self.cfg(version=2)), ["$.version: must be 1"])

    def test_jira_needs_site_and_project(self):
        errors = self.write(self.cfg(backlog={"type": "jira", "site": "acme.atlassian.net"}))
        self.assertEqual(errors, ["$.backlog: jira needs 'project'"])
        good = {"type": "jira", "site": "acme.atlassian.net", "project": "APP"}
        self.assertEqual(self.write(self.cfg(backlog=good)), [])

    def test_jira_transitions(self):
        good = {"type": "jira", "site": "acme.atlassian.net", "project": "APP",
                "transitions": {"start": "In Progress", "ship": "In Review"}}
        self.assertEqual(self.write(self.cfg(backlog=good)), [])
        bad = dict(good, transitions={"done": "Done"})
        self.assertEqual(len(self.write(self.cfg(backlog=bad))), 1)
        self.assertIn("done", self.write(self.cfg(backlog=bad))[0])

    def test_jira_fields_on_github(self):
        errors = self.write(self.cfg(backlog={"type": "github", "project": "APP"}))
        self.assertEqual(errors, ["$.backlog: 'site', 'project' and 'transitions' are only for jira"])

    def test_duplicate_gate(self):
        gate = {"name": "art", "paths": ["a/**"]}
        self.assertEqual(self.write(self.cfg(gates=[gate, gate])), ["$.gates: duplicate gate 'art'"])

    def test_verify_script_must_exist(self):
        errors = self.write(self.cfg(verify={"command": "bash scripts/missing.sh --quick"}))
        self.assertEqual(errors, ["$.verify.command: file not found: scripts/missing.sh"])

    def test_verify_plain_command_is_not_checked(self):
        self.assertEqual(self.write(self.cfg(verify={"command": "npm test"})), [])

    def test_role_file_must_exist(self):
        errors = self.write(self.cfg(roles={"gd": "docs/roles/gd.md"}))
        self.assertEqual(errors, ["$.roles.gd: file not found: docs/roles/gd.md"])

    def test_done_file_must_exist(self):
        self.assertEqual(self.write(self.cfg(done="docs/roles/qa.md")), [])
        self.assertEqual(self.write(self.cfg(done="docs/pronto.md")), ["$.done: file not found: docs/pronto.md"])

    def test_unknown_role(self):
        errors = self.write(self.cfg(roles={"dev": "docs/roles/qa.md"}))
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("$.roles.dev: unknown key"))


class FindTest(RepoCase):
    def test_found_from_subfolder(self):
        self.write(EXAMPLE)
        sub = self.root / "a" / "b"
        sub.mkdir(parents=True)
        self.assertEqual(config.find_config(sub), self.path.resolve())

    def test_stops_at_repo_root(self):
        inner = self.root / "inner"
        (inner / ".git").mkdir(parents=True)
        self.write(EXAMPLE)
        self.assertIsNone(config.find_config(inner))

    def test_none_without_config(self):
        self.assertIsNone(config.find_config(self.root))


if __name__ == "__main__":
    unittest.main()
