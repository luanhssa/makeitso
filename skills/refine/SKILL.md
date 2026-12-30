---
name: refine
description: Refines an issue before development - reads it with its parent and siblings, questions only what is missing and changes the delivery, and records a brief the makeitso flow reuses. Writes no code. Use when the user asks to refine, groom or prepare an issue.
argument-hint: <#issue | URL | APP-123>
---

# Refine

A quick check of one issue: is it ready to build? What to build or how still open is not a gap to fill here; it goes to
`/makeitso:brainstorm`.

Input: `$ARGUMENTS` (empty: ask which issue and stop). Leave the issue ready to build: whoever picks it up should
not need to ask the basics. No code, no branch. Talk to the user in their
language.

## 1. Read the minimum

- `makeitso issue show <ref> --body`. Open a sibling's body only when its title hints at overlap, dependency or
  conflict. Jira backlog: the script does not read Jira; read the issue and its relatives with the Atlassian MCP,
  pass `--title "<issue title>"` to `makeitso task start` and post the issue comment with the MCP.
- The project's design documents on the subject, when its CLAUDE.md or AGENTS.md points to them.
- Check in the code what you can (does the system exist? is the current behavior what the issue says?). Wide
  searches go to `makeitso:explorer`.
- A brief already in the state (`makeitso show` after `makeitso task start <ref>`): this is a new round; ask only
  what changed or is still open.

## 2. Map what is answered

Mark each question **clear**, **partial** or **missing**, counting the issue, the parent and the docs:

- **Epic**: what the user gains; scope and out of scope; the stories cover the scope, in the order that lowers
  risk the most.
- **Story**: what changes for the user; acceptance criteria that can be checked; edge cases; numbers (a guess,
  written down).
- **Task**: why; expected result and how to check it; systems and files affected; risk and how to revert.
- **Bug**: steps to reproduce; expected and actual; version or commit; severity; evidence.

Also look for contradictions (parent, siblings, docs, code), criteria nobody can check, and an issue too big
(more than one independent delivery: propose the split). A well-written issue can leave with zero questions.

## 3. Question (one round)

Only for small gaps, when the way to build it is clear. Order the gaps by impact times uncertainty; low-impact ones become assumptions ("assumed X because Y"). One
`AskUserQuestion` call, up to 4 questions, your recommendation first. A second round only when an answer opens a
new blocking gap, with up to 2 questions. What the user does not know becomes an open question, marked as
blocking or not. Never invent.

## 4. Verdict and record

Verdict in one line with the reason, worded in the language you write in: **ready**, **needs design** (a decision about
what to build or how is open, or a medium or high risk issue has no approved design), **needs adjustment**
(non-blocking open question) or **blocked** (blocking question, contradiction or an issue to split).

Record the brief: `makeitso task start <ref>` (it starts at intake and creates no branch), then
`makeitso task brief --goal "..." --criterion "..." --out "..."`. Each assumption, open question or known weakness
that can change the plan also goes into the state, in one short sentence:
`makeitso task open add "..." --kind assumption|question|weakness`. The plan is often made in another session, which
reads only the state. The rest stays in the issue comment below.

Show the user in up to 15 lines: verdict, what was answered, assumptions, open questions, contradictions.

## 5. Publish

Comment the summary on the issue with `gh issue comment`, or the Atlassian MCP on Jira (criteria, out of scope, assumptions, open questions),
in the project language. Rewriting the issue body or creating issues for a split: offer it and do it only on a yes.

## 6. Hand over

Say the next step in one line: `/makeitso <ref>` in a new session, which reuses the brief without asking again.
**Needs design**: `/makeitso:brainstorm <ref>`, which
reuses this brief. For an epic, say which story goes first. Blocked: say what must happen first.
