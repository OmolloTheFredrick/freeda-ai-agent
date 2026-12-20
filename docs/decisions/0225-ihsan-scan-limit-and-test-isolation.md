# 0225: Ihsan scan limit reaches the live reader; Ihsan flags pinned in tests

- Date: 2026-12-17
- Status: accepted
- Source: the owner's live test (the 6 test emails; "Fix the limit")

## Question
Why did `FREEDA_IHSAN_SCAN_LIMIT=10` still scan only 5 emails, and why did the suite go
red once `FREEDA_IHSAN_DEMO_LIVE=1` was added to `.env`?

## Finding
- **The limit never reached the reader.** `scan_cycle.run_once` called `live.build_tenant()`
  with no limit, and `build_tenant` constructed `LiveInbox(root=root)` with its **default
  limit (5)**; `scans.scan_once`'s `limit` only sliced an already five-row list. So the live
  scan read the 5 newest messages and dropped the oldest of the owner's 6 test emails — the
  `[IHSAN DEMO 5/5]` fraud one — which is why it never flagged.
- **`.env` leaked into the suite.** `mobile_bridge` and `workspace` call
  `load_dotenv(..., override=True)` at import/startup. Once `.env` carried
  `FREEDA_IHSAN_DEMO_LIVE=1`, a test import pulled it into the process, so
  `home.inbox_rows()` served live rows where `test_inbox_rows_carry_mail_ids` expected the
  fixtures. The full suite failed while the isolated Ihsan run passed.

## Consequence
- `live.build_tenant(root, *, limit=None)` forwards the limit to `LiveInbox` (which still
  clamps it to `DEFAULT_LIMIT`…`MAX_LIMIT`), and `scan_cycle.run_once` passes `limit()`. So
  `FREEDA_IHSAN_SCAN_LIMIT` now actually controls how many messages a tick reads.
- `tests/conftest.py` gains an autouse `_isolate_ihsan_flags` fixture that pins
  `FREEDA_IHSAN_DEMO`, `FREEDA_IHSAN_DEMO_LIVE` and `FREEDA_IHSAN_SCAN_CYCLE` off per test;
  a test that wants the demo sets the flags itself with `monkeypatch`. The suite is green
  regardless of the developer's `.env`.
- The owner restarts the **bridge** to pick up the new limit.