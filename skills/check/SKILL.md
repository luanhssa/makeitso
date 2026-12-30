---
name: check
description: Entry point of the makeitso flow for work already in progress - diagnoses a branch or PR started outside the flow, questions what is undefined and, on the user's yes, records the state so /makeitso continues from the right phase. Use when a branch already has commits or changes the flow did not make.
argument-hint: <#issue | PR number or URL | empty for the current branch>
---

# Check

Input: `$ARGUMENTS`; empty means the current branch. You implement nothing. Find out where the work is, what is
still undefined and which phase it enters. Talk to the user in their language.

Until step 5 nothing changes: no code, commit, branch, issue, PR or task state. Never discard code (`reset`,
`checkout --`, `stash`, deleting files) without a yes for that action.

## 1. Gather by command

- Target: the current branch (on the base branch with no local change there is no work in progress: say so and
  stop) or the PR given (`gh pr view <n>`; adopting needs its branch checked out here).
- Already in the flow: `makeitso next` shows a current task for this same issue. Say its phase and the way forward
  (`/makeitso`, or `/makeitso:feedback` when the PR has comments) and stop.
- State: `git log --oneline $(git merge-base origin/<base> HEAD)..HEAD`, `git status --short`,
  `git diff --stat $(git merge-base origin/<base> HEAD)` (with no remote, `git merge-base <base> HEAD`), and `makeitso issue show <ref> --body` when there is an issue
  (from the argument, the branch name or the PR's closing line). Jira backlog: read the issue with the Atlassian
  MCP instead, and pass `--title "<issue title>"` to `makeitso task start`.
- `makeitso verify` is not recorded without a task; run the project's check command directly and keep only the
  summary and failures.

## 2. Rebuild the intent

Compare what the task asks (issue, PR, commits) with what the code does. A diff up to ~300 lines: read it
yourself, file by file. Larger: `makeitso:explorer` in summary mode with the diff command and the request.

Build **Done** (with files), **Missing**, **Extra** (what the diff does that nobody asked for) and **Undefined**
(what neither the issue nor the code answers).

## 3. Question (one round)

Only what is Undefined and changes the verdict or the implementation: one `AskUserQuestion` call, up to 4
questions, your recommendation first. Nothing undefined: skip.

## 4. Verdict

Risk and size by `makeitso:triage` (size counts only what is missing). Show in up to 15 lines: Done, Missing,
Extra, what is still undefined, the check result and one entry point:

- badly defined, and that changes what to build: brief; the existing code is a draft;
- defined but incomplete: plan, only with what is missing and the Extra to remove;
- complete, with the check passing: review of the whole diff;
- open PR with pending comments: `/makeitso:feedback`, without recording state;
- not worth adopting (experiment, cancelled task): say why and stop.

## 5. Adopt (only on a yes)

Ask whether to bring the task into the flow. On a yes: `makeitso task start <ref> --risk <risk>`, the brief with
`makeitso task brief ...` for medium and high risk, the steps that are missing with `makeitso task step add`, what
is still undefined with `makeitso task open add`, and
the entry phase with `makeitso task phase <phase>` (the skip it records, of the brief or the design, is expected here).
Work that is badly defined goes to `/makeitso:brainstorm` instead of skipping the design. Do not rename the
branch or touch commits. Then say the next command: `/makeitso` (skill `makeitso:makeitso` when you run it yourself).

Without a yes, record nothing.
