# M-PESA SMS on iPhone: implementation plan

- Status: M1, tool-side M2 and balances (M3a) shipped and verified live; M5 (iOS
  backup history import) shipped and unit-tested, awaiting a real backup; poller,
  CLI and spending insights deferred
- Owner: Fred
- Related code: `mpesa_parser.py`, `mpesa_store.py`, `mpesa_balances.py`,
  `mpesa_ios_backup.py`, `mpesa_tool.py`, `mpesa_gateway.py`, `mobile_bridge.py`,
  `freeda-mobile/expo-freda-mobile/modules/mpesa-gateway/`
- Decision: `0055` (route choice + read-only, flag-off design), `0056` (balances +
  reference dedupe), `0057` (iOS backup reader: format, decryption, security)

## 1. Goal

Freeda can see the owner's M-PESA SMS on an **iPhone** and answer questions about
balance, spending and history — with the data staying on the Mac. The Android
forwarder already works; this plan closes the iPhone gap.

## 2. Constraint (why an iOS build cannot do it)

iOS gives no third-party app the SMS inbox and no entitlement exists. A Message
Filter extension can only classify a message (allow/junk) and runs sandboxed
without network access, so it cannot forward content. The shipped forwarder
(`modules/mpesa-gateway`, `MpesaSmsReceiver.kt` on
`Telephony.Sms.Intents.SMS_RECEIVED_ACTION`) is Android-only
(`expo-module.config.json:2`; the config plugin uses only `withAndroidManifest`).
**No iOS build can read SMS.**

## 3. Routes

- **A — Mac Messages reader (primary, iPhone).** Turn on iPhone → Settings →
  Messages → **Text Message Forwarding** → this Mac. macOS copies each SMS into
  `~/Library/Messages/chat.db`. A read-only reader syncs M-PESA rows into the
  existing `mpesa_store`. No iOS app involved.
- **B — Android build (secondary).** EAS `development`/`preview` APK
  (`eas.json`); the module forwards matching SMS to `POST /api/mpesa/sms`
  (needs `FREEDA_MPESA_TOKEN` and same Wi-Fi). Already implemented.
- **C — iOS Shortcuts (rejected).** Signing the HMAC request is impractical and
  unattended "message received" triggers are unreliable — **UNKNOWN**, not
  verified.

## 4. Design (route A)

### M1 — Reader module `mpesa_messages.py`  ✅ shipped

- DB path: `FREEDA_MESSAGES_DB`, else `~/Library/Messages/chat.db`; opened
  `file:...?mode=ro` (never written).
- Rows from `message` joined `handle`; keep non-outgoing SMS/MMS rows (or a
  sender naming `M-?PESA|SAFARICOM`). Every candidate goes to both parsers, which
  decide between them: the transaction parser (`mpesa_parser`) and the balance
  parser (`mpesa_balances`). The sender name is not used to gate — the Mac stores
  M-PESA as a short code, and the iPhone's "MPESA" label is display-only — so
  KCB, M-Shwari and ZIIDI messages are read too.
- Body from `text`, else decoded from `attributedBody` (the typedstream
  `NSString`), with a printable-bytes fallback. Defensive because the layout
  varies by macOS version.
- Time: Apple Cocoa epoch (ns since 2001-01-01) → ms since 1970, normalising
  seconds/milliseconds/nanoseconds by magnitude.
- Reuse `mpesa_store.ingest(sender, body, received_at_ms)`; its existing
  `dedupe_key` makes re-runs idempotent.
- Cursor: highest `message.rowid` seen, in `<home>/mpesa_messages.json`
  (0600, atomic via `freeda_core.paths.write_private`).
- Returns **counts only**; never logs message content.

### M2 — Trigger

**Shipped:** the `mpesa_transactions` tool syncs first (best-effort) for
`summary`, `search` and a new `sync` action, only when `FREEDA_MPESA_MESSAGES`
is on. A missing database is reported, never raised.

**Deferred:** a `freeda mpesa sync` CLI command and a bridge background poller
(`FREEDA_MPESA_SYNC_SECONDS`). The tool-side sync covers chat modes; a poller
would keep the store warm for code mode and dashboards.

### M3 — Balances ✅ shipped (`mpesa_balances.py`)

- Parse the M-PESA wallet, M-PESA Pochi, KCB M-PESA, M-Shwari deposit, M-Shwari
  Lock Savings, ZIIDI and the KCB account balance out of confirmation SMS into a
  `balances` table (account, balance, reference, as_of, sender, dedupe_key).
- `latest()` returns one row per account; the `mpesa_transactions` tool gains an
  `action=balances` and reports the tracked account count in `summary`.
- **Deferred:** spending by day/week/month per type, a running balance and top
  counterparties.

### M4 — Android path

- Document the EAS commands and verify the gateway; no code change expected.

### M5 — iOS backup history import ✅ shipped (`mpesa_ios_backup.py`)

Forwarding cannot backfill (§8), so the backlog is only in a Finder backup. This
module reads `Library/SMS/sms.db` out of a backup and runs it through the same
parsers as route A.

- **Where.** Backups under `~/Library/Application Support/MobileSync/Backup/`
  (override `FREEDA_IOS_BACKUP_DIR`); `list_backups()` reads `Info.plist` +
  `Manifest.plist` and returns them newest-first.
- **Encrypted backups.** `Manifest.plist` → `BackupKeyBag` (TLV). The class keys
  are unwrapped with a key derived from the passphrase by **PBKDF2-SHA256**
  (`DPSL`/`DPIC`) then **PBKDF2-SHA1** (`SALT`/`ITER`), guarded by iteration caps
  (20M / 1M). `ManifestKey` and each file's `EncryptionKey` are unwrapped
  (RFC 3394) with the class key, and files are AES-256-CBC with a **zero IV as one
  continuous stream**, read in 1 MiB chunks with only the last chunk's padding
  removed. `ManifestKey`'s first 4 bytes (LE) are the protection class.
- **Unencrypted backups** copy `sms.db` as-is (no `EncryptionKey`).
- **Flow.** `sync()` decrypts just that one file to a `0600` temp, opens it
  read-only, pages `message`/`handle` rows past a cursor, and calls
  `mpesa_messages.ingest_message` — so transactions, balances and reference
  dedupe behave exactly as the live route. The temp directory is removed in a
  `finally`.
- **Cursor.** `<home>/mpesa_ios_backup.json` keyed by backup name + highest
  `ROWID`; a different backup resets it, so a new phone re-reads from the start.
- **CLI.** `python mpesa_ios_backup.py --list`, or a run with `--backup DIR`,
  `--password-stdin`, `--limit N`. Off unless `FREEDA_MPESA_IOS_BACKUP` is set.
- **Not yet run against a real backup** — see §8.

## 5. Flags and configuration

Flags default **off**, so today's behaviour is unchanged until enabled (§7).

| Env | Default | Meaning |
| --- | --- | --- |
| `FREEDA_MPESA_MESSAGES` | off | Gate for route A (the Mac reader). |
| `FREEDA_MESSAGES_DB` | `~/Library/Messages/chat.db` | Messages database path. |
| `FREEDA_MPESA_SYNC_SECONDS` | `300` | Bridge poll interval (deferred; not read yet). |
| `FREEDA_MPESA_DB` | `~/.freeda/mpesa.sqlite3` | The store the tool reads (existing). |
| `FREEDA_MPESA_TOKEN` | unset | Route B gateway token (existing). |
| `FREEDA_MPESA_IOS_BACKUP` | off | Gate for the iOS backup reader (route M5). |
| `FREEDA_IOS_BACKUP_DIR` | `~/Library/Application Support/MobileSync/Backup` | Where to look for backups. |
| `FREEDA_IOS_BACKUP_PASSWORD` | unset | Backup passphrase (env only; never logged/stored). |
| `FREEDA_MPESA_IOS_BACKUP_CURSOR` | `<home>/mpesa_ios_backup.json` | Import cursor path. |

## 6. Owner setup

1. iPhone: Settings → Messages → Text Message Forwarding → enable this Mac.
2. Mac: grant **Full Disk Access** to every process that runs the reader — the
   code backend that executes shell here (OpenCode), the Freeda Mini app (desktop
   chat), the Freeda Workspace app, and the Homebrew Python that runs the bridge.
   Done 2026-11-25; the database now opens (`available()` is true).
3. Confirm with `freeda mpesa sync --dry-run` (prints counts, no writes) or the
   tool's `sync` action.

**Note on Full Disk Access and environments.** A newly added item only takes
effect once the process restarts, and an in-place `os.execv` restart keeps the
env recorded at the *original* exec, so `ps eww` will not show a variable the
process then reloads from `.env`. Verify a flag through the reader
(`mpesa_messages.enabled()`), not through `ps`.

## 7. Tests

- `tests/test_mpesa_messages.py`: the reader — fixture `message`/`handle`, `text`
  and `attributedBody` paths, Apple-epoch conversion, sender/body filtering,
  cursor idempotency, missing DB, the flag-off path, a short-code sender, a
  balance-only SMS, and same-reference dedupe.
- `tests/test_mpesa_balances.py`: every balance layout, plus `latest()`/`stats()`.
- `tests/test_mpesa_store.py`: the reference-dedupe migration (drops a
  pre-existing double, is idempotent) and that distinct references are kept.
- `tests/test_mpesa_ios_backup.py`: builds a small **encrypted** backup in a temp
  folder (keybag, wrapped class/file keys, AES-CBC files) and checks the reader
  recovers M-PESA rows, stores balances, is idempotent, refuses a wrong/absent
  passphrase, reads an unencrypted backup, auto-picks the newest backup, resets
  the cursor on a new phone, and round-trips a >1 MiB payload across the chunk
  boundary (asserting the temp file is `0600`).

## 8. Risks and UNKNOWN

- `attributedBody` — **resolved 2026-11-25** against the owner's real
  `chat.db`: all 18 rows had `text` NULL with `attributedBody` present, and the
  decoder returned clean text for every one (15/18 through the strict
  NSString-length path, 3 through the printable fallback; mean printable ratio
  1.0). Re-check if a future macOS changes the typedstream layout.
- **Live verified 2026-11-25:** real forwarded SMS were read end to end. Across 35
  forwarded rows, 12 carried M-PESA-ecosystem content; the store now holds 6
  transactions (KES 1,960.74) and 7 account balances (11 snapshots).
- **Dedupe by reference.** `mpesa_parser.dedupe_key` now keys on the M-PESA
  reference alone, so one event reported by two senders (Safaricom and KCB) is
  stored once. `mpesa_store` migrates old rows once on open — deletes the extras,
  re-keys the survivors, and records `dedupe_scheme=ref` in a `meta` table — so
  the double count observed live was removed (7 → 6).
- **Forwarding does not backfill.** Text Message Forwarding delivers only SMS
  received *after* it is enabled; the existing M-PESA thread on the phone will
  never appear on the Mac. The first SMS that did arrive (2026-11-25) was a
  personal one, and all iMessage rows are months old. The sender is a bare short
  code, so the reader now keys on `service` (SMS/MMS) rather than the sender
  name.
- **iOS backup reader (M5) — built, not yet verified live.** `mpesa_ios_backup.py`
  is unit-tested against a synthetic **encrypted** backup generated with the same
  spec, but no real backup exists on this Mac
  (`~/Library/Application Support/MobileSync/` is absent), so a first live run is
  pending. The two-stage KDF and the continuous-CBC file stream follow the public
  format (`iphone_backup_decrypt` / `iphone-dataprotection`); the keybag layout
  must be confirmed against the owner's iOS version. **UNKNOWN:** the iOS version,
  and whether the real `sms.db`'s decrypted size matches the manifest's `Size`
  (the reference library warns they routinely differ for live databases; we
  ignore `Size` and trust the decrypted bytes).
- Full Disk Access is per-binary, so the code backend, the Mini app, the
  workspace and the bridge Python each need it. Confirmed granted for the code
  backend/workspace; Mini and bridge were restarted by the owner.
- `chat.db` is WAL; a read-only open may need `immutable=1` on some versions
  (not needed on this Mac).

## 9. Decisions to record

- `0055`: route A over an iOS build, read-only access, cursor in Freeda's home,
  flag default off.
- `0056`: balances tracked beside transactions; the scan covers the M-PESA
  ecosystem (KCB, M-Shwari, ZIIDI); transactions dedupe on the reference.
- `0057`: an iOS backup reader for SMS history; the encrypted-backup format and
  decryption, the read-only/private-temp/env-passphrase security posture, and the
  flag-off design.
