# 0074: Revert the prompt-box blanking; it brought the launcher jump back

- Date: 2026-11-27
- Status: accepted
- Source: owner report that the orb "animates smoothly towards the top left,
  jerks back to the bottom right" again after decisions 0072/0073.
  Supersedes 0072 and 0073.

## Question

Decisions 0072 and 0073 blanked the prompt box around the native frame change.
The owner then saw the exact 0069 symptom return: on open the orb slides to the
window's top-left, and on close it slides off the bottom-right, before snapping
back. Why, and what is the safe state?

## Finding

- `RESIZE_DISPLAYS` and `RESIZE_ANIMATES` were still `False` (`mini_orb.py`), so
  the frame change itself was unchanged from 0070.
- The symptom is the window server showing the surface it already has while
  WebKit has not yet repainted the new viewport (decision 0070). 0070 stayed
  smooth because WebKit repainted the reflowed page in the same step as the
  frame change.
- 0072/0073 put JavaScript round-trips on that step: a `_js` hide before the
  frame change and a nested-`requestAnimationFrame` reveal after it. Those force
  extra style/layout work and schedule their own paints around the resize, so
  the window server's rescaled old surface stays visible for the delay — read
  as the orb sliding to the top-left and back.
- **UNKNOWN:** the exact compositor frame accounting. The user-visible
  regression and the code timing are the evidence; a headless test cannot see
  which surface is painted.

## Consequence

- `mini_orb._place()` and the page are restored byte-for-byte to the 0070 state
  (`git diff 89d48db -- mini_orb.py tests/test_mini_orb_fan.py` is empty), so
  the smooth orb is back and the band is back.
- Full suite **860 -> 857** (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`,
  2026-11-27): the three 0072/0073 guards went with the mechanism.
- The band needs a fix that does not touch the frame-change step. The structural
  option 0070 records is the next step: give the orb a native window that never
  resizes, and let a second window carry the fan and the prompt box, so a wide
  card is never part of a rescaled surface.

## Restart path (this surface)

Freeda Mini was relaunched on the reverted code.
