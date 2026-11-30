# 0125: show a safe continuation handover in the improved workspace

- Date: 2026-11-30
- Status: shipped
- Source: owner request to wire recovery after terminal turn errors, redesign
  the recovery UI for the improved workspace, and handle 600-second API timeouts
  with a suitable handover prompt

## Finding

- The improved workspace already reused the live workspace's opt-in recovery
  component and its host-side checks. It showed the card for a just-failed turn,
  but did not restore it when reopening a failed chat or project session.
- The Continue action sent only a generic continuation sentence. It did not
  include the saved request or visible partial response, and the fresh-session
  action created an empty session without continuing the task.
- A 600-second API timeout does not establish whether the provider accepted or
  completed the request. Retrying a coding or external-action request can repeat
  side effects even when the local handler has exited.

## Consequence

- Keep the existing `FREEDA_TURN_RECOVERY_UI` gate and backend validation:
  refresh status first, and enable turn-starting actions only after the old
  local work is confirmed stopped. Continue/Retry remain explicit choices and
  retain the one-recovery-per-turn guard.
- Restyle the recovery card only in `workspace-improved.py` to match its blue
  glass surface. Explain the 600-second timeout's unknown remote outcome and
  distinguish continuing from retrying the original request.
- Build the Continue handover from the saved original request, visible partial
  answer, and tool/event names with status. Exclude hidden reasoning and raw
  tool arguments/results. Instruct Freeda to inspect current state and verify
  uncertain effects before repeating them.
- Reopening a failed chat or project session restores its recovery card. A
  fresh-session continuation now starts the same handover in that session.
- This does not prove that remote work stopped. It keeps the prior local
  stopped-work gate and makes the uncertainty visible; Retry remains a manual
  action. The change is reversible by reverting its commit, and the recovery
  UI remains switchable through the existing flag.

## Verification

- No test suite was run for this change. Source syntax and whitespace/diff
  checks were reviewed before commit.
