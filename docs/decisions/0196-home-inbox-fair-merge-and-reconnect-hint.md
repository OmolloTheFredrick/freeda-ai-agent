# 0196: The Home inbox merges both accounts fairly, and a rejected sign-in reads as a reconnect hint

- Date: 2026-12-15
- Status: accepted
- Source: the owner saw only Outlook rows after re-authorizing Gmail, then asked
  why the newer Gmail mail did not appear

## Question

With Gmail and Outlook merged into one Home inbox list, how do we keep one busy
inbox from hiding the other — and how should a rejected Gmail sign-in read?

## Finding

- The merged list was built as one flat list, sorted purely by time and capped at
  `_INBOX_EXPANDED = 15` (`workspace.py`, `_gmail_inbox_html`). When one source's
  newest rows are all newer than the other's, the quieter inbox disappears: a live
  check on 2026-12-15 (15 Gmail + 15 Outlook unread rows) collapsed to **15 Gmail,
  0 Outlook**, because every Gmail row was newer than every Outlook row.
- `gmail_client.is_configured()` is True from the token **file and scopes** alone,
  so a saved token whose refresh token has been revoked still counts as
  "configured". The next read then failed: `authorize(interactive=False)` raised
  `FileNotFoundError: no usable Gmail token …`, which the widget showed as a raw
  "Could not read Gmail: …" rather than a reconnect hint. (Confirmed 2026-12-15:
  the saved token's refresh raised `invalid_grant: Token has been expired or revoked`.)

## Consequence

- `workspace._merge_inbox_sources` interleaves the sources one row per source in
  turn (each source ordered unread-first, newest-first by `_inbox_source_order`)
  up to `_INBOX_EXPANDED`, so a chatty inbox cannot crowd another off the card; a
  single non-empty source keeps its own order. This **deviates from plan §13.2**
  ("merge, sort by time desc, cap 15"). Recorded as plan §14.
- `gmail_client.ReauthRequired` (with the user-facing `REAUTH_HINT`) distinguishes a
  **rejected** saved sign-in from a token that is simply absent (still
  `FileNotFoundError`). `gmail_inbox.fetch` maps it to `REAUTH_HINT`, and
  `gmail_inbox.error_note` shows that verbatim, so the card reads
  "Gmail needs reconnecting: … run `python gmail_client.py auth`" instead of a raw
  read error.

Verified: `tests/test_home_inbox.py` + `tests/test_gmail_auth.py` (**42**) with fake
services; full suite **1,553 passed, 5 failed** (the same five pre-existing). Highest
decision on this branch was 0195, so this is 0196.
