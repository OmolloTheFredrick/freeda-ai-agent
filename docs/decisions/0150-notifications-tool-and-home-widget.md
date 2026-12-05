# 0150: The `notifications` tool drives the Home view's Notifications widget

- Date: 2026-12-05
- Status: confirmed
- Source: owner request — a notifications base tool to set/edit/delete
  notifications, displayed in the improved workspace's Home notifications widget.

## Question

How should Freeda set, edit and delete notifications, and how do they reach the
Home view's Notifications widget?

## Finding

- The Home view (`workspace_home.html`) **already has** a Notifications widget —
  header, unread badge, All/Unread filter, "Mark all read", dismiss buttons, and
  five hard-coded demo rows (`workspace_home.html:917-1068`). Its inline JS
  already filters and dismisses `.notif-row` rows client-side (`:2451-2520`).
- The Home view is static HTML rendered in an iframe (`workspace._home_page()`,
  `workspace.py:4415`; `home_html()`, `:6201`; the workspace sets
  `frame.srcdoc = html`), so it has no direct bridge. Data must be rendered
  server-side into the page.
- The store pattern to copy is `freeda_core/status.py`: a small owner-only JSON
  file under `freeda_core.paths.home()`, written with `paths.write_private`
  (0600/0700), with the text redacted on write.
- Tools are thin `BaseTool` adapters registered in one list (`agent.py:246`) and
  mode-gated by `freeda_tools.json` (`work`/`terminal` = `*`, `chat` an explicit
  list). `status_set`/`status_get` are the closest model.

## Consequence

- New `freeda_core/notifications.py` — the owner-only store: `add`, `edit`,
  `delete`, `mark_read`, `clear`, `items`, `unread_count`, at
  `<home>/principals/owner/notifications.json` (0600, capped at 100, redacted).
- New `notifications_tools.py` — `NotificationsTool` (`name="notifications"`)
  with actions add/edit/delete/mark_read/clear/list; owner only. Registered in
  `agent.py` beside the status tools and added to `freeda_tools.json` (chat mode;
  `work`/`terminal` get it via `*`).
- `workspace.home_html()` now renders the store's items into
  `<!--FREEDA_NOTIFICATIONS-->` and the unread count into
  `<!--FREEDA_NOTIF_BADGE-->`, so the widget shows real data each time Home opens
  (`_notifications_html()` in `workspace.py`). The demo rows were removed from
  `workspace_home.html`.
- Limitation: the widget's own **dismiss / mark-all-read buttons stay
  client-side** (the pre-existing JS), so they don't persist to the store yet.
  Deleting and marking read go through the tool. Wiring the buttons back through
  the iframe to the bridge is an open follow-up.
- Files: `freeda_core/notifications.py`, `notifications_tools.py`, `agent.py`,
  `freeda_tools.json`, `workspace.py`, `workspace_home.html`,
  `tests/test_notifications.py`, `tests/test_workspace_improved.py`.