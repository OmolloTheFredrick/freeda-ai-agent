# Turn Narration Retention Implementation Plan

Status: implemented — desktop phase decision 0135; bridge and mobile phases
decision 0136. This brief is kept for reference; see `docs/CHANGELOG.md`.
Scope: the improved desktop workspace (`workspace-improved.py`) and mobile chat
(`freeda-mobile/expo-freda-mobile`). The bridge journal and history serializers
are shared infrastructure. Do not substitute `workspace.py` for the improved
workspace target.

## Goal

Keep every user-facing progress narration produced during a turn in that turn's
**Thought process** timeline on both desktop and mobile. Preserve the original
ordering relative to reasoning, tools, and other activity. Preserve it when a
turn completes, fails, is stopped, the app or bridge restarts, or history is
reloaded. The final completed answer remains in the normal formatted response
area and must not be duplicated in Thought process.

This plan concerns authored progress narration and activity. It does not
authorize exposing private/internal model reasoning. Maintain the existing
reasoning visibility policy.

## Findings that motivate the fix

- The canonical live-turn journal stores text parts in ordered `blocks` and
  exposes `stream` as the most recent text block (`live_turn.py`,
  `_fold_journal` and `_apply_ops`). Consecutive text updates are merged, while
  intervening reasoning/tool/event blocks create boundaries.
- Mobile's local turn updates `stream` as each text event arrives
  (`src/app/index.tsx`, `ev.type === 'text'`) and also maintains ordered local
  blocks. On `reply`, it currently removes the most recent `text` block. If the
  final answer was not emitted as a distinct text block, that block can be the
  last narration and gets discarded. Confirm the exact producer event sequence
  before changing this boundary.
- Mobile history already maps canonical `narration` and `text` blocks, and
  `splitTurnBlocks` can display them in Thought process. This does not prove
  every live narration survives the end-of-turn transition or bridge history
  refresh; test both paths.
- The improved desktop history renderer (`workspace-improved.py`,
  `paintSnapshotBlock`) currently renders a `text` block only when it is the
  last text block. It has no explicit `narration` branch, so a narration block
  can fall through to generic event rendering. This is a confirmed rendering
  gap even when the bridge supplied the block.
- `mobile_bridge._history_turn` and `_merge_journal_turn` convert history and
  recovered journal blocks. `live_turn._row_from_turn` backfills lost
  transcript rows. These paths must preserve the distinction and ordering
  instead of relying on the UI to guess from the final text block.
- Existing docs claim earlier narration is retained (especially
  `LIVE_TURNS_AND_CHAT_FOLDS.md` §14 and §22.33). Treat that as intended
  behavior, not proof: the implementation and regression coverage below are the
  acceptance source.

## Required canonical contract

Before editing, inspect the producers and establish whether text events are
delta/cumulative updates to one part or announce separate narration parts. Do
not infer a new narration boundary from an arbitrary time gap or from the text
changing. Preserve the existing event order and stream update behavior.

Use an unambiguous ordered block role across the bridge, journal, transcript,
and clients:

- `narration`: user-facing progress text; append one record per completed
  narration part, retaining all prior parts.
- `reasoning`: existing reasoning block, with existing access/rendering policy.
- `tool` and other activity/event kinds: retain their current meaning and
  ordering.
- `response`: the final completed answer, if it is stored in the block list.
  Alternatively keep it in the existing separate `reply` field, but make this
  role explicit at every conversion boundary. Never identify the answer by
  deleting the last arbitrary `text` block in a client.
- `stream`: transient display of the currently updating narration part only;
  never the sole saved copy of narration.

If a backend currently emits generic `text` updates, add/propagate a stable
part identifier or explicit start/end boundary at the producer/bridge boundary.
Updates for one part replace/extend that part in place; a new narration part
appends a new block. A final response event is classified separately. Keep
compatibility readers for old `text` journals and transcript blocks. Do not
rewrite immutable journal data merely to render history.

## Implementation sequence

### 1. Map producers and event semantics

1. Read the producer paths for chat and code mode, including the mobile chat
   gateway callback, OpenCode stream adapter, `mobile_bridge.run_turn`, and the
   improved workspace live event handlers.
2. Record for each event source whether text callbacks are deltas, cumulative
   snapshots, or separate completed parts, and how the final reply is signaled.
3. Confirm where `live_turn.begin/event/finish` receives each part and which
   session id is used. Confirm whether a final response is journaled as text,
   supplied only to `finish(reply=...)`, or both.
4. Add or refine focused tests before changing the contract so they reproduce:
   two narration parts separated by a tool; two narration parts separated by
   reasoning/event; narration followed directly by final response; failed and
   stopped turns; and a restart after an intermediate narration.

### 2. Make the journal authoritative for ordered narration

1. Update `live_turn.py` block folding so same-part stream updates update the
   active narration block and a new-part boundary appends a distinct narration
   block. Preserve arrival order with tools, reasoning, notices, routes, and
   other events.
2. Keep `stream` pointed at the active/latest narration for live display, but
   do not use it as history storage.
3. On finish, store the final response separately (prefer the existing `reply`
   field) and stop using “remove the last text block” as the way to separate a
   final answer from narration. If the producer emits response blocks, mark
   them `response` explicitly.
4. Ensure error/stopped finish retains all recorded narration and activity,
   then records the error/status after them. No failed/stopped narration may be
   promoted into a completed answer.
5. Keep journal writes append-only and session-scoped. Snapshot/history reads
   must not mutate the journal.

### 3. Preserve the contract through bridge and transcript history

Update `mobile_bridge.py` conversions (`_history_turn`, `_merge_journal_turn`,
`_backfill_journal_turns`, and `chat_history`) and `live_turn.py` recovery
(`_block_from_journal`, `_row_from_turn`, `recover_turns`) so that:

- all narration blocks survive in original order;
- the final answer is represented once in the response field/response area;
- recovered error/stopped turns preserve their prompt, narration, activity, and
  error disclosure;
- ordinary chat and code mode use the same shape;
- older records with `type/kind: text` remain readable using documented legacy
  rules; and
- duplicate matching/backfill remains idempotent across repeated history loads.

Do not replace an existing journal timeline with a locally reconstructed
timeline if the journal has the richer ordered blocks. Merge by stable turn id
and part identity where available. Do not pair turns by prompt alone when an
authoritative turn id is available.

### 4. Render the same behavior in both requested UIs

**Improved desktop — `workspace-improved.py`:**

1. Update `paintSnapshotBlock` and history/adopted renderers to render every
   `narration` block as a narration row inside Thought process.
2. For legacy `text` blocks, render all non-final parts as narration rows and
   render the final answer only in the formatted response area. Prefer explicit
   response identity over “last text index” heuristics.
3. Keep the current live narration visible while it updates. When a new part
   starts or the turn ends, retain the prior completed part in the fold; do not
   erase it when a tool or reasoning block arrives.
4. Verify live, adopted/remote, restored-after-restart, normal history, older
   page loading, failed, and stopped paths. Do not edit `workspace.py` for this
   task.

**Mobile — `freeda-mobile/expo-freda-mobile/src/app/index.tsx`:**

1. Keep the active narration visible during streaming, but append/finalize each
   completed narration part in `localBlocksRef` instead of keeping it only in
   `localStreamRef` / `turn.stream`.
2. On the `reply` event, do not remove the last narration block. Use an explicit
   response block or the separate assistant response to keep the final answer
   outside Thought process.
3. Ensure `splitTurnBlocks` renders all saved narration blocks in order and
   excludes only an explicitly identified final response. Avoid suppressing a
   historical narration merely because its text equals the current stream;
   suppress duplication by stable part identity.
4. Verify local phone turns and turns adopted from desktop use the same bridge
   history after reload, with no lost or duplicated narration.

### 5. Backfill what is recoverable

1. Use existing durable journals and transcript blocks to backfill narration
   into history for older turns where the source data contains it.
2. Keep history backfill read-only/idempotent unless an existing migration
   mechanism explicitly requires persisted transcript repair.
3. For turns whose narration was never journaled or whose source has already
   been truncated, document that it cannot be reconstructed. Never fabricate
   narration from prompts, tool outputs, or private reasoning.
4. Confirm history pagination and repeated refresh do not drop blocks or append
   duplicates.

### 6. Tests and acceptance checks

Add/adjust focused tests in the existing suites:

- `tests/test_live_turn.py`: block-boundary semantics, same-part updates,
  multiple narration parts, final response separation, and finish/reload.
- `tests/test_live_turn_recovery.py`: recovered completed/error/stopped turns
  preserve ordered narration and response/error separation; repeated backfill
  remains stable.
- `tests/test_workspace_fold.py`: improved-workspace renderer explicitly
  handles narration; history renders all prior narration; final answer appears
  once outside the fold. Test the source embedded by `workspace-improved.py`,
  not `workspace.py`.
- `tests/test_mobile_live_turn.py` and relevant bridge tests: local text part
  finalization, reply does not delete narration, history conversion preserves
  all parts, and adopted/history mobile paths agree.
- Run the full Python suite, mobile TypeScript check, and Expo lint. Report
  failures separately from pre-existing failures; do not claim device behavior
  is verified without opening the mobile app.

Acceptance scenario (must pass on both surfaces): produce narration A, run a
tool, produce narration B, complete with answer C. While running, B may be the
live text. After completion and after a full app/bridge restart, Thought process
contains A then B in order, the tool call remains available in its Tool calls
fold, and the formatted response area contains C exactly once. The durable
journal retains the original order across all three. Repeat with failure and
stop: all narration/activity remains visible in the fold, the error/status is
shown separately, and no partial narration is presented as the final answer.

## Out of scope

- Visual redesign of the fold or other workspace/mobile navigation.
- Changing the code-mode Default Session pointer.
- Changing the private reasoning policy or copying hidden reasoning to the UI.
- Replacing the bridge/journal architecture or making the legacy
  `workspace.py` the implementation target.
- Claiming backfill for data that was never persisted.

## Completion report expected from the coding agent

Report the actual event semantics found, the canonical block contract chosen,
files changed, legacy compatibility behavior, tests and their results, and any
historical turns whose narration cannot be recovered because no durable source
exists. Confirm explicitly that no Default Session pointer was changed and
that all desktop edits target `workspace-improved.py`.
