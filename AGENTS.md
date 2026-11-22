# Freeda (freeda-ai)

## Working agreements

- **Always restart the mobile bridge after changing code it loads.**
  Run `.venv/bin/python mobile_bridge.py --restart` once the change is committed.
  It sends SIGHUP; the bridge finishes the current turn, then re-executes in place
  (`os.execv`, same PID) so the live bridge runs the new code. The restart waits
  for the in-flight turn, so it completes as the turn that triggered it returns.
- **Verify the restart took.** The process keeps its PID, so compare
  `startedAt`/`uptime` from `bridge.info` (or watch the pidfile/port) before
  claiming the new code is live.

## Notes

- Run Python with the project venv: `.venv/bin/python`.
- Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- Decisions live in `docs/decisions/` (see its README for the template).
