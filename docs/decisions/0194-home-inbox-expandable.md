# 0194: The Home inbox list expands from 5 to 15 ("Show more")

- Date: 2026-12-14
- Status: accepted
- Source: owner's request; scope §13 of `docs/HOME_INBOX_WIDGET_PLAN.md`

## Question

How does the Home inbox widget show the newest 5 across all inboxes, then expand to a scrollable 15?

## Finding

- The widget rendered a fixed **`_INBOX_LIMIT = 5` per source** (`gmail_inbox.fetch`,
  `outlook_inbox.fetch`), merged and time-sorted, with no expand control.
- Rows render into `#inbox-reply-live` (`<!--FREEDA_INBOX-->`); the live/demo switch and
  Refresh are client JS in the iframe (no read bridge).

## Consequence

- One merged list, **unread first then read** (each newest-first), capped at
  **`_INBOX_EXPANDED = 15`**; the mini shows **`_INBOX_PREVIEW = 5`**. Fetch
  **`_INBOX_FETCH = 15`** per source with `_INBOX_QUERY = "in:inbox"`, so Gmail contributes read
  mail too (`gmail_inbox` rows gain a `read` flag from `labelIds`; `outlook_inbox` keeps read rows
  with `read`).
- Rows past the 5th carry `inbox-extra hidden`; a new `<!--FREEDA_INBOX_MORE-->` renders a
  "Show more" button when rows > 5. The iframe JS reveals the extras, turns the list into a scroll
  region (`#inbox-reply-live.inbox-expanded`), toggles to "Show less", and **remembers the state in
  `localStorage`** across a Home re-render. No network on expand.
- Badge = the unread count shown (≤15), else "Recent". Owner-only; metadata only.

Verified: `tests/test_home_inbox.py` (**29**, +6); full suite **1,542 passed, 5 failed** (the same
five pre-existing). Highest decision on this branch was 0193, so this is 0194.
