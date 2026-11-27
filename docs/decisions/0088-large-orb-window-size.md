# 0088: the large orb window is 560x820

- Date: 2026-11-27
- Status: accepted
- Source: owner — "increase the width and height of the orb"

## Question
How much should the large orb window grow, and what does that do to the radial
mode fan built in 0086 / 0087?

## Finding
- The orb window is sized by `freeda.ORB_WIDTH` / `ORB_HEIGHT` and clamped in
  `compute_layout` (`orb_w = clamp(uw - 2*(side+m+g), 320, ORB_WIDTH)`,
  `orb_h = min(ORB_HEIGHT, avail)`); `orb_x`/`orb_y` centre it. On the current
  1512x950 screen the available centre column is 618 wide and `avail` is 922, so
  a 560x820 window fits and is still centred.
- The mode fan radius is capped by the window width, not the `baseR` term
  (decision 0087). Quartz confirmed the live window at 440x700.
- Recomputing the page's own fan formula: 440x700 gives radius 194 and a 25px
  visible gap; 560x820 gives radius 254 and a 48px gap, every token inside.

## Consequence
- `ORB_WIDTH = 560`, `ORB_HEIGHT = 820` (from 440x700). The orb art scales with
  the window (`artMap` / `S`), so the sphere simply gets larger; `compute_layout`
  still shrinks the window on a smaller display (width clamp to the centre
  column, height clamp to the screen).
- Quartz on a live launch reported the orb window at 560x820.
- The fan needs no further change; widening the window is what let it spread.

## Status
confirmed — window bounds read from the live app via Quartz.
