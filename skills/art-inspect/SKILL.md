---
name: art-inspect
description: Close visual inspection, frame by frame, of art and game scenes (sprites, animations, effects, icons, game interface) before it reaches the user or a pull request. Runs the project's automatic checks, looks at the check images zoomed in, and records the gate. Use whenever an asset or a game scene is created or changes, without waiting to be asked. For the screens of an app or a site use ui-inspect.
argument-hint: <#issue | files or folder of the frames>
---

# Art inspect

The user reviews art closely and should not have to point out the obvious. This skill does that review first.
What a script can measure, a script measures; what needs eyes, you look at in the check images. Read first the
file in `roles.art-inspect` of `.claude/makeitso.json`: which paths are visual, which check commands to run and
where they write their images. The project's rules win over this skill.

Input: `$ARGUMENTS`. Empty: everything visual in the branch diff,
`git diff --name-only $(git merge-base origin/<base> HEAD)` (with no remote, `git merge-base <base> HEAD`), split into assets (images, frames) and screens
(scenes, layouts, themes, fonts, interface icons). The `paths` of the gates whose `role` is `art-inspect` say
what counts as visual.

## 1. Automatic checks (required)

Run every check the project file lists, on every changed asset and screen. Typical ones: frames of a
retouch compared with their reference drawing, with only the declared moving area allowed to differ; screens opened at
each supported aspect ratio, flagging controls off screen, clipped text and overlapping text. A new screen or state
goes into that check.

A problem found is a defect: record the failed inspection first (Record), then fix it at the source (the
generator, the scene) and run again. Never loosen a check to pass. If the rule itself is wrong (a false alarm), fix
the rule with a test that shows the case.

## 2. Look closely (required, the script does not replace it)

Start from the list of what moves in each animation (`/makeitso:art` writes it; missing: ask whoever made it, or write
it from the request before you look). It says which kind each one is:
- **Retouch over a drawing**: in the difference images, anything changed outside the allowed area is a defect, even a
  little.
- **Full movement** (strike, jump, walk, anything rendered from a model): every part on the list has to move. A part
  that should take part and is the same in all frames (legs and trunk frozen in a strike) is a defect, never a sign of
  quality. A difference image says nothing good or bad here.

Then open the check images one by one:
- **Zoomed images** with a grid: body shape different from the reference, a limb whose thickness or length
  changes between frames, broken or double outline, smudges, a visible seam where generated art meets the
  reference, deformed hands or feet, a color off from the rest.
- **Frame against frame** of the same animation, side by side: nothing grows, shrinks or moves without a reason
  in the pose. No jump between neighbors: a part does not cross a long distance, turn over or change sides from one
  frame to the next with nothing in between. In a loop, that includes the last frame and the first.
- **Contact and gaps**: what should touch touches (hand and handle, foot and ground), what should not has a gap, and
  nothing goes through anything else (a hand through the body, a blade through a leg). Follow each hand and foot
  through all frames.
- **Proportion**: each part against the others and against the reference (head, hand, forearm, leg), not only against
  the same part in the frame before.
- **A pose a body can do**: joints bend the way they bend, the weight is over a support, the shoulder follows the arm.
- **Real size and speed**: all frames in order on one strip at the size the game shows them, with how long each one
  stays. The action reads without zoom and without knowing what it should be. If you cannot see it playing, say so to
  the user.
- **Screens** at real size: read every piece of text.

Keep images lean: at most 1000 px on the longest side, cropped to what you are judging.

## 3. Someone who did not make it

You know what you meant to draw, and you read the image with that in mind. Before a `pass`, call `makeitso:inspector`
once, with all the sheets: the request in the user's words, the list of what moves, the path of the reference and the
paths of the images. Never the plan, how it was made, what you already found or what you think of it.

A `[defect]` of the inspector is a failed inspection. If you think it is wrong, look at that frame zoomed in: still
unsure, or you would have to explain why it is fine, show it to the user and let them decide. A `[weak]` goes in the note.

## 4. Record

For each gate whose `role` is `art-inspect` and whose paths the branch touches:
`makeitso task gate <name> pass|fail|unchecked --note "<what was checked, with which commands; what you saw>"`.
Record `fail` before you fix anything, with every defect of that inspection in the note, then `pass` when a new
inspection finds none. The state keeps both; a `pass` alone hides that the first version was wrong.
Something you could not look at (a scene that does not open here, a check that does not run): `unchecked`, with what
and why in the note, never `pass`. `ship` shows it on the PR.
The gate counts while the files in its paths stay the same: a commit that changes one needs a new inspection, one
that does not (docs, tests) keeps it. Code outside the paths can also change what is seen: `makeitso next` names it
in a warning. If it does, inspect again and suggest the path for the gate to the user.

Only after a pass, show it to the user, in their language, with before and after images. Say what you checked, the
weakest points the inspector named, and what still depends on their eye (taste, pose, reading in motion).
