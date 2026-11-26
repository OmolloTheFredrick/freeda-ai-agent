# 0061: Code conversations pin the first native session; child sessions are never linked

- Date: 2026-11-26
- Status: accepted
- Source: incident `docs/CODE_SESSION_SWAP_INCIDENTS.md` 001 — a code turn
  resumed a read-only `explore` child session.

## Question

How does a conversation's OpenCode session id move, and what stops it drifting
onto a subagent child session that the project browser also lists?

## Finding

- The registry row is **unpinned by default**. `code_backend.link_session` and
  `register_session` are last-write-wins (`slot["session"] = str(session_id)`),
  so the pointer follows the most recently reported or adopted id. Only 1 of the
  16 code conversations in the affected folder had a `pinned_session`
  (`~/.freeda/code_sessions.json`).
- The project browser listed subagent children.
  `workspace.OpenCodeProjects._normalise_sessions` read `agent` (for the row
  subtitle) but never `parentID`, so `explore` children looked like ordinary
  rows. Opening one calls `workspace.open_project_session` /
  `mobile_bridge.open_project_session`, which `adopt` the session;
  `code_backend.adopt` then `link_session`s it (`code_backend.py:840`) with no
  child check.
- The run stream is **not** the source of the child ids: `opencode run --format
  json` emits only the prompt's (root) session id — its emitter is
  `{type, timestamp, sessionID: input.sessionID, ...}` and child updates are
  ACP-only (`opencode/child-session`). Confirmed in the v2.3.2 binary and with a
  live subagent run (all 12 lines carried one root id).

## Decision

1. `code_backend.link_session` / `register_session` pin the session on the
   **first** link (when the slot has no `session` yet). Later different ids are
   ignored, so an in-flight or stray id cannot move the pointer.
2. Deliberate switches move the pin through `set_backend_session`: `adopt` (a
   reader opening a session from the browser) and the OpenCode adapter's
   session rotation and stale-session fresh retry. Rotation can no longer be
   defeated by the pin.
3. Child/subagent sessions are never linked: `_normalise_sessions` drops rows
   with a `parentID`; `open_project_session` refuses to adopt one; and the run
   path is root-only — `agent.py` yields the session event only for the first id
   and skips any `opencode/child-session`-tagged event, and `opencode.py` keeps
   the first id per attempt (first-wins, like `ide.py` already does).

## Consequence

- A conversation's native session no longer drifts after its first turn. The
  reader can still move it, but only on purpose (`set_backend_session`, i.e.
  opening another session from the browser).
- `9.85`–style recovery still works: `unpin_backend_session` and
  `unlink_session` are unchanged, and the fresh-retry/rotation paths pin the new
  session rather than being silently ignored.
- The project browser no longer shows subagent children for any device (desktop
  `list_sessions` and the phone's `project_sessions` share `_normalise_sessions`).
