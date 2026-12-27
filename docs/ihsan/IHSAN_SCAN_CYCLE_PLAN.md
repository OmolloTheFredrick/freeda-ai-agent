# Ihsan Demo — Live Inbox Scan Cycle (implementation plan)

- Date: 2026-12-17 · Revision **0.2 (plan, not built)** · Owner: Fred Omollo
- 0.2 folds in the notification question: a flagged scan may also enter the owner notifications pool and
  appear in the Home bell, clickable through to the scan (§4.5, D5, D7, D8).
- Basis: the shipped live-inbox adapter (`freeda_core/ihsan_demo/live.py`) and the shipped scan records
  (`freeda_core/ihsan_demo/scans.py`), both on branch `feat/ihsan-demo` (HEAD `78cbbd4`, 2026-12-17).
- Companion to `IHSAN_DEMO_PLAN.md`, `IHSAN_DEMO_PROGRESS.md`, `IHSAN_BUILD_PLAN.md`.
- Authority: this is a plan. It describes intent, not current behaviour. Where it disagrees with the code,
  the code wins — verify it, then record the finding in `docs/decisions/`.
- Engagement material, **not** a Freeda product plan. The demo is wired behind `FREEDA_IHSAN_DEMO`
  (off by default); the live inbox is behind `FREEDA_IHSAN_DEMO_LIVE` (off by default).
- Build status: **Slices A, B and C shipped** 2026-12-17 (the record store; the bridge loop, notice
  and pool entry — decision 0223; the Home inbox and clickable notification — decision 0224).
  The optional reminder (§4.6, D9) shipped 2026-12-17 behind `FREEDA_IHSAN_SCAN_REMINDERS` — decision
  **0230**. Progress lives in `IHSAN_DEMO_PROGRESS.md`.

## 1. What the owner asked for

> "Does the scan read from inbox … on a cycle, reads my inbox, then if appropriate, the scan is done?
> I would like to send some test emails to my inbox and have them scanned and evaluated."

Concretely: the owner sends test mail to the real inbox, and — unattended — it is **read**, **triaged /
classified**, **recorded**, and **shown on Home** with the existing pills and modals. No presenter needs
to run a CLI or open the demo for a new message to be scanned.

"Evaluated" here means what the demo already produces deterministically: the bucket
(`needs_ceo` / `agent_can_draft` / `information_only` / `possible_fraud`), the data label
(Public / Internal / Confidential / Restricted), the checks (payment-detail change, instruction inside the
email, data label), the one-line brief, and the status. A model-written brief stays optional
(`FREEDA_IHSAN_DEMO_MODEL`), exactly as today (`writer.py`).

## 2. Current behaviour (grounded)

- **The scan is one-shot over the fixtures.** `fixtures.reset` writes `scans.json` once from the mock
  inbox: `scans.build_scans(INBOX, [DEAL])` (`fixtures.py`, inside `reset()`). There is no loop and no
  live input to it.
- **`build_scans` already takes any message list.** `scans.build_scans(messages, deals=None)` returns one
  record per email plus deal rows (`scans.py:83`); `scans.current()` reads the saved set (`scans.py:122`).
  It builds with an audit-silent gate, so building never appends to `audit.jsonl`.
- **The live inbox adapter reads the real mail.** `LiveInbox.messages()` merges Gmail
  (`gmail_inbox.fetch`) and Outlook (`outlook_inbox.fetch`), newest first, mapping each row to
  `{id, from, subject, received, body}`, with ids namespaced `gmail:<id>` / `outlook:<id>`
  (`live.py:161`). `body` is the account's **preview/snippet**; `message(id)` fetches the full body on
  demand (`live.py:181`). `build_tenant()` returns `LiveInbox` only when `FREEDA_IHSAN_DEMO_LIVE` is on
  (`live.py:228`, `live.py:40`). A read failure is recorded in `last_errors`, never raised.
- **Nothing feeds the live inbox into `build_scans`.** `home.render()` uses `build_tenant()` for the
  widgets, but the scan-record slot `_ihsan_scans_body()` reads the **saved** `scans.current()`
  (`workspace.py:4503`) — never rebuilt from live mail.
- **The Home surface exists but keys off the fixtures.** The `#ihsan-scans` card and the per-row pills
  render from the JSON in `<!--IHSAN_SCANS_START/END-->`; pills attach to rows carrying `data-mail-id`
  (`workspace_home_claude.html`, the Ihsan integration script). But `home.inbox_rows()` builds those rows
  from `fixtures.load("inbox")` (`home.py:310`), i.e. the **mock** inbox — so with live mail the pill ids
  never match.
- **The loop pattern exists.** The bridge owns the schedulers: `_reflection_loop`, `_career_loop`,
  `_pm_loop`, `_brief_loop`, `_notices_loop` (`mobile_bridge.py:1711`–`1890`), each started in `serve()`
  (`mobile_bridge.py:2711`–`2719`), each gated by its own `enabled()` and sleeping ~900 s between ticks.
  The demo currently has no entry there.

## 3. The gap, precisely

Three core links turn "reads my inbox" into "reads my inbox on a cycle and shows the result":

1. a **scheduler** that reads the live inbox and calls `build_scans` (today: neither exists for the demo);
2. a **persistence step** that merges new records into `scans.json` without duplicating or re-notifying;
3. a **Home surface** whose inbox rows use the saved records' ids, so pills attach to real mail
   (today `inbox_rows()` shows the mock).

A fourth, optional link makes a flagged scan **announce itself** in the owner notifications pool and be
clickable through to the scan (§4.5). It is additive to the three above.

## 4. Design

### 4.1 Where the cycle runs — the bridge

Run it as a new bridge loop, `_ihsan_scan_loop()`, started in `serve()` beside the others. Reasons:

- the bridge is the long-running scheduler and already owns the notice/push pipes
  (`recent_notices.emit([notice], push=push_event)`), so a new flagged email can announce itself;
- the scan must keep running when the workspace window is closed (the owner sends mail from the phone);
- it matches the established pattern (one `enabled()`-gated coroutine that never dies, logs and retries on
  the next tick).

The workspace stays a **reader** of `scans.json` (as it is today for the slot), so the two processes do
not need to talk.

### 4.2 The cycle (one tick)

```
if not enabled(): return                      # FREEDA_IHSAN_SCAN_CYCLE off, or demo/live off
tenant = build_tenant()                        # LiveInbox when FREEDA_IHSAN_DEMO_LIVE is on
new = scans.scan_once(tenant, limit=limit())   # read + build + merge + write (audit-silent)
if new["flagged"]: emit one notice             # propose, never ask
if new["flagged"]: add one pool entry          # D7: the Home bell, clickable (D8)
```

- **Window and limit.** Read the recent window each tick via `LiveInbox(limit=...)`; clamp the limit to
  `live.DEFAULT_LIMIT`/`MAX_LIMIT` (`live.py:32`–`33`). Rebuilding the same window is idempotent.
- **Persistence and idempotency.** `scan_once` merges the built records into `scans.json`, keeping each
  record's existing `first_seen` and adding a `scanned_at`, so a tick that sees the same mail changes only
  `scanned_at`. A `meta` block (last scan time, counts, per-source `last_errors`, and the `notified` map)
  is written beside `scans`/`deals`; `current()` already tolerates extra keys (`scans.py:122`).
- **"New" detection.** A message whose id was not in the saved set is *new this tick*; only new messages
  in `needs_ceo` or `possible_fraud` raise a notice, so a re-read never re-notifies and an
  `information_only` item never pings. The same `notified` map gates the pool entry (§4.5, D5).
- **Failure handling.** A read failure is already swallowed to `last_errors` (`live.py:167`–`172`); the
  tick keeps the previous records and writes only the error into `meta`. The loop never dies.

### 4.3 The Home surface

- **Inbox rows from the saved records, not the live tenant.** When the cycle is on, `home.inbox_rows()`
  renders from `scans.current()["scans"]` (ordered by `received` desc) instead of `fixtures.load("inbox")`.
  This is deliberate: `inbox_rows()` runs on the UI thread inside `home_html()`, so it must **not** do a
  live mail read (the same reason `home.render()` is cached 120 s — `home.py:35`). Reading the saved
  `scans.json` is disk-only and cheap.
- **Pills attach by id.** Because both the inbox rows and the pills now carry the record ids
  (`gmail:<id>` / `outlook:<id>`), the existing `scanForRow`/`decoratePills` path in
  `workspace_home_claude.html` attaches without change. The `#ihsan-scans` card already lists every record
  regardless.
- **Freshness.** No new refresh machinery is needed: the Home view re-renders every 60 s while visible
  (decision 0197), and the scans slot is refilled on every `home_html()` call (`workspace.py:7435`). Set
  the default interval at or above the 60 s Home refresh so a scanned item appears within about one
  refresh. `home.render()`'s 120 s body cache is unaffected because the scans slot is separate.

### 4.4 Taint, authority and privacy (invariants)

- **Reads only.** No new write path to mail; `LiveInbox` never sends, labels or archives (`live.py`,
  docstring). The scan is a record, not an action.
- **Jobs propose; they do not ask.** The loop opens **no** approval card; a flagged email raises a notice
  and a pool entry only (§4.5). Sending a held draft stays where it is: `send_draft` behind the Level 2 card.
- **Untrusted text is data.** Live mail stays untrusted input to the deterministic triage; any model brief
  keeps the existing fencing (`writer.py`), and a scan is not committed to memory or self.
- **Persisted content.** The live record stores the listing **snippet** (what `LiveInbox.messages()`
  already returns as `body`), not the full body. The full body is fetched only on demand when the
  presenter opens the modal (`LiveInbox.message`). This keeps `scans.json` small and avoids persisting
  full mail. (Confirm as decision **D2** below.)
- **Secrets.** None are logged or written; ids are account-namespaced content ids, and `meta` carries only
  counts, timestamps and a masked error string.

### 4.5 The notification (D5) and the owner pool (D7/D8)

The cycle raises **two** signals for the same new flagged mail — a transient **notice** and a durable
**pool entry**. Both are derived fields only (subject + bucket + label, never the body), and both are
gated by the same `notified` map, so a mail id fires once.

**The notice (D5).** Delivered through the bridge's existing pipe, exactly as the other loops do
(`mobile_bridge.py:1815`):

```python
import recent_notices
recent_notices.emit([notice], push=push_event, notify=recent_notices.desktop_notify)
```

- `recent_notices.emit` is a pure fan-out with **no** dedupe (`recent_notices.py:257`) — dedupe is ours
  (`notified`), not the helper's.
- `push_event` sends `{type:"event", name:"notice", data}` to every connected phone
  (`mobile_bridge.py:404`); `desktop_notify` posts a macOS banner, gated by `FREEDA_NOTIFY_DESKTOP`
  (`recent_notices.py:323`).
- **Delivery reality (the honest catch).** The phone app's global push handler covers only `approval`,
  `approval_closed`, `bridge_restarting`, `offline`, `media` and `modes`; anything else is dropped
  (`freeda-mobile/.../index.tsx:1563`–`1592`, `gateway.ts:477`–`507`). So an **outside-turn notice reaches
  macOS and Home today, not the phone** — the open **R2.1** item recorded in decision **0080**. Two options:
  - **A (ship now):** macOS banner + Home card; no phone ping until R2.1.
  - **B (phone first):** add a global `notice` branch to the app's push listener, then D5 works on both
    surfaces. Recommended follow-up, not a blocker for the demo.
- **Seed silently.** Like `recent_notices.poll` (`recent_notices.py:227`, `243`), the first scan after
  enabling records the inbox as seen and announces nothing, so turning the cycle on never replays banners.

**The pool entry (D7) and its click (D8).** The durable surface is the owner notifications pool the Home
bell renders (`freeda_core/notifications.py`; `_notifications_bell_html`, `workspace.py:4625`).

- **Add it (D7).** `notifications.add(None, title=…, body=…, level="warning"|"critical",
  source="ihsan")` writes `<home>/principals/owner/notifications.json` (0600).
  - **Owner-only nuance:** `add` calls `_owner_only(principal)`, and `_role_of` treats a non-`"owner"`
    *string* as a role (`notifications.py:57`–`69`) — so the demo principal `ihsan-ceo` **cannot** write
    the pool; passing `None` (or the owner principal) is treated as owner. The cycle adds **as the owner**,
    which is correct: the pool is the owner's and this is the owner's opt-in demo.
  - Caps: `MAX_ITEMS = 100`, title 120 / body 500 chars (`notifications.py:21`).
- **Make it clickable (D8).** Notifications carry no link today (`notifications.py:93`), and the bell row's
  click only marks read (`workspace_home_claude.html:3260`). Two additive changes: an optional `target`
  on `add(...)` persisted and emitted by `_notif_row_html` (`workspace.py:4588`) as `data-notif-target` /
  `data-notif-mail-id`; and a bell-click branch that resolves the target and navigates — the Ihsan
  integration already exposes `window.FreedaIhsan.navigate('ihsan-scans')` (`workspace_home_claude.html:5660`,
  proven by the scan modal's "Show on Ihsan page →", lines 5677/6021), and `openScan(r)` exists internally
  (line 5875) to be exposed for a direct landing on the email. A click then = mark read (+ persist via the
  existing `notifyHost('read', id)`) **and** navigate to / open the scan.
- **Isolation caveat.** This puts demo entries in the owner's real pool. Mitigation: `source="ihsan"` + a
  distinct level so they are obvious, and only ever when `FREEDA_IHSAN_SCAN_CYCLE` is on. The stricter
  alternative — a separate demo list rendered into the same bell — costs more code; not recommended for the
  demo. Listed as a risk in §8.

### 4.6 The reminder (D9)

The same flagged mail may also add one owner reminder, so a follow-up lands in the Home agenda rather than
only a transient banner. Behind `FREEDA_IHSAN_SCAN_REMINDERS` (default off), `scan_cycle.run_once` adds one
reminder per new flagged id through `freeda_core.reminders.add` (owner-only), deduped by `source`
(`ihsan:<mail_id>:fraud|ceo`): a suspected fraud is due in two hours, a needs-the-CEO mail the next 09:00
(brief timezone). Text is derived only (the short subject). Firing a banner when the reminder comes due
still waits on the `_reminders_loop` (EV2, `docs/REMINDER_EVENTS_PLAN.md`); until then it shows in the
widget/agenda only.

## 5. Decisions to confirm before building

| # | Question | Recommendation |
| --- | --- | --- |
| **D1** | Where the cycle runs. | Bridge loop (survives a closed workspace; already owns notices). |
| **D2** | What is persisted per live email. | The snippet + derived fields only; full body fetched on demand. |
| **D3** | Interval and limit. | `FREEDA_IHSAN_SCAN_INTERVAL` default `300` s (clamp ≥ 120 s, matching the Home refresh); limit from `FREEDA_IHSAN_SCAN_LIMIT` default `10`, clamped to `live.DEFAULT_LIMIT`…`MAX_LIMIT`. |
| **D4** | Its own flag, or implied by demo + live? | A dedicated `FREEDA_IHSAN_SCAN_CYCLE` (default off), so reading live mail on a timer is always explicit. |
| **D5** | Which new items raise a notice, and where it lands. | `needs_ceo` and `possible_fraud` only, once each, via `recent_notices.emit`. **Today it reaches macOS + Home, not the phone** (the app has no outside-turn `notice` handler — R2.1, decision 0080). Ship option **A** (macOS + Home); phone (**B**) is a follow-up. |
| **D6** | Should the demo cycle also scan when the workspace is the only surface? | Yes — `scans.json` is the shared handoff; the workspace reads it, so no second reader is needed for the Ihsan widgets. (Open: the Ihsan Fund widgets still do their own live read; see §8.) |
| **D7** | Does a flagged scan also enter the owner notifications pool? | Yes — `notifications.add(owner, …, source="ihsan")` for the same flagged ids; the Home bell shows it. Demo entries land in the owner pool (source-tagged); see the §4.5 isolation caveat. |
| **D8** | Should the notification be clickable through to its widget? | Yes — add an optional `target` to `notifications.add(...)` and a bell-click branch that navigates (`window.FreedaIhsan.navigate` / a newly exposed `openScan`). Small, generic, useful beyond Ihsan. |
| **D9** | Should a flagged scan also add a reminder? | Yes, optional behind `FREEDA_IHSAN_SCAN_REMINDERS` (default off): fraud due +2 h, needs-the-CEO due next 09:00, deduped by `source`. Confirmed by decision **0230**. |

Record the confirmed choices as decision records **0223+** at build time (highest existing is `0222`;
see `ls docs/decisions | sort | tail`). Do not renumber `0221`/`0222`.

## 6. Build slices

### Slice A — the record store (no scheduler yet)

- `freeda_core/ihsan_demo/scans.py`
  - add `scan_once(tenant, *, limit=DEFAULT_LIMIT) -> dict` — read `tenant.messages()`, `build_scans(...)`,
    merge into the saved set preserving `first_seen`, stamp `scanned_at`, write `scans.json` (0600 via
    `paths.write_private`, the same writer `fixtures._write` uses), return
    `{"added": [...ids], "flagged": [...ids], "scanned_at": ..., "errors": {...}}`;
  - add `save(data)` / a small `_write` local to the module (or reuse `fixtures._write`), and
    `meta()` for the Home "last scanned" line;
  - keep `build_scans`, `current` and the audit-silent gate unchanged.
- `freeda_core/ihsan_demo/fixtures.py` — leave `reset()` seeding from the mock (the offline demo must not
  read live mail). `reset()` already clears the Home cache.
- Tests: `tests/test_ihsan_scans.py` gains `scan_once` cases (below).

### Slice B — the cycle (scheduler + flags)

- new `freeda_core/ihsan_demo/scan_cycle.py` (mirrors the small `career/daily.py` policy module):
  `enabled()`, `interval()`, `limit()`, `run_once(tenant=None) -> dict`, `maybe_run() -> dict|None`.
  `enabled()` requires `FREEDA_IHSAN_SCAN_CYCLE` on **and** `wiring.enabled()` (demo) **and**
  `live.enabled()` (live) — a cycle with no live source scans the mock, which the fixtures already seed.
- `freeda_core/ihsan_demo/__main__.py` — add `--scan` (one `run_once`, prints the summary) and
  `--scan-loop` (foreground loop) so the owner can exercise it without restarting the bridge.
- `mobile_bridge.py` — add `_ihsan_scan_loop()` modelled on `_brief_loop` (`mobile_bridge.py:1791`):
  `await asyncio.sleep(30)` settle, then loop `maybe_run` via `asyncio.to_thread`, emit a notice for
  `flagged` ids through `recent_notices.emit([...], push=push_event, notify=recent_notices.desktop_notify)`
  (D5), `except Exception: log`, sleep `scan_cycle.interval()`. Start it in `serve()` beside the others
  (`mobile_bridge.py:2711`–`2719`) and cancel it in the `finally` block like the rest.
- **the pool entry (D7)** — for the same flagged ids, `freeda_core.notifications.add(None, title=…,
  body=…, level=…, source="ihsan", target=…)`. Put this in `scan_cycle.run_once` (not the loop) so the
  `--scan` CLI and the tests exercise it too; add **as the owner** (`None`), never as `ihsan-ceo`
  (`notifications.py:66`, §4.5).
- Tests: `tests/test_ihsan_scan_cycle.py` (fake `LiveInbox`; no network).

### Slice C — the Home surface

- `freeda_core/ihsan_demo/home.py`
  - `inbox_rows()` sources `scans.current()["scans"]` (ordered by `received` desc) when the cycle/live path
    is active; the mock `fixtures.load("inbox")` path stays for the offline demo and is the flag-off
    behaviour;
  - add a "last scanned" line (from `scans.meta()`), rendered with the existing card style; put the value
    in the scans JSON slot rather than a new marker if a new marker is avoidable.
- **the clickable notification (D8)** — three additive edits outside the demo package:
  - `freeda_core/notifications.py` — an optional `target` (default `""`) on `add`/`edit`, carried in the
    stored item; backward compatible with the `notifications` tool.
  - `workspace.py` `_notif_row_html` (`workspace.py:4588`) — emit `data-notif-target` (and
    `data-notif-mail-id` when present) on the row.
  - `workspace_home_claude.html` `bindBellRow` (`:3260`) — after marking read, if the row has a target,
    navigate: `window.FreedaIhsan.navigate(target.widget)` and, when a mail id is present, open that scan.
    Expose `openScan` on `window.FreedaIhsan` (`:6032`).
- `freeda_core/ihsan_demo/scans.py::current()` — no shape change needed; extra keys are ignored.
- Optional: a `workspace.py` marker only if a separate "last scanned" element is chosen; prefer reusing the
  slot.
- Tests: `tests/test_ihsan_home.py` + `tests/test_ihsan_scans.py` (pills attach to live ids; flag-off
  static page unchanged); `tests/test_notifications.py` (the `target` round-trips); a Home test that the
  bell row carries the target.

### Docs (with the build, not this plan)

- `IHSAN_DEMO_PROGRESS.md` — a new "Live scan cycle" section; `docs/CHANGELOG.md`; decision records `0223+`;
  `docs/TOOLS.md` only if a tool is added (none planned — this is a bridge loop, no new tool).
- Update `IMPLEMENTATION_PLAN.md` only if the owner wants the engagement tracked there; the Ihsan work is
  engagement material, so progress stays in `docs/ihsan/`.

## 7. Flags

| Flag | Default | Meaning |
| --- | --- | --- |
| `FREEDA_IHSAN_DEMO` | off | existing: render the demo on Home. |
| `FREEDA_IHSAN_DEMO_LIVE` | off | existing: read the real Gmail + Outlook inbox. |
| `FREEDA_IHSAN_SCAN_CYCLE` | off | **new** (D4): run the timed scan loop in the bridge. |
| `FREEDA_IHSAN_SCAN_INTERVAL` | `300` | **new** (D3): seconds between ticks; clamped ≥ 120. |
| `FREEDA_IHSAN_SCAN_LIMIT` | `10` | **new** (D3): messages read per tick; clamped to `live`'s range. |
| `FREEDA_IHSAN_SCAN_REMINDERS` | off | **new** (D9): also add one owner reminder per new flagged mail. |
| `FREEDA_IHSAN_DEMO_MODEL` | off | existing: optional model-written brief. |

## 8. Risks and open items

- **Two live readers (UNKNOWN magnitude).** The Ihsan Fund **widgets** (`home.render()`) read the live
  inbox in the workspace process (cached 120 s), while the **cycle** reads it in the bridge process. Both
  are read-only and the `gmail_inbox._FETCH_LOCK` is per-process, so it does not serialise across
  processes. Not measured. Mitigations to consider at build time: point the widgets at `scans.json` too
  (single reader), or lengthen the widget cache. Decision **D6**.
- **Read cost / rate limits.** Each tick lists mail from two accounts. The interval and limit clamps keep
  this small; a per-source failure is recorded, not retried in a loop.
- **Duplicate notices.** Handled by `first_seen` tracking; verify a re-read raises none.
- **Outside-turn phone notice (known gap).** D5's notice reaches macOS + Home but **not** the phone, until
  the app gains an outside-turn `notice` handler (R2.1, decision 0080). Option B in §4.5; not a demo
  blocker.
- **Demo entries in the owner pool.** D7 writes `source="ihsan"` notifications into the owner's **real**
  pool (`principals/owner/notifications.json`), which is not isolated from genuine owner notifications. It
  only happens while `FREEDA_IHSAN_SCAN_CYCLE` is on, and every entry is source-tagged; a fully separate
  demo list is the stricter alternative (§4.5). Decide at build.
- **Stale records.** `scans.json` grows with the window; consider pruning ids older than the window
  (keep the newest N). Low priority for a demo; note it.
- **Not a real DLP or retention engine.** Unchanged from the demo's honesty statement
  (`IHSAN_REAL_VS_SIMULATED.md`).
- **Email to a personal inbox is a live step.** Sending test mail uses the real `email` tool and the
  approval broker; the script `scripts/send_ihsan_demo_emails.py` is untracked (it holds a recipient
  address) and must stay untracked.

## 9. Tests and verification plan

- `tests/test_ihsan_scan_cycle.py` (new): flag off → `maybe_run` is a no-op and never reads mail;
  `run_once` with an injected `LiveInbox` (fake listers) writes records; a second run adds none and
  preserves `first_seen`; one notice **and one pool entry** per new flagged id, none for `information_only`;
  a failing source keeps prior records and records the error; the interval/limit clamps.
- `tests/test_notifications.py` (extend): the optional `target` round-trips through `add`/`edit`/`items`;
  an old item without a target still renders.
- `tests/test_ihsan_scans.py` (extend): `scan_once` is audit-silent (`read_audit` length unchanged);
  `inbox_rows()` uses saved live ids when the cycle path is on and the mock rows when off; the JSON slot
  still escapes `</script>` and `<!--`.
- `tests/test_ihsan_home.py` (extend): flag-off Home is byte-for-byte the static page (regression);
  flag-on shows a scanned live row with its pill id.
- Baseline before starting: re-measure `tests/test_ihsan_demo.py tests/test_ihsan_home.py
  tests/test_ihsan_scans.py tests/test_ihsan_live_inbox.py` (the last recorded demo run was **68 passed**
  on 2026-12-17; counts in older docs are hints). Record the full-suite before/after.
- One live call only, per `AGENTS.md` §8: a single `--scan` against a scratch `FREEDA_HOME`, and at most
  one end-to-end tick with the owner's flags on, then stop the process started for it.

## 10. Flag-off regression (must hold)

With `FREEDA_IHSAN_SCAN_CYCLE` unset: the bridge starts no loop (or `_ihsan_scan_loop` returns
immediately), no live mail is read, `scans.json` is exactly what `reset()` wrote, and Home is the static
page. A test asserts each.

## 11. Restart requirements (owner's job — never run here)

- **Bridge** restart to load `_ihsan_scan_loop` and its wiring.
- **Workspace** restart to load the `home.py` `inbox_rows()` change and the bell-click change
  (`workspace_home_claude.html`).
Both are the owner's; a change is live only after the owner restarts the affected process.

## 12. How to run (after the build)

```
# one scan, no scheduler (prints the summary)
FREEDA_IHSAN_DEMO=1 FREEDA_IHSAN_DEMO_LIVE=1 \
  PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --scan

# the full cycle in the foreground (for a test run)
FREEDA_IHSAN_DEMO=1 FREEDA_IHSAN_DEMO_LIVE=1 FREEDA_IHSAN_SCAN_CYCLE=1 \
  PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --scan-loop

# send test mail first (untracked script; TTY required for the one card)
PYTHONPATH=. .venv/bin/python scripts/send_ihsan_demo_emails.py --dry-run
PYTHONPATH=. .venv/bin/python scripts/send_ihsan_demo_emails.py
```

## 13. Acceptance checklist

- [ ] Send a test email; within about one Home refresh it appears as a scanned row with its label and
      bucket, and the pill opens its modal.
- [ ] A fraud/injection email lands in `possible_fraud` / `Restricted` and raises exactly one notice
      (macOS + Home; the phone gap is accepted under D5 option A).
- [ ] The same email appears once in the Home bell (`source: ihsan`), and clicking it opens the scan
      (D7/D8).
- [ ] An already-scanned email does not re-notify and adds no second pool entry on the next tick, and keeps
      its `first_seen`.
- [ ] A Gmail or Outlook read failure keeps the previous records and logs the error (no blank card).
- [ ] With the flags off, the bridge reads no live mail and Home is unchanged (regression test).
- [ ] No approval card is ever raised by the cycle; the only card is the existing Level 2 send path.
