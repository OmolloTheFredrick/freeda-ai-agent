# 0209: The Home Calendar hides events once they have ended

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked whether a calendar event's end can be detected and, if
  so, whether it should drop off the calendar as soon as it is over.

## Question

Can the Home Calendar & Meetings widget tell that an event has ended, and should it
remove it from the view?

## Finding

- Calendar events store an explicit `end` epoch (`freeda_core/calendar.py`
  `_end_for`, `"end": end_ts`), and `agenda()` copies `start` and `end` onto every
  event row. So "is it over?" is `end <= now`.
- `workspace._calendar_html()` called `calendar.today()` and rendered **every**
  event on today's agenda, including events whose end had already passed. It only
  used `start >= now` to mark a "Next" chip, not to hide anything.
- Outlook and Google rows also carry `end`; reminders and tasks carry `end: None`.

## Consequence

- `workspace._calendar_event_over(row, now)` returns True for `event`/`outlook`/
  `google` rows whose `end <= now`. `_calendar_html()` filters those out after
  merging the store, Outlook and Google rows, so an event disappears from the
  widget at its end time. It is **hidden, not deleted**: the event stays in
  `calendar.json`.
- Reminders and tasks are never hidden this way (`end` is None), and the badge
  counts the rows that remain. The Home refresh (60 s, visibility-gated) picks the
  change up; nothing runs a background timer.
- Evidence: `tests/test_calendar.py` adds `test_calendar_event_over_helper` and
  `test_home_calendar_hides_an_ended_event` (ended hidden; in-progress and upcoming
  kept; reminder kept; badge `3 today`). Two tests that seeded times now "ended" were
  made deterministic: `tests/test_google_calendar.py` used a 1970 event
  (`end: 2800`) and `test_workspace_improved.py` seeded a noon event — now a future
  event and a clock frozen at 09:00 respectively. Full suite **1,717 passed / 5
  pre-existing failed**.
- Highest decision was 0208.