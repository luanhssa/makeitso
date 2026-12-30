# makeitso

A Claude Code plugin that takes a task from an issue to a merged pull request. A script holds the state
and the rules; hooks remind the agent at the right moments; skills are left for the parts that need judgment.

> Status: used on a real project with GitHub Issues, on low and medium risk tasks. Design and next steps:
> [docs/roadmap.md](docs/roadmap.md).

## What it does

- `/makeitso <issue>` runs a task through phases (intake, brief, plan, implement, verify, review, ship),
  with the phase order set by the task's risk.
- `/makeitso:brainstorm` settles an idea or an issue before any code: it investigates, explains how things are today, asks
  until no decision is open and records a design with what gets better, for the user to approve.
- `/makeitso:refine`, `/makeitso:check` and `/makeitso:feedback` refine an issue, adopt work already in
  progress and handle pull request comments.
- Names: Claude Code lists plugin skills as `/makeitso:<skill>`. The bare `/makeitso` also works while no other
  command or skill uses that name; if it does not, type `/makeitso:makeitso`. The other skills keep the prefix
  because bare names such as `/plan`, `/review` and `/feedback` belong to Claude Code's own commands.
- Judgment skills the flow loads on its own: `triage` (risk and size), `plan` (steps in the state) and
  `review` (findings and verdict for the current code).
- Agents: `explorer` (Sonnet, read-only), `implementer` (Sonnet, one commit per step), `reviewer`
  (Opus, read-only, gets only the brief, for high-risk tasks and medium ones marked
  with `makeitso task risk medium --second-look "<why>"`) and `inspector` (Opus, read-only, gets only the request,
  the reference and the images, before a visual gate passes).
- The `makeitso` script keeps the task state in a comment on the issue, so any machine can pick the task up,
  and validates every write.
- Hooks remind instead of block: the current task and next step when a session starts, a note when a session
  ends with edits after the last check, and a nudge to use `makeitso ship` instead of `gh pr create`
  and to look at the checks before `gh pr merge`.
- Backlogs: GitHub Issues and Jira, set per project. With Jira the state stays on the machine, and the agent
  reads and moves issues through the Atlassian MCP.
- Worktrees share the task: the local copy lives in `~/.claude/makeitso/` (or `MAKEITSO_HOME`), and each
  checkout finds its task by the issue key in the branch name (`feat/123-slug`, `feat/APP-123-slug`). A worktree
  without `.claude/makeitso.json` uses the main clone's.

## Install

```
/plugin marketplace add luanhssa/makeitso
/plugin install makeitso@makeitso
```

Needs Python 3.9 or newer as `python3`, `python` or `py -3`. Set `MAKEITSO_PYTHON` to pick another one: a path
(spaces are fine) or a command such as `py -3`.

## Project config

Each repo opts in with `.claude/makeitso.json`. Without it, the plugin does nothing in that repo; only
`makeitso issue show` still reads an issue by its full reference (`owner/repo#12` or the URL), from any folder.

```json
{
  "$schema": "https://raw.githubusercontent.com/luanhssa/makeitso/main/schema/config.schema.json",
  "version": 1,
  "backlog": { "type": "github" },
  "verify": { "command": "bash scripts/check.sh" }
}
```

`language` (optional) sets the language of the text the user reads: the task comment on the issue, the section
makeitso adds to the PR body (an HTML comment, for agents; only the closing line shows), and the `status` summary. `"en"` (default) or `"pt-BR"`. Text for agents (CLI
messages, task state data) is always English.

### Jira

The script does not call Jira, so no token is needed. Connect the
[Atlassian MCP](https://www.atlassian.com/platform/remote-mcp-server) in Claude Code; the agent uses it to read
the issue, move it between statuses and comment the pull request link.

```json
"backlog": {
  "type": "jira",
  "site": "acme.atlassian.net",
  "project": "APP",
  "transitions": { "start": "In Progress", "ship": "In Review" }
}
```

- Tasks take a key (`/makeitso APP-123`), a bare number in the project (`123`) or an issue URL.
- `makeitso task start APP-123 --title "..."` needs the title, read by the agent through the MCP.
- The task state lives only in `~/.claude/makeitso/` on that machine: there is no state comment on the issue,
  so another machine does not see the task. Every worktree of the repo on that machine does.
- `transitions` (optional) names the status for each event; the script prints what to do and the agent does it.
- `makeitso ship` puts the issue link in the PR body. The key goes in the branch, commits or PR title only if
  the project's own rules ask for it. The code host is still GitHub.

`verify.command` runs without a shell: no `&&`, `|` or redirection. Put several commands in a script.

Optional `verify.count` is a regex whose first group is the number of tests in the output (`"^Ran (\\d+) tests"`; several
matches add up). With it, a green verify that ran fewer tests than before, in this task or on the code the branch left
from when it was verified on this machine, warns: a test file that did not load leaves some tools green. The warning
stays in `next` and `ship` until the tests are back.

Optional `decisions` says who takes the technical decisions of a design: `"agent"` (it takes the purely technical ones,
explains why in plain words and asks only what changes the result, cost, deadline or risk, or is hard to undo) or
`"ask"` (default: each relevant one goes to the user, with a recommendation).

Optional `done` points to the project's definition of done, which the review and `qa` apply.

Optional `roles` points each role skill to a project file with what is specific to it (how to run the product,
the style guide, the check commands, where the design and publishing documents live). The skills stay generic:

- `/makeitso:qa` tests a delivery against its criteria and records bugs (`makeitso task bug add ... --severity`).
- `/makeitso:art` keeps the look and the asset licenses; it calls `art-inspect` before showing anything.
- `/makeitso:art-inspect` runs the project's visual checks, looks at the images and records the gates whose
  `role` is `art-inspect`.
- `/makeitso:ui-inspect` opens the changed screens of an app or a site, compares them with the design and the design
  system, and records the gates whose `role` is `ui-inspect`.
- `/makeitso:gd` keeps the design document and turns a phase or an idea into epics and stories in the backlog.
- `/makeitso:mkt` prepares the store page, the launch checklist and the promotion material; it never publishes
  or pays on the user's behalf.

Gate `paths` and `ignore_dirty` take globs (`**` for any folders); in `paths`, a leading `!` excludes. `ignore_dirty` lists tracked files that tools rewrite on every build:
uncommitted changes to them do not make verify, review or gates stale, and `ship` does not warn about them.

Full example: [examples/makeitso.json](examples/makeitso.json). Schema: [schema/config.schema.json](schema/config.schema.json).

```
makeitso config check
```

## Phases

A task goes through `intake`, `brief`, `plan`, `implement`, `verify`, `review` and `ship`. Phases are free:
`makeitso task phase <phase>` moves anywhere. Going forward without the entry conditions of that
phase, or of one jumped over, prints a warning and records the skip in the state; going back is always silent. The recorded phase also follows the evidence on its own (a
brief or steps: plan; a finished step: implement; every step done: verify; green verify on this code: review;
approved review on this code: ship), only forward and never past a missing condition.

```
intake ─► brief ─► plan ─► implement ─► verify ─► review ─► ship ─► PR
                              ▲            │         │
                              ├── fails ───┘         │
                              └──── changes ─────────┘
```

Low risk skips the brief, design and plan conditions. Changing the brief or the design takes the approval back, and a
task started before 0.12.0 is not asked for a design. Any edit to the code makes verify and review stale, and
`task phase` can jump anywhere, recording a skip when it jumps forward.

| Phase | Entry condition |
|---|---|
| plan | a brief and a design the user approved, `makeitso task design` (not needed for low risk) |
| implement | a plan with at least one step (not needed for low risk) |
| verify | every step done |
| review | `makeitso verify` green on the current code |
| ship | review approved on the current code, no open findings, every gate the branch touches passed on the files in its paths, evidence for each criterion of the brief (not needed for low risk) |

"Current code" is the git tree of the working copy, so committing what was verified keeps it valid and any
edit makes it stale. A gate looks only at the files in its `paths`: it stays valid while they are the same, so a
docs commit keeps it, and `next` and `ship` warn with the other files that changed after it, in case one belongs in the
paths. If the verify command itself writes files (a formatter, a lockfile), the result is recorded for
the code it left, with a warning.

```
makeitso next              # phase the evidence reaches, and what the next one lacks
makeitso status            # short summary in the project language
makeitso verify [filter]   # runs verify.command; only the unfiltered run is recorded
                           # a green run already recorded for the same code is reused (--force runs again)
makeitso task review approved|changes [--independent]   # --independent: the reviewer agent took part
makeitso task design --before "..." --after "..." --who "..." --see "..." --proof "..." --approach "..."
                           # what gets better and how; also --dropped, --by-agent, --by-user and --visual
makeitso task design --approve   # the user said yes; a later change to it or to the brief takes this back
makeitso task step edit|remove <id>   # the plan changed on the way
makeitso task open add "<text>" --kind assumption|question|weakness
                           # what is known and fragile; next warns until each one is settled
makeitso task open settle <id> --step <id>|--asked|--accepted
makeitso task evidence <n> passed|failed|unchecked --note "..."
                           # what was seen for criterion n of the brief; ship says which ones have none
makeitso task attempt "<item>" --method "<how>" --result refused|same|better|accepted
                           # warns after 2 refusals, or 3 tries in a row without improving, with one method
makeitso task stack <bottom> <next>... # split the task into stacked PRs (--clear: one PR again)
makeitso task clear        # this checkout has no current task; the state is kept
```

After the merge there is nothing to do: `ship` records the pull request, and at the next session start, first tool call
or stop the hook looks for its merge or squash commit in the base branch **as last fetched** and detaches the checkout.
It only does so on the base branch, or on the delivered branch with the delivered code, with no open step and no unsent
change; otherwise the task stays and the context says it was merged. A rebase merge has no such commit: use `task clear`.
A task started again after that is not detached twice for the same pull request.

Offline, commands use the local copy and say so once; the change is sent on the next command that reaches the issue.
If the issue changed elsewhere meanwhile, commands that write stop and `show`, `next` and `status` still work on the
local copy, until `makeitso task drop-local` discards it.

## Reminders

The plugin's hooks never block for good. Each reminder is given once per session and situation, then the agent
goes on. On Windows they run in Git Bash, which Claude Code uses when Git for Windows is installed; without
it there are no reminders, and the `makeitso` command still works. They read only the local cache, and a repo without `.claude/makeitso.json` costs one quick bash check.

- **SessionStart**: the current task, the phase the evidence reaches, what the next one lacks, and the rules.
- **PostToolUse**: the same context once, after the first Bash, Read, Edit or Write inside the repo, for sessions that
  started in a parent folder (several clones, worktrees below it). The repo comes from the session's current folder,
  or from the file when that folder is in no repo.
- **Stop**: once, if the last `makeitso verify` failed, if the code changed after it, if steps are done (or, on low
  risk without steps, the code changed) and verify never ran, if implementation stopped with steps still open, or if the review was approved with a gate still open.
- **PreToolUse**: the first `gh pr create` of a session is turned back with a pointer to `makeitso ship`;
  running it again goes through. The first `gh pr merge` too, with or without a current task: it asks to look at the
  checks and names the gates still open. The hook does not read the checks itself.

## Ship

```
makeitso ship --title "feat: barra de vida" --body-file pr.md
makeitso pr feedback [number]
makeitso task gate <name> pass|fail|unchecked [--note "..."]
```

`ship` pushes the branch and opens the pull request, or updates it if it is already open. The agent writes the
content (`--body-file`); makeitso appends its own section in the project language: verify and review on the pushed code,
open findings and bugs, gates whose paths the branch touches and that did not pass, skipped phases, and
`Closes #N`. Nothing blocks: what is missing goes into the PR and into the command output.

A gate that could not be checked whole is `unchecked`, with `--note` naming what and why: it stays open and that note
shows on the PR page, not only in the hidden part.

`task finding add` and `task bug add` take `--by self|reviewer|gate|user`. For a defect the user found after a gate
passed, `--gate <name>` says which one should have caught it (`none`: no gate looks at that). That gate reopens, and
`status` counts what reached the user and which gate missed it.

A gate that fails needs `--note` with the defect. The failure stays in the state after a later pass, with the reasons of
the last three, and `makeitso status` shows how many times the review and each gate asked for fixes.

With `"ship": { "body": "minimal" }` the body is a summary of up to 2 lines, for repos where nobody reads the pull request;
`ship` warns when it is longer. The closing line and what nobody checked still show.

A new pull request opens as a draft and assigned to the user `gh` is logged in as. Turn either off in the config
with `"ship": { "draft": false, "assign_author": false }`. An open pull request keeps its draft state and
assignees; taking it out of draft is up to whoever opened it. On a repository that does not allow drafts, it opens
ready for review, and the report says so.

A task split into stacked PRs (`makeitso task stack feat/12-data feat/12-ui`, bottom first; steps take
`--branch`) ships them all at once: `ship` pushes each branch and opens or updates its PR against the branch below
it (the first against the base branch), fixing the base of a PR opened by hand. Every PR gets the makeitso section
with its place in the stack (`Stack 1/2: **#101** → #102`). Only the top PR closes the issue, so merging the bottom
one does not close it early. Verify, review and gates count on the top branch, which holds the whole stack.
`--title` and `--body-file` go to the PR of the branch checked out; the others keep their text. A lower PR already
merged leaves the stack, and the next one goes on the branch below it or on the base. A lower branch the top does
not hold is reported as missing. Stacks need their branches in the PR's repository, not in a fork.

`pr feedback` lists what still asks for attention: failed checks, unresolved review threads, reviews and
comments, without bots. On a very long PR, a `warning` names the lists that did not fit.

## Output format

`makeitso show` and `makeitso issue show` print [TOON](https://github.com/toon-format/toon) by default: the same
data as JSON in fewer tokens for the agent. Use `--format json`, or set `MAKEITSO_FORMAT=json` to change the default.

## Develop

```
python -m unittest discover -s tests -t .
```

Python standard library only. CI runs on Ubuntu and Windows with Python 3.9 and the latest, and on
macOS with the system's own bash 3.2 and Python 3.9, the oldest supported.

## License

MIT
