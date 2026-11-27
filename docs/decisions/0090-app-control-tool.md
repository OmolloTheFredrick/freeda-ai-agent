# 0090: one app tool opens, focuses and closes the desktop apps

- Date: 2026-11-28
- Status: accepted
- Source: owner — "I should be able to tell you to open up my jira and show me the
  most important ticket with the most recent comment ... open/close/interact
  finely with the jira widget/app features and run it ... a principle for all the
  other apps, but let's start with the jira widget first."

## Question
How should Freeda open, focus and close the desktop apps — and surface a Jira
ticket — from a chat turn, when the tools, the widget and the workspace each run
in their own process?

## Finding
- PyClaw tools run **in the surface's own process**: `local_qwen_client.chat`
  calls `agent.select_tools` (`local_qwen_client.py:1396`), so a tool can import
  a module and act where the turn runs, but it cannot reach a window inside a
  different process (webview windows are not shared across processes).
- The launcher already opens fan apps by **script on the process table**, raising
  a running copy and starting one only when there is none
  (`freeda.open_mini_app`, `freeda.MINI_APP_SCRIPTS`, `_mini_app_pids_map`).
  The new module reuses that shape.
- The Jira widget `jira_widget.py` is a standalone, frameless pywebview widget
  (`Api.refresh`/`close`/`get_details`, `main()`), but nothing launches it today;
  only its pure helpers are imported by `recent_updates`.
- Its page already renders the board sorted by priority and expands a card to
  load the description and last comment (`render`, `openCard`, `loadDetails`),
  so "show the most important ticket" needs only an expand-and-scroll call.

## Decision
- New shared registry/controller `apps.py`: the apps Freeda knows (jira,
  terminal, radio, music, video, movie, workspace, orb), found by script on the
  process table (`psutil`), opened/raised by `_start`/`_raise`, closed by
  `SIGTERM`. A surface that owns a window in-process registers a *presenter* /
  *closer* so its own window is shown, not a second copy started.
- Cross-process control uses a small **file mailbox** in `~/.freeda`
  (`apps.send_command` / `apps.take_command`); the Jira widget runs a
  `command_loop` that consumes `focus` / `refresh` / `close` and calls the page's
  new `focusIssue(key)` (expand + scroll + flash).
- New tool `app_tools.AppTool` (`name="app"`): `list`, `open`, `focus`, `close`,
  `status`, and per-app `show`. Jira's `show` opens the widget, focuses the most
  important open ticket (the widget's own rule: primary work items, sorted by
  priority; the board's `priority DESC, updated DESC` order puts the most
  recently updated first within a priority) and returns a summary with next
  steps; `key` picks a specific ticket instead.
- Registered in `agent.select_tools` only when `FREEDA_APP_TOOL` is on
  (default off), so the flag-off toolset is unchanged.

## Consequence
- `FREEDA_APP_TOOL` gates the tool; `apps.APPS` and `freeda.MINI_APP_SCRIPTS`
  share the fan ids and a test keeps them in step.
- Live probe: `open_app("jira")` started the widget (pid), it logged its poll
  loop, consumed a `focus` command, stayed open, and the `close` command made it
  exit cleanly — no leftover processes.
- Suite 962 -> 977. The widget's command loop runs unconditionally (harmless
  when nothing sends); only the tool is flag-gated.

## Status
confirmed — live open/focus/close probe and the new tests.
