# 0044: The phone's live turn read and claim are scoped to the shown session

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` Phase 3.3 (phone session-scoped
  adopt); the desktop equivalent is decision 0041

## Question

The desktop scopes its live-turn read to the conversation the window shows
(decision 0041). The phone did not: `chat.live`/`chat.live.since`, `chat.stop`
and `live_turn_claim` all resolved the turn through the per-principal document
(`live_turn._path`), which holds only the **latest** `begin` across every
conversation. So a turn running in another chat could be read — and adopted — as
this phone chat's. How should the phone resolve the session, and can it be fixed
without a phone rebuild?

## Finding

- The per-principal document is a single file: `live_turn._path` returns
  `~/.freeda/live_turn.json` for the owner (`live_turn.py:205`), written by the
  legacy (session-less) `begin`. It is overwritten by the newest `begin`, so it
  cannot hold two conversations at once.
- Turns are journaled under a session key computed by
  `live_turn.session_for(mode, client)` (`live_turn.py:182`): for `code` that is
  `code_backend.conversation()`; otherwise `Path(client.active_session_path()).stem`
  (`live_turn.py:190-202`). The turn's own `begin` uses this key
  (`assistant.py:398`, `mobile_bridge.py:1197`).
- The phone's `chatState.active` is **not** that key: `mobile_bridge._chat_state`
  builds it as `Path(client.active_session_path()).name` (`mobile_bridge.py:674`)
  — a `.name` (with extension), a different value from the `.stem` the journal
  uses, and for code mode `active_session_path()` returns the resumed native path,
  not the Freeda conversation. Passing it would have been wrong, which is why this
  was fixed server-side instead (no phone rebuild).
- The bridge already accepted an explicit `session` on `chat.live`; it just never
  supplied one when the phone omitted it.
- `live_turn.claim(turn_id, surface)` only consulted the legacy document, so
  claiming an older-but-active session turn read "already finished" — the same
  class of bug the read had.

Evidence: `live_turn.py:182-202,205`; `mobile_bridge.py:674`; `assistant.py:398`;
`workspace.py:7123-7152` (`_live_view_session`, the desktop twin). A fresh
`live_turn.claim(old, "phone")` against a newer `begin` returns `None`, while
`claim(old, "phone", session="conv-a")` succeeds (test
`test_claim_reads_the_named_session`).

## Consequence

- `mobile_bridge._live_session(params)` resolves the phone's journal session:
  an explicit `session` wins, else `live_turn.session_for(phone_mode(), client)`
  — the same key turns are journaled under, and the same resolution the desktop
  uses in `WorkspaceApi._live_view_session`. `chat.live`, `chat.live.since`,
  `chat.stop` and `live_turn_claim` all use it; the phone sends nothing new.
- `live_turn.claim` gains an optional `session`. With it, the claim is verified
  against that conversation's folded journal and recorded as a `claim` row
  (`{"type": "claim", "owner", "taken_over_at"}`) that `_fold_journal` folds into
  the snapshot's `owner`/`taken_over_at`. Without it the legacy document path is
  unchanged.
- `_claim_legacy` mirrors the claim into the per-principal document **only when it
  holds the same turn**, so approval routing that still reads that document sees
  the new owner. Residual: approval routing is the last reader of the legacy
  document; when routing moves to session keys, `_claim_legacy` can go.
- The desktop's `live_turn_claim` passes its own `_live_view_session()`, so the
  same scoping now covers the desktop's claim as well as its read.
