# 0189: The calendar tool reads the Microsoft 365 calendars too

- Date: 2026-12-11
- Status: accepted
- Source: owner asked to add the office_365 calendar to the "calendar base tool"
  "so you can read all my calendars from a common place"

## Question

How should the `calendar` tool expose the owner's Microsoft 365 calendars
alongside the local store?

## Finding

- `calendar_tools.CalendarTool` reads the local store (`freeda_core.calendar`):
  events plus due reminders and open task deadlines, merged at read time
  (`today` / `upcoming` / `list`).
- office-connect exposes `o365_list_calendars` (no args) and
  `o365_get_events {start_date, end_date, limit}`. Events are snake_case, with
  `start_time`/`end_time` in **UTC** (`2026-12-11 13:30:00`) and a full HTML
  `body`.
- The M365 transport (`m365_session`) already serves the email tool (decisions
  0187–0188).

## Consequence

- `calendar_tools` gains `source=local|outlook|all` (default **all**) and
  `action=calendars`:
  - **all** (default): `today`/`upcoming`/`list` show the local agenda **and** the
    Outlook lines; when `FREEDA_OFFICE_365` is off/unavailable it silently stays
    local, so the flag-off path is unchanged.
  - **outlook**: Outlook only (errors when off / not ready / not owner).
  - **calendars**: `o365_list_calendars`, rendered as `- Name`.
- New `m365_calendar.py` (read-only): `calendars_text` + `events_text`, normalizing
  events to `HH:MM–HH:MM Subject (location · Teams)` in **local time** (converted
  from UTC) and never printing the body.
- The shared gate (flag / available / owner) moved to `m365_session.gate()`;
  `m365_mail` uses it too.
- Owner-only. Writes (create / update events) are a later slice, behind the
  approval card.

Verified: `tests/test_m365_calendar.py` (**11**) with a stubbed transport; a live
read (calendars, and `today` merged) through the tool; full suite **1,517 passed,
5 failed** (the same five pre-existing). Highest decision number was 0188, so
this is 0189.