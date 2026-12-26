---
name: feedback
description: Handles the comments on an open pull request of the makeitso flow - classifies each with evidence, asks the user which changes make sense, implements the accepted ones and answers the reviewers. Use when a PR has review comments, open threads or failed checks.
argument-hint: <PR number or URL | empty for the current branch's PR>
---

# Feedback

Input: `$ARGUMENTS`; empty means the current branch's PR. No PR: say so and stop. Talk to the user in their
language; answer reviewers in the PR's language.

## 1. Gather by command

`makeitso pr feedback [n]` lists human comments, open threads and failed checks, already without bots and
resolved threads. A `warning` in it: the PR is too long to read whole, so open what it names with `gh`. `makeitso show` gives the brief and steps when the task is in the flow; when it is not,
consider `/makeitso:check` first.

## 2. Classify

Each item by `makeitso:triage`, checked against the code and the brief. A failed check: read only its failing
lines.

## 3. Decide with the user (one round)

Real bugs with clear evidence: accept them yourself and list them. The rest: one `AskUserQuestion` call, one
question per comment (group them past 4), your recommendation first: accept, refuse with the reason, or a
separate issue.

## 4. Apply the accepted ones

- A real bug the user or a reviewer of the PR found: `makeitso task bug add ... --by user --gate <name|none>` first.
- Each becomes a step (`makeitso:plan`) and the task goes back with `makeitso task phase implement`.
- Trivial: edit yourself; otherwise `makeitso:implementer` with the repo path, the branch and the step ids.
- `makeitso verify`, then review the delta (`makeitso:review`) and record the verdict.
- `makeitso ship` pushes and updates the PR.

## 5. Answer the reviewers

One reply per thread: what was done (with the commit) or why not, with the context that was missing. Post with
`gh pr comment` or `gh api` on the thread. Items that become a separate issue: create it only on the user's yes,
with `gh issue create` or, when `backlog.type` is `jira`, with the Atlassian MCP, and cite it in the reply.
