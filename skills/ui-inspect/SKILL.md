---
name: ui-inspect
description: Inspects the screens of an app or a site running for real (simulator, emulator or browser) against the design and the design system, and records the visual gate. Use whenever a change can be seen on a screen, before the review verdict and the pull request, without waiting to be asked. For sprites, animations and game scenes use art-inspect.
argument-hint: <#issue | files or folder of the screens>
---

# UI inspect

A green verify does not show what the user sees: this skill opens the screen and looks. Read first, when they
exist: the file in `roles.ui-inspect` of `.claude/makeitso.json` (how to run each app, test accounts and mocks,
where the design is, where the images go) and the design system rules of the repo (CLAUDE.md, AGENTS.md). The
project's rules win over this skill.

Input: `$ARGUMENTS`. Empty: what the branch changes on screen, from
`git diff --name-only $(git merge-base origin/<base> HEAD)` (with no remote, `git merge-base <base> HEAD`) and
`git status --short`. The `paths` of the gates whose `role` is `ui-inspect` say what counts as a screen. With no
such gate, anything that changes what is drawn counts: layout, component, text, theme, icon, visible state.

## 1. List what to look at

Every screen the diff changes, and every other screen that uses a changed component. For each one, its states:
filled, loading, empty, error, disabled, long text. A state that the change can reach and is hard to open needs a
mock or a test account, not a guess.

## 2. Run it

Open the app from this branch, in the simulator, emulator or browser, and go to each screen the way a user does.
Build it first: an app already open may be older than the code. A widget test or a golden image helps, but does not
replace this.

## 3. Compare

- **Design**: open the frame the issue links (Figma through its MCP) and put it beside the screenshot. Check
  spacing, size, alignment, color, typography, icon, text and order. No design linked: ask the user for it once;
  without one, compare with the closest screen of the product and say so.
- **Design system**: colors, spacing, text styles and components come from it in the code of the diff. A fixed
  value or a hand-made copy of an existing component is a defect.
- **Fit**: small and large screen, largest supported font size, dark theme when the product has it, keyboard open
  over a field, content under the system bars.
- **Use**: touch, scroll, go back and come in again; nothing jumps, flickers or gets stuck.

A defect goes to `makeitso task finding add ... --by gate` with the screen, what the design asks and what shows; record the
failed look (Record), fix it and look again. A difference from the design that looks intended is the user's decision: ask, do not "fix" it.

Images: at most 1000 px on the longest side, cropped to what you are judging, and outside the repo unless its rules
say where.

Before a `pass`, call `makeitso:inspector` once with the screenshots: the request in the user's words, the images of the
design and the paths. Never the plan, the diff or what you think of it. A `[defect]` is a failed look, unless the screen
itself shows it is wrong; one you would have to explain away is the user's decision.

## 4. Record

For each gate whose `role` is `ui-inspect` and whose paths the branch touches:
`makeitso task gate <name> pass|fail|unchecked --note "<device; screens and states seen; design compared>"`.
Record `fail` before you fix anything, with the defects of that look in the note, then `pass` when a new look finds
none. The state keeps both.
The gate counts while the files in its paths stay the same: a commit that changes one needs a new look, only at what
that commit can change. Code outside the paths can also change a screen: `makeitso next` names it in a warning. If it
does, look again and suggest the path for the gate to the user.

Never record `pass` for a screen you did not open. If it cannot run here (no device, login, backend down), record
`unchecked`, with the screens and states you could not open and why, and ask the user how to go on. `ship` shows it
on the PR.

Then show the user, in their language, the screenshots beside the design, what you checked and what still depends on
their eye.
