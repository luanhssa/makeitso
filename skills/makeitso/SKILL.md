---
name: makeitso
description: Runs a task from an issue to a pull request - questions the why, writes a brief and a plan, delegates the edits, verifies, reviews and ships. Use when the user gives an issue to do (number, URL or Jira key) or asks to continue the current task.
argument-hint: <#issue | URL | APP-123 | empty to continue>
---

# makeitso

Input: `$ARGUMENTS`. Empty: continue the current task (the session context says which); none either: ask which issue and stop.

You judge: question, decide, plan and review. Agents do the volume work. The state lives in the issue and is
changed only through the `makeitso` CLI; never keep your own state files. Talk to the user in their
language; keep agent prompts in short English.

## Rules

- Process in proportion to risk (`makeitso:triage`). No ceremony on a trivial task.
- Questions come before the code, in the design (`makeitso:brainstorm`). After its approval, ask only about a real surprise
  in the code: one round with `AskUserQuestion`, up to 4 questions, your recommendation first.
- Deterministic work never goes through a model: `makeitso verify`, `makeitso next`, `makeitso ship`.
- Agent prompts are minimal: paths, step ids and the request. Nothing from the conversation.
- Search and reading of large material go to `makeitso:explorer`; edits go to `makeitso:implementer`, except
  trivial ones (see `makeitso:triage`: one file plus its test, up to ~10 changed lines), which you make yourself.
- After fixing one part, look at what is next to it. A defect your fix caused is yours to fix now; never report it as
  a side effect.
- Never use `Explore` or `general-purpose` in this flow.
- The project's own rules (CLAUDE.md, AGENTS.md, files listed in `.claude/makeitso.json` under `roles`) win over
  this skill where they are stricter.

## Stop and ask the user

Even mid-phase, stop when:
- `makeitso verify` fails twice in a row;
- the user refuses the same item twice, or three tries in a row do not improve it (art, tuning, anything judged by eye
  or by trial). Count each try with
  `makeitso task attempt "<item>" --method "<how>" --result refused|same|better|accepted`; it warns at the limit.
  Then say the cause and change the method, or take 2 or 3 options side by side to the user. Never another touch-up of
  the same kind;
- the plan does not fit the real code and the way out changes architecture or scope;
- the change touches what `git revert` cannot undo (files outside git, accounts, external services, user data)
  or secrets;
- a project rule or design document must change for the task to close.

## Flow

The phases are free: `makeitso next` says which phase the evidence reaches and what the next one lacks. Move
with `makeitso task phase <phase>`; moving forward without the conditions records a skip, so do it only on
purpose.

1. **Start.** `makeitso issue show <ref> --body` (issue with body, parent, children, related). A question that asks for no code
   change: answer it with files cited and stop. Otherwise create or reuse the branch `<type>/<id>-<slug>` from
   the updated base (keep the current branch if it is already a work branch), then
   `makeitso task start <ref> --risk <risk>` with the risk from `makeitso:triage`. Say the risk and why in one
   line, and record the second look when a medium task needs one. Work already on the branch that you did not make: run `/makeitso:check` instead.
   **Jira** (`backlog.type` is `jira`): the script does not read Jira. Read the issue, its parent and subtasks
   with the Atlassian MCP instead of `makeitso issue show`, and pass `--title "<issue title>"` to `task start`. Do what its `next:` line says (move the issue) with the MCP.
2. **Brief and design** (medium and high risk). An approved design in the state (`makeitso show`): go on, and repeat no
   question. A task already past the plan goes on too. None: run `makeitso:brainstorm`, which records the brief and the design and asks for the approval. It covers
   what the brief needs: fill what the issue, the code and the docs answer; question the rest:
   why the task exists, how the user notices it worked, contradictions with related issues and current
   behavior, acceptance criteria that can be checked, out of scope. The brief is recorded with
   `makeitso task brief --goal "..." --criterion "..." --out "..."` (repeat `--criterion`/`--out`).
   A brief from `/makeitso:refine` is already in the state: ask only what is still open.
   A limitation you know of and leave behind, here or in any later phase: `makeitso task open add "..." --kind weakness`,
   never only a note in the chat. `makeitso next` warns until it has a destination.
3. **Plan.** Follow `makeitso:plan`. `visual` in the design is `image` or `video`: capture the "before" now, ahead of any
   edit.
4. **Implement.** Trivial: edit yourself, `makeitso verify <filter>`, `makeitso task step done <id>`. Otherwise
   call `makeitso:implementer` with the repo path, the branch, the step ids and only the notes the steps do
   not carry. When
   it returns: a deviation within the plan's intent is fine (`makeitso task step edit <id>`; a step
   no longer needed: `makeitso task step remove <id>`, never a false `done`); one that changes architecture or
   scope goes to the user; a failed check goes back to it with only the failing lines. An `undecided` step is a flaw of
   the plan: settle it, edit the step, record
   `makeitso task finding add "plan: step <id> left <what> open" --severity minor --by self` and resolve it.
5. **Verify.** `makeitso verify` with no filter. This is your independent proof.
6. **Look** (required on any risk when the change can be seen). Screens of an app or a site: `/makeitso:ui-inspect`;
   art and game scenes: `/makeitso:art-inspect`. Do it without being asked, even when no gate in the config covers
   the files; then suggest the gate to the user once. A gate that did not pass keeps `makeitso next` out of ship.
7. **Use it** (medium and high risk). Open the product, or run the command or the endpoint, and check each criterion of
   the brief the way its user would. Record what you saw:
   `makeitso task evidence <n> passed|failed|unchecked --note "<screen, output, log>"`, `<n>` as the brief lists them.
   What nobody notices from outside (a refactor, an internal rule) is proved by the test that covers it: name the test.
   What you could not open is `unchecked` with the reason, never `passed`; `ship` shows it on the PR. A failed one goes
   back to implement. With a `qa` gate in the config, run `/makeitso:qa`, which does this and more.
   Low risk: say in one line that it does not apply, or what you opened.
8. **Review.** Follow `makeitso:review`. At most 2 cycles of findings, then take it to the user. A fix that changes
   a screen goes back to 6 for that screen, and one that changes behavior to 7.
9. **Ship.** Write the PR body to a temporary file in the project language (`language` in the config, default English).
   `ship.body` is `minimal` in the config: a summary of up to 2 lines, nothing else. Otherwise, why the PR exists and what
   it brings, short:
   **Problem**, **What changed** (up to 5 lines), **How to validate** (3 to 6 lines); for `pt-BR`, **Problema**,
   **O que mudou**, **Como validar**; or the repo's PR template, and the language its rules ask for, if it has
   them. Never mention makeitso in the title or body: it is for agents only. Then
   `makeitso ship --title "<type>: <summary>" --body-file <file>`, with the title in the language the repo's rules
   ask for in PRs and commits (no rule: that of its last merged PRs); it pushes, adds the closing line and
   its status in a hidden HTML comment, and lists what is missing. A `next` in the report (Jira): do it with the Atlassian MCP. A missing gate: run the role skill its `role` names
   (`/makeitso:ui-inspect`, `/makeitso:art-inspect`, `/makeitso:qa`), which records it, or ask the user. Before `ship`, not after:
   with a visual gate missing or `unchecked`, ship only if the user agreed. An `unchecked` gate says what nobody checked:
   tell the user which items. Once they check them, record `pass` with that in the note.
   A task with a stack (`makeitso task stack`): run verify and review on the top branch; `ship` from any branch of
   the stack pushes them all and opens or updates each PR against the one below it. `--title` and `--body-file` go
   to the PR of the branch checked out; the report lists every PR under `stack`.
10. **Report** to the user, on any risk, in plain words they could pass on to someone who does not program, with the labels
   in their language: **Before**, **Now**, **Who notices** (nobody in use: say so, and why it was worth it), **How to see
   it**, **Proof**, **PR** (link). Tell what really happened, from the evidence, not what the design promised; when they
   differ, say it. Add what was not checked, if anything, and the images when the user asked for them. Once the PR is merged and fetched, the checkout
   leaves the task on its own; `makeitso task clear` does it by hand.

If the user reports a problem after delivery, ask one question about how they reproduced it before digging, and
record it with `makeitso task bug add "<steps; expected; actual>" --severity <severity> --by user --gate <name|none>`:
the gate that passed and missed it reopens.
PR comments: `/makeitso:feedback`.
