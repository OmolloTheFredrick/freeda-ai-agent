# 0153: The reminders tool and the Home Reminders widget

- Date: 2026-12-05
- Status: confirmed
- Source: owner request — "implement a reminder tool, date being displayed in the
  reminder widget on the same homepage. Also look at options so reminders and
  notifications can trigger a python event".

## Question

How should reminders be set, edited and completed, shown with their date on the
Home view, and how should they (and notifications) be able to fire a Python event?

## Finding

- The Home view already has a Reminders widget with demo rows, a "+1h" snooze, a
  check-off, a due badge and an add form (`workspace_home.html:970-1080`, JS
  `:2421-2507`). Its rows carry `data-reminder-done`.
- The notifications feature (decisions 0150/0151) is the exact template: a
  `freeda_core` store, a thin `BaseTool`, a mode-gated `freeda_tools.json` entry,
  `home_html()` injecting rows into markers, and an iframe→host→bridge action path.
- The Home page is a `srcdoc` iframe with no bridge, so the widget posts messages
  to the host (`workspace_improvements.html`), which calls `WorkspaceApi`.
- For events: `recent_notices.emit(notices, push=, notify=)` and
  `mobile_bridge.push_event` exist, and there is a scheduler pattern
  (`_reflection_loop`, `_notices_loop`), but **no generic event bus**.

## Consequence

- New `freeda_core/reminders.py` (owner-only JSON store: `add`, `edit`, `delete`,
  `set_done`, `snooze`, `items`, `due`, `due_count`; 0600; redacted) and
  `reminders_tools.py` (`RemindersTool`, actions add/edit/delete/done/undo/snooze/
  list; a due time from ISO 8601, epoch, or `in_minutes`).
- Registered in `agent.py`, added to `freeda_tools.json` and the chat/plan defaults
  (`work`/`terminal` via `*`), and classified as a side-effect tool in
  `freeda_core/policy.py` so it can never run in read-only modes.
- `workspace.home_html()` renders `<!--FREEDA_REMINDERS-->` and
  `<!--FREEDA_REMINDERS_BADGE-->` from the store; demo rows removed. Rows carry
  `data-reminder-id`; the widget posts `{freeda:'reminders', ...}`; the host calls
  `WorkspaceApi.reminders_add/done/undo/snooze/delete` (with an HH:MM/ISO due
  parser) and re-renders.
- **Events are deferred to `docs/REMINDER_EVENTS_PLAN.md`** (options A–D, an
  owner decision to pick). Nothing is implemented there yet.
- Files: `freeda_core/reminders.py`, `reminders_tools.py`, `agent.py`,
  `freeda_tools.json`, `context.py`, `freeda_core/policy.py`, `workspace.py`,
  `workspace_home.html`, `workspace_improvements.html`,
  `tests/test_reminders.py`, `tests/test_workspace_improved.py`. Committed
  `2eca314`, `94cc149`.
- Live behaviour in the workspace is **UNKNOWN** until exercised on screen.