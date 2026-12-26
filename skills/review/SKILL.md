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
- Check against the brief (`makeitso show`): every acceptance criterion has a test or a written way to check it, and
  evidence that holds (`evidence` in the state: what was seen, not "works");
  nothing outside the steps changed (files, renames, extra "improvements"); no debug output left behind.
- Look for what was not foreseen and what was left out: error paths, empty and null values, callers of changed
  code.
- Follow what crosses a boundary (below) to who receives it.
- Apply the project's own definition of done: the file in `done` of `.claude/makeitso.json`, or the one its
  CLAUDE.md, AGENTS.md or a role file points to.
- Confirm in the code before reporting a bug. Do not report style with no effect.

## Follow it to the consumer

For everything the diff sends, publishes or changes the shape of (topic or queue message, analytics event, push,
webhook, API field, job, feature flag), find who receives it, not only who sends it:

- Search the exact name (topic, event, route, field) in this repo and in the others you can read: the clones beside it,
  the infra and contract repos, `gh search code`. The name in the config of each environment counts too.
- Read the consumer: it listens to that name, in that environment, and accepts that payload (fields, types, required
  ones, version). Compare with what the diff really sends.
- Cite it as repo and `file:line`. A producer's own test, a mock or a document does not prove there is a consumer.
- No consumer found: record a finding (`major`; `blocker` when a criterion depends on it) and ask the user who
  consumes it. Not being able to read the other repo is also a finding, never an assumption.
- The other way too: a new consumer needs someone who really sends that name.

## Independent review (high risk, and medium with a second look)

Call `makeitso:reviewer` in parallel with your own review, passing the brief's content (goal, criteria, out of
scope) and the repo path. Never pass the plan or your reasoning: its independence is the point.

Medium with `second_look` in the state: start the prompt with `Short review:` and the rule or behavior at stake, in
neutral words, without saying what you think is right. High risk: the full review.

Record the verdict with `--independent` when the reviewer took part. Without it, `makeitso next` and `ship` warn. The
fixes that follow need only your own review of the delta.

## Record

- Each finding: `makeitso task finding add "<problem. fix>" --severity blocker|major|minor --file <path>
  --by self|reviewer`.
- Blockers and majors become steps (`makeitso:plan`) and the task goes back to implement. Review only the delta
  next time. After 2 cycles, take what is left to the user.
- Minors you choose not to fix: say so in the PR body and resolve them with `makeitso task finding resolve <id>`.
- Verdict for the current code: `makeitso task review changes` when there is at least one blocker or major still
  open, yours or the reviewer's, else `makeitso task review approved`. Record `changes` before fixing, even
  when you fix it yourself right away: an approval alone hides what the review caught. A commit after the approval changes the
  code: review the delta and record the verdict again.
