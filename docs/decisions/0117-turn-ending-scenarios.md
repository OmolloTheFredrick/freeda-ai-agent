# 0117: Classify all turn endings before offering recovery actions

- Date: 2026-11-29
- Status: open
- Source: owner requested other turn-ending and interruption scenarios be included
  in the turn recovery proposal

## Question

Which user-visible events belong in turn recovery, and which are connection,
approval, tool, storage, attachment, or playback states that should not be
misrepresented as a terminal model failure?

## Finding

- The current proposal covered provider timeouts, rate limits, quota, context,
  authentication, user stop, restart, and unknown interruption, but did not
  enumerate other ways the UI can lose contact with an active turn or fail to
  persist/display a completed response.
- The live-turn record is shared across clients; the mobile client can reconnect
  and adopt its snapshot, while the desktop separately renders error cards and
  adopted turns. Recovery decisions should be backend-owned to avoid clients
  classifying the same event differently.
- Pending approval is a wait state; individual tool failure may be recoverable
  inside an agent turn; attachment, transcript hydration, and persistence errors
  may occur without the model turn itself failing; audio playback may outlive a
  completed model turn.
- A lost send acknowledgement can cause duplicate work unless the client
  request is idempotent. A disconnect does not prove cancellation, and a restart
  or timeout does not prove child processes exited (incident 009).

## Consequence

Expand `docs/TURN_FAILURE_RECOVERY_PLAN.md` to inventory terminal and non-
terminal scenarios separately: user/device actions, app and service lifecycle,
approval and tool states, provider/model/runtime failures, context and output
limits, attachment/storage/history errors, duplicate submission, and post-turn
audio/presentation. Define the UI treatment for each and extend proposed public
error categories, recovery endpoint boundaries, tests, acceptance criteria, and
open questions.

This is documentation only. It does not approve or implement runtime changes.
Retry or Continue must remain gated on reliable turn identity and process
cleanup; non-terminal UI failures should reconnect or repair their own resource,
not blindly re-run the model request.
