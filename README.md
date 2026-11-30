# makeitso

A Claude Code plugin that takes a task from an issue to a merged pull request. A script holds the state
and the rules; hooks remind the agent at the right moments; skills are left for the parts that need judgment.

> Status: early. This is the plugin skeleton. The plan, in Portuguese, is in [docs/plano.md](docs/plano.md).

## What it will do

- `/makeitso <issue>` runs a task through phases (intake, brief, plan, implement, verify, review, ship),
  with the phase order set by the task's risk.
- `/makeitso:refine`, `/makeitso:check` and `/makeitso:feedback` refine an issue, check a task's state and
  handle pull request comments.
- The `makeitso` script keeps the task state in a comment on the issue, so any machine can pick the task up,
  and validates every write.
- Hooks remind instead of block: the current task and next step when a session starts, a note when a session
  ends with edits after the last check, and a nudge to use `makeitso ship` instead of `gh pr create`.
- Backlogs: GitHub Issues and Jira, set per project.

## Install

```
/plugin marketplace add luanhssa/makeitso
/plugin install makeitso@makeitso
```

Needs Python 3.9 or newer as `python3`, `python` or `py -3`. Set `MAKEITSO_PYTHON` to pick another one.

## Project config

Each repo opts in with `.claude/makeitso.json`. Without it, the plugin does nothing in that repo.

```json
{
  "$schema": "https://raw.githubusercontent.com/luanhssa/makeitso/main/schema/config.schema.json",
  "version": 1,
  "backlog": { "type": "github" },
  "verify": { "command": "bash scripts/check.sh" }
}
```

Full example: [examples/makeitso.json](examples/makeitso.json). Schema: [schema/config.schema.json](schema/config.schema.json).

```
makeitso config check
```

## Output format

`makeitso show` and `makeitso issue show` print [TOON](https://github.com/toon-format/toon) by default: the same
data as JSON in fewer tokens for the agent. Use `--format json`, or set `MAKEITSO_FORMAT=json` to change the default.

## Develop

```
python -m unittest discover -s tests -t .
```

Python standard library only. CI runs on Ubuntu, Windows and macOS with Python 3.9 and the latest.

## License

MIT
