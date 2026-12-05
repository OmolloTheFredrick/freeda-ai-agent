# 0157: task planner tool and Home tasks widget

- Date: 2026-12-05
- Status: accepted
- Source: owner asked for a tool that assigns, stores, updates, edits and deletes
  daily/weekly/monthly and goal-tied tasks, shown in the Home tasks widget

## Question
Where should goals and their tasks live, how are recurring (daily/weekly/monthly)
tasks handled, and how does the improved workspace's Home tasks card render and
manage them?

## Finding
The reminders feature (decision 0153) is the working pattern to reuse: an
owner-only store in `freeda_core/`, a thin PyClaw tool adapter, server-side
marker rendering into `workspace_home.html` through `WorkspaceApi.home_html()`,
and postMessage actions bridged by `workspace_improvements.html` to
`WorkspaceApi` methods. The Home "PLAN FOR TODAY" card in `workspace_home.html`
was entirely demo markup (five hard-coded "Freeda" tasks, three personal ones,
filter tabs hard-coded to All (8)/Freeda (5)/Me (3)).

Two modelling choices were needed:

1. **Goals and tasks in one store.** A goal (product/project/personal, optional
   deadline) and its tasks must be read together for progress, so one 0600 file
   `<home>/principals/owner/tasks.json` holds `{"version":1,"goals":[],"tasks":[]}`
   with `freeda_core/tasks.py` as the only writer. Deleting a goal unlinks its
   tasks rather than deleting them.
2. **Recurrence means roll-forward, not archive.** Completing a `daily`/`weekly`/
   `monthly` task advances its due time (one day, seven days, or the same day next
   month clamped to month end) and leaves it open; completing a `once` task closes
   it. A stale recurring task is walked forward so it can never roll into the past.
   `complete()` is the one place this rule lives.

## Consequence
- `freeda_core/tasks.py`: owner-only store — goals (`add_goal`/`edit_goal`/
  `delete_goal`/`goals`), tasks (`add`/`edit`/`delete`/`complete`/`reopen`/
  `assign`), readers (`items`/`groups`/`summary`/`due`), goal links by id or exact
  title, and `CADENCES=(once,daily,weekly,monthly)`, `ASSIGNEES=(me,freeda)`.
- `task_planner_tools.py`: `TaskPlannerTool` (`name="task_planner"`) with actions
  `add|edit|delete|done|undo|assign|list|add_goal|edit_goal|delete_goal|goals`;
  due accepts epoch, ISO 8601, `YYYY-MM-DD`, `HH:MM`, or `in_days`/`in_hours`/
  `in_minutes`.
- `workspace.py`: `_tasks_html()` renders goal cards (progress bar, kind, due) and
  both task groups into the widget markers; `WorkspaceApi` gains `tasks_add`,
  `tasks_done`, `tasks_undo`, `tasks_assign`, `tasks_delete`, `tasks_goal_add`,
  `tasks_goal_delete`.
- `workspace_home.html`: the demo card body is replaced by markers plus an
  add-task form (assignee/cadence/due/goal), a goals strip with an add-goal form,
  and `notifyTasks(...)` wiring for complete/undo/assign/delete.
- `workspace_improvements.html`: the Home-iframe message handler accepts
  `freeda === 'tasks'` and calls the matching bridge methods, then re-renders
  `home_html`.
- Registration: `TaskPlannerTool` in `agent.py`; `task_planner` in the chat and
  plan mode lists (`context.py`, `freeda_tools.json`; voice copies chat; work and
  terminal allow all); `"task_planner"` added to `SIDE_EFFECT_PATTERNS` in
  `freeda_core/policy.py`, so it is never allowed in read-only modes.
- No flag: the tool is inert until it is called, and the widget renders an empty
  state when the store is empty (the demo rows are gone, so the Home card is
  honest about having nothing yet).

## Open questions / UNKNOWN
- Firing a Python event when a task falls due is **UNKNOWN** and not built; the
  reminders/notification event plan (`docs/REMINDER_EVENTS_PLAN.md`) is the place
  for it. `freeda_core.tasks.due()` is the reader such a loop would use.
- Whether tasks should also be created from chat automatically (e.g. "add that to
  my plan") is a prompt decision, not enforced here.
- Sub-tasks, dependencies, per-task cost estimates and the card's "$" chips are
  not modelled; the demo's cost labels were dropped rather than faked.