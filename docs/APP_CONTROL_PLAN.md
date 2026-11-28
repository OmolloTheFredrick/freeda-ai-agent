# Freeda: desktop app control — one tool for every app

Date: 2026-11-28 (rev 1)
Basis: the owner's request to open Jira, be shown the most important ticket with
its latest comment, and open/close/interact with the app precisely — as a
principle for all apps, with Jira first. Grounded in the code and the probe in
decision 0090.
Companion documents: `docs/decisions/0090-app-control-tool.md`,
`docs/CHANGELOG.md` (2026-11-28 entry), `docs/IMPLEMENTATION_PLAN.md`.
Authority: this plan describes the app-control feature. Where it disagrees with
the code, the code wins; record the finding in `docs/decisions/`.

## 1. Goal

Let the owner control a desktop app from a chat turn: open it, bring it to the
front, close it, and ask an app to surface its most useful view. Jira is the
first app, because the owner asked for "the most important ticket with the most
recent comment".

The principle is one shape for every app, so each new app is a row in a registry
plus, when it has something worth surfacing, one `show` action — never a
bespoke tool.

## 2. Shape

- **One registry.** `apps.APPS` in `apps.py` maps an app id to its script and
  args. It mirrors the launcher fan's `freeda.MINI_APP_SCRIPTS`; a test keeps
  the two in step.
- **One controller.** `apps.py` finds an app by its script on the process table
  (`psutil`), raises a running copy (`NSRunningApplication`), starts one only
  when there is none, and closes by `SIGTERM`. A surface that owns a window in
  its own process registers a *presenter* / *closer* so its own window is shown,
  not a second copy started.
- **One tool.** `app_tools.AppTool` (`name="app"`) exposes `list`, `open`,
  `focus`, `close`, `status` and per-app `show`. The first `show` is Jira: open
  the widget, focus the most important open ticket (the widget's own rule,
  `sort_by_priority(filter_primary_or_fallback(...))`), and return a summary with
  suggested next steps.
- **One channel for finer control.** An app that runs in its own process and
  watches for commands is driven through a small file mailbox in `~/.freeda`
  (`apps.send_command` / `apps.take_command`, an atomic write-then-rename). The
  Jira widget runs a `command_loop` that consumes `focus` / `refresh` / `close`
  and calls the page's `focusIssue(key)`. This is how a tool in one process
  reaches a window in another.

## 3. Why not drive the window directly

PyClaw tools run in the surface's own process (`local_qwen_client.chat` calls
`agent.select_tools`), and a pywebview window is not shared across processes.
So a tool can act where the turn runs, and reaches another process's window only
by raising it (across processes) or through the mailbox (inside it). The
dashboard's `JIRA_PAGE` panel is a second Jira surface; the owner chose the
standalone widget, so the panel is left alone.

## 4. Flag and rollout

- **Flag:** `FREEDA_APP_TOOL` (default off). Off, `app_tools.enabled()` is False
  and `agent.select_tools` does not add the tool, so the toolset is unchanged.
  The widget's command loop runs unconditionally; it is inert when nothing
  sends a command.
- **Allowlist gate:** registering the tool is not enough. Each mode's allowlist
  (`freeda_tools.json` `modes`, else `DEFAULT_MODE_TOOL_NAMES`) must name `app`
  as well. It is in `chat`, `voice` (which inherits the chat list) and the `*`
  modes; add it to a mode before promising the tool there (decision 0091).
- **Rollout order:**
  1. Jira — landed 2026-11-28 (decision 0090; the `docs/CHANGELOG.md` entry of
     that date): registry row, mailbox command loop, `focusIssue`, `show`.
  2. The media players (radio, music, video/movie) — add presenters so `app`
     reaches the windows the workspace already owns, rather than starting second
     copies.
  3. Terminal, workspace, orb — mostly `open`/`focus`/`close`; add a `show` only
     where there is a useful view.
  4. GitHub — registry row `github` landed with the shared git surface
     (decision 0093). `open`/`focus`/`close`/`status` work; `show` is not added
     yet, so it falls through to `open`.
- **Flip the default off→on** in a separate commit, after acceptance, with the
  owner's approval and a flag-off regression test (root `AGENTS.md` §7).

## 5. Tests

`tests/test_app_tool.py`:

- The flag-off toolset is unchanged; the flag-on toolset has `app`.
- `apps.APPS` matches `freeda.MINI_APP_SCRIPTS` / `MINI_APP_ARGS`.
- `open` starts when nothing runs, raises what is already up, `close`
  terminates, an unknown app is rejected.
- The mailbox round-trips once and then reports none.
- Jira `show` picks the highest-priority ticket, includes its latest comment and
  next steps, and sends the `focus` command; a `key` focuses that ticket; an
  empty board is reported.
- The widget page defines `focusIssue`; `list` / `status` need no window.

A live probe (decision 0090) opened the widget, drove it through the mailbox and
closed it. Live desktop steps stay one deliberate pass per verification.

## 6. Open items

- Presenters for the media players and the workspace (rollout step 2) so `app`
  never starts a duplicate of a window a surface already owns.
- Whether `show` should exist for apps other than Jira (GitHub's overview has
  the facts for a useful one; the app's mailbox handler does not exist yet).
- `freeda restart <surface>` reloads a surface in place; the app-control tool
  runs in the surface's process, so a surface must be restarted to pick up a
  change to `apps.py` / `app_tools.py`.
