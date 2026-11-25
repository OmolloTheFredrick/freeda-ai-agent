# 0041: The desktop reads live turns for the session it is showing

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` rev 16, Phase 3.2 (session-scoped
  adopt); builds on decision 0028

## Question

The desktop's recover/adopt panel calls the `live_turn_snapshot` RPC with no
session, so it folded the legacy per-principal document. That is one slot per
*principal* (decision 0028), so a turn running in another conversation — the
phone in chat B while the desktop shows chat A — could be adopted into the
wrong window. Which session should the desktop read?

## Finding

With decision 0028, producers journal a turn under
`live_turn.session_for(mode, client)`: `code_backend.conversation()` in code
mode, else the client's active-transcript stem (`live_turn.py:174-194`).
`assistant.ask` and the workspace publisher both pass that key.

`WorkspaceApi` already knew the equivalent anchor for *writing* a turn:
`_open_session()` (resumed chat, else the open project conversation) mirrors the
client's `_resolve_code_conversation` (`workspace.py:7311-7342`). The reader had
no matching resolution, so it fell back to the legacy document.

## Consequence

- Add `WorkspaceApi._live_view_session()` with the resolution order **resumed
  chat transcript → open project conversation → code conversation (in code
  mode) → active transcript stem → `""`**. It mirrors the key a turn of this
  window would be published under.
- `live_turn_snapshot`, `live_turn_since`, and the claim fallback resolve that
  session when the caller names none, so the desktop only ever reads (and can
  only adopt) the conversation it is showing.
- The JS adopt loop records the snapshot's `session` and stops when the polled
  snapshot's session no longer matches, so a window never keeps following a turn
  after it moves chats.
- The legacy per-principal document remains the producer-side compatibility
  write (0028) and is still read when no view session can be resolved.
