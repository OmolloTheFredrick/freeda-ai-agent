# Daily brief — a deterministic 08:00 EAT briefing

- Status: **planned** (draft for owner review). Status lives only in
  `docs/IMPLEMENTATION_PLAN.md` (track **DB**).
- Date / revision: 2026-12-16, r1
- Owner: Fred
- Basis: the owner's brief (2026-12-16) — an eight-item-style digest: *"Approvals: N
  waiting… Inbox: N priority threads… Calendar: N sessions today… Career Discovery:
  N matches… Yesterday's Reflection…"* — to be generated daily at **08:00 EAT** on a
  schedule. Owner answers (2026-12-16): live approval-card count when the UI is up;
  banner **and** Home card; run the career agent first if it has not run; deterministic
  (no model call); the hour is **08:00**, not 20:00.
- Companion documents: root `AGENTS.md` (§7 invariants, §9 vocabulary), `docs/AGENTS.md`,
  `docs/IMPLEMENTATION_PLAN.md` (track DB), `docs/TOOLS.md` (any tool change),
  `docs/decisions/0202-daily-brief-design.md`, `docs/CHANGELOG.md`, and the tracks it
  reads: `docs/CALENDAR_PLAN.md`, `docs/REMINDER_EVENTS_PLAN.md`,
  `docs/CAREER_AGENT_PLAN.md`, `docs/HOME_INBOX_WIDGET_PLAN.md`.
- Authority: none over other documents. Where this plan and the code disagree, the code
  wins; record the finding in `docs/decisions/` and mark the deviation here.

## 1. Goal

One **deterministic, owner-only** daily brief, built from data Freeda already keeps,
written at **08:00 Africa/Nairobi**, delivered as **one banner notice** and a **Home
card**. Behind `FREEDA_DAILY_BRIEF` (default off). No model call — it assembles known
values, so it is cheap, offline-capable and repeatable.

## 2. The five items already have real sources

| Item | Source (verified on `main` at `e8546aa`) |
| --- | --- |
| **Approvals: N waiting** | live pending cards: `approvals.BROKER` (`approvals.py:324`, `_pending` `:122`) — needs a small `pending_count()`; plus memory-inbox proposals `mem.proposed()` (`freeda_core/mem.py:705`). |
| **Inbox: N priority threads** | `gmail_inbox.fetch(query=…)` with `recent_updates.EMAIL_NEEDS_ACTION_QUERY` (`recent_updates.py:42`), plus `outlook_inbox` when enabled. |
| **Calendar: N sessions today** | local `freeda_core.calendar.agenda(start, end)` / `today()` (`calendar.py:230/283`), merged with `m365_calendar` and `google_calendar.fetch_events()` (Google read works again). |
| **Career Discovery** | today's career briefing, `freeda_core.career.briefing.read(day)` (`briefing.py:101`) — new matches, top role, drafts ready. |
| **Yesterday's Reflection** | `freeda_core.reflection.read(day=yesterday)` (`freeda_core/reflection.py:123`) — headline, "Learned", open items. |

Most of this is **assembly of existing readers**, not new integrations.

## 3. Schedule

- **A new `_brief_loop()` in `mobile_bridge.py`**, mirroring `_reflection_loop`
  (`mobile_bridge.py:1711`), started with the other daily loops at boot
  (`mobile_bridge.py:2669-2677`). It polls every ~15 min and fires once the local hour
  passes. With `FREEDA_BRIEF_REFRESH` (DB5) the poll interval is
  `FREEDA_BRIEF_REFRESH_INTERVAL` (default 900 s) and each tick also refreshes.
- **Hour / timezone:** `FREEDA_BRIEF_HOUR` (default **8**) in `Africa/Nairobi`, using the
  same local-time helpers as `freeda_core/reflection.py` (`scheduled_hour`, `_tz`).
- **Career first:** if `career.enabled()` and `career.daily.due()` (`daily.py:60/70`),
  the loop calls `career.daily.maybe_run(...)` **before** composing, so "Career
  Discovery" reflects today. (Its own 06:00 run normally precedes the brief; this is the
  safety net the owner asked for.) It never opens a card.
- **Idempotent per local day** via a state file, exactly like
  `ak5.maybe_write_pm_briefing` and the reflection loop.

## 4. Composition (`freeda_core/brief.py`, new)

A thin, never-raising module (the loop stays thin):

- `compose(now)` → a structured dict (the five sections + counts + headline).
- `render(data)` → Markdown.
- `maybe_run(now, notify)` → once per local day, write the brief and emit one notice.
- `refresh(now)` (DB5) → re-compose and rewrite only when a `fingerprint` of the
  meaningful sections changes; never creates the file.
- `reminders_for(data)` (DB5) → the actionable rows (currently the approvals
  backlog), added to the owner's reminders deduped by `source`.
- Each source is wrapped so a failure degrades to a line like *"Inbox unavailable"*,
  never an exception (the reflection/ak5 pattern).
- Writes `<principal_root>/briefs/YYYY-MM-DD.md` (0600, `paths.write_private`) with a
  `.json` sidecar, like reflections and career briefings.

## 5. Delivery

- **Banner:** one `recent_notices.emit([notice], push=push_event)` (`recent_notices.py:257`),
  the same path the reflection/career/PM loops use — reaches desktop and phone.
- **Home card:** a `<!--FREEDA_BRIEF-->` marker filled by `home_html` (`workspace.py`)
  from the day's brief. The live homepage is `workspace_home_claude.html`
  (`workspace.py:4423`); the marker is added there during implementation.
- **Read-back:** a small owner-only tool action mirroring `reflection_get`, so chat can
  answer "what's my brief?". (Exact tool/action is §9 open question 1.)

## 6. Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `FREEDA_DAILY_BRIEF` | `0` | Master switch. Off → no loop, no banner, no Home card. |
| `FREEDA_BRIEF_HOUR` | `8` | Local hour the brief runs (Africa/Nairobi). |
| `FREEDA_BRIEF_REFRESH` | `0` | DB5: each tick re-composes and rewrites the brief when its content changed. |
| `FREEDA_BRIEF_REFRESH_INTERVAL` | `900` | DB5: seconds between refresh ticks (floored at 60). |
| `FREEDA_BRIEF_NOTIFY` | `0` | DB5: raise one Home notification at the first write. |
| `FREEDA_BRIEF_REMINDERS` | `0` | DB5: add a `source`-deduped reminder for what needs action. |

## 7. Invariants (root `AGENTS.md` §7)

- **Flags default off.** `FREEDA_DAILY_BRIEF=0` leaves the Home, the loops and the
  notices unchanged; a regression test proves it.
- **Jobs propose; they do not ask.** The brief is read-only: it *counts* waiting
  approvals, it never opens or resolves a card.
- **Deterministic.** No model call; no provider quota is spent.
- **Owner-only / principal-isolated.** The brief file is 0600 under the owner's root.
- **Taint.** Email subjects, calendar titles and ticket text are untrusted data; the
  brief renders them as plain text and never follows instructions inside them.
- **No secrets.** Counts and short titles only; never tokens, keys or full bodies.

## 8. Phases (track DB)

### DB0 — Pre-checks (this plan) [planned]
- Grounded the five sources and the loop precedent (§2, §3); recorded decision **0202**.

### DB1 — `freeda_core/brief.py` + `approvals` count [planned]
- Add `compose`/`render`/`maybe_run`; add `approvals.BROKER.pending_count()`.
- **Tests:** a fake per source (proposals, inbox, calendar, career briefing, reflection);
  each failing source degrades gracefully; the brief is written once/day at 0600.
- **Acceptance:** `maybe_run` writes the file and returns the snapshot; a source failure
  appears as a line, not an exception.

### DB2 — The 08:00 loop [planned]
- `_brief_loop()` in `mobile_bridge.py`; career-first trigger; started at boot.
- **Tests:** fires only after the hour; runs once a day; calls career first when due;
  opens no approval card; no-op when the flag is off.
- **Acceptance:** after `FREEDA_BRIEF_HOUR`, `<principal_root>/briefs/<day>.md` exists and
  one notice was emitted.

### DB3 — Home card [planned]
- Add `<!--FREEDA_BRIEF-->` to the live homepage and fill it in `home_html`.
- **Acceptance:** the card shows the day's five lines; empty/inactive with the flag off;
  no unfilled `<!--FREEDA_*-->` markers remain.

### DB4 — Read-back [planned]
- An owner-only action that returns the day's brief (mirrors `reflection_get`).
- **Acceptance:** the action returns the saved brief; unknown day → a clear message.

### DB5 — Clocked refresh, notifications and reminders [done — 2026-12-17; see `IMPLEMENTATION_PLAN.md` DB5]
- `brief.refresh()` re-composes on the loop's tick and rewrites only when the
  section `fingerprint` changes; `maybe_run` may raise one Home notification and
  add a `source`-deduped reminder for the approvals backlog.
- **Flags:** `FREEDA_BRIEF_REFRESH`, `FREEDA_BRIEF_REFRESH_INTERVAL`,
  `FREEDA_BRIEF_NOTIFY`, `FREEDA_BRIEF_REMINDERS` — all default off.
- **Tests:** `tests/test_brief_refresh.py` (11 cases): flags, fingerprint,
  rewrite-on-change, no-op, flag-off, notification, reminder dedup.
- **Acceptance:** first write once a day; a refresh with unchanged content is a
  no-op; a changed source rewrites; at most one notification and one reminder per
  day for a given rule; flag off → byte-identical to DB1–DB4.
- **Depends on:** the due-reminder banner (`_reminders_loop`, EV2,
  `docs/REMINDER_EVENTS_PLAN.md`) to fire a reminder when it comes due.

## 9. Open questions / UNKNOWN

1. **Read-back surface:** resolved — a read-only owner-only `brief` tool
   (`brief_tools.BriefGetTool`), decided in DB4.
2. **Approvals detail:** the sample said "2 actions, 3 weekly proposals"; render the live
   card count and the proposal count separately (my default) or one total.
3. **Phone:** the notice path reaches phones, but the R2.1 phone notice handler is still
   open (`docs/REMINDER_EVENTS_PLAN.md`) — the banner may only appear on the desktop.
4. **Many device timezones:** the hour is fixed to Africa/Nairobi; a per-device override
   is out of scope.
5. **Retention:** keep the last N briefs, or all (like reflections).

## 10. Acceptance criteria

| # | Criterion | How to verify |
| --- | --- | --- |
| 1 | Brief exists after 08:00 EAT | `<principal_root>/briefs/<day>.md` (0600) |
| 2 | Writes once per local day, then refreshes on change | first call writes; a later same-day call rewrites only with `FREEDA_BRIEF_REFRESH` and a changed fingerprint; unchanged → no-op |
| 3 | One banner notice | a notice with source `brief` is emitted once (at the first write) |
| 4 | Home card shows the brief | the card renders the five lines |
| 5 | Career runs first | when `career.daily.due()`, today's briefing exists before compose |
| 6 | Deterministic | no model/provider call in the path |
| 7 | Flag-off changes nothing | `FREEDA_DAILY_BRIEF=0` → no loop, no banner, no card |
| 8 | Refresh is change-gated | an unchanged fingerprint is a no-op; a changed section rewrites |
| 9 | Notification/reminder are opt-in | `FREEDA_BRIEF_NOTIFY`/`_REMINDERS` off → neither is written |

## 11. Implementation order

| Phase | What | Est. |
| --- | --- | --- |
| **DB0** | Pre-checks (done in this plan) | — |
| **DB1** | `freeda_core/brief.py` + `pending_count` + tests | 3 h |
| **DB2** | `_brief_loop()` + career-first + tests | 2 h |
| **DB3** | Home card (live homepage) | 2 h |
| **DB4** | Read-back action + tests | 1 h |
| **DB5** | Clocked refresh, Home notification, reminders + tests | 2 h |

**Total:** ~10 h across five phases.
