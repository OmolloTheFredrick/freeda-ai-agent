# 0159: Keep an OpenCode turn open for delegated reports

- Date: 2026-12-06
- Status: accepted
- Source: incident 017; owner requested a temporary code-mode UX fix grounded in
  the bridge and shared by desktop and mobile

## Question

Should a root OpenCode final/idle event immediately finish the chat turn when a
delegated `task`/agent tool is still running?

## Finding

`agent.py` tracks tool start/end but previously ended on the root final-step
event without checking for an outstanding delegated call. The adapter in
`freeda_core/coding_agents/opencode.py` breaks as soon as it receives
`turn_done`. The bridge already journals generic events and exposes turn
snapshots to clients; `mobile_bridge.py` also has a forwarded-event allowlist.
The mobile and improved desktop already render thought/event blocks. The exact
OpenCode event trace in the reported incident is unavailable, so whether those
specific narrated investigations were actual child tasks is UNKNOWN.

## Consequence

- Treat recognized OpenCode task/agent tool starts as delegated work. When the
  root run reports final while one is active, keep the turn active, journal a
  waiting event, and do not emit `turn_done` until the corresponding result is
  received.
- Resume that same OpenCode session after its delegated reports return, so the
  final answer is synthesized after the evidence is present.
- Store lifecycle events through the live-turn bridge for all surfaces. Keep
  this as a temporary OpenCode adapter change; C6 `code_wait` remains future
  native code-mode work.
- If a recognized delegated call never reports, fail the turn instead of
  presenting earlier narration as a completed answer. Other background-task
  protocols remain an open compatibility question.
