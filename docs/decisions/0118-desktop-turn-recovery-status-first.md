# 0118: desktop turn recovery starts with status only

- Date: 2026-11-29
- Status: superseded by 0122
- Source: turn failure recovery plan, decisions 0116–0117, incident 009

## Question

What can the first live PyWebView recovery integration safely offer before the
planned backend retry and continuation API exists?

## Finding

The OpenCode driver owns and terminates its process group in
`agent.py::_stop_process_tree`, but the shared `live_turn` snapshot has no
uniform cleanup acknowledgement for all drivers, side effects, or remote
outcomes. The component itself only renders actions supplied by its host.

## Consequence

Ship stable, sanitized failure categories and the desktop status panel behind
`FREEDA_TURN_RECOVERY_UI=1` (default off). The only enabled action refreshes the
saved turn status. Do not offer Retry or Continue until cleanup, session
ownership, deduplication, and continuation-state validation are implemented for
all supported backends. Keep mobile recovery controls for a later shared-UI
phase.
