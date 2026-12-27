# 0206: A flag-gated live inbox for the Ihsan demo

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked for the `LiveInbox` adapter that the earlier proposal
  described; the demo ran on fixture emails.

## Question

How does the Ihsan demo read the owner's real inbox without changing the demo's
workflows, its authority gate, or the tests?

## Finding

- The `email` tool exposes one read surface with `account` in `{gmail, outlook}`
  (`email_tool.py:89`), and two clean read layers already exist:
  `gmail_inbox.fetch(limit, query, service=…)` and `outlook_inbox.fetch(limit, session=…)`.
  Both return metadata rows `{id, sender, subject, snippet, ts, read, …}` — **no body**.
- `gmail_client` keeps one long-lived `httplib2` connection that is not thread-safe;
  `gmail_inbox._FETCH_LOCK` serialises Gmail reads to avoid an SSL record-layer failure.
- `MockM365` (the demo tenant) is already the seam: its `messages()`/`message()` are
  the only inbox methods the workflows use, and `calendar`/`deadlines`/`commitments`/
  `voice_note`/`document`/`drafts`/`sent` are independent of them.

## Consequence

- New `freeda_core/ihsan_demo/live.py`: `LiveInbox(MockM365)` overrides only
  `messages()`/`message()`, reading `gmail_inbox` + `outlook_inbox`, merging newest
  first and capping at the limit. Ids are namespaced `gmail:<id>` / `outlook:<id>` so
  the accounts cannot collide and a held draft keeps a stable id. Rows map to the demo
  shape `{id, from, subject, received, body}`; classification/fraud/injection come from
  content, exactly as for fixture mail.
- `build_tenant()` returns `LiveInbox` only when `FREEDA_IHSAN_DEMO_LIVE` is on (default
  off), else `MockM365`; `run_send`, `walkthrough` and `dashboard.collect` use it.
  Calendar, deal, deadlines, commitments and voice note stay the mock.
- The list read uses each account's `snippet` as `body`; `message(id)` fetches the full
  body (Gmail `format=full` under `gmail_inbox._FETCH_LOCK`; Outlook `o365_get_mail`
  `body_format=text`), and falls back to the snippet on any error. A source failure is
  recorded in `last_errors`, never raised; it never sends or changes mail.
- Evidence: `tests/test_ihsan_live_inbox.py` **7 passed** (flag off → mock; flag on →
  live; merge/newest-first; a failed source skipped; full body + fallback; triage flags
  a live fraud/injection from content; registers stay mock); demo files 60 passed; full
  suite **1,708 passed / 5 pre-existing failed**.
- **UNKNOWN:** the exact JSON shape `o365_get_mail` returns (the reader tries
  `body_text/body/content/bodyPreview` then the raw text) and the Gmail full-body
  extraction were not verified against a real account — no live call was made; tests use
  injected fakes.
- Highest decision was 0205.