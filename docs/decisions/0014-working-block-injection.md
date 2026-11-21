# 0014: The working block is injected once per change, and the owner's Goal outranks the summariser's

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §3.2 rule 5, §4.1 step 5; spec §3.1–3.2

## Question
When is the working block re-injected into the turn, and which Goal wins when the
notebook and the compaction summariser both derive one?

## Finding
The tiers doc §3.2 rule 5 says to "render the working block only if it changed or
the segment is new". Two consequences fall out that the code has to pin down:

- There is no per-`(principal, session)` marker on disk for "was this block
  already sent", and adding a field to the session index for a payload that is
  harmless to repeat is not worth it. The chat path already resolves the same
  PyClaw session id that the working file is keyed by
  (`freeda_sessions.describe(path)["id"]`), so the marker can live in process.
- `compact_now` builds a Goal from the summariser's structured output, and the
  owner may also have stated a Goal in the notebook (`working.add(..., "Goal",
  ...)`). Both are "the Goal"; the hand-over must pick one.

## Decision
- `working.turn_block(principal, session, segment=...)` renders the block only
  when the rendered notebook (minus its timestamp line) differs from the last
  block injected for that `(principal, session)`, or the segment changed. The
  marker is a process-local `_INJECTED` dict; `reset_injection_state()` clears
  it for tests. A restart re-injects once — harmless, since the block is data.
- In `compaction.compact_now`, the notebook's `handover_contributions` are
  merged into the hand-over and the **owner's Goal wins** over the summariser's
  (`goal = str(contrib.get("goal") or "") or goal`). Pinned Decisions/Constraints
  go in verbatim; open items go in as open items.
- Pinned entries are never trimmed out of the block, even if they alone exceed
  the cap; lower-priority sections (Findings, Refs, then Open items) are dropped
  first.

## Consequence
M1 satisfies W2 (a new segment's first turn already knows the Goal and
Decisions) and S2 (pinned constraints survive three compactions verbatim)
without changing the system prompt: the hand-over is prepended to the user turn,
the working block is appended, and the recall block stays in the middle. The
in-process marker is deliberately not persisted, which keeps the session index
free of transient turn state.
