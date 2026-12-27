# 0197: The Home widgets refresh on a visibility-gated timer

- Date: 2026-12-15
- Status: accepted (the interval was shortened to 3 s by 0226)
- Source: the owner asked how often the inbox and calendar widgets update, then
  chose a lightweight periodic refresh

## Question

The Home inbox and calendar caches are pull-based with a 120 s TTL, but nothing
re-renders Home while it stays open, so the widgets can show data older than the
TTL indefinitely. How should Home refresh periodically without a backend scheduler?

## Finding

- `home_html()` renders from per-process caches (TTL 120 s) and sets
  `data-refresh="1"` only when a cache is cold/stale; the page then asks the host to
  pull once (`workspace_home.html:3331-3349`). So data refreshes **only when Home is
  rendered**, and `showHome` loads it just once (`workspace_improvements.html:1841-1844`).
- The repo's only cross-cutting scheduler is the mobile bridge's asyncio loops
  (`_reflection_loop` / `_career_loop` / `_notices_loop`, 900 s each,
  `mobile_bridge.py:1711-1827`), but those run in the **bridge** process, not the
  desktop workspace, so they cannot refresh the workspace's own caches. The S0
  `freeda_core/scheduler.py` is planned, not built.
- The desktop workspace already runs small visibility-gated JS polls (the
  model-info poll at `workspace.py:4262`), so a page timer matches the codebase.

## Consequence

- `workspace_improvements.html` adds `refreshHomeIfVisible`, on
  `setInterval(..., HOME_REFRESH_MS = 60000)`. It returns early unless the Home view
  is displayed and the window is not backgrounded, re-fetches `home_html` through the
  existing bridge, and restores the iframe's scroll position so the rebuild is not
  jarring.
- No backend change and no new flag; dormant whenever Home is hidden. Worst-case
  staleness while Home stays open is bounded by the 60 s tick plus the 120 s TTL.

Verified: `tests/test_workspace_improved.py` (string-hook test); full suite **1,555
passed, 5 failed** (the same five pre-existing). Highest decision was 0196.