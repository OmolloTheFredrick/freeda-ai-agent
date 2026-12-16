# Reminder & notification events: implementation plan

- Status: **planned** (draft for owner review; nothing here is built yet)
- Date / revision: 2026-12-16, r2 (r1: 2026-12-05)
- Owner: Fred
- Basis r2: the owner asked to ground r1 into an implementation ("ground it, don't
  code first"). Re-grounded against the tree on `feat/ihsan-demo` at commit
  `844302f` (2026-12-16); r1 was grounded at `94cc149`, which is an ancestor of
  `844302f`, so r1's claims are still the same claims — only the line numbers moved.
- Basis r1: "look at options so reminders and notifications can trigger a python
  event ... so I can build a custom notification/reminder event".
- Companion documents: root `AGENTS.md` (working rules, invariants §7, tests §8),
  `docs/AGENTS.md` (document rules), `docs/TOOLS.md`, `docs/decisions/` (r2 record:
  **0215**), `docs/CHANGELOG.md`.
- Authority: none over other documents. Where this plan and the code disagree, the
  code wins; record the finding in `docs/decisions/` and mark the deviation here.

## 0. How to use this plan (for the coding agent)

1. Read root `AGENTS.md` first. Its rules win over this file.
2. Do the phases in order. Each phase is one commit, tests green against your own
   baseline, a decision record where it settles a question, and a `CHANGELOG.md`
   entry. The bridge is restarted by the **owner**, never by you (root `AGENTS.md` §2).
3. Every "verified" claim carries a `file:line` hint from `844302f`. **Line numbers
   drift: re-grep before you rely on one.** Name the symbol, not just the line.
4. Stop and ask the owner at each **Owner decision** (`EVn`) not already answered in §9.

## 1. Goal

When a reminder comes due (or a notification is added), the owner's own Python can
react — a hook they write against, delivered through the surfaces Freeda already has
(a desktop banner and a phone push). Not a fixed feature: the owner chooses what runs.

### Non-goals

- No approval cards from background events ("jobs propose; they do not ask",
  root `AGENTS.md` §7). A due reminder banners; it never opens a card.
- No secrets or raw text in any journal; redact exactly as the stores already do.
- No new network surface (no HTTP webhook; see option D, rejected).
- No self-escalation: hooks are owner-authored code loaded from an env variable at
  bridge start, never from model output, and may not edit policy, grants or provider
  config (root `AGENTS.md` §7).

## 2. What already exists (verified at `844302f`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Reminders store + due reader | `freeda_core.reminders.due(now)` returns undone reminders whose due has passed ("the scheduler's reader"); `snooze`, `edit`, `set_done` | `freeda_core/reminders.py:197` (`due`), `:173` (`snooze`), `:124` (`edit`), `:164` (`set_done`) |
| Notifications store + writer | `freeda_core.notifications.add(...)` is the only function that creates a row | `freeda_core/notifications.py:85`; the only caller is `notifications_tools.py:62` |
| User-facing delivery | `recent_notices.emit(notices, push=, notify=) -> int`; `push` broadcasts to phones, `notify` (a callable) shows a desktop banner | `recent_notices.py:257-259` |
| The two delivery sinks | `mobile_bridge.push_event(name, data)` broadcasts `{"type":"event",…}` to every phone from any thread; `recent_notices.desktop_notify` posts the banner | `mobile_bridge.py:404`; `recent_notices.py:302` (`_post_freeda_banner`) |
| A loop that already delivers notices | `_notices_loop` gates on `recent_notices.enabled()` and calls `emit([notice], push=push_event, notify=desktop_notify)` | `mobile_bridge.py:1866`, `:1884-1885` |
| Background-loop precedent + startup | `_reflection_loop`, `_brief_loop`, `_career_loop`, `_pm_loop`, `_notices_loop`, each `asyncio.create_task(...)` in `serve()` | `mobile_bridge.py:1711`, `:1791`, `:1866`, `:2709-2719` |
| Background jobs propose, not ask | `daily.maybe_run(notify=…)`, `brief.maybe_run(notify=…)`, `ak5.maybe_write_pm_briefing(notify=…)` deliver a notice with no card | `mobile_bridge.py:1757`, `:1820`, `:1781` |
| No generic event bus | Approvals has sinks (`approvals.py`), a turn has `on_event` (`local_qwen_client._emitter`, `:887`), the orb has `assistant.B.add_sink` (`assistant.py:405`). None is a general pub/sub. | grep `subscribe|add_sink|event bus` |
| No fire-once marker | A reminder dict has `id, text, due, done, source, duration_minutes, created, updated` — nothing records that it already fired | `freeda_core/reminders.py:108-117` |

## 3. Where r1 needs care (grounding r1 at `844302f`)

1. **Line drift.** r1's numbers (`:186`, `:381`, `:1688`, `:1749`, `:2591`) all moved;
   the symbols are unchanged. The table above is current. `recent_notices.emit` is
   still `:257`; r1's `:302` is now `_post_freeda_banner`.
2. **Emit `notification.added` from the store, not the tool.** r1 says "the
   notifications tool emits `notification.added`". The tool is only one writer; the
   store `add()` (`freeda_core/notifications.py:85`) is the single funnel. Emit there
   so every caller fires, and the tool stays a thin adapter.
3. **Option A is in-process only — and the writer and the loop may be different
   processes.** The reminders loop would run in the **bridge** (like `_notices_loop`),
   but a `notifications` tool call runs in whichever process owns the turn
   (`mobile_bridge.run_turn` is shared by every surface). If the notification is added
   in the workspace process, a hook loaded in the bridge never sees it. EV0 must settle
   either (a) emit at the store and accept same-process-only delivery, or (b) route
   cross-process events through the option-C journal (`<home>/global/events.jsonl`).
4. **The fire-once marker must reset on snooze and on an edit to `due`.** A new
   `notified_at` is not enough on its own: `snooze` (`freeda_core/reminders.py:173`) and
   `edit(due=…)` (`:140`) must clear it, or a snoozed reminder fires once and then never
   again.
5. **Delivery is the existing two sinks.** Do not build a second fan-out: a due
   reminder is one `recent_notices.emit([notice], push=push_event, notify=desktop_notify)`
   — the same call `_notices_loop` already makes (`mobile_bridge.py:1884-1885`).
6. **`notify` is a callable, not a boolean** (`recent_notices.py:258`); the banner is
   `recent_notices.desktop_notify`, the phone sink is `mobile_bridge.push_event`.

## 4. Recommendation

**A + B, with C later if §3.3 needs it.** A small bus (`freeda_core/events.py`) for the
owner's in-process handlers, delivered through the existing notice sinks so the same
event also banners and phones. A flag-gated `_reminders_loop` in the bridge (mirroring
`_notices_loop`) takes `freeda_core.reminders.due(now)`, emits `reminder.due` for each,
delivers one notice, and stamps `notified_at` so it fires once. The store's `add()`
emits `notification.added`. Skip D (HTTP webhook).

## 5. Phases

`EV0`–`EV2` are the r1 proposed IDs (owner decision EV1).

### EV0 — settle the design  [read-only]

Pin down, and record in a decision: where events are emitted (store vs tool, and the
cross-process answer in §3.3), the hook loading (env vs a config file), sync vs async
handlers, and the fire-once marker (`notified_at`, reset on snooze/edit). No code.
**Settled (2026-12-17): decision 0216** — tools run in the surface's own process, so
hooks load in bridge + workspace + launcher; the reminders loop stays bridge-only and
reads the shared reminders file.

### EV1 — the bus and `notification.added`  [flag: `FREEDA_EVENTS`, default off]

`freeda_core/events.py`: `subscribe(kind, fn)`, `emit(kind, **payload)`, and a loader
that imports hooks named by `FREEDA_EVENT_HOOKS="module:function,…"` at bridge start.
`freeda_core.notifications.add()` emits `notification.added`. Tests with a fake
subscriber; flag-off path unchanged.

### EV2 — the due-reminder loop  [flag: `FREEDA_REMINDERS_LOOP`, default off]

A `_reminders_loop` in `mobile_bridge.py` (started in `serve()` beside the others): every
tick, `freeda_core.reminders.due(now)`, emit `reminder.due`, deliver one notice via
`recent_notices.emit([notice], push=push_event, notify=recent_notices.desktop_notify)`,
and stamp `notified_at`. `snooze`/`edit(due=…)` clear `notified_at`. Tests with a frozen
clock prove fire-once and the snooze reset.
**Shipped (2026-12-17): decision 0218** — implemented as `reminders.fire_due` (one
read + deliver + stamp) called by `mobile_bridge._reminders_loop`; the loop announces
`reminder.due` on the EV1 bus and delivers through `recent_notices.emit`.

Each phase: tests green against your own baseline, `CHANGELOG.md` + a decision record,
`docs/TOOLS.md` if a tool changes, and the **owner restarts** the bridge afterwards.

## 6. Flags

All default **off**; today's behaviour unchanged with every flag off (invariant §7).

| Flag | Phase | What it turns on |
| --- | --- | --- |
| `FREEDA_EVENTS` | EV1 | the in-process bus + hook loading + `notification.added` |
| `FREEDA_REMINDERS_LOOP` | EV2 | the due-reminder scheduler that emits `reminder.due` and banners |

`FREEDA_EVENT_HOOKS` is configuration (a comma-separated `module:function` list), not a
boolean flag.

## 7. Tests and acceptance

- **Unit (Python):** a fake subscriber receives `notification.added` when the store
  `add()` runs; a frozen clock fires `reminder.due` exactly once, then not again; a
  snoozed or re-dated reminder fires again; the flag-off path is today's path; a hook
  that raises does not kill the loop or the turn.
- **Acceptance:** a due reminder produces one banner and one phone push and one hook
  call; a notification add produces one hook call. Counts recorded in the plan's status
  entry with a date and commit.
- **Regression:** the whole suite stays green against the owner's own baseline.
- **Live:** one deliberate on-device pass per verification, no loop (root `AGENTS.md` §8).

## 8. Risks and invariants

- **Background work never asks** (invariant §7): the loop banners, it never opens an
  approval card.
- **Hooks are owner code, loaded from env at start** — not model output — so nothing
  Freeda can call may add or change a hook (no self-escalation).
- **A slow or raising hook must not stall the loop or a turn.** Run handlers defensively
  (wrap in `try/except`, keep them off the turn's critical path).
- **Restarts are the owner's job** (root `AGENTS.md` §2). The bridge loads this code;
  this plan reports the need, and never restarts it.
- **Privacy:** notice payloads carry the reminder's own (already-redacted) text; a
  journal, if built, stays 0600 and carries no secrets (root `AGENTS.md` §6).

## 9. Owner decisions

| ID | Question | Proposed default |
| --- | --- | --- |
| EV1 | Approve the `EV0`–`EV2` IDs? | Yes |
| EV2 | Hook loading: env `FREEDA_EVENT_HOOKS` or a config file? | Env |
| EV3 | Event journal (option C) now or later? | Later (`FREEDA_EVENTS_JOURNAL`, off) |
| EV4 | Event names | `reminder.due`, `notification.added` |
| EV5 | Due-reminder loop on by default or flag-gated? | Flag-gated (`FREEDA_REMINDERS_LOOP`, default off) |
| EV6 | Where is `notification.added` emitted, given §3.3 (store in-process only, or routed through the journal)? | Store now; journal when a second process must see it |
| EV7 | Do hooks run in the bridge process only, or should the desktop also load them? | Bridge first |

## 10. Deviations and UNKNOWN

- **Resolved (2026-12-17) — which process executes the `notifications` tool per
  surface.** Each surface runs its own turns: the workspace process for desktop
  (`workspace.py:10410`), the launcher for orb/mini (`freeda.py:2712`), the bridge for
  phone/Telegram/hosted (`mobile_bridge.py:2188`). See decision 0216.
- **Resolved (2026-12-17) — hook import path.** No process sets `sys.path`; the repo
  root is on it in practice (bare `import assistant` etc.), so `module:function`
  resolves. Hooks outside the repo need `PYTHONPATH`. See decision 0216.
- **Deviation — none yet.** No code has changed; this is a plan only.
