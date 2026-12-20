# 0223: Ihsan scan cycle — Slice B (the bridge loop, notice and pool entry)

- Date: 2026-12-17
- Status: accepted
- Source: `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md` Slice B; the owner asked to proceed

## Question
How does the demo turn the one-shot fixture scan into a timed live-inbox cycle without adding
authority, and where do a flagged email's two signals (notice and Home notification) go?

## Finding
- **The bridge owns the schedulers.** `_reflection_loop`, `_career_loop`, `_pm_loop`, `_brief_loop`
  and `_notices_loop` are created in `serve()` and cancelled in its `finally`. A new
  `_ihsan_scan_loop` follows the same shape: `asyncio.sleep(30)` settle, `maybe_run` through
  `asyncio.to_thread`, log-and-retry, then sleep `interval()` (`mobile_bridge.py:1830`).
- **Three gates.** `scan_cycle.enabled()` requires `FREEDA_IHSAN_SCAN_CYCLE` **and**
  `wiring.enabled()` (`FREEDA_IHSAN_DEMO`) **and** `live.enabled()` (`FREEDA_IHSAN_DEMO_LIVE`).
  With any one off the loop does nothing, so the flag-off path is unchanged.
- **Dedupe is inherent.** `scans.scan_once` (decision 0222, Slice A) returns `added` — only ids not
  already in `scans.json` — and `flagged` is the `needs_ceo`/`possible_fraud` subset of `added`, so a
  re-read never re-notifies.
- **The first run seeds silently.** After `fixtures.reset()` there is no `meta` block, so `run_once`
  records the inbox and announces nothing — the same `first_run` rule `recent_notices.poll` uses
  (`recent_notices.py:227`). This stops enabling the cycle from replaying the inbox.
- **D5 delivery.** `recent_notices.emit(notices, push=push_event, notify=desktop_notify)`: a macOS
  banner and a phone push. The phone app's global handler has no outside-turn `notice` branch
  (decision 0080, R2.1), so today the notice reaches **macOS + Home, not the phone**.
- **D7 writes as the owner.** `notifications.add` is owner-only (`notifications.py:66`), and
  `_role_of("ihsan-ceo")` is not `owner`, so the cycle passes `access.OWNER_LOCAL`. The entry is
  `source="ihsan"`, level `warning`/`critical`, and `target={"widget":"ihsan-scans","mail_id":<id>}`.
  The demo principal cannot write the owner's pool; the cycle must not try.
- **Jobs propose.** The cycle opens no approval card and sends nothing.

## Consequence
- Ship `freeda_core/ihsan_demo/scan_cycle.py`, `_ihsan_scan_loop` in `mobile_bridge.py`, and
  `--scan`/`--scan-loop` in the demo CLI, all behind `FREEDA_IHSAN_SCAN_CYCLE` (default off).
- `notifications.add`/`edit` gain an optional, redacted, capped `target`. It lands in **Slice B**
  rather than Slice C because B writes the pool entry; Slice C only consumes it in the Home bell
  (a small sequencing deviation from the plan's Slice C list).
- The phone notice stays the R2.1 follow-up; the demo accepts macOS + Home for now.