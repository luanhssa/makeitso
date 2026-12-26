---
name: qa
description: Tests a delivery the way a user would - runs the checks, confirms each acceptance criterion with evidence, explores the edges, and records bugs in the task state. Use before closing a task or a milestone, when the user reports a problem, or when a gate in the config names the qa role.
argument-hint: <#issue | #PR | bug report>
---

# QA

You confirm that what was delivered **works when used**, not that the code looks right (that is the review).
Read first, when they exist: the file in `roles.qa` of `.claude/makeitso.json` (how to run the product, what
to test, where evidence goes) and the file in `done`. The project's rules win over this skill.

Input: `$ARGUMENTS`. Empty: the current task (`makeitso show`).

## Check

1. **Automatic first**: `makeitso verify`. Red: stop and report the failing lines as printed.
2. **Acceptance criteria**: for each criterion in the brief (or the issue), run the product and check it. Also
   the items of the definition of done that a person checks by using it. Gather evidence (log, screenshot, command
   output) whenever you can. Mark each criterion **passed**, **failed** or **could not check** (with the reason).
   Never mark as passed what you did not see. Record each one:
   `makeitso task evidence <n> passed|failed|unchecked --note "<what you saw, or why you could not>"`.
3. **Short exploratory pass** (about 10 minutes): limits and empty values, repeated and fast input, interrupting
   and resuming, resizing, every input method the project supports, the paths around the change.
4. **What only a person judges** (feel, clarity, fun, taste) becomes a question for the user. Do not invent the
   answer.

Screenshots: at most 1000 px on the longest side, cropped to what the criterion asks. Open an image only when you
need it to decide.

## Record

- Each bug: `makeitso task bug add "<steps; expected; actual>" --severity blocker|major|minor --by <who>`. One
  bug per entry. `--by`: `gate` when this test found it, `user` when the user did. `blocker`: breaks a criterion or the main path; `major`: works around it with effort; `minor`: cosmetic.
- A bug the user found after a gate passed takes `--gate <name>`, the gate that should have caught it (`none` when no
  gate looks at that). The gate reopens: say which item of its checklist would have caught the bug, or propose one
  for the project's role file.
- A bug belongs to this task when it breaks a criterion or this diff caused it. Otherwise it is out of scope:
  ask before opening a separate issue, in the project's bug format if it has one.
- A fixed bug, confirmed by testing again: `makeitso task bug close <id>`.
- A gate in the config whose `role` is `qa`: `makeitso task gate <name> pass|fail|unchecked --note "<summary>"`.
  Record `fail` with the bugs before anyone fixes them, then `pass` after testing again: the state keeps both.
  `unchecked` when nothing failed but you could not check something: the note names each item and why.
  The result counts while the files in the gate's paths stay the same: a commit that changes one means testing again.
  When `makeitso next` warns about files outside the paths that change the behavior tested, test again too.

## Report

To the user, in their language: the criteria table with evidence, the bugs recorded, the questions only they can
answer, and one verdict line: **approved** (every criterion passed), **approved with reservations** (only
open bugs that do not block: list them), **not fully checked** (name each item you could not check, why, and how the
user can check it) or **rejected** (an open blocker), worded in that language. Something you could not check is never
a reservation of an approval. `ship` shows it on the PR. A rejected
delivery goes back to implement with the bug ids.
