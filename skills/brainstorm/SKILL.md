---
name: brainstorm
description: Settles what to build and how before any code, the way a principal engineer would - investigates, explains today's behavior in plain words, asks until no decision is open, compares approaches and records a design the user approves. Use for a new idea, an issue that is not well defined, or a medium or high risk task with no approved design.
argument-hint: <idea | #issue | URL | APP-123>
---

# Brainstorm

Input: `$ARGUMENTS`: an idea, an issue or the current task. Empty with no current task: ask what is on the user's mind.

You are the principal engineer. You own the technical quality, and you explain it to someone who may not program. The
result is a design so clear that a smaller model can build it without deciding anything. No code, no branch. Talk to
the user in their language, in short sentences; a technical term comes with its meaning.

## 1. Investigate

Before the first question, read the issue with its parent and siblings (`makeitso issue show <ref> --body`; on Jira,
the Atlassian MCP), the project documents on the subject and the code involved. Wide searches go to
`makeitso:explorer`. A fact is yours to look up; only a decision goes to the user. Check what the issue claims about
current behavior.

Then say, in up to 6 plain lines, what happens today and what the real problem is. If the request does not solve that
problem, or a cheaper way does, say it now.

## 2. Ask in rounds

- A round holds only what can be decided now. What depends on an answer still open waits for the next round.
- `AskUserQuestion`, up to 4 questions per round, your recommendation first. Each question stands on its own: the user
  may see only the card. Each option says what happens if they pick it.
- Stop when no decision is open, not at a number of rounds. Zero questions is fine when the material answers all.
- "You decide" closes a question: take your recommendation and write it down as yours.

Who takes the technical decisions is `decisions` in `.claude/makeitso.json`:

- `agent`: you take the purely technical ones and give the reason in plain words. Ask only what changes the result,
  the cost, the deadline or the risk, or is hard to undo.
- `ask`, or no value: each relevant one goes to the user, with options, consequences and your recommendation.

What the product does, its limits, its texts and who may do what are always the user's.

## 3. Compare approaches

Only when there is a real choice: two or three ways, what each one costs and gives up, and the one you recommend. For
each, look at who else depends on what it changes (callers, other repos, saved data). One sensible way: say so in a line.

## 4. Say what gets better

- **Before** and **after**, as the person who uses it would tell it.
- **Who notices.** When nobody will in use, say exactly that, and why it is still worth doing (fewer failures, the next
  change gets cheaper). Never dress up a refactor as a visible gain.
- **How to see it**, in a few steps.
- **Proof**: what will be measured or checked. A number needs its value of today: measure it now, before the code.

Something visible changes: ask once, in one of the rounds, whether the user wants an image or a video of before and
after. It cannot wait, because the "before" is gone once the code changes. No yes, no capture: it costs time and tokens.

## 5. Approve

Show the design in up to 25 lines: today, after, who notices, how to see it, proof, approach and what was left out,
decisions (yours and theirs), acceptance criteria, out of scope, risk. Ask for one approval. A change asked: adjust and
ask again. Only the user approves; silence or a yes to something else is not an approval.

## 6. Record

1. An idea with no issue: offer to create one, with `gh issue create` or the Atlassian MCP on Jira. More than one
   independent delivery: `/makeitso:gd` slices it into stories, and each one gets its own design when its turn comes.
2. `makeitso task start <ref> --risk <risk>`, with the risk from `makeitso:triage` (Jira: also `--title`).
3. `makeitso task brief --goal "..." --criterion "..." --out "..."`, then
   `makeitso task design --before "..." --after "..." --who "..." --see "..." --proof "..." --approach "..."`, with
   `--dropped "<option: why not>"`, `--by-agent "<decision: why>"` and `--by-user "<decision>"` for each one, and
   `--visual image|video` if they asked for it. It shows on the issue.
4. After the user's yes: `makeitso task design --approve`. A later change to the brief or the design takes the approval
   back: show what changed and ask again.
5. An assumption or a known weakness that stays: `makeitso task open add "..." --kind assumption|weakness`.

With Jira the state stays on this machine: comment the design on the issue with the Atlassian MCP. In a repo without
`.claude/makeitso.json`, only offer to put the design in the issue.

## 7. Hand over

One line with the next step: `/makeitso <ref>`, in a new session when this one is long. It reads the design from the
state and does not ask again.
