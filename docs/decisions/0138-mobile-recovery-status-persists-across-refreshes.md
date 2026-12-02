# 0138: mobile recovery status persists across refreshes

- Date: 2026-12-02
- Status: accepted
- Source: incident 014; recovery controls reverted after the next mobile poll

## Question

How should a checked recovery state survive the bridge's live polling and
history reconstruction without trusting a stale UI snapshot?

## Finding

`turn.recovery.action` computed a stopped/active result and returned it only in
that response. The session journal retained the original failure-time recovery
object, so later `chat.live` and history reads reconstructed `cleanup=unknown`.
Mobile's 1.5-second poll then replaced the enabled controls with the stale
metadata. The host already revalidates turn identity and active work before it
starts a continuation.

## Consequence

Append a per-turn `recovery_status` event to the existing session journal after
a successful status check. Fold the latest event after the finish record and
mirror it to the legacy snapshot when that snapshot still names the same turn.
Recompute the live display state against current work status on refresh; do not
let a superseded turn retain a stopped confirmation. Keep the existing host-side
identity and busy checks as the authority for Continue/Retry.
