---
name: plan
description: Writes the plan of a makeitso task as small vertical steps in the task state, each with its files and check, so an agent can run it without making decisions. Use after the brief, or when review findings or accepted PR comments add work.
user-invocable: false
---

# Plan

Read the brief, the design and the current state with `makeitso show`. The design already settled the approach: follow it.
The real code does not allow it, or a decision shows up that it does not cover: small and technical, decide and give the
reason in one line; one that changes the design goes back to the user (`makeitso:brainstorm`).

On any risk, when the issue claims current behavior ("as already happens in X", "works in the other menus"),
confirm it in the code before writing the steps. False: the steps add what is missing, and you say so to the user.

The task sends or changes an event, a message or an API field: before the steps, find who consumes it, by its exact
name (how: "Follow it to the consumer" in `makeitso:review`). No consumer: ask the user before planning on top of it.

Settle every item under `open` in the state (assumptions, questions, known weaknesses): a step deals with it
(`makeitso task open settle <id> --step <step>`), you put it to the user (`--asked`) or it stays as it is on purpose
(`--accepted`, and say why to the user). A weakness you find while planning goes in with `makeitso task open add`.

## Steps

Each step is recorded with
`makeitso task step add "<what to do>" --files <path,path> --check <verify filter>`:

- Nothing left to decide: expected behavior, files, the example to imitate, edge cases and check. Whoever runs it is a
  smaller model that stops at an open decision.
- Small and vertical: it leaves the project working, fits one commit and has its own check.
- The title says exactly what changes, in short sentences in the project language (`language` in the config,
  default English): it shows in the issue comment and the PR. Name signatures and the file to imitate when there is
  one.
- `--files`: the exact files the step touches. A file not listed is out of the step.
- `--check`: the filter for `makeitso verify` that proves the step. Tests come in the same step as the code.
- A change of text or a number: one step per item, with the current text and the new one.

### Split into stacked PRs

When the project asks for small PRs (one per layer, for example), record the split before the steps:
`makeitso task stack <bottom branch> <next branch>...`, bottom first. Each step then takes `--branch <branch>`.
Implement from the bottom up, each step committed on its branch, and bring every change up to the branches above
(merge or rebase) before verify. Verify, review and gates run on the top branch, which holds the whole stack;
`makeitso ship` opens or updates every PR, each against the branch below it.

Low risk: one or two steps are enough. Steps that need more than a title (a long before/after, a tricky
signature) carry that detail in the implementer prompt, not in a file.

Work added later (review findings, accepted PR comments) becomes new steps the same way, and the task goes
back with `makeitso task phase implement`.

## Before moving on

`makeitso next` must show `implement` as reached. The user approved the design, so the plan needs no approval of its own,
unless it departs from the design.
