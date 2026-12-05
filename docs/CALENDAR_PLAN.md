# Calendar: events, agenda and the Home widget

- Status: **built** — CAL1 (tool + store + widget) shipped 2026-12-05, no flag;
  CAL2+ are planned. Phase status lives in `docs/IMPLEMENTATION_PLAN.md`.
- Date / revision: 2026-12-05, r1
- Owner: Fred
- Basis: "create a calendar tool that works with the calendars widget on the
  homepage. It should reuse task planner, reminders where necessary. Also add
  the reminders tool to all modes." Grounded in the code at commit `28941fb`.
- Companion documents: root `AGENTS.md`, `docs/AGENTS.md`, `docs/TOOLS.md`
  (the tool entry), `docs/decisions/0158-*`, `docs/TASK_PLANNER_PLAN.md`,
  `docs/REMINDER_EVENTS_PLAN.md`, `docs/CHANGELOG.md`,
  `docs/IMPLEMENTATION_PLAN.md`.
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation.

## 1. What shipped (CAL1)

| Piece | Where | Evidence |
| --- | --- | --- |
| Owner-only event store, 0600 JSON | `freeda_core/calendar.py` | `FREEDA_CALENDAR_PATH`; `paths.write_private` |
| Agenda merges events + due reminders + open task deadlines | `freeda_core/calendar.py` | `agenda()`, `today()`, `upcoming()` |
| Tool (`name="calendar"`) | `calendar_tools.py` | `add/edit/delete/today/upcoming/list` |
| Registration + side-effect class | `agent.py`, `context.py`, `freeda_tools.json`, `freeda_core/policy.py` | chat + plan (voice copies chat; work/terminal allow all) |
| Home widget: agenda rows, badge, date, add form | `workspace_home.html`, `workspace.py` | markers `FREEDA_CALENDAR`, `FREEDA_CALENDAR_BADGE`, `FREEDA_CALENDAR_DATE` |
| Widget actions | `workspace.py` (`calendar_*`), `workspace_improvements.html` | postMessage `freeda: 'calendar'` → `bridgeCall('calendar_*')` |

## 2. Mode coverage (verified, not assumed)

Reminders and the calendar are offered in chat, plan, voice, work and terminal.
They are intentionally absent from `research`/`review` (read-only: policy denies
side-effect tools), `guest`/`ambient` (tool-less) and `code` (empty allowlist; the
code backend runs its own tools). `tests/test_calendar.py` pins this.

## 3. Planned (CAL2+)

- **CAL2 — external sync.** Google Calendar first (the repo already ships Google
  API client libraries for mail), then CalDAV; pull-only with an explicit
  owner-approved import, never a silent write-back.
- **CAL3 — recurrence for events** (weekly standups), mirroring the task
  roll-forward rule.
- **CAL4 — reminders/task events.** Fire the hook described in
  `docs/REMINDER_EVENTS_PLAN.md` when an agenda item is due; the agenda reader is
  the natural join point.
- **CAL5 — Join and prep.** Render `link` as a Join button and generate a prep
  brief from the event's notes plus related tasks/goal.
- **CAL6 — phone glance view** of today's agenda.

## 4. Open questions

1. Should an event's reminder fire at a fixed offset (e.g. 10 minutes) or be an
   explicit field?
2. Whose timezone wins when a synced calendar differs from the Mac's local zone?
3. Should completing a task from the calendar row be allowed, or stay in the
   tasks widget as it is today?