# 0099: Stop a code turn's whole process tree, and abort it before a restart

- Date: 2026-11-28
- Status: confirmed
- Source: incident 009 (`docs/INCIDENTS.md`); review of the OpenCode subprocess
  path (`agent.stream_opencode`), the code adapter
  (`freeda_core/coding_agents/opencode.py`) and the two restart paths
  (`workspace.py`, `mobile_bridge.py`).

## Question

When a code turn ends (completes, errors, is stopped or times out), or a surface
restarts, what guarantees that no process the turn spawned is still running?

## Finding

Before this change, three gaps let a turn's work outlive its UI state:

- `agent.stream_opencode` started `opencode` with
  `asyncio.create_subprocess_exec` without a new session/process group, and its
  `finally` killed only the direct CLI child (`proc.kill()`). A shell or tool
  descendant could survive the turn.
- `OpenCodeAgent.run` (`freeda_core/coding_agents/opencode.py`) and the IDE
  (`ide.py`) `break` out of the stream on `turn_done`/liveness, leaving the
  async generator (whose `finally` does the cleanup) suspended until it was
  garbage-collected — after `code_backend.hold` had already released the folder
  lock.
- `WorkspaceApi.finish_live_turns_for_restart` (`workspace.py`) and
  `mobile_bridge._restart_soon` closed the turn journal at their wait cap and
  re-exec'd without cancelling the active turn, so any process it had spawned
  was reparented and kept running.

## Consequence

- The run is started as its own session/process-group leader
  (`start_new_session=True`); `agent._stop_process_tree` signals the whole group
  — SIGTERM, a bounded grace (`FREEDA_OPENCODE_STOP_GRACE`, default 3 s), then
  SIGKILL — from the `finally`, on every exit path (completion, error, timeout,
  Stop).
- The OpenCode adapter wraps the stream in `contextlib.aclosing`, and the IDE
  closes it explicitly in a `finally`, so the process-tree cleanup runs before
  `code_backend.hold` releases the folder lock.
- Both restart paths abort the active turn at their cap and wait a bounded
  cleanup interval (`FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT` /
  `FREEDA_BRIDGE_RESTART_CLEANUP_WAIT`, default 10 s) before re-exec.
- Tests: `tests/test_opencode_process_cleanup.py` drives a scripted `opencode`
  that leaves a delayed child — the child must not survive either a normal end
  or a Stop, and the adapter must close the stream before `run()` returns;
  `tests/test_bridge_restart.py::test_restart_stops_the_active_turn_at_the_cap`
  covers the bridge restart.
- The TUI's OpenCode branch already drains its stream (no early `break`), and a
  Stop propagates through the generator, so it needed no change.
- Limitation: occurrence attribution for the reported orb/window movement remains
  **UNKNOWN**; this ties every OpenCode child to its turn but does not prove that
  a leaked child caused every reported instance.
