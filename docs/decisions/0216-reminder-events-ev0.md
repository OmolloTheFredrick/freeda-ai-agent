# 0216: EV0 — reminder & notification events design settlement

- Date: 2026-12-17
- Status: confirmed
- Source: **EV0** of `docs/REMINDER_EVENTS_PLAN.md` r2 (owner: "Proceed").

## Question

EV0 asks to settle, with evidence: which process runs the `notifications` tool per
surface (r2 §3.3 / §10), whether `module:function` hooks can be imported, the emit
point, the hook loading, sync vs async handlers, and the fire-once marker.

## Finding

- **Turns — and therefore tools — run in the process that owns the surface.**
  - **Desktop workspace:** `workspace.py` runs its own turns in-process —
    `assistant.ask(text, source="workspace")` (`workspace.py:10410`), with its own
    client configured at `:10647` (`LocalLMClient`, `:10638`). So a desktop
    `notifications add` executes in the **workspace process**.
  - **Orb / mini (launcher):** `freeda.py:2712` and `:2881`
    (`mini_orb.on_ask = lambda text: assistant.ask(text, source="mini")`).
  - **Phone / Telegram / hosted:** the **bridge** — `mobile_bridge.py:2188`
    (`run_turn(..., source="phone")`), `telegram_bridge.py:489`, `freeda_server.py`.
  - **TUI:** `freeda_tui.py:1143`.

  Consequence: an in-process bus loaded only in the bridge misses an event emitted in
  the workspace process. This confirms r2 §3.3.
- **The repo root is effectively on `sys.path`.** No process sets `sys.path`
  explicitly (`mobile_bridge.py`, `workspace.py`, `freeda.py`: no match), and each is
  launched as `python <file>.py` importing repo-root modules by bare name
  (`import assistant`, `import recent_notices`, `from local_qwen_client import
  LocalLMClient` — `workspace.py:10637-10638`). So `module:function` resolves for a
  repo-root module or one on `PYTHONPATH`.
- **No fire-once field exists** (`freeda_core/reminders.py:108-117`).
- **Delivery precedent:** `_notices_loop` runs its blocking poll with
  `asyncio.to_thread` and calls `recent_notices.emit(...)` there
  (`mobile_bridge.py:1882-1885`); `recent_notices.emit` wraps each sink in
  `try/except` (`recent_notices.py:266-275`).

## Consequence — the settled design

- **Emit point:** inside the store, not the adapter — `freeda_core.notifications.add()`
  (`:85`); the reminders loop stamps the fire-once field itself.
- **Process scope:** the bus is **per-process**. Load hooks in **each long-lived
  surface process that can emit** — bridge, workspace and launcher — at startup. The
  reminders loop stays **bridge-only**; because the reminder store is one shared JSON
  file, a reminder added on the desktop is still fired by the bridge loop, so
  `reminder.due` hooks always run in the bridge.
- **Hook loading:** env `FREEDA_EVENT_HOOKS="module:function,…"` (owner decision EV2),
  resolved by normal import; document `PYTHONPATH` for hooks outside the repo.
- **Handler contract:** synchronous callables, each wrapped in `try/except` so one
  failure never stops the others or the loop (mirroring `recent_notices.emit`); the
  reminders loop dispatches through `asyncio.to_thread` so a slow hook cannot stall the
  event loop.
- **Fire-once marker:** a new `notified_at` (epoch) on the reminder dict; the loop
  skips reminders already stamped; `snooze` (`freeda_core/reminders.py:173`) and
  `edit(due=…)` (`:140`) clear it.
- **Still owner calls:** EV2 (env vs a config file), EV6 (store-only vs the journal for
  cross-process), EV7 (load on the desktop too, or bridge first). EV0 recommends: env;
  store now and the journal later; load in bridge + workspace + launcher.

Highest decision was 0215.
