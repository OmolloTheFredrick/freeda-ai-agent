# 0116: Offer safe next steps after a failed turn

- Date: 2026-11-28
- Status: open
- Source: owner request to offer retry/continue or explain errors that end,
  interrupt, or prevent a turn

## Question

How should Freeda explain terminal turn failures and let the user retry or
continue when appropriate, across desktop and mobile?

## Finding

- The live-turn journal stores terminal `complete`, `error`, and `stopped`
  states, partial text, event blocks, and a string error (`live_turn.py`). It has
  no typed recovery recommendation or linked retry attempt.
- The desktop shows generic error cards and a `Turn error` line
  (`workspace.py:errorCard`, `updateAdoptedLive`); its stream closes the composer
  state on an error. There is no turn-scoped retry/continue action.
- The mobile app records streamed errors and closes the local turn in `finally`
  (`freeda-mobile/expo-freda-mobile/src/app/index.tsx`); the bridge ends the
  journal as `error` and returns an error response (`mobile_bridge.py:run_turn`,
  `run_chat`). It does not offer a turn-scoped recovery action.
- Provider routing already retries some transient failures and chooses fallback
  models internally (`local_qwen_client.py`). User actions should appear after
  those automatic paths are exhausted, not replace them.
- A timed-out or interrupted code turn may still have child processes running.
  Incident 009 records this as a lifecycle gap; retry must wait for verified
  cleanup, or it can duplicate side effects in the same working tree.
- Restart/cancel are intentionally neutral `stopped` outcomes, not provider
  failures (decision 0115). They must not become generic Retry prompts.

## Consequence

Draft `docs/TURN_FAILURE_RECOVERY_PLAN.md` as a proposed, documentation-only
design. It specifies a backend-owned error taxonomy and sanitized recovery
metadata, distinct Retry and Continue semantics, a shared desktop/mobile error
card, typed actions for quota/context/auth/transient/interrupted failures,
process cleanup and idempotency gates, phased implementation, tests, acceptance
criteria, and open interaction questions.

No runtime code or UI behavior changes in this commit. Before implementation,
resolve the open questions in the plan and coordinate its cleanup gate with
incident 009. Preserve successful automatic fallback, explicit stop, and neutral
restart behavior.
