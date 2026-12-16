# 0202: Daily brief — deterministic 08:00 EAT, built from existing readers

- Date: 2026-12-16
- Status: accepted
- Source: the owner's brief request (2026-12-16) and their answers to the design
  questions the same day; repository code checked at `main` `e8546aa`.

## Question

How should a daily brief be generated on a schedule, and what should each of its five
items read — without a model call and without new integrations?

## Finding

- Every item already has a reader: approvals `approvals.BROKER` (`approvals.py:324`,
  `_pending` `:122`) + `mem.proposed` (`freeda_core/mem.py:705`); inbox
  `gmail_inbox.fetch` with `recent_updates.EMAIL_NEEDS_ACTION_QUERY`
  (`recent_updates.py:42`) (+ `outlook_inbox`); calendar `freeda_core.calendar.agenda`
  (`calendar.py:230`) + `m365_calendar` + `google_calendar`; career daily
  briefing `freeda_core.career.briefing.read` (`briefing.py:101`); reflection
  `freeda_core.reflection.read` (`reflection.py:123`).
- The bridge already hosts daily loops — `_reflection_loop` (`mobile_bridge.py:1711`),
  `_career_loop` (`:1736`), `_pm_loop` (`:1767`), started at boot (`:2669-2677`) — so a
  brief loop slots in with no new scheduler.
- The career daily run is idempotent (`freeda_core/career/daily.py`: `DEFAULT_HOUR = 6`,
  `due`/`maybe_run`), so "run it first if due" is a single call.
- The live homepage is `workspace_home_claude.html` (`workspace.py:4423`), so a Home card
  needs a new `<!--FREEDA_BRIEF-->` marker there (the original page is not served).
- `ApprovalBroker` exposes no count today; a small read-only accessor is needed.

## Consequence

- New track **DB**; new `freeda_core/brief.py`; new `_brief_loop()` in `mobile_bridge.py`;
  behind `FREEDA_DAILY_BRIEF` (default 0) with `FREEDA_BRIEF_HOUR` (default 8,
  `Africa/Nairobi`). Delivered as one banner (`recent_notices.emit`) **and** a Home card;
  written to `<principal_root>/briefs/YYYY-MM-DD.md` (0600). Deterministic — no model
  call; owner-only; read-only (counts waiting approvals, never opens a card).
- The owner's choices are recorded: **live approval-card count when the UI is up**
  (plus proposals); **banner + Home card**; **run the career agent first if it has not
  run**; **deterministic**; and the hour is **08:00**, corrected from the original 20:00.
- Highest decision on `main` was 0201.
