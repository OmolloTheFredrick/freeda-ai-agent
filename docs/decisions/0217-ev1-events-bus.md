# 0217: EV1 — the owner event bus and `notification.added`

- Date: 2026-12-17
- Status: confirmed
- Source: **EV1** of `docs/REMINDER_EVENTS_PLAN.md` r2 (owner: "Proceed"), with the
  plan's proposed defaults accepted for owner decisions EV2/EV6/EV7 (see below).

## Question

Ship the first slice of the events track: an in-process bus, owner-hook loading, and
`notification.added` — behind `FREEDA_EVENTS` (default off), with the flag-off path
unchanged.

## Finding

- `freeda_core/events.py` is new: `enabled()`, `subscribe`, `unsubscribe`, `emit`,
  `clear`, `load_hooks`, `_resolve`. A handler is `fn(kind, payload)` subscribed to one
  kind or to `"*"`. `emit` is a **no-op returning 0** unless `FREEDA_EVENTS` is a true
  word, wraps each handler in `try/except` (a raising hook is logged and never stops the
  others), and delivers to the kind plus the `"*"` subscribers.
- `freeda_core.notifications.add()` now emits `notification.added` **after** the write,
  inside a `try/except`, so an event can never fail the write.
- Hooks load at the three emitters per EV0 (decision 0216): `mobile_bridge.serve`
  (bridge), `workspace.main` (desktop), `freeda.main` (launcher). Each call is guarded
  and returns early when the flag is off, so a flag-off build is inert.
- Accepted defaults: **EV2** hooks come from `FREEDA_EVENT_HOOKS` (`module:function,…`);
  **EV6** emit at the store (the cross-process journal stays deferred, option C);
  **EV7** load in the bridge, workspace and launcher.

## Consequence

- New flag `FREEDA_EVENTS` (default off). `FREEDA_EVENT_HOOKS` is configuration, not a
  boolean.
- New tests: `tests/test_events.py` (9) cover the off-by-default no-op, kind vs
  wildcard delivery, kind isolation, a raising handler, idempotent subscribe, hook
  loading from a module, and the `notification.added` emit on/off. `tests/test_events.py`
  plus `tests/test_notifications.py`: **16 passed**. Full suite (2026-12-17):
  **1,730 passed, 5 failed** vs baseline **1,721 passed, 5 failed** — the same five
  pre-existing failures, +9 new.
- EV2 (the due-reminder loop, `FREEDA_REMINDERS_LOOP`) is **not built** yet.
- Highest decision was 0216.
