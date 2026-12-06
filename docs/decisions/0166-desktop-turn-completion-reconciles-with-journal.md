# 0166: Desktop turn completion reconciles with the journal

- Date: 2026-12-06
- Status: confirmed
- Source: incident 018; owner report that the CA1 code-mode turn had no visible final answer

## Question
Should the improved desktop close an assistant fold on a raw OpenCode idle
callback, or wait for the Freeda turn's durable terminal status and recover its
saved final response?

## Finding
- `WorkspaceApi._live_event` forwards native OpenCode idle events through
  `liveIdle`, while the improved workspace's old `liveIdle()` directly called
  `endAssistant(true)`. OpenCode session idle can precede completion of the
  outer Freeda turn, including delegated report synthesis.
- `WorkspaceApi._run` durably finishes the chat journal before emitting `done`.
  The improved UI's old `done` handler closed the fold but did not read the
  journal's saved reply. Thus missed text delivery could leave a completed fold
  with no final answer.
- The exact event order from the owner's desktop was not captured; that detail
  remains UNKNOWN. The code path permits the reported race.

## Consequence
- A raw idle callback now leaves the fold open as Finishing and reconciles
  against `live_turn_snapshot`. Only a matching terminal snapshot closes it;
  the saved reply or last text block is restored first.
- A final `done` callback also reconciles the snapshot and remains the fallback
  completion signal when the snapshot read is temporarily unavailable.
- Prompt and timestamp checks prevent an old completed snapshot from closing a
  new turn. Regression coverage belongs in `tests/test_workspace_improved.py`.
