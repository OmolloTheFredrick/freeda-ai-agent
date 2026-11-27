# 0081: Forwarded M-PESA SMS also earn live notices

- Date: 2026-11-27
- Status: accepted (code ships behind `FREEDA_RECENT_UPDATES` + `FREEDA_MPESA_MESSAGES`)
- Plan: `docs/RECENT_UPDATES_PLAN.md` (R2); follows decisions 0079 and 0080.

## Question

An M-PESA SMS can reach the Mac two ways: the phone gateway posts it to
`/api/mpesa/sms`, or iOS Text Message Forwarding puts it in
`~/Library/Messages/chat.db`, which :mod:`mpesa_messages` copies into the same
store. R2 wired a live notice into the first path only. Should the forwarded
path banner too, and how do we avoid replaying a backlog?

## Finding

- `mpesa_gateway.create_app(token, on_ingest=...)` emits a notice for accepted,
  non-duplicate gateway rows (decision 0080).
- `mpesa_messages.sync()` is pull-only: `mpesa_tool` calls it when the owner
  asks. It returned counts only, so no caller could know *which* rows were new.
- The notices poll covers `email,jira`; banking is deliberately not polled, so
  rows ingested by the Messages reader produced nothing at all.
- The reader is read-only on `chat.db` and idempotent (a cursor file), so a
  recurring sync is cheap and safe; it shares the store and balance parser with
  the gateway path.

## Consequence

- `mpesa_messages.ingest_message` now also returns the stored `reference`, and
  `sync()` returns `new_references` for the rows it accepted (an extra key;
  the "counts only" contract for callers that ignore it is unchanged).
- New `recent_notices.transaction_notices(references)` maps each reference
  through `mpesa_store.notice_for_reference` and shapes a banner with
  `banking_notice`. It is deduped by the same `~/.freeda/recent_notices.json`
  state as every other notice.
- **Freshness rule.** A row older than `max(1 hour, 4 × poll interval)` is
  remembered as seen but not announced, so a first sync or a wake-from-sleep
  does not replay history. A genuinely new SMS banners.
- `_notices_loop` syncs the Messages reader first (only when
  `mpesa_messages.enabled()`), then polls mail and Jira. Both flags must be on:
  with either off, the loop behaves exactly as before.
- The gateway path is untouched, so the two ingress routes cannot double-banner
  the same transaction (different rows, different references).
- Notices still carry derived fields only (type, amount, counterparty) — never
  the SMS body or a full phone number when a name parsed.

## Verification

- `pytest tests/ -q`: 931 → 934 passed. New: `sync` reports references; fresh
  rows banner once, stale rows stay quiet, repeats are deduped.
- Live: a manual sync ingested 14 transactions and 12 balances (cursor
  35 → 78) with no banner, which is the intended quiet-backlog path. A real
  banner from a newly forwarded SMS is UNKNOWN until one arrives.
