# 0115: A bridge restart closes its own turn neutrally, not as an error

- Date: 2026-11-28
- Status: accepted
- Source: owner — "this is why I said proceed. Look at my last 2 screenshot on
  Desktop exactly. I thought this was fixed?" Incident 005, whose symptom 2 was
  the same `Turn error: interrupted (the process running it exited)` row.

## Question

The desktop already closes its in-flight turn with a neutral note before an
in-place restart (`WorkspaceApi.finish_live_turns_for_restart`,
`workspace.py:7157`). When *the mobile bridge* re-execs and cuts a turn it owns
(a phone, Telegram or orb turn), what closes that turn — and does it read as a
failure?

## Finding

- The bridge's restart path waited for the turn and then, at the safety cap,
  called `_abort_active_turns()` (`mobile_bridge.py:1057`) and re-executed
  (`_exec_self`, `:1071`). It never called `live_turn.finish_all_local`, so the
  bridge's own turn was left `status=active`.
- The fresh image's same-PID reconcile then closed it via
  `live_turn._reconcile` (`live_turn.py:849`): a turn whose `driver_pid` names
  *this* process but is no longer in this process's `_TURN_PATHS` is stale, and
  gets `error: "interrupted (the process running it exited)"`. The workspace
  renders any truthy `snapshot.error` as `Turn error: <error>` (`workspace.py:1825`),
  so the row appeared in the owner's screenshot.
- Measured on `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl` on 2026-11-28:
  turn `4b8c21b0` (source `phone`, `driver_pid` 35214 — the bridge) started
  22:12:42 and was cut at 22:56:16 with `status=stopped`,
  `error=interrupted (the process running it exited)`; the bridge re-execed at
  22:56:13 (`bridge.info startedAt`). Its 1800 s `RESTART_MAX_WAIT`
  (`mobile_bridge.py:984`) had elapsed with the turn still running.
- A parallel symptom in the same screenshots — the visible `reasoning` block — is
  **by design**: `reasoning_store.py` persists each turn's reasoning and the
  workspace renders `reasoning` blocks (`workspace.py:1765`). It is not the defect.

## Consequence

- `_restart_soon` closes the bridge's own turns with a neutral note before the
  re-exec, mirroring the desktop:
  `live_turn.finish_all_local("stopped", note="the bridge restarted")`. A planned
  restart then renders as `Turn ended · the bridge restarted` (`workspace.py:1827`),
  never `Turn error`.
- `finish_all_local` only touches turns begun in *this* process (`live_turn.py:792`),
  so the bridge restart never disturbs a desktop turn (a different process owns
  its own registry). The desktop already closes its own turns, so the two
  surfaces stay independent.
- Tests: `test_restart_closes_in_flight_turns_with_a_neutral_note` and
  `test_restart_closes_the_turn_even_after_the_cap_aborts_it` in
  `tests/test_bridge_restart.py`; the latter covers the cap path that
  `_abort_active_turns` exercises. The flag-off/unchanged path (a restart with no
  turn in flight) still logs `Restart proceeding: no turn in flight` and is
  covered by `test_restart_waits_for_the_turn_to_finish`.
- UNKNOWN: whether the *orb* process (a separate PID, e.g. 22928 for turn
  `78d3144b`) closes its own turns the same way. The orb launcher is not part of
  this change; the bridge covers the phone/Telegram turns it owns.
