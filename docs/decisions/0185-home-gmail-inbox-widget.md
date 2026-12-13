# 0185: The Home inbox card reads the owner's real Gmail

- Date: 2026-12-11
- Status: accepted
- Source: `docs/HOME_INBOX_WIDGET_PLAN.md` (rev 0.1), implemented on branch
  `feat/config-modes-json`; owner chose "reuse the existing card" and "newest
  unread" when asked

## Question

How should the Home **Email Inbox** card show the owner's real Gmail without
blocking Home, and where should the real list render now that the card is a
native widget rather than the small placeholder the plan assumed?

## Finding

The plan's §3 "current state" is stale. The read path and the widget pattern
both already exist:

- The card is no longer the old mock popup: `workspace_home.html` has
  `<article id="email-inbox-card">` as a `cos-card` (the same chrome as
  Notifications/Reminders) with Folders/Categories/Filters columns and their
  toggles. The `toolResponses.inbox` mock and its triggers (`activateTurn`, the
  `/inbox` slash item, the telemetry link) still exist but are separate from the
  card.
- The read path exists and was configured on 2026-12-11: `gmail_client.build_service`
  (built once per process, `_SERVICE`), `is_configured`, `setup_hint`, scope
  `gmail.modify`. `recent_updates.EmailSource.fetch` is the read precedent
  (`messages().list(q=EMAIL_NEEDS_ACTION_QUERY)` then `messages().get(format="metadata")`).
- The Home view is an iframe with `srcdoc` and **no bridge**: actions go by
  `postMessage` to the host, which calls the `js_api` (`bridgeCall`) and re-renders
  `home_html`. A `js_api` call runs on a worker thread, so a blocking Gmail read
  does not freeze the GUI.
- `home_html()` (in `workspace.py`) is the server render and must not call Gmail
  itself (it runs on the UI thread).

The plan wanted a **new** `<article id="inbox-widget-card">`, which would give
Home two inbox cards beside the card the owner had just rebuilt. The owner chose
to **reuse the existing card** and to show **newest unread** (`in:inbox is:unread`).

## Consequence

- New read layer `gmail_inbox.py` (`enabled`, `available`, `setup_hint`,
  `items`, `fetch`) behind `FREEDA_HOME_INBOX` (default off). `fetch` never
  raises: a failure is `([], "<reason>")`; `items` returns rows only. Rows are
  metadata only (`id, sender, subject, snippet, when, ts`), no bodies.
- `recent_updates.EmailSource.fetch` now calls `gmail_inbox.fetch`, so there is
  one list-and-get implementation; it keeps its own needs-action query.
- `workspace.py` renders from a module cache (`_INBOX_CACHE`, TTL 120 s) so
  `home_html()` never blocks; `WorkspaceApi.inbox_refresh()` (bridge thread) is
  the only writer. The card's body is chosen by a `<!--FREEDA_INBOX_MODE-->`
  marker: flag off → the current demo body (and badge "3 Unread"), unchanged;
  flag on → the live unread list, a Refresh button, and a loading / setup /
  "all caught up" note.
- Refresh is pull-based, not a server push: on load the page posts
  `{freeda:'inbox', action:'refresh'}` when it needs data, and the Refresh button
  posts the same; the host bridges it to `inbox_refresh` and re-renders. This
  replaces the plan's §4.3 "background thread that re-renders when rows land"
  (there is no server→iframe push), with the same first-paint-never-blocks result.
- Read-only: no approval card, owner only, everything HTML-escaped, scope stays
  `gmail.modify`. Row click opens the thread in Gmail.

Verified: `tests/test_home_inbox.py` (12) plus additions to
`tests/test_workspace_improved.py`; full suite **1,479 passed, 5 failed** (the
same five pre-existing). No live Gmail call in the suite.

Highest decision number was 0184, so this is 0185.
