# 0111: A code task's sub-agent steps nest under its card (C5b)

- Date: 2026-11-28
- Status: accepted
- Source: spec §22 C5, master plan W7 task 1 (C5b)

## Question

Can the workspace show a native `code_task`'s sub-agent steps under the parent
card — a collapsible timeline — instead of as siblings in the turn body, and can
the same provenance reach the phone, without changing the flag-off path?

## Finding

- The adapters already stamp every sub-agent event with `parent_call_id`,
  `agent` and `child_session` (`freeda_core/coding_agents/base.py:251-253`), and
  `code_task_tools._emit` defaults them (`code_task_tools.py:158-161`).
  `tests/test_code_native.py` (`test_code_task_streams_events_with_provenance`)
  proves the emitted payloads carry them.
- The fields were dropped at every surface: `mobile_bridge._wire_event` rebuilt
  `tool_start`/`tool_end` frames with only `name`/`args` (or
  `name`/`result`/`error`); `workspace.WorkspaceApi._on_client_event` did the
  same; and `live_turn._apply_ops` built tool blocks without them, so an adopted
  or reopened turn lost the hierarchy too.
- The parent `code_task:<backend>` `tool_start` is emitted before the adapter
  runs (`code_task_tools.py:730`) and shares the task's call id with its
  children, so arrival order lets a surface anchor the parent first.

## Consequence

- Provenance is copied only when present, so a flag-0 frame or block is
  byte-identical to before (regression tests assert the exact shape).
- `mobile_bridge._wire_event` keeps the three keys on `tool_start`/`tool_end`;
  `workspace._on_client_event` keeps them on the frames it emits to the page;
  `live_turn._apply_ops` keeps them on the `kind: "tool"` block.
- The desktop page holds `nestedHosts[parent_call_id]`. A `code_task:` card owns
  a `.substeps` container; any later tool event with the same call id appends
  there. A nested step is tagged `data-subtool` and does not drive the fold
  line, so the parent card stays the turn's step and the step count does not
  double.
- History and adopted rendering pass the block's fields through the same
  `historyTool` → `toolStart` path, so a reopened or watched turn nests too.
- No new flag: `FREEDA_CODE_NATIVE` (default 0) is still the only producer, so
  the flag-off behaviour is unchanged.
- Verification on 2026-11-28: `tests/test_code_native_c5b.py` (12) covers the
  bridge frame, the live-turn block, the desktop dispatch, the page structure
  and an end-to-end `code_task` → `_wire_event` check. Full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 → 1046 passed**;
  evals memory **41/41**, recall **11/11**.
- Open: the phone app receives the fields but does not draw the nesting yet
  (the bridge half is done); live Codex/Copilot mobile parity is **UNKNOWN**
  because the flag is off and the Copilot account is out of quota. C5c (listing
  from the session model) and C5d (retire the log and handoff) remain.
- C5b does not add a rotation or approval decision.