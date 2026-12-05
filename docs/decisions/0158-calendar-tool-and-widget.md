# 0158: calendar tool and Calendar & Meetings widget

- Date: 2026-12-05
- Status: accepted
- Source: owner asked for a calendar tool for the Home calendar widget that
  reuses task planner and reminders, and for reminders to reach all modes

## Question
How should a calendar tool sit beside the task planner and reminders without
duplicating their data, and which modes may run the calendar and reminders?

## Finding
The Home "Calendar & Meetings" widget was three hard-coded demo meetings
(`workspace_home.html`, 10:30 / 14:00 / 16:30 plus a "3 today" badge). There was
no calendar backend. The reminders/task stores already answer "what is due",
so an agenda can be assembled at render time:

- `freeda_core.reminders.items()` — undone reminders with a due epoch;
- `freeda_core.tasks.items(include_done=False)` — open tasks with a due epoch;
- a new event store for everything that is neither a reminder nor a task
  (meetings with a start/end, location, join link, notes).

Copying reminders/tasks into a calendar file would fork the truth: completing a
task in its own widget would leave a stale calendar row.

Mode coverage was checked against `agent.select_tools` rather than assumed:
reminders is already offered in **chat, plan, voice (copy of chat), work and
terminal (`*`)**. It is not offered in `research`/`review` because those are
read-only modes and `freeda_core/policy.py` blocks every side-effect tool there;
`guest`/`ambient` are tool-less by design and `code` is `[]` because the code
backend runs its own tools. Listing reminders there would be dead configuration.

## Consequence
- `freeda_core/calendar.py`: owner-only event store (0600,
  `<home>/principals/owner/calendar.json`, `FREEDA_CALENDAR_PATH` override) with
  add/edit/delete, overlap-range reads, `day_bounds`, and `agenda(start, end)`
  merging events + due reminders + open task deadlines. `today()`,
  `upcoming(days)` and `summary()` back the widget, and `include_reminders` /
  `include_tasks` keep the merge optional.
- `calendar_tools.py`: `CalendarTool` (`name="calendar"`) with
  `add|edit|delete|today|upcoming|list`; times accept ISO 8601, `YYYY-MM-DD`,
  `HH:MM`, epoch, or `in_minutes`/`in_hours`/`in_days`.
- Widget: `workspace.py` `_calendar_html()` renders today's agenda into
  `<!--FREEDA_CALENDAR-->` plus the badge and date; event rows keep a "Prep
  Brief" button when they have notes and a delete control; reminder/task rows are
  read-only here (their own widgets own the check-off). `WorkspaceApi` gains
  `calendar_add`/`calendar_delete`; `workspace_home.html` adds an add-event form
  and `notifyCalendar`; `workspace_improvements.html` routes
  `freeda:'calendar'` to the bridge and re-renders.
- Modes: `calendar` is registered in chat and plan (`agent.py`, `context.py`,
  `freeda_tools.json`; voice copies chat; work/terminal allow all) and is a
  side-effect tool in `freeda_core/policy.py`. Reminders' placement is unchanged
  and now pinned by a test: present in every writable mode, absent from
  read-only, tool-less and code-backend modes.
- No flag: both tools are inert until called and the widget shows an empty
  state. The demo meetings are removed, so the card never invents events.

## Open questions / UNKNOWN
- No external calendar sync (Google/CalDAV) and no ICS import; those are future
  work, not implied by this tool.
- Recurring events are **not** modelled; a weekly meeting is entered per
  occurrence (task cadence covers recurring tasks, not events).
- Invitations, attendees and "Join" are not modelled; a stored `link` is not
  rendered as a button yet. The demo "Join"/"Confirm Slot" controls were removed
  rather than left as dead UI.
- Due-task/reminder Python events remain unbuilt (`docs/REMINDER_EVENTS_PLAN.md`).