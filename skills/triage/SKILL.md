---
name: triage
description: Classifies incoming work for the makeitso flow - the risk and size of a task, a PR comment, or a bug report - so the process stays proportional. Use when starting or adopting a task, and when sorting PR feedback or bugs found while testing.
user-invocable: false
---

# Triage

Say each verdict in one line with the reason. The user can correct it; record the change with
`makeitso task risk <low|medium|high>`.

## Task risk (sets the process)

- **low**: text, a number, an asset, configuration; no new logic. No brief, minimal plan, your own review.
- **medium**: a contained bug or change, no architecture decision. Short brief, plan, your own review.
- **high**: new behavior across more than one system, a change to a shared base, persisted user data, or an
  architecture decision. Full brief, plan approved by the user, and an independent review by
  `makeitso:reviewer`.

When in doubt between two levels, pick the higher one.

## Task size (sets who edits)

- **trivial**: up to 2 files where one is the test of the other, up to ~30 changed lines, no new file outside
  tests. You edit it yourself.
- **small** or **large**: `makeitso:implementer`, with steps in the state. Size counts only what is left to do.

## PR comment or review thread

Check each one against the code and the brief before classifying:

- **real bug**: the code is wrong, with evidence. Accept it without asking.
- **valid improvement**: clear and within scope.
- **preference**: style with no effect.
- **missing context**: answered by something the reviewer did not know (a brief decision, a project rule).
- **out of scope**: valid, but not for this PR; becomes a separate issue.

## Bug found while testing

Record it with `makeitso task bug add "<steps; expected; actual>" --severity blocker|major|minor --by <who>` (`self`,
`reviewer`, `gate` or `user`; for the user's, see `--gate` in `makeitso:qa`). It belongs to this task when it breaks an
acceptance criterion or was caused by this diff; otherwise it is out of scope and becomes a separate issue (ask
before creating it).
