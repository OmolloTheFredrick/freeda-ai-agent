# 0082: The bridge needs Full Disk Access to read Messages

- Date: 2026-11-27
- Status: accepted
- Source: live verification of 0081 (forwarded M-PESA SMS)

## Question

The notices loop produced no banking banner even though a forwarded SMS was
waiting and `FREEDA_MPESA_MESSAGES=1`. Was the code wrong, or the environment?

## Finding

The code path is sound. Running `mobile_bridge._poll_banking_notices()` from a
shell that can read `~/Library/Messages/chat.db` moved the cursor 78 → 79, took
the store 20 → 21 rows, and wrote one `banking:` entry to
`~/.freeda/recent_notices.json` at 19:00:10 — sync → `new_references` →
`transaction_notices` → `emit` all work.

Run from inside the bridge, the same call returned
`{"ok": false, "reason": "Messages database is not readable"}`; a temporary
in-bridge probe (since removed) recorded the underlying
`sqlite3.OperationalError: unable to open database file`.
`mpesa_messages._connect()` opens the file read-only (`mode=ro`), and
`available()` swallows `sqlite3.Error` and returns False, so a TCC denial is
indistinguishable from "no Messages database" and the loop stays silent by
design.

The cause is process identity, not code. The bridge is a child of Freeda
Terminal (`ai.freeda.terminal`,
`~/Library/Application Support/Freeda/Freeda Terminal.app`). macOS applies a
Full Disk Access grant to a process launched after the grant, so restarting
only the bridge (`os.execv`: same PID, same start time) keeps the old decision.
The diagnostic shell ran under a different app that already held the grant,
which is why identical code succeeded there.

After the owner granted Full Disk Access to that exact app, quit and relaunched
it (`freeda power down` / `up`) and restarted the bridge, the in-bridge probe
read the database cleanly (`read=ok ok=True cursor=79`); the probe was then
removed and the bridge restarted clean.

## Consequence

- Full Disk Access is a deployment prerequisite for forwarded-SMS banners:
  granted to the app that hosts the bridge, followed by a relaunch of that app.
  A bridge-only restart does not pick it up.
- `available() == False` from the bridge is not evidence that the flag or the
  reader is broken; check the host app's privacy grant first.
- The silent failure stays. A denied reader must not put noise on the owner's
  screen. If this proves confusing, a one-line hint belongs to R2.1, not to the
  poll loop.
