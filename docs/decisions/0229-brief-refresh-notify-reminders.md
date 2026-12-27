# 0229: the daily brief refreshes through the day and can notify or remind

- Date: 2026-12-17
- Status: accepted
- Source: owner request (make the brief capture the true case; add notifications
  and reminders); DB5.

## Question

Should the 08:00 brief stay frozen for the day, or refresh from its sources — and
may it raise a Home notification or a reminder?

## Finding

- `freeda_core/brief.py::maybe_run` returns `None` once `briefs/<day>.md` exists
  (`if path_for(OWNER, day).exists(): return None`), so the first write is the
  day's only write and a noon approval never changes it.
- `compose()` already reads the live sources (approvals + proposals, inbox,
  calendar, career, reflection) with **no model call**, so a re-compose is cheap.
- `freeda_core/reminders.py::add` and `freeda_core/notifications.py::add` are
  owner-only stores; a background job may write them (neither opens an approval
  card), so this does not cross the "jobs propose; they do not ask" line.

## Consequence

- Add `brief.refresh()`: re-compose and rewrite `briefs/<day>.md` only when a
  stable fingerprint of the meaningful sections (`headline`, `approvals`,
  `inbox`, `calendar`, `career`, `reflection`; timestamps excluded) changes. It
  never creates the file, so it cannot pre-empt the first write or pre-run a new
  day.
- Three default-off flags: `FREEDA_BRIEF_REFRESH` (plus
  `FREEDA_BRIEF_REFRESH_INTERVAL`, default 900 s), `FREEDA_BRIEF_NOTIFY` (one Home
  notification at the first write), `FREEDA_BRIEF_REMINDERS` (a `source`-deduped
  reminder for the approvals backlog).
- **Amends 0202.** The brief is now "first write once a day, refresh on change",
  not "once a day, a second call the same day is a no-op".
- A reminder lands in the Home widget and agenda; firing a banner when it comes
  due still waits on the `_reminders_loop` (EV2, `docs/REMINDER_EVENTS_PLAN.md`).