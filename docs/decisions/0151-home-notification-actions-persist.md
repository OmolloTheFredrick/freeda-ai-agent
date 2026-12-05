# 0151: The Home widget persists dismiss / mark-read through the host bridge

- Date: 2026-12-05
- Status: confirmed
- Source: owner request ("Proceed") — decision 0150 left the widget's dismiss and
  mark-all-read buttons acting on the DOM only.

## Question

The Home view is a static page in an iframe with no bridge of its own, so its
Notifications widget could not persist a dismiss or a mark-read. How should those
actions reach the store?

## Finding

- The Home page is an iframe with `srcdoc` set from `bridgeCall('home_html')`
  (`workspace_improvements.html:1838-1864`; frame markup `:884`). It has no
  `bridgeCall` of its own, and a `srcdoc` iframe's origin is opaque.
- The widget's JS (`workspace_home.html`) already filtered and dismissed rows
  client-side, and each row carries `data-notif-unread` (`dataset.notifUnread`).
- `WorkspaceApi` is the host's bridge surface (`workspace.py`), where new
  methods are callable as `bridgeCall('<method>')`.

## Consequence

- `freeda_core/notifications.mark_all_read(principal)` added (bulk read).
- `WorkspaceApi` gained owner-only `notifications_delete(nid)`,
  `notifications_mark_read(nid)` and `notifications_mark_all_read()`, each
  returning `{ok, unread}`.
- The Home widget posts `{freeda: 'notifications', action: delete|read|read_all,
  id}` to `window.parent`; the host page listens for it (guarding `event.source`
  is the Home frame), calls the matching bridge method, then re-fetches
  `home_html` and re-renders the widget so the rows and the unread badge stay in
  sync. Rendered rows now carry `data-notif-id`.
- Rejected: giving the iframe its own bridge (it is sandboxed and origin-less);
  a polling endpoint (the action is a one-shot write, not a read).
- Files: `freeda_core/notifications.py`, `workspace.py`,
  `workspace_home.html`, `workspace_improvements.html`,
  `tests/test_notifications.py`, `tests/test_workspace_improved.py`. Committed
  `c620499`.
- Live behaviour in the workspace is **UNKNOWN** until exercised on screen; the
  unit tests cover the store, the bridge methods, and the wiring strings.