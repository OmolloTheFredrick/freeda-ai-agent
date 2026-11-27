# 0075: Give the orb its own fixed window; move the fan and the box out

- Date: 2026-11-27
- Status: accepted (behind `FREEDA_MINI_SPLIT`, default off)
- Source: owner report that the orb still "animates smoothly towards the top
  left, jerks back to the bottom right" on open, and slides off the bottom-right
  on close, after decisions 0072-0074.
- Phase: Phase 5 orbs (smoother fan)

## Question

The single launcher window holds the orb, the app fan and the prompt box. On
open it grows from 131 px to the fan/panel size anchored bottom-right; on close
it shrinks again. Why does the orb still jump, even with `RESIZE_DISPLAYS` and
`RESIZE_ANIMATES` off (decision 0070), and what structure removes the cause?

## Finding

- `mini_orb._place_single` applies one native frame change
  (`setFrame_display_animate_`, `mini_orb.py`). With display off, the window
  server moves and rescales the surface it already has until WebKit repaints the
  new viewport (the comment above `RESIZE_DISPLAYS`). The page is laid out
  bottom-right only after the reflow, so for the frames in between the orb is
  shown at the new frame's top-left. That is the reported jump.
- Decision 0072's fix (blank the box around the frame change) added two
  JavaScript round-trips to the resize step and delayed the repaint, which made
  the jump come back (0074, reverted). Anything that keeps the orb in the
  resizing window is therefore fighting the compositor.
- The orb is a 131 px square; the fan and the panel are the only wide surfaces.
  If the orb is never in a window that changes size, no resize can carry it.
- Live check on 2026-11-27 (PID 9167, two-window path): with the fan open the
  orb window stayed `131x131` at `(1381, 851)` and the surface was `380x380` at
  `(1132, 602)`; with the box open the surface was `641x194` at `(871, 788)`.
  Both are bottom-right anchored (`x+w = 1512`, `y+h = 982`) and the orb did not
  move in either. Frames captured 0.12 s and 0.9 s after the click show the orb
  at the same place while the fan animates.
- **UNKNOWN:** the transient frames inside the surface window. The surface is
  fully transparent at rest (panel `opacity: 0`, markers `opacity: 0` until
  `body.radial-open`), so growing it from hidden has nothing stale to show, but a
  headless capture cannot prove the absence of a one-frame artefact.

## Consequence

- Two windows behind `FREEDA_MINI_SPLIT=1` (default off):
  - the orb window: one fixed 131 px box, `LEVEL_ORB`, created from
    `mini_orb.ORB_PAGE`;
  - the surface window: the fan + prompt box, `LEVEL_FRONT` (below the orb, so a
    click can never raise it over the orb), created hidden from
    `mini_orb.SURFACE_PAGE` and ordered in only while `panel_open or radial_open`.
- One page, three roles (`ROLE` in the page): `single` (the old behaviour),
  `orb`, `surface`. The role CSS hides `#panel`/`#radial-*`/`#link` in the orb
  window and `#orbbox` in the surface, so the orb's canvas and animation loop are
  unchanged.
- The link line is drawn in the surface to the orb's virtual box at the window's
  bottom-right corner (`orbRect()`).
- Focus is tracked per mini window (`mini_orb.report_focus`, `activate`): moving
  between the orb and the surface is not "leaving the box", and clicking the orb
  does not open it (as before). The box closes only after both windows are
  blurred (0.25 s debounce).
- Flag off, the single-window path is byte-identical: `_place_single` is the old
  `_place` body (`git diff` against the pre-change commit is empty for that
  function), and `PAGE` is the `single` role. Full suite 857 -> 866 on
  2026-11-27 (9 new guards in `tests/test_mini_orb_split.py`).
- Acceptance is the owner's click. Until then the flag stays off by default.

## Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` -> 866 passed.
- Live: `FREEDA_MINI_SPLIT=1 .venv/bin/python freeda.py --mini`, then a posted
  left click (fan) and right click (box) at the orb; window geometry read with
  `Quartz.CGWindowListCopyWindowInfo`, screenshots of the bottom-right corner.
- The single-window launcher is unchanged and remains the default.