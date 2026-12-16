# 0193: Outlook mail in the Home inbox widget

- Date: 2026-12-14
- Status: accepted
- Source: the owner's clarification — the **Home inbox widget** (not the `email`
  tool) should also read Outlook; scope §12 of `docs/HOME_INBOX_WIDGET_PLAN.md`
  (branch `docs/home-inbox-outlook`)

## Question

How does the Home inbox card show the owner's Outlook mail beside Gmail?

## Finding

- The widget was **Gmail-only**: `_gmail_inbox_html()` →
  `_INBOX_CACHE` → `gmail_inbox.fetch()`. Outlook in the Home view was the
  **calendar** only (`_outlook_calendar_*`); no Outlook mail path existed.
- `o365_list_mail {folder:"inbox", limit:N}` returns the newest inbox messages
  with `is_read`, `from_name`, `subject`, `body_preview`, `local_timestamp` and
  `outlook_url` (verified live 2026-12-14: 25/25 unread). `o365_search_mail` with
  **no query** returns non-JSON, so the read layer uses `o365_list_mail`.

## Consequence

- New `outlook_inbox.py`: `enabled()` (both `FREEDA_HOME_INBOX` and
  `FREEDA_OFFICE_365`), `available()`, `setup_hint()`, and
  `fetch(limit, *, session=None)` → unread rows
  `{id, sender, subject, snippet, ts, source:"outlook", url}`, newest first;
  never raises.
- `workspace.py`: `_OUTLOOK_INBOX_CACHE` (TTL 120 s) + `_outlook_inbox_fetch`;
  `_gmail_inbox_html` merges Gmail + Outlook, sorts by time, and the badge shows
  the **combined** unread count; `_inbox_rows_html` is **source-aware** (Outlook →
  `outlook_url` + a violet "Outlook" chip, Gmail unchanged); `inbox_refresh`
  refreshes both.
- Gate: rows appear only when `FREEDA_HOME_INBOX` **and** `FREEDA_OFFICE_365` are
  both on — mirroring the calendar widget's Outlook merge. With the flag off the
  widget is exactly today's Gmail view. Owner-only; metadata only; no bodies.

Verified: `tests/test_home_inbox.py` (**23**, +5) with a fake Gmail service and a
fake Outlook session; a live read renders 5 Gmail + 5 Outlook rows (badge
"10 unread", 5 "Outlook" chips); full suite **1,536 passed, 5 failed** (the same
five pre-existing). Highest decision on this branch was 0191; 0192 is taken by
the in-flight `feat/outlook-email-bulk` branch, so this is **0193**.
