# 0055: M-PESA SMS from the Mac Messages app (iPhone)

- Date: 2026-11-25
- Status: accepted
- Source: the owner's iPhone cannot use the Android SMS forwarder

## Question

How can Freeda read the owner's M-PESA SMS when the phone is an iPhone? The
shipped forwarder cannot help there, so what route is actually available, and
what must it cost in privacy and risk?

## Finding

iOS gives no third-party app the SMS inbox and no entitlement exists; a Message
Filter extension can only classify a message and runs without network access.
The shipped forwarder is Android-only by construction —
`modules/mpesa-gateway/expo-module.config.json:2` lists `["android"]`, the config
plugin (`plugins/withMpesaGateway.js`) only edits the Android manifest, and the
receiver hooks `Telephony.Sms.Intents.SMS_RECEIVED_ACTION`. So **no iOS build
can read SMS**.

The Messages app already receives the SMS, and with iPhone → Mac Text Message
Forwarding the Mac keeps a copy in `~/Library/Messages/chat.db`. Verified on the
owner's Mac: the file exists but the current process cannot open it
(`unable to open database file`) — reading it needs Full Disk Access.

## Consequence

Add a read-only Mac Messages reader as route A; keep the Android gateway as
route B.

- `mpesa_messages.py` opens `chat.db` `mode=ro`, keeps non-outgoing SMS/MMS (or
  messages whose sender names `M-?PESA|SAFARICOM`) whose body contains `M-PESA`,
  decodes `text` or the typedstream `attributedBody`, converts Apple Cocoa time, and calls the existing
  `mpesa_store.ingest`. It writes only to Freeda's store and a `rowid` cursor in
  `<home>/mpesa_messages.json` (0600, atomic).
- `FREEDA_MPESA_MESSAGES` (default **off**) gates it, so today's behaviour is
  unchanged. `FREEDA_MESSAGES_DB` overrides the database path.
- The `mpesa_transactions` tool syncs first (best-effort) for `summary`/`search`
  and gains a `sync` action; a missing database is reported, never raised.
- `docs/MPESA_SMS_PLAN.md` holds the phases (M1 shipped; CLI/poller and insights
  deferred).

Full Disk Access is per-binary, so every process that runs the reader (the code
backend, the Mini app, the workspace, the bridge Python) must be granted it; the
owner granted it on 2026-11-25 and the database now opens. `attributedBody`
decoding is **no longer UNKNOWN**: against the owner's real `chat.db`, all 18
rows (text NULL, blob present) decoded to clean text — 15 by the strict NSString
length path, 3 by the printable fallback. What remains to prove is the live body
filter, because forwarding does **not** backfill: at verification time the
database held only months-old iMessage rows plus one personal SMS, while the
M-PESA thread on the phone predates forwarding. The stored sender is a bare
short code (the iPhone's "MPESA" label is display-only), so the reader keys on
`service` (SMS/MMS) rather than the sender name.
