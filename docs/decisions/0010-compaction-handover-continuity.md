# 0010: Compaction, hand-over and segment continuity (§12, §20.4–§20.6)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §12/§20.4–§20.6/Appendix E / plan §6 (Phase 5)

## Question
When a conversation outgrows the model's window, how do we rotate the active
segment without losing the thread — what triggers compaction, what survives
verbatim, how is the swap made crash-safe, and how does a fact planted before a
rotation stay recallable?

## Decision
- **Trigger at a turn boundary, never inline.** `note_context` (called from
  `local_qwen_client._remember_context`) flags `compact_due` once a turn's usage
  crosses `FREEDA_COMPACT_THRESHOLD` (default `0.70`) of the real window, or the
  session exceeds `FREEDA_COMPACT_TURN_CAP` (default `160`). The rotation itself
  runs at the *next* turn boundary via `compact_chat_if_due`, so a turn is never
  interrupted. Code mode never uses this: OpenCode self-compacts, and its own
  compaction is captured (`capture_opencode_compaction`).
- **Cheapest-first procedure** (`compact_now`): trim old tool output
  (`trim_tool_outputs`, keeping the last `keep_recent=8` turns whole, clipping
  only `tool_output` turns to 400 chars), then summarise the older turns. The
  model summary runs only when the trimmed history is larger than
  `max(MIN_SUMMARISE_TURNS=6, keep_recent)`, so a short chat is never sent to the
  model. Summarising goes through the direct streaming path
  (`local_qwen_client.summarize_segment`), so nothing is written to a PyClaw
  session; `FREEDA_COMPACT_MODEL` routes it through the active chat provider.
- **Pinned items are verbatim and never dropped.** Decisions and constraints
  passed to `compact_now` (or already on the record) are carried on the session
  record and rendered by `build_handover` (Appendix E). `build_handover` drops
  in a fixed order — long tail, then file list, then open items, then pointers —
  and only ever truncates the *non-pinned* text; if pinned items alone exceed
  the cap it says so and still prints them all.
- **Hand-over is data, injected into the user message.** The `[Handover from
  previous segment]` block carries the goal, pinned decisions/constraints, open
  items, file list and **recall pointers** (`session#segment#from-to`, §20.4).
  Chat prepends it to the next user message; code injects it only when
  `_run_opencode` builds a *fresh* prompt (`full=True`). It is never the system
  prompt.
- **Write-new-first, then swap, then reset.** The new segment file is written
  (atomic temp + `os.replace`) before the index's `active_segment` pointer moves,
  so a crash in between leaves the intact old segment active and a harmless
  orphan file. Only after the swap does the chat path call
  `client.reset_session(provider)` so the model starts the new segment with a
  bounded context.
- **Sequence numbers continue across segments (§20.5).** `seq_base` starts at
  `segment.last_seq(principal, session) + 1`, so `session#segment#from-to`
  pointers never collide across rotations.
- **A failed model summary never regresses recall.** If the summariser raises,
  the deterministic digest is still stored as the segment summary (so the fact
  stays recallable) and the model summary is retried off-path when
  `background_summary=True`; the rotation returns immediately either way.
- **Stale summaries are ignored.** After cascade forgetting, `archive.mark_stale`
  excludes a summary from recall until it is regenerated.

## Consequence
Acceptance holds (`tests/test_compaction.py`, `tests/test_continuity.py` second
half, `scripts/eval_recall.py` 11/11): a fact planted across ≥3 rotations is
recalled with **no tool call**, pinned constraints survive verbatim, a failing
summariser does not delay a turn and keeps the digest, the swap survives a crash
between write and index patch, and stale summaries stay hidden. The session
stays **one** conversation across segments, so recall keyed by logical session
finds earlier segments unchanged.
