# 0028: Live turns are session-scoped, and every producer publishes

- Date: 2026-11-23
- Status: accepted
- Source: request — "live turns persistent across all devices, coherent history
  no matter which surface" (see `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`)

## Question

Can today's single `~/.freeda/live_turn.json` snapshot deliver "live turns,
async and viewable with coherent history no matter which surface"?

## Finding

No, for two independent reasons.

- The snapshot is one slot **per principal**, not per session. `begin()`
  replaces the whole document (`live_turn.py:98-120`), and the record has no
  session/conversation field, so a turn in session A is lost as soon as
  session B starts.
- **Workspace code-mode turns never write it.** `live_turn` is imported only
  in `mobile_bridge.py` (`:1095`, `:1106`) and `assistant.py` (`:263`);
  `workspace.py` only calls the `live_turn_snapshot` RPC. Code turns stream
  from the OpenCode server through the workspace's own `/api` path, so the
  most-used desktop mode is invisible to other surfaces.

A related defect: `assistant.ask` resolves the caller's principal
(`assistant.py:267`) but calls `live_turn.begin(...)` without it (`:270`),
which would let a non-owner surface overwrite the owner's snapshot.

## Consequence

- Key live turns by `(principal, session)` and add a monotonic `seq` with a
  `since(seq)` read, so a reconnecting surface replays deltas instead of
  re-reading the newest snapshot.
- Publish from the workspace's code path too, using the OpenCode session id.
- Pass the resolved principal in `assistant.ask`.
- Keep the legacy single-file read for one release; `LiveTurnSnapshot` only
  gains additive `session`/`seq` fields.
- The fold is the *view* of that journal, not a second data source.