# 0148: The desktop turn pill shows the bridge's status label

- Date: 2026-12-05
- Status: confirmed
- Source: owner report — "the desktop turn status on top doesn't show as
  detailed information as the one on mobile."

## Question

Why is the desktop's header status pill less detailed than the phone's, when
both receive the same events?

## Finding

- The bridge already emits a per-phase `status` event with a label
  (`mobile_bridge.py:2012-2014`, from `live_turn.phase_for` /
  `PHASE_LABELS`, `live_turn.py:761-772`), e.g. `Routing to X`, `Responding`,
  `Running a tool`, `Completed`.
- The phone renders that label in the pill: `turnActivity` returns
  `turn.activity.label` and the pill draws it (`index.tsx:555-558`, `:668`).
- The desktop instead routed the label into the Thought fold as an uncounted
  `status` row (`workspace-improved.py:2397` → `:1843` → `:1841`) and kept the
  header pill on a flat three-word state from `setState` (`:2450-2454`). The
  only place it used `activity.label` in the pill was the restore path
  (`:1426`).

## Consequence

- `liveStatus` now also writes the label into the header pill
  (`.turn-status`) while keeping the fold row and its `data-step="0"`, so the
  desktop matches the phone. `setState` still sets the coarse
  thinking/speaking/listening text, but the next `status` event overrides it.
- No Python change: the labels already arrive on both surfaces.
- Files: `workspace-improved.py`, `tests/test_workspace_improved.py`.
