# Roadmap

## Principle

Prevent mistakes made by forgetting, without locking the agent in. The plugin reminds at the right moments
(session start, session end, before a pull request) and keeps the task state where any machine can read it.
Nothing blocks.

## Design

- **State**: one `task.json` per task (phase, plan steps, last verify and review with the code they ran on,
  findings, bugs, gates), kept in a hidden block of an issue comment. The visible part lists the steps. A local
  copy is only a cache; the script writes to the issue only when something changes, and refuses to overwrite a
  comment that changed since it was read.
- **Phases** are free: the phase the evidence reaches is computed, moving forward without the conditions
  records a skip, and going back is always free.
- **Hooks only remind**: SessionStart gives the current task and next step, Stop warns once about edits after
  the last verify or an unfinished phase, PreToolUse points `gh pr create` to `makeitso ship`.
- **`ship`** opens the pull request even when something is missing, and says what is missing in the body.
- **Skills** hold only judgment; deterministic work stays in the script. Agents: `explorer`, `implementer`,
  `reviewer`.
- **Output** for agents is TOON by default, JSON with `--format json`.

## Done

1. Plugin skeleton, config schema, CI.
2. Task state in an issue comment (GitHub), `task` subcommands, issue with parent, children and related.
3. `show` and TOON.
4. Phases, `next`, `verify` and `status`.
5. Reminder hooks.
6. `ship`, `pr feedback` and gates.
7. Technical flow: skills and agents.

## Next

- Role skills (`qa`, `art`, `art-inspect`, `gd`, `mkt`) that record bugs and gates; what is specific to a project
  stays in project files listed under `roles` in the config.
- Jira adapter: `APP-123` keys, configurable transitions, state comment, link in the PR title.
- Measure on real tasks: token use against the previous flow, TOON against JSON, and whether reminders are enough
  without locks.

## Open questions

- The short `/makeitso`: Claude Code documents that a plugin skill also answers to its bare name when nothing
  else uses it, but the skill list shows only `makeitso:makeitso`. Still to confirm by typing it.
- The cost of the hooks' quick exit in every session of a machine that has the plugin installed.
