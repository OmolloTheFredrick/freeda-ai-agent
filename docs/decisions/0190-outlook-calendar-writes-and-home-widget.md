# 0190: Outlook event writes, and the merged agenda in the Home widget

- Date: 2026-12-11
- Status: accepted
- Source: owner asked to write events (create/update) behind the approval card
  and render the merged agenda in the Home Calendar widget

## Question

How do Outlook event writes work in the `calendar` tool, and how does the Home
Calendar & Meetings widget show the merged agenda without blocking the UI thread?

## Finding

- office-connect exposes `o365_create_event {subject, start, end, body?,
  location?, is_all_day?, attendees?, calendar_id?}` and `o365_update_event
  {event_id, …}`. There is **no delete-event tool**.
- Events come back snake_case with **UTC** `start_time`/`end_time` and a full
  HTML `body`; the tool's `add`/`edit` take local times.
- The Home view renders `home_html()` on the UI thread, so it must not call the
  network (the inbox-cache rule, decision 0187).

## Consequence

- `calendar_tools`: `add`/`edit` with `source=outlook` run `o365_create_event` /
  `o365_update_event` **after** `approvals.request_approval` (kind
  `office_calendar`); times are sent as local ISO 8601 with offset; `delete` is
  refused (no office-connect tool). Off / not ready / not owner → the gate message.
- `workspace.py`: `_OUTLOOK_CAL_CACHE` (TTL 120 s) + `_outlook_calendar_fetch`;
  `_calendar_html` merges today's Outlook rows (kind `outlook`, violet chip) into
  the widget's list; `home_html` fills `<!--FREEDA_CALENDAR_REFRESH-->`; and
  `WorkspaceApi.outlook_calendar_refresh()` is the only writer.
- The Home page posts `{freeda:'outlook_calendar', action:'refresh'}` when the
  cache is cold/stale; the host bridges it to `outlook_calendar_refresh` and
  re-renders — the same pull-based pattern as the inbox.
- Owner-only. Flag off → the widget is unchanged.

Verified: `tests/test_m365_calendar.py` (**19**) plus additions in
`tests/test_workspace_improved.py`; a live read; full suite **1,526 passed, 5
failed** (the same five pre-existing). Highest decision number was 0189, so this
is 0190.