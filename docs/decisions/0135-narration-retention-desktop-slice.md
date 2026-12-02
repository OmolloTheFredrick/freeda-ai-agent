# 0135: narration retention — desktop slice

- Date: 2026-12-02
- Status: accepted
- Source: `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md`

## Question

Should the improved workspace keep every progress-narration part, and where is
the gap?

## Finding

- The journal already keeps each narration part as its own `text` block:
  `live_turn._apply_ops` merges same-part updates into the trailing block and
  opens a new block at a tool/reasoning boundary (`live_turn.py:713-778`);
  `stream` is the last text block (`live_turn.py:224-228`); the final answer is
  the separate `reply` field (`live_turn.py:180`). `_row_from_turn` already maps
  `text`→`narration` for failed turns (`live_turn.py:337`).
- The improved workspace dropped narration. `renderItems` skipped a non-final
  assistant part ("Narration is transient; only the final response is retained in
  history"), and `paintSnapshotBlock` rendered only the **last** `text` block, so
  every earlier part vanished.
- The plan targets `workspace-improved.py`, not `workspace.py`; its tests live in
  `tests/test_workspace_improved.py` (the page is one string, so they pin the
  wiring by source, as that file already does).

## Consequence

- `paintSnapshotBlock` now renders every non-final `text` block as a Narration
  thought row; `renderItems` keeps a non-final assistant part as narration
  instead of dropping it. The final answer is unchanged (last text block /
  `reply`), so it still appears once in the response area.
- Guarded by two source-pin tests in `tests/test_workspace_improved.py`.
- **Still open (not in this slice):** explicit `narration`/`response` block roles
  in `live_turn.py`, bridge history hardening (`mobile_bridge.py`), the mobile UI
  (`freeda-mobile/.../index.tsx`), and backfill of older turns. Those files have
  another agent's uncommitted work in the shared tree, so this slice is on the
  isolated branch `feat/narration-retention`.