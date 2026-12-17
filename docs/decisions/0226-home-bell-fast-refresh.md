# 0226: The Home re-syncs fast enough to surface a new bell notification

- Date: 2026-12-17
- Status: accepted
- Source: the owner's live Ihsan test — the macOS banner fired on the bridge's first
  tick, but the Home bell only updated after a workspace restart

## Question
The Home bell is rendered server-side per `home_html()`, so how soon does a notification
written by another process (the bridge) appear, and can it be prompt without a restart?

## Finding
- The improved Home already re-syncs through `refreshHomeIfVisible` → `HomeSync.sync()`
  (`workspace_improvements.html`), which fetches `home_html()` and merges only the
  changed top-level `[data-widget]` regions; the iframe is never reloaded.
- `#notifBellWrap` carries `data-widget="notifications"` and is top-level, so a new
  notification changes that region. `FreedaHome.refreshWidget('notifications', …)`
  morphs it in place and rebinds the rows (`bindBellRow` via `bindNewNodes`), so the
  bell button's handler survives.
- The interval was **60 s** (decision 0197), so a new notification could take up to a
  minute to show; restarting the workspace side-stepped the wait but was unnecessary.
- The workspace has **no live channel** to the bridge (no websocket into it), so a true
  push is not available without new plumbing; polling is the mechanism.
- `home_html()` renders in about **6 ms** (measured, demo off and on), and the 120 s
  caches keep the periodic re-render cheap.

## Consequence
- `HOME_REFRESH_MS` drops from `60000` to **`3000`** in `workspace_improvements.html`, so
  a new bell item appears within ~3 s of the write while Home is visible.
- Still visibility-gated and diff-based: a hidden or backgrounded Home does nothing, and
  unchanged widgets are not touched.
- The 120 s server caches are unchanged; the Ihsan live read still happens at most once
  per cache expiry.
- A real push (bridge → workspace) remains an open item if 3 s ever matters.