# 0172: CA6 career UI reuses the Home cos-card widgets

- Date: 2026-12-07
- Status: confirmed
- Source: `docs/CAREER_AGENT_PLAN.md` CA6; `workspace_home.html`, `workspace.py`, `workspace_improvements.html`

## Question
How should CA6 surface the career agent's briefing and job pipeline on the
desktop Home, without building a second widget system or letting the display-only
page call the career code directly?

## Finding
- The Home page already ships a styled but **static** `career-briefing-card`
  (`workspace_home.html`) inside the existing `cos-card` widget system. The other
  widgets (notifications, reminders, tasks, calendar) are plain HTML with
  `<!--FREEDA_*-->` placeholders that `WorkspaceApi.home_html()`
  (`workspace.py`) fills server-side each time Home opens.
- The Home iframe has no bridge. The widgets that persist an action post
  `{freeda: '<widget>', action, id}` to the parent, and
  `workspace_improvements.html` routes it to a `WorkspaceApi` method, then
  re-renders `home_html`.
- The career engine already exposes what the widget needs: the daily payload
  (`freeda_core.career.briefing.read`), and `career.store.list_jobs` / `count` /
  `set_state` / `dismiss`.

## Consequence
- Reuse the existing card and add a `career-pipeline-card`; fill both from a new
  `workspace._career_html()` helper, gated by `FREEDA_CAREER`.
- Add `WorkspaceApi.career_shortlist` / `career_dismiss`, reached through the
  existing `freeda: 'career'` postMessage path.
- The mobile endpoint and phone card remain the open half of CA6. Tests:
  `tests/test_career_home.py`; code commit `0c912ff`.