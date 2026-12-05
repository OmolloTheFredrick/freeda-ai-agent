# Task planner: goals, tasks and the Home widget

- Status: **built** — TP1 (tool + store + widget) shipped 2026-12-05 behind no
  flag; TP2+ are planned. Phase status lives in `docs/IMPLEMENTATION_PLAN.md`.
- Date / revision: 2026-12-05, r1
- Owner: Fred
- Basis: "implement a task_planner tool that interacts with, assigns, stores,
  updates, edits and deletes daily, weekly, monthly and product/project
  goal-tied deadlines tasks. Its info should be displayed and managed in the
  tasks widget on the improved workspace homepage." Grounded in the code at
  commit `4196c82`.
- Companion documents: root `AGENTS.md`, `docs/AGENTS.md`, `docs/TOOLS.md`
  (the tool entry), `docs/decisions/0157-*`, `docs/REMINDER_EVENTS_PLAN.md`
  (due-task events), `docs/CHANGELOG.md`, `docs/IMPLEMENTATION_PLAN.md`.
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation
  here.

## 1. What shipped (TP1)

| Piece | Where | Evidence |
| --- | --- | --- |
| Owner-only store: goals + tasks, 0600 JSON | `freeda_core/tasks.py` | `FREEDA_TASKS_PATH` override; `paths.write_private` |
| Recurrence = roll-forward on complete | `freeda_core/tasks.py` | `complete()`, `_next_due()` |
| Tool (`name="task_planner"`) | `task_planner_tools.py` | actions `add/edit/delete/done/undo/assign/list/add_goal/edit_goal/delete_goal/goals` |
| Registration | `agent.py`, `context.py`, `freeda_tools.json` | chat + plan (voice copies chat; work/terminal allow all) |
| Side-effect class | `freeda_core/policy.py` | `SIDE_EFFECT_PATTERNS` has `task_planner` |
| Home widget: goals strip + two task groups | `workspace_home.html`, `workspace.py` | markers `FREEDA_GOALS`, `FREEDA_TASKS_FREEDA`, `FREEDA_TASKS_ME`, counts |
| Widget actions | `workspace.py` (`tasks_*`), `workspace_improvements.html` | postMessage `freeda: 'tasks'` → `bridgeCall('tasks_*')` |

## 2. Planned (TP2+)

- **TP2 — due-task events.** When an open task passes its due time, fire the same
  kind of hook the reminder event plan describes; `freeda_core.tasks.due(now)`
  is the reader. Blocked on the owner's decision in `docs/REMINDER_EVENTS_PLAN.md`.
- **TP3 — weekly/monthly review tie-in.** Feed open goals and overdue tasks into
  the Sunday retrospective and a month-end roll-up.
- **TP4 — richer model.** Sub-tasks, dependencies, per-task cost estimate (the
  demo card's `$` chips were dropped rather than faked), and moving a task
  between goals from the widget.
- **TP5 — phone surface.** The task card is Home-only today; a phone glance view
  would reuse `freeda_core.tasks.summary()` and `groups()`.

## 3. Open questions

1. Should completing a recurring task keep history (each completion as a row) or
   only a `completions` counter, as now?
2. Whose quota pays for tasks Freeda is assigned — relevant once task execution
   is automated rather than a label.
3. Should the widget's assignee filter hide completed rows by default?
