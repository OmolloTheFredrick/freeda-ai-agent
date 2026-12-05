# Reminder & notification events: options

- Status: **planned** (options for owner decision; nothing built)
- Date / revision: 2026-12-05, r1
- Owner: Fred
- Basis: "look at options so reminders and notifications can trigger a python
  event ... so I can build a custom notification/reminder event". Grounded in the
  code at commit `94cc149`.
- Companion documents: root `AGENTS.md`, `docs/AGENTS.md`, `docs/TOOLS.md`,
  `docs/decisions/`.

## 0. Question

When a reminder comes due (or a notification is added), how can the owner's own
Python react — a hook they can write against, rather than a fixed feature?

## 1. What already exists (verified at `94cc149`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Reminders / notifications stores | `freeda_core/reminders.py` (`due(now)` returns what is due), `freeda_core/notifications.py` | `freeda_core/reminders.py:186` |
| User-facing delivery | `recent_notices.emit(notices, push=, notify=) -> int`; `notify` shows a desktop banner | `recent_notices.py:257`, `:302` |
| Phone push | `mobile_bridge.push_event(name, data)` broadcasts `{"type":"event",...}` to phones, any thread | `mobile_bridge.py:381` |
| Scheduler precedent | `_reflection_loop` (`mobile_bridge.py:1688`) and `_notices_loop` (`:1749`): asyncio tasks started in `serve()` (`:2591`), each polling with a flag off by default | `mobile_bridge.py:2591-2593` |
| A generic event bus | **None.** Approvals has sinks (`approvals.py:121`); turns use `on_event` callbacks (`local_qwen_client.py:3363`). No shared pub/sub. | grep `subscribe|add_sink|event bus` |

## 2. Options

**A. In-process event bus (`freeda_core/events.py`) + env hooks.**
`subscribe(kind, fn)`, `emit(kind, **payload)`; at bridge start, load hooks named
by `FREEDA_EVENT_HOOKS="career.events:on_reminder_due,myhooks:notify"` (importable
`module:function`). A flag-gated scheduler emits `reminder.due`; the notifications
tool emits `notification.added`.
- *Pro:* the owner writes a plain function; no protocol, no process boundary.
- *Con:* in-process only (inside the bridge); a hook can block the loop if slow.

**B. Reuse `recent_notices.emit`.** Emit a notice with `push`/`notify` sinks.
- *Pro:* already wired to phone + desktop banner; zero new machinery.
- *Con:* user-facing only; not a Python hook. Good alongside A, not instead of it.

**C. Durable JSONL event journal.** Append each event to
`<home>/global/events.jsonl` (0600), newest-last, capped.
- *Pro:* cross-process and replayable; a separate watcher, a cron job, or another
  Freeda surface can consume it; survives a restart.
- *Con:* needs a reader; timestamps/tail offsets to get right.

**D. HTTP webhook.** POST the event to a configured URL.
- *Pro:* decoupled, language-agnostic.
- *Con:* a network surface and a failure mode; overkill for a single-machine setup.

## 3. Recommendation

**A + B (+ C later).** A small bus for the owner's in-process handlers, delivered
through the existing notice sinks so the same event also banners/phones; add C as
a durable sidecar if a second process must see events. Drive it from a flag-gated
`_reminders_loop` (like `_notices_loop`): every tick, take
`freeda_core.reminders.due(now)`, emit `reminder.due` for each, and mark it
notified so it fires once. The notifications tool emits `notification.added` at
write time. Skip D.

## 4. Proposed phases

`EV0`–`EV2` are proposed IDs (owner decision EV1; `docs/AGENTS.md` §2).

- **EV0** (read-only): settle the event names, the hook loading (env vs a config
  file), sync/async handlers, and the "fire once" marker for a due reminder
  (a new `notified_at` field). Write the decision.
- **EV1**: `freeda_core/events.py` (bus + hook loader) behind `FREEDA_EVENTS`;
  `notification.added` emitted from the notifications tool; tests with a fake
  subscriber.
- **EV2**: `_reminders_loop` behind `FREEDA_REMINDERS_LOOP`, emitting
  `reminder.due` once each, plus a notice; tests with a frozen clock.

Each phase: tests green, `CHANGELOG.md` + `decisions/` + `TOOLS.md` as needed, and
the bridge restarted.

## 5. Owner decisions

| ID | Question | Proposed default |
| --- | --- | --- |
| EV1 | Approve the `EV0`–`EV2` IDs? | Yes |
| EV2 | Hook loading: env `FREEDA_EVENT_HOOKS` or a config file? | Env |
| EV3 | Event journal (option C) now or later? | Later |
| EV4 | Event names | `reminder.due`, `notification.added` |
| EV5 | Due-reminder loop on by default or flag-gated? | Flag-gated (`FREEDA_REMINDERS_LOOP`, default off) |

## 6. Non-goals

- No approval cards from background events ("jobs propose; they do not ask").
- No secrets or raw text in the journal; redact as the stores do.
