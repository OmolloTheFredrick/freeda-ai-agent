# 0134: closing a media player must not hang the process

- Date: 2026-12-02
- Status: accepted
- Source: owner report — the close buttons on every media player (mini and large)
  crash the app; it has to be force-stopped from the dock.

## Question

Why does clicking a media player's close button freeze the app, and how should
close work?

## Finding

- The close buttons call the pywebview JS API (`api().close()`), e.g.
  `media_player.py`, `music_player.py`, `radio_player.py`.
- pywebview 6.2.1 runs each JS-API method on a **non-daemon** worker thread
  (`webview/util.py:335`, `Thread(target=_call)`), then delivers the return value
  with `window.evaluate_js(...)` (`util.py:264`).
- Destroying the window *inside* that method stops the Cocoa run loop first, so
  the worker blocks forever in `evaluate_js` (its `AppHelper.callAfter` never runs
  once the loop has stopped). Python then waits forever for that non-daemon thread
  at interpreter exit — the app stays up with no window until a Force stop.
- Reproduced with a hidden pywebview window: a direct destroy printed the line
  after `webview.start()` but never exited (killed at 20 s); a live-thread dump
  showed `Thread-3 (_call)` still alive. Deferring the destroy left only
  `MainThread` and the process exited 0.

## Consequence

- `media_core.destroy_soon(win)` destroys the window about 0.2 s after the JS-API
  call has returned. `media_player.MediaHub.close_window` and
  `radio_player.RadioApi.close` use it, covering music, video, movie and radio, in
  both mini and large mode, and also when the desktop hosts a player in-process.
- Guarded by `tests/test_media_close.py` (5 tests).
- Recorded in `docs/CHANGELOG.md`.