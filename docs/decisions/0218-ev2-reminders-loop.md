# 0218: EV2 — the due-reminder loop

- Date: 2026-12-17
- Status: confirmed
- Source: **EV2** of `docs/REMINDER_EVENTS_PLAN.md` r2 (owner: "Proceed").

## Question

Ship EV2: fire a due reminder once — an owner-hook event plus a desktop banner and a
phone push — and let a snoozed or re-dated reminder fire again.

## Finding / what shipped

- `freeda_core/reminders.py`:
  - `fire_due(*, announce=None, deliver=None, now=None)` is the scheduler's writer. It
    reads the store once, takes each undone reminder whose `due` has passed and whose
    `notified_at` is unset, runs `announce(item)` then `deliver(item)`, then stamps
    `notified_at`/`updated` so it fires once; returns the items fired.
  - `loop_enabled()` reads `FREEDA_REMINDERS_LOOP` (a true word only).
  - `snooze` (`:189`) and `edit(due=…)` (`:140`) now **pop `notified_at`**, so a snoozed
    or re-dated reminder fires again.
- `mobile_bridge.py`: `_reminders_loop` (30 s tick, first after a 45 s settle) runs
  `reminders.fire_due` via `asyncio.to_thread`; `_announce_reminder` emits
  `reminder.due` on the EV1 bus and `_deliver_reminder` banners/pushes through
  `recent_notices.emit([notice], push=push_event, notify=recent_notices.desktop_notify)`.
  The task is created in `serve()` beside the other loops and cancelled in `finally`.
- The loop runs **in the bridge** but reads the one shared `reminders.json`, so a
  reminder added on the desktop or launcher still fires here (decision 0216).

## Consequence

- New flag `FREEDA_REMINDERS_LOOP` (default off). With it off the loop does nothing;
  with `FREEDA_EVENTS` off the `reminder.due` event is a no-op (the banner/push still
  fire when the reminders loop is on).
- New tests in `tests/test_reminders.py` (5): the flag, fire-once, skip done/future,
  snooze and due-edit reset the marker, and a sink-less fire. Targeted
  `test_reminders` + `test_events` + `test_notifications`: **28 passed**.
- `EV0`–`EV2` are now built; the flag stays off until the owner flips it.
- Highest decision was 0217.