# 0124: the improved preview remembers a mode per session and opens a project's Default Session

- Date: 2026-11-29
- Status: accepted
- Source: owner request to carry the live workspace's session, mode and approval
  behaviour into `workspace-improved.py` before switching the window over.

## Question

What does "the mode selection should default to the last turn's mode for a
session" mean when the live workspace has no per-session mode at all, and how
should a project card pick the session it opens?

## Finding

- The live workspace keeps **one mode per window**, not per session:
  `WorkspaceApi._mode` with `_set_mode` (`workspace.py:8105`) and
  `assistant.get_modes()` persisted in `~/.pyclaw/freeda_modes.json`
  (`assistant.py:25`). `sync_state` restores that single mode
  (`workspace.py:6057`).
- Session records carry no mode field: `freeda_core/session_model.py:65-69`
  `MODEL_FIELDS` and `freeda_sessions.list_sessions` rows
  (`freeda_sessions.py:484-500`) have no `mode`. `code_backend.conversations_in`
  likewise has none (`code_backend.py:1062-1068`). So the mode has to be stored
  beside the session, not inside it.
- The mode switch has a real gate: `WorkspaceApi.set_mode`
  (`workspace.py:8332`) refuses modes outside `_TOGGLES` (chat/plan/work/code),
  and calls `_confirm_mode_change` (`workspace.py:8178`) which raises an
  approval card (`kind="mode_change"`) whenever a chat or project session is
  resumed. With no sink it allows the switch, so a headless run cannot wedge.
- "Default Session" is a **stored display title** on a code conversation
  (`code_backend.set_title`, `code_backend.py:1118`), not a selection rule;
  there is no default-session concept in `workspace.py`. The project's newest
  conversation simply happens to carry that title
  (`docs/decisions/0062-project-session-titles.md:41`).
- The live "Bridge log" is a DOM-only buffer: `log()` (`workspace.py:735`) keeps
  60 `<p>` rows in `#log`, fed by `WorkspaceApi._log` (`workspace.py:7922`) and
  by event branches in `FreedaBridge.onEvent` (`workspace.py:3721`). There is no
  Python accessor that returns log lines.
- An approval's payload is fixed by `ApprovalRequest.payload()`
  (`approvals.py:82-95`): id, kind, title, message, code, meta, question,
  approve/deny labels, options and fields. The preview's first card ignored
  options, fields, code and meta, so a code approval could only be answered
  blindly.

## Consequence

- `workspace-improved.py` keeps a small sidecar, `~/.freeda/workspace_session_modes.json`,
  keyed `chat:<transcript>`, `code:<conversation>` or `default` (functions
  `read_session_modes`, `remember_session_mode`, `stored_session_mode`,
  `_session_key`). It is UI state only, capped at 200 keys, newest kept, written
  atomically.
- `ImprovedApi` overrides `ask` (remember the turn's mode), `set_mode` (remember
  a mode the gate allowed), `open_session` / `open_project_session` (emit the
  session's stored mode), and `sync_state` (restore the active session's mode on
  restart). `_mode_key` uses the same precedence as `_open_session`: resumed chat
  transcript, then open conversation, then the client's active chat file.
- A restore never re-runs `set_mode`: the gate exists to warn before a switch
  rewrites a live session, and returning to a session's own mode is not a switch.
  Restores paint quietly (no "Switched to ..." toast).
- Clicking a project calls `list_project_sessions` and opens the row titled
  "Default Session" when one exists (case-insensitive); otherwise it lists the
  project's sessions and opens nothing. `+ New Project` (`new_project`) uses
  pywebview's folder dialog, sets the code folder through the existing
  `set_code_folder`, starts a fresh session and switches to Code through the
  same gate.
- The Session Log fold is wired to the real bridge log: `window.log` is the
  preview's `logLine` (60 rows, timestamps, console mirror), the mockup's five
  demo rows are stripped at page build (`_session_log_hook`), and bridge failures
  are logged instead of being swallowed.
- The mode selector goes through `set_mode` before it paints, so a refused or
  unconfirmed switch never moves the dropdown, header button, right panel or
  composer. The design's own `pickMode` does the painting, from one mode value.
- Approval cards render the broker's whole payload (title, message, code, meta,
  question, option buttons, field inputs) and answer with
  `resolve_approval(id, approved, option, answers)`.
- `workspace.py` is untouched: the preview is still a separate window, so the
  live workspace's behaviour is unchanged and no flag had to move.