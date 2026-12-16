# 0215: Reminder & notification events — r2 grounding

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked to ground `docs/REMINDER_EVENTS_PLAN.md` r1 into an
  implementation ("ground it, don't code first").

## Question

Is r1's account of the code correct, and what does an implementation need that r1
did not say?

## Finding

Re-checked at `844302f` on `feat/ihsan-demo`; r1 was grounded at `94cc149`, which is
an **ancestor**, so r1's claims stand — only the line numbers moved
(`push_event` `:381`→`:404`, `_reflection_loop` `:1688`→`:1711`, `_notices_loop`
`:1749`→`:1866`, the `serve()` tasks `:2591`→`:2709-2719`; `recent_notices.emit` is
still `:257`). Five things r1 did not say:

- **Emit at the store, not the tool.** `freeda_core.notifications.add()`
  (`freeda_core/notifications.py:85`) is the only writer; the tool is a thin adapter
  (`notifications_tools.py:62`). `notification.added` belongs in the store.
- **Option A is per-process, and the writer and the loop may be different processes.**
  The reminders loop runs in the bridge; a `notifications` tool call runs in whichever
  process owns the turn (`mobile_bridge.run_turn` is shared by every surface). A hook
  loaded in the bridge may miss an add raised in the workspace process.
- **The fire-once marker must reset.** `freeda_core.reminders.snooze` (`:173`) and
  `edit(due=…)` (`:140`) must clear `notified_at`, or a snoozed reminder never fires
  again.
- **Delivery is the existing sinks.** A due reminder is one
  `recent_notices.emit([notice], push=mobile_bridge.push_event,
  notify=recent_notices.desktop_notify)` — the call `_notices_loop` already makes
  (`mobile_bridge.py:1884-1885`). No second fan-out.
- **The reminder dict has no fire-once field today** (`freeda_core/reminders.py:108-117`).

## Consequence

- `docs/REMINDER_EVENTS_PLAN.md` is extended to **r2** ("implementation plan") rather
  than duplicated: r1's question and options are kept, §2 is corrected to `844302f`,
  a new §3 lists the five grounding points, and §5–§9 add the phases `EV0`–`EV2`, the
  flags (`FREEDA_EVENTS`, `FREEDA_REMINDERS_LOOP`, default off), and owner decisions
  `EV1`–`EV7`.
- **No code changed.** Highest decision was 0214.
