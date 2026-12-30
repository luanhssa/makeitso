"""Skills and agents: valid frontmatter, and every CLI command or plugin name they cite exists."""
import argparse
import re
import unittest
from pathlib import Path

from makeitso import cli

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))
AGENTS = sorted((ROOT / "agents").glob("*.md"))
MODELS = {"sonnet", "opus", "haiku", "inherit"}
TOOLS = {"Read", "Edit", "Write", "Bash", "Grep", "Glob"}
COMMAND = re.compile(r"`(makeitso [^`]+)`")
PLUGIN_REF = re.compile(r"(?<![\w/.-])/?makeitso:([a-z-]+)")


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise AssertionError(f"{path.name}: no frontmatter")
    head, _, _ = text[4:].partition("\n---\n")
    fields = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            raise AssertionError(f"{path}: bad frontmatter line {line!r}")
        if ": " in value or value.startswith(("[", "{", "'", '"')):
            raise AssertionError(f"{path}: value would not parse as a plain YAML string: {line!r}")
        fields[key.strip()] = value.strip()
    return fields


def subparsers(parser: argparse.ArgumentParser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return None


def check_command(text: str):
    """Walk the subcommand words of `makeitso ...`; return the first unknown one, or None."""
    parser = cli._parser()
    for word in text.split()[1:]:
        choices = subparsers(parser)
        if choices is None or not re.fullmatch(r"[a-z][a-z-]*", word):
            return None
        if word not in choices:
            return word
        parser = choices[word]
    return None


def documents():
    return SKILLS + AGENTS


class FrontmatterTest(unittest.TestCase):
    def test_expected_files(self):
        self.assertEqual({p.parent.name for p in SKILLS},
                         {"makeitso", "brainstorm", "refine", "check", "feedback", "plan", "review", "triage",
                          "qa", "art", "art-inspect", "ui-inspect", "gd", "mkt"})
        self.assertEqual({p.stem for p in AGENTS}, {"explorer", "implementer", "reviewer", "inspector"})

    def test_skills(self):
        for path in SKILLS:
            with self.subTest(path.parent.name):
                fields = frontmatter(path)
                self.assertEqual(fields.get("name"), path.parent.name)
                self.assertGreater(len(fields.get("description", "")), 40)
                self.assertIn(fields.get("user-invocable", "true"), {"true", "false"})

    def test_agents(self):
        for path in AGENTS:
            with self.subTest(path.stem):
                fields = frontmatter(path)
                self.assertEqual(fields.get("name"), path.stem)
                self.assertGreater(len(fields.get("description", "")), 40)
                self.assertIn(fields.get("model"), MODELS)
                tools = {t.strip() for t in fields.get("tools", "").split(",")}
                self.assertTrue(tools <= TOOLS, tools - TOOLS)

    def test_read_only_agents_cannot_edit(self):
        for name in ("explorer", "reviewer", "inspector"):
            tools = frontmatter(ROOT / "agents" / f"{name}.md")["tools"]
            self.assertNotIn("Edit", tools)
            self.assertNotIn("Write", tools)


class ReferencesTest(unittest.TestCase):
    def test_cli_commands_exist(self):
        found = 0
        for path in documents():
            for text in COMMAND.findall(path.read_text(encoding="utf-8")):
                found += 1
                with self.subTest(file=path.relative_to(ROOT).as_posix(), command=text):
                    self.assertIsNone(check_command(text))
        self.assertGreater(found, 20)

    def test_unknown_command_is_caught(self):
        self.assertEqual(check_command("makeitso task step list"), "list")
        self.assertIsNone(check_command("makeitso task step add \"x\" --files a"))

    def test_merge_base_has_a_local_fallback(self):
        for path in documents():
            text = path.read_text(encoding="utf-8")
            if "git merge-base origin/<base>" in text:
                with self.subTest(path.relative_to(ROOT).as_posix()):
                    self.assertIn("`git merge-base <base> HEAD`", text)

    def test_issue_commands_mention_jira(self):
        for path in documents():
            text = path.read_text(encoding="utf-8")
            if re.search(r"gh issue (create|comment)", text):
                with self.subTest(path.relative_to(ROOT).as_posix()):
                    self.assertIn("Atlassian MCP", " ".join(text.split()))

    def test_no_fixed_chat_language(self):
        # The plugin is public: the chat follows the user, and what is published the project's language.
        for path in documents():
            with self.subTest(path.relative_to(ROOT).as_posix()):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)portuguese|english only|APROVAD|PRONTA|BLOQUEAD")

    def test_reviewer_and_review_skill_agree_on_the_verdict(self):
        rules = {}
        for name in ("agents/reviewer.md", "skills/review/SKILL.md"):
            text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
            found = re.search(r"`(?:VERDICT:|makeitso task review) changes` when there is at least one ([a-z ]+?)"
                              r"(?: still open)?,.*? else `(?:VERDICT:|makeitso task review) approved`", text)
            self.assertIsNotNone(found, name)
            rules[name] = found.group(1)
        self.assertEqual(set(rules.values()), {"blocker or major"}, rules)

    def test_the_flow_goes_through_the_design(self):
        read = lambda rel: (ROOT / rel).read_text(encoding="utf-8")
        self.assertIn("`makeitso task design --approve`", read("skills/brainstorm/SKILL.md"))
        for name in ("makeitso", "refine"):
            self.assertIn("makeitso:brainstorm", read(f"skills/{name}/SKILL.md"))
        self.assertIn("~10 changed lines", read("skills/triage/SKILL.md"))
        self.assertNotIn("~30 changed lines", read("skills/triage/SKILL.md") + read("skills/makeitso/SKILL.md"))

    def test_plugin_names_exist(self):
        names = {p.parent.name for p in SKILLS} | {p.stem for p in AGENTS}
        for path in documents():
            for name in PLUGIN_REF.findall(path.read_text(encoding="utf-8")):
                with self.subTest(file=path.relative_to(ROOT).as_posix(), ref=name):
                    self.assertIn(name, names)


if __name__ == "__main__":
    unittest.main()
