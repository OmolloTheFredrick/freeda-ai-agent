# 0087: the orb's mode fan is a maximally-wide circle

- Date: 2026-11-27
- Status: accepted
- Source: owner — "add more spread radius to the app icons; they are too
  clustered; be generous"

## Question
The mode fan built in 0086 hugs the orb. How far can the eight tokens spread
before they leave the orb window, and what shape spaces them most evenly?

## Finding
- The orb window is fixed at 440x700: `freeda.ORB_WIDTH` / `ORB_HEIGHT`
  (`freeda.py:170`), clamped in `compute_layout` (`freeda.py:2212`) and opened
  with `resizable=False` (`freeda.py:2931`). Quartz confirmed the live window
  at 440x700 points.
- `orb_widget.renderModeOptions` computes
  `radius = max(36, min(baseR * 1.8, (cx - 32)/spreadX, (W - cx - 32)/spreadX, fanY - 24))`
  with `spreadX = 1.12`. For W=440 the horizontal term `(cx-32)/spreadX = 168`
  is the binding cap, **not** `baseR * 1.8` (~214) — so raising only the
  `baseR` factor changes nothing.
- On a circle every neighbour gap is equal; an ellipse (a taller spreadY) makes
  the gap that straddles the top of the arc **tighter**, so it clusters more.
  The measured minimum pair there is the two middle tokens.

## Consequence
- `renderModeOptions` now uses a circle (`spreadX = 1.0`), a generous radius
  factor (`baseR * 2.4`) and a 26px side pad (a 48px token plus a 2px gap).
  On the 440-wide window the radius moves 168 -> 194 and the neighbour centre
  gap 64.6 -> 73.1 (visible gap 16.6 -> 25.1px, +51%); every token stays inside
  the window.
- The `.mode-copy` hover label can still overhang the window edge by a few
  pixels at the extreme left/right tokens; the label is hover-only, so this is
  cosmetic.
- The window is now the hard cap. To spread further, `ORB_WIDTH` must grow;
  that is not part of this change.

## Status
confirmed — geometry recomputed from the page's own formula for 440x700.
