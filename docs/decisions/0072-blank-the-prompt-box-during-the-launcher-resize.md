# 0072: Blank the prompt box for the launcher's native frame change

- Date: 2026-11-27
- Status: accepted (implementation corrected by 0073)
- Source: plan Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`;
  follow-up to decision 0070.

## Question

After decision 0070 the orb holds its corner, but the owner still sees "a band
that appears and disappears across the middle" when the app fan opens and
closes, and asks whether it is the prompt box. What is the band, and how do we
stop it without reintroducing the orb jump?

## Finding

- The launcher grows and shrinks its native window between the orb (131 px), the
  prompt box (641 x 194) and the fan (380 x 380), anchored bottom-right:
  `freeda.mini_geometry` returns `(right - w, bottom - h, w, h)` (`freeda.py`).
- `mini_orb._place()` applies that rect with `display=False, animate=False`
  (decision 0070). The window server therefore rescales the surface it already
  has until WebKit repaints into the new viewport.
- The only wide painted surfaces in the launcher page are `#card` and `#dock`,
  both inside `#panel` (`mini_orb.PAGE`). When the window changes from 131 x 131
  to 641 x 194 (or 641 x 380) and back, that wide card is rescaled from the old
  surface and reads as a horizontal band across the middle of the window. The
  orb and the fan markers are siblings of `#panel`, so they are not part of that
  band.
- The panel is open across the fan toggle whenever the box is showing: the two
  share one window on purpose (`body.radial-open` and `body.open`), and
  `mini_orb.refresh_panel` resizes the window for both.

## Consequence

- `_place()` now adds `body.resizing` before the frame change and removes it on
  the second `requestAnimationFrame` after it (`mini_orb._place`);
  `body.resizing #panel { visibility: hidden; }` (`mini_orb.PAGE`) blanks only
  the prompt box for that frame. The orb and the fan markers are untouched, so
  the 0070 fix still holds.
- Guards: `tests/test_mini_orb_fan.py`
  `test_the_prompt_box_is_blanked_while_the_native_window_resizes` and
  `test_the_resize_blanks_the_prompt_box_around_the_frame_change` assert the
  class is added before the frame change and removed after the reflow. Full
  suite **857 -> 859** (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`,
  2026-11-27).
- **UNKNOWN:** that the band is gone on screen. The rescale is a
  window-server/compositor effect a headless test cannot observe. If it
  persists, the next step is the structural one 0070 records: give the orb its
  own window that never resizes and let a second window carry the fan and the
  prompt box. A secondary candidate is the media dock window: `on_layout`
  re-anchors it on every panel change (`freeda.media_dock_anchor`,
  `media_player.relayout_dock`), so it can flash when media is playing.

## Restart path (this surface)

The resize belongs to the standalone **Freeda Mini** launcher (`freeda.py
--mini`), not the workspace or the bridge (decisions 0065, 0068-0070); the
change is live only after that process is relaunched.
