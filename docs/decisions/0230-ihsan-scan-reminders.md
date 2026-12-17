# 0230: the Ihsan scan adds an owner reminder for flagged mail

- Date: 2026-12-17
- Status: accepted
- Source: owner request (the scan should add notifications and reminders where
  necessary); follows 0223.

## Question

May the timed Ihsan scan add a reminder, not only a notice and a Home
notification?

## Finding

- `freeda_core/ihsan_demo/scan_cycle.py::run_once` already notices and pools new
  flagged mail (`_notice`, `_pool`), and `scans.scan_once` reports only genuinely
  new ids in `flagged` (`scans.py:217`: `flagged = [mid for mid in added ...]`).
- The demo's authority model lists `set_reminder` at Level 1 ("act"),
  `freeda_core/ihsan_demo/policy.py:38`, so a reminder is inside the model.
- `freeda_core/reminders.py::add` is owner-only and carries a `source` field that
  is a natural dedup key.

## Consequence

- Behind `FREEDA_IHSAN_SCAN_REMINDERS` (default off), each new flagged mail adds
  one reminder: a suspected fraud is due +2 h; a needs-the-CEO mail is due the
  next 09:00 in the brief's timezone (fallback +12 h). `source` is
  `ihsan:<mail_id>:fraud|ceo`, so a repeat tick adds nothing.
- Reminder text is derived only (the short subject), never the body — the same
  rule the notice and pool paths already follow for untrusted mail.
- The seeded tick and the flag-off path are unchanged. As with 0229, a due
  reminder does not banner until the `_reminders_loop` (EV2) lands.