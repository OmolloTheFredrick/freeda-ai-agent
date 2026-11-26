# 0070: Stop forcing the synchronised, animated launcher frame change

- Date: 2026-11-27
- Status: accepted
- Source: plan Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`;
  supersedes decision 0069.

## Question

Decision 0069 animated the launcher's native frame change so the orb would keep
its bottom-right corner. The owner reports it made the move worse: on open the orb
"animates smoothly towards the top left, jerks back to the bottom right and the
apps fan out smoothly"; on close the orb "disappears further towards the unseen
bottom right of the screen then jerks back to the visible bottom right". Why does
animating the frame change move the orb instead of holding it, and what frame
change keeps it still?

## Finding

- The launcher grows and shrinks its native window between the orb (131 px),
  panel and fan sizes, always anchored bottom-right: `freeda.mini_geometry`
  returns `(right - w, bottom - h, w, h)` (`freeda.py`), and `mini_orb._place()`
  applies that rect with `NSWindow.setFrame_display_animate_` (`mini_orb.py`).
- The orb is positioned by CSS relative to the page viewport, not the window
  origin: `#wrap { position: absolute; inset: 0; ... flex-end }` with `#orbbox`
  at its bottom-right (`mini_orb.py` `PAGE`). So the orb sits in the window's
  bottom-right only *after* WebKit has reflowed the page to the new viewport.
- Until that reflow the content is drawn at the window's top-left. With
  `animate=YES` (decision 0069) the frame origin slides up-left by the size delta
  over the resize animation while the content stays pinned to the window's
  top-left, so the orb is carried to the top-left and then snaps to the
  bottom-right when the animation ends and WebKit repaints. On close the origin
  moves down-right, carrying the orb off the bottom-right edge before it snaps
  back. That is exactly the reported motion. So `animate=YES` does **not** give
  WebKit frames to reflow during the resize, which was 0069's assumption.
- With `display=YES` and animation off (the code before 0069) the window server
  paints the stale old-size page into the new frame the same way, for a single
  frame — the "couple of milliseconds" jerk the owner first reported. Forcing the
  display (`display=YES`) is what makes the stale page paint synchronously.

## Consequence

- `_place()` now calls `setFrame_display_animate_` with `display=False` and
  `animate=False`. Two named constants, `RESIZE_DISPLAYS = False` and
  `RESIZE_ANIMATES = False` (`mini_orb.py`), carry the reason. Leaving the display
  to the normal cycle lets the window server move and rescale the surface it
  already has under the same bottom-right anchor until WebKit repaints, instead of
  the app painting the stale top-left page; and no animation means the content is
  never carried to the top-left in the first place. The rect is unchanged: still
  one step that fixes the bottom-right corner.
- Guard: `tests/test_mini_orb_fan.py`
  `test_the_native_resize_does_not_force_display_or_animate` drives `_place()`
  with a fake `AppKit` module and a fake native window and asserts the frame
  change is applied with `display=False, animate=False`. Full suite **847 -> 847**
  (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, 2026-11-27).
- **UNKNOWN:** that the orb is now visibly still. The stale-paint behaviour is a
  window-server/compositor effect that a headless test cannot observe, and the
  owner is the only one who can see it. If the orb still moves, the next step is
  structural: give the orb its own native window that never resizes, and let a
  second window carry the fan and panel, so the resizing surface never holds a
  visible orb.

## Restart path (this surface)

The resize belongs to the standalone **Freeda Mini** launcher (`freeda.py --mini`),
not the workspace or the bridge (decisions 0065, 0068, 0069); the change is live
only after that process is relaunched.
