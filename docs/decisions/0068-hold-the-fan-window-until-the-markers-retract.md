# 0068: Hold the launcher window at fan size until the markers retract

- Date: 2026-11-27
- Status: accepted
- Source: plan Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`;
  follow-up to decision 0065.

## Question

The first fan pass (decision 0065) smoothed the markers on the CSS side, but the
fan still opened and closed with a jolt. What else moves the frame during an open
or a close, and what is the smallest change that removes it?

## Finding

- Closing still resized the native window in the same tick the markers began to
  retract. `set_radial(False)` called `_js("setRadial(false)")` and then `_place()`
  immediately (`mini_orb.py`). `mini_geometry(panel_open, radial=False)` returns
  the 131 px orb box anchored bottom-right (`freeda.py`), so the window snapped to
  orb size while the outer markers were still out on the arc — `renderRadialApps`
  places them at `orb * 1.40` from the centre, well outside the orb box — and they
  were clipped mid-flight. Decision 0065 fixed only the CSS retract curve
  (`body.fan-closing .radial-app`, `.2s` unstaggered); the native shrink stayed
  immediate.
- The panel collapse already defers its refit: `_collapse()` takes the card down
  and refits 0.24 s later through `_finish_collapse` (`mini_orb.py`). The fan had
  no equivalent.
- Opening added `radial-open` before the markers existed. `setRadial(true)` toggled
  the class and only then, in a `requestAnimationFrame`, called
  `renderRadialApps()` (`mini_orb.py`). A node inserted already matching the open
  rule has no prior computed style, so it does not transition: the **first** open
  after each launch snapped the markers onto the arc, while later opens glided.

## Consequence

- `set_radial(False)` now keeps the window at fan size and refits to the orb only
  after the retract, via a new `_finish_radial_close` timer
  (`RADIAL_CLOSE_SECONDS = 0.24`, matching the `.fan-closing` timer in `PAGE` and
  the panel collapse's own delay). A reopen before the timer fires bumps
  `_radial_generation`, so the stale shrink is dropped instead of racing the
  growing window.
- `setRadial(true)` builds or refreshes the markers first and adds `radial-open` on
  the next frame, so the first open has the same rest state to animate from as
  every later one.
- Guards in `tests/test_mini_orb_fan.py`: the deferred refit and its interval, the
  reopen cancel, and the render-before-open order. Full suite **843 -> 846**
  (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, 2026-11-27); the page's
  `<script>` body passes `node --check`.
- The assumption from decision 0065 still stands: "smoother" means the open/close
  motion, not the arc spacing or the markers' look.

## Restart path (this surface)

The visible fan is served by the standalone **Freeda Mini** launcher
(`freeda.py --mini`), not the workspace or the bridge (decision 0065); the change
is live only after that process is relaunched.
