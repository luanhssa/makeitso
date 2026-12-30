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
- **Jira**: the script never calls Jira. The state stays in the local copy only, and the agent reads issues,
  moves them (`transitions` in the config) and comments the PR link through the Atlassian MCP.
- **Phases** are free: the phase the evidence reaches is computed, moving forward without the conditions
  records a skip, and going back is always free.
- **Hooks only remind**, with one exception: they detach a checkout from a task whose pull request was merged. SessionStart gives the current task and next step, Stop warns once about edits after
  the last verify or an unfinished phase, PreToolUse points `gh pr create` to `makeitso ship` and
  asks for the checks before `gh pr merge`.
- **`ship`** opens the pull request even when something is missing, and says what is missing in the body.
- **Skills** hold only judgment; deterministic work stays in the script. Agents: `explorer`, `implementer`,
  `reviewer`, `inspector`.
- **Output** for agents is TOON by default, JSON with `--format json`.

## Done

1. Plugin skeleton, config schema, CI.
2. Task state in an issue comment (GitHub), `task` subcommands, issue with parent, children and related.
3. `show` and TOON.
4. Phases, `next`, `verify` and `status`.
5. Reminder hooks.
6. `ship`, `pr feedback` and gates.
7. Technical flow: skills and agents.
8. Role skills `qa` (records bugs), `art` and `art-inspect` (record gates); what is specific to a project stays
   in the files listed under `roles` in the config.
9. Role skills `gd` (design document and backlog) and `mkt` (store page and launch), in the same format.
10. Jira backlog: `APP-123` keys, state kept locally, configurable transitions done by the agent through the
    Atlassian MCP, issue link in the PR body.

11. Measured on real tasks: a small one takes about 30 model calls from the issue to the pull request, and most of
    the tokens are the session's starting context, not the plugin. TOON is 18% to 37% smaller than JSON in `show`,
    `next` and `issue show`, but that is under 1% of a session, so it stays the default without being a big saving.
12. Hook cost in a folder without the config: about 30 ms per call on Windows, half of it starting bash.
13. Visual gate for apps and sites (`ui-inspect`); an open gate keeps the evidence out of the ship phase.
14. A merged pull request detaches its checkout from the task, read from the local git history.
15. Independent visual inspector, measured on 16 sheets drawn by `evals/inspector` (10 with a planted defect, 6 good). One
    run each: Opus refused 10 of 10 and named the right frame in all, and refused none of the good ones, for about 4
    cents and 11 seconds a sheet. Sonnet also found 10 of 10, for 2 cents, and refused 1 good sheet. The figures are
    simple and the defects clear, so real art should do worse.
16. A design the user approves before the plan of a medium or high risk task: what is there today, what gets better, who
    notices, how to see it and the proof. A change to it or to the brief takes the approval back.

## Next

- Run a high-risk task to the end, with the `reviewer` agent.

## Open questions

- Are reminders enough without locks?
