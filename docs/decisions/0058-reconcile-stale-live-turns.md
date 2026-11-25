# 0058: A live turn whose driver is gone is closed, not left "active"

- Date: 2026-11-25
- Status: accepted
- Source: the owner reported the workspace stuck on "Live turn restored" after a
  desktop restart ("this has happened before")

## Question

The workspace window kept showing a turn that had stopped streaming as if it were
still running: an adopted turn sat under "Refresh live turn · Work from here ·
Live turn restored" and never ended, and a later prompt had to push it away. Why
is a turn left `active`, and how should it end?

## Finding

- `live_turn.begin` writes `status: "active"`; only `finish` — called from the
  streaming caller's normal path — sets a terminal status (`live_turn.py`).
- An **in-place restart** re-execs the process (`inplace_restart.py`'s `os.execv`)
  without returning through that path, so the turn is left active. The workspace
  armed `inplace_restart.install("workspace")` with **no `before_restart`**, so
  nothing closed it (`workspace.py`).
- No reader reconciled a stale turn: `snapshot()` returned the stored document
  verbatim, so every window — and the phone — kept adopting it.
- Evidence of the recurring leak: `~/.freeda/live/owner/c-1795551711-ab2b23.jsonl`
  held a turn (`bf6724cc`, started 2026-11-24 23:22) with **no `finish`** record —
  still `active` ~23 h later.

## Decision

1. `live_turn.begin` records `driver_pid` (the process running the turn), in both
   the snapshot and the session journal's `turn` record.
2. `snapshot()` reconciles at read time (`_reconcile`): an `active` turn is
   closed when its `driver_pid` names **this** process but the turn is not in this
   process's live registry (the in-place-restart case — the PID survives the
   exec, so liveness alone cannot see it), or when the driver process is **gone**;
   a legacy turn with no pid is closed only after `_STALE_AFTER_NO_PID` (900 s) of
   quiet. A definite reconcile is then **persisted** (`_persist_finish` appends a
   `finish` to the journal; the legacy document is rewritten), so every reader —
   the desktop window and the phone — agrees, and a live turn is never touched.
3. `finish_all_local(status, error)` finishes every turn **this** process still
   owns, and the workspace passes
   `before_restart=api.finish_live_turns_for_restart` to `inplace_restart.install`,
   so a clean in-place restart closes a running turn as `stopped` with a neutral
   `note` ("the workspace restarted"). `finish` takes `error` for a failure and
   `note` for a planned end, so a deliberate restart is not shown to the owner as
   an error. Together with (2) this covers both a clean restart (the PID survives
   the exec) and a crash (the PID is gone).
4. The workspace UI clears the "Live turn restored" note and stops polling once
   an adopted turn is no longer active, and renders a finished turn's `note`
   neutrally ("Turn ended · …") while a real `error` keeps its amber "Turn error:"
   styling — so a reconciled or finished turn cannot read as still running, and a
   restart cannot read as a failure.

## Consequence

- Tests: `tests/test_live_turn.py` gains the liveness helper, the read-time
  reconcile (legacy and session views; dead driver and same-PID restart), the
  leave-a-live-driver-alone guard, the no-pid quiet rule, and the workspace
  restart hook. Suite 774 → **782 passed**; evals 41/41 and 11/11; `ruff` clean.
- Scope is cross-surface: the phone reads the same snapshot, so it benefits too.
  There is no flag — this restores the intended meaning of `active` (a turn that
  is actually running), and changes nothing for a live driver.
- §0.6's "queue the restart if it would cut a streaming turn" is satisfied by
  closing the turn at re-exec instead of deferring the restart. A full
  queue-until-idle deferral is a possible follow-up if a restart must not cut the
  visible stream.
