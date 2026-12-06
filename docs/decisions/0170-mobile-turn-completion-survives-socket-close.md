# 0170: Mobile turn completion survives socket close

- Date: 2026-12-07
- Status: confirmed
- Source: CA5 mobile incident; bridge turn journal and bridge log; mobile chat reconnect path

## Question
How should mobile present and restore a turn that the bridge completed after the
phone WebSocket closed before its reply frame arrived?

## Finding
- The CA5 turn journal records a phone-originated code turn as complete with a
  saved reply. The bridge log records the chat finishing, then the response
  failing to reach the phone because the peer had closed the WebSocket.
- `GatewayClient.chat()` rejects pending chat work when its socket closes. The
  mobile chat handler treated that transport failure as a terminal turn error.
- The mobile app already reconnects and polls `liveTurn`, whose completed
  snapshot includes the saved reply, but its terminal polling path did not
  reconcile that reply into the local failed turn or chat messages.

## Consequence
- Treat a socket-close error as uncertain delivery and keep the local turn
  pending while reconnecting. Do not resend the user's prompt.
- When the bridge reports a matching completed turn, clear the local error,
  restore the journal reply if the transcript has no answer (or only a
  transport-error placeholder), and retain the turn timeline. Genuine journal
  failures remain failures.
- `freeda-mobile/expo-freda-mobile/src/app/index.tsx` owns this surface-level
  reconciliation. The durable journal remains authoritative across reconnects.
