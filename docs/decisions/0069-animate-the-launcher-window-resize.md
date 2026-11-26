# 0069: Animate the launcher window resize so the orb keeps its corner

- Date: 2026-11-27
- Status: superseded by 0070
- Source: plan Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`;
  follow-up to decisions 0065 and 0068.

## Question

After the second fan pass (0068) the markers glide, but the owner still saw the
orb itself jump: on open it snaps to the window's top-left for a moment before
returning to the bottom-right, then the fan plays; on close the orb jitters. What
moves the orb, and what is the smallest change that removes it?

## Finding

- The orb is anchored to the window's bottom-right through CSS only: `#wrap` is
  `position: absolute; inset: 0` with `align-items/justify-content: flex-end`
  (`mini_orb.py` `PAGE`), and the window itself is anchored bottom-right
  (`freeda.py` `mini_geometry` returns `right - w, bottom - h, w, h`). The orb is
  therefore positioned relative to the page viewport, whatever its size.
- `_place()` changed the native frame in one step but with animation off:
  `ns.setFrame_display_animate_(NSMakeRect(...), True, False)` (`mini_orb.py`).
  With `display=YES` the window server paints the window immediately, but WebKit
  has not reflowed the page to the new viewport yet, so the old 131 px page is
  drawn into the larger frame. The orb, being at the old viewport's bottom-right,
  lands in the new window's top-left for that frame — the reported jump. The same
  happens in reverse on the shrink after `_finish_radial_close` (decision 0068).
- Apple documents `setFrame:display:animate:` with `animate:YES` as a smooth
  resize of the window, so the frame change is spread over
  `animationResizeTime`, giving WebKit frames to reflow. The launcher trusted the
  instant path, so it never had that.

## Consequence

- `_place()` now animates the frame change: a new module constant
  `RESIZE_ANIMATES = True` (`mini_orb.py`) is passed as the `animate` argument of
  `setFrame_display_animate_`. The rect is unchanged — still a single step that
  fixes the bottom-right corner — only its application is animated, so the orb
  keeps its screen corner instead of being repainted at the top-left.
- This covers every launcher resize, not just the fan: the same `_place()` grows
  and shrinks the window for the reasoning panel too.
- Guard: `tests/test_mini_orb_fan.py`
  `test_the_native_resize_is_animated` drives `_place()` with a fake `AppKit`
  module and a fake native window, and asserts the frame change is applied with
  `animate=True`. Full suite **846 -> 847**
  (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, 2026-11-27).
- **UNKNOWN:** that the animated path is visibly free of the top-left frame. It
  cannot be observed from a headless test. The owner is asked to confirm after
  the launcher is relaunched; if the orb still flashes, the next step is to stop
  forcing `display=YES` on the resize (let the window server scale the backing
  store through the transition) before considering a heavier redraw method.

## Restart path (this surface)

The resize is the standalone **Freeda Mini** launcher (`freeda.py --mini`), not
the workspace or the bridge (decisions 0065, 0068); the change is live only after
that process is relaunched.
