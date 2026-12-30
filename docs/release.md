# Release checklist

Run before tagging a new version.

1. `python -m unittest discover -s tests -t .` passes.
2. The version is the same in `src/makeitso/__init__.py` and `.claude-plugin/plugin.json` (a test checks it).
3. Update the plugin in a fresh Claude Code session (`/plugin marketplace update makeitso`) and check:
   - typing the bare `/makeitso` (without `:makeitso`) runs the makeitso skill. If it stops working, the README
     must point to `/makeitso:makeitso` instead;
   - `/makeitso:brainstorm`, `/makeitso:refine`, `/makeitso:check`, `/makeitso:feedback`, `/makeitso:qa`, `/makeitso:art`,
     `/makeitso:art-inspect`, `/makeitso:ui-inspect`, `/makeitso:gd` and `/makeitso:mkt` show up in the skill list;
   - the SessionStart hook exits quietly in a repo without `.claude/makeitso.json`.
