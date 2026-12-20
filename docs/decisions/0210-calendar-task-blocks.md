# 0210: Tasks and reminders occupy a calendar block (min 15 minutes)

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked that every item in the Home Calendar & Meetings widget
  show a title, time and details like the other meetings, and that tasks get a
  minimum 15-minute block.

## Question

How does a task or reminder in the Home agenda get a time range and a useful
detail line, like an event or an Outlook/Google meeting?

## Finding

- `freeda_core/calendar.py` `agenda()` built task and reminder rows with
  `end: None`, and their only `detail` was the assignee (`"me"`) or the source.
- `workspace._calendar_html()` prints a time **range** only when a row has an
  `end`, so those rows showed a start time alone and a thin detail line
  (`23:59 / "me"`) — unlike events (`22:00 – 22:30 · Microsoft Teams Meeting ·
  Teams`).
- Tasks had no duration field; reminders had none either.

## Consequence

- `freeda_core/tasks.py` and `freeda_core/reminders.py` gain a stored
  `duration_minutes`, defaulting to and **floored at 15** (`MIN_BLOCK_MINUTES`,
  `_block_minutes`); `add`/`edit` accept it, and the `task_planner`/`reminders`
  tools expose it (`minimum: 15`).
- `calendar.agenda()` sets `end = start + duration_minutes * 60` on task and
  reminder rows (and carries `duration_minutes`), so the widget's existing
  range formatter shows `start – end`. A task's `detail` is now
  `cadence · goal · note · owner` (empties skipped), resolved from the task's
  goal id via `tasks.goals()`.
- Scope kept to tasks/reminders; events keep their own duration, and the
  ended-event filter (`_calendar_event_over`) still applies only to
  event/outlook/google rows.
- Evidence: `tests/test_calendar.py` (block + floored block + composed detail),
  `tests/test_tasks.py`, `tests/test_reminders.py`; full suite **1,721 passed /
  5 pre-existing failed**. A manual `_calendar_html()` render shows
  `task | 22:37 – 22:52 · weekly · Ship v2 · with the team · freeda`,
  `reminder | 23:07 – 23:22 · email`, `event | 23:37 – 00:07 · Room 1`.
- Highest decision was 0209.