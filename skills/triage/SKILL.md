---
name: triage
description: Classifies incoming work for the makeitso flow - the risk and size of a task, a PR comment, or a bug report - so the process stays proportional. Use when starting or adopting a task, and when sorting PR feedback or bugs found while testing.
user-invocable: false
---

# Triage

Say each verdict in one line with the reason. The user can correct it; record the change with
`makeitso task risk <low|medium|high>`.

## Task risk (sets the process)

- **low**: text, a number, configuration, an asset the user already approved put in its place; no new logic. No brief, minimal plan, your own review.
- **medium**: a contained bug or change, a new or redone asset, no architecture decision. Brief, approved design (`makeitso:brainstorm`), plan,
  your own review, plus a second look when it needs one (below).
- **high**: new behavior across more than one system, a change to a shared base, persisted user data, or an
  architecture decision. Brief, approved design (`makeitso:brainstorm`), plan, and an independent review by
  `makeitso:reviewer`.

When in doubt between two levels, pick the higher one.

### Second look (medium only)

Risk has two sides: how much a mistake costs, and how likely nobody notices it. The levels above weigh the first. A
medium task also gets a short independent review when one of these is true, however small the diff:

- **Central rule**: it changes a rule other parts depend on (where a shot leaves from, how a price is rounded, who may
  see a record, the order of events).
- **Silent mistake**: if it were wrong, no test, screen or error would show it soon: a wrong value that still looks
  right, a case that is rare or only happens up close, late or at the limit.

Record it with `makeitso task risk medium --second-look "<the rule, or how it would go unnoticed>"`. If neither is true,
do not ask for one: a contained fix with a test that fails without it, a screen the inspection opens, a new asset
(the inspection has its own independent eye). Examples: the point a projectile leaves from moved a few pixels, second
look (near targets may be missed and nothing fails); a button with the wrong label, none.

## Task size (sets who edits)

- **trivial**: one file plus its test, up to ~10 changed lines, no new file outside tests. You edit it yourself.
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
