# 0137: mobile history recovery uses journal identity

- Date: 2026-12-02
- Status: accepted
- Source: incident 013; mobile recovery action rejected for a failed history turn

## Question

How should mobile recovery actions identify a failed turn restored from history,
and how should a status check update the card after it returns?

## Finding

`mobile_bridge._merge_journal_turn()` rebuilt the timeline but omitted the
journal's `id`, `session`, and recovery state. Mobile `historySnapshot()` replaced
that identity with `history:<timestamp>`. The `turn.recovery.action` bridge
handler compares the submitted id with `live_turn.work_stopped()`'s durable id
and rejects a mismatch before checking status. Further, the mobile history fold
renders from `messages[].turn`, so changing only `liveRecovery` does not update
the rendered card.

## Consequence

Carry the journal id, session, and recovery object into each history turn. Mobile
may show recovery controls only when that id matches the current saved turn; it
sends the saved session key and merges the response back into the matching
history row. History entries without a durable id or no longer-current turn do
not offer recovery controls. The bridge's existing id and cleanup validation
remains authoritative.
