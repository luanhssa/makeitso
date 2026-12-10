---
name: review
description: Reviews the diff of a makeitso task against its brief and plan, records findings and the verdict for the current code. Use after a green makeitso verify, and again on the delta after fixes.
user-invocable: false
---

# Review

Starts only with `makeitso verify` green for the current code (`makeitso next` shows `review` reached).

## Your review

- `git diff --stat $(git merge-base origin/<base> HEAD)` first (with no remote, `git merge-base <base> HEAD`),
  then the diff file by file. Over ~400 lines, never read it all at once. Include new files from `git status --short`.
- Check against the brief (`makeitso show`): every acceptance criterion has a test or a written way to check it;
  nothing outside the steps changed (files, renames, extra "improvements"); no debug output left behind.
- Look for what was not foreseen and what was left out: error paths, empty and null values, callers of changed
  code.
- Apply the project's own definition of done: the file in `done` of `.claude/makeitso.json`, or the one its
  CLAUDE.md, AGENTS.md or a role file points to.
- Confirm in the code before reporting a bug. Do not report style with no effect.

## Independent review (high risk only)

Call `makeitso:reviewer` in parallel with your own review, passing the brief's content (goal, criteria, out of
scope) and the repo path. Never pass the plan or your reasoning: its independence is the point.

## Record

- Each finding: `makeitso task finding add "<problem. fix>" --severity blocker|major|minor --file <path>`.
- Blockers and majors become steps (`makeitso:plan`) and the task goes back to implement. Review only the delta
  next time. After 2 cycles, take what is left to the user.
- Minors you choose not to fix: say so in the PR body and resolve them with `makeitso task finding resolve <id>`.
- Verdict for the current code: `makeitso task review approved` or `makeitso task review changes`. A commit
  after the approval changes the code: review the delta and record the verdict again.
