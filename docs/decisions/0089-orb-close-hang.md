# 0089: the large orb's close button hung the process

- Date: 2026-11-27
- Status: accepted
- Source: owner — "pressing the close button on the large orb causes a hang or
  crash; the close button should close the large orb"

## Question
Why did the large orb's ✕ (`onclick="pywebview.api.close_all()"`, wired to
`_close_all`) hang instead of closing the window, and what is the safe fix?

## Finding
- A pywebview `js_api` call runs on a worker thread and returns its result with
  `evaluate_js`, which queues the JS callback on the main loop and then blocks on
  `JSResult.result_semaphore.acquire()` until the main thread runs it
  (`.venv/.../webview/util.py:247` `js_bridge_call`; `platforms/cocoa.py:895`
  `evaluate_js`).
- `_close_all` calls `Window.destroy()` -> `AppHelper.callAfter(self.window.close)`
  (`cocoa.py:758`). When the last window closes, `windowWillClose_` calls
  `BrowserView.app.stop_` and the run loop ends (`cocoa.py:95-118`) **before** the
  queued JS completion runs, so the semaphore is never released. The worker
  `Thread` is not a daemon (`util.py:335`), so the interpreter waits on it at
  shutdown: the window disappears but the process hangs.
- An **off-screen pywebview probe** (`close_probe.py`) reproduced it exactly:
  `bug` (destroy before the call returns) -> HUNG; an immediate worker thread
  delegating the destroy -> HUNG (same race); a `threading.Timer` teardown ->
  exits rc=0; a no-JS control -> exits rc=0.
- `BarApi`, `SysApi`, `JiraApi`, `NewsApi`, the three `assistant.configure
  (close_all=...)` callbacks and `recent_work.attach(..., _close_all)` all called
  `_close_all` straight from a `js_api` handler, so every surface shared the bug.

## Consequence
- New `_close_all_soon` schedules `_close_all` with `threading.Timer(0.3, ...)`,
  so the `js_api` call returns and its completion fires before any window is
  destroyed. Every `js_api` close path routes through it; `_close_all` itself is
  unchanged for internal, non-JS callers.
- End-to-end: a live large orb at 560x820 exited cleanly (rc=0) after a synthetic
  click on its ✕, with no hang.

## Status
confirmed — probe reproduction and an end-to-end live close.
