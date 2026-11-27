# 0073: Never run evaluate_js inside the launcher's main-thread frame work

- Date: 2026-11-27
- Status: superseded by 0074
- Source: report that the relaunched launcher "crashed/hang when I clicked on
  it", after decision 0072.

## Question

After 0072 the launcher hung on the first click of the orb. Why?

## Finding

- `mini_orb._place()` runs its frame change inside `work()`, which `_on_main`
  posts with `PyObjCTools.AppHelper.callAfter` (`mini_orb._on_main`), so it runs
  on the main thread.
- 0072's first cut called `_js(...)` from inside `work()` to add and remove
  `body.resizing`. `_js` calls `window.evaluate_js` (`mini_orb._js`), and
  pywebview's macOS backend queues the script with `AppHelper.callAfter(eval)`
  and then waits on a semaphore for the answer
  (`webview/platforms/cocoa.py`, `BrowserView.evaluate_js`). A semaphore wait on
  the main thread for work queued to that same main thread never returns: the
  launcher froze on the first orb click, which is the first `_place()`.
- The process stayed alive at about 1% CPU (sleeping on the semaphore); it had
  not exited, so it looked like a hang rather than a crash.

## Consequence

- `_place()` now blanks the box on the caller's thread before it posts `work` to
  the main thread, and schedules the reveal after the post; `work()` no longer
  calls `_js`. `_on_main` and `evaluate_js` both queue with `callAfter`, so FIFO
  order still gives blank -> frame -> reveal.
- Guard: `tests/test_mini_orb_fan.py`
  `test_the_resize_blanks_the_box_before_posting_to_the_main_thread` records what
  the caller had run when `_on_main` is called, and asserts the blank is already
  there and the frame change is not. Full suite **859 -> 860**
  (`PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, 2026-11-27).
- General rule for this module: nothing that calls `_js` may sit inside a
  function passed to `_on_main`.

## Restart path (this surface)

The hung Freeda Mini process was terminated and relaunched; the change is live
in the new one.
