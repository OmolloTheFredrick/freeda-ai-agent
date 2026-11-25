# 0057: iOS backup reader for M-PESA SMS history

- Date: 2026-11-25
- Status: accepted
- Source: the owner asked to close the "forwarding does not backfill" gap on
  iPhone, choosing the iOS backup route over an Android history import

## Question

Text Message Forwarding (route A, `mpesa_messages.py`) only copies SMS received
*after* it is enabled, so the existing M-PESA thread on the phone never reached
the Mac (decision `0055`, plan §8). How do we read the backlog without an iOS app
(which cannot read SMS) and without leaving the machine?

## Finding

A Finder backup of the phone contains the whole `Library/SMS/sms.db`. Finder
defaults to an **encrypted** backup, where files are indexed by SHA-1 in
`Manifest.db` and every file (including `Manifest.db`) is AES-256-CBC encrypted.
The class keys are wrapped in `Manifest.plist`'s `BackupKeyBag` and protected by
a passphrase. `cryptography` (already a dependency) covers AES-CBC, RFC 3394 key
unwrap and PBKDF2, so no new package is needed. The format and keybag layout are
public: `iphone_backup_decrypt` and `iphone-dataprotection` (BSD-3), and
<https://stackoverflow.com/a/13793043>.

## Decision

1. **Build `mpesa_ios_backup.py`** to read `Library/SMS/sms.db` from a backup and
   feed its rows through the **same** parsers as the live route
   (`mpesa_messages.ingest_message`, added for this reuse), so transactions,
   balances and reference dedupe are identical.
2. **Decrypt in-process, no new dependency.** Passphrase key =
   `PBKDF2-SHA256(passphrase, DPSL, DPIC)` then `PBKDF2-SHA1(round1, SALT, ITER)`;
   class keys unwrapped with it (RFC 3394); `ManifestKey` (class + wrapped key)
   and each file's `EncryptionKey` unwrapped with the class key. Files are
   AES-256-CBC with a **zero IV as one continuous stream**, read in 1 MiB chunks,
   padding removed only from the last chunk. Iteration counts are capped
   (DPIC ≤ 20M, ITER ≤ 1M) to reject a malicious `Manifest.plist`.
3. **Security posture.** The backup is opened read-only; the decrypted `sms.db`
   is a `0600` temp removed in a `finally`; the passphrase is read from
   `FREEDA_IOS_BACKUP_PASSWORD` (or a prompt) and is never logged or stored.
   `sync()` returns **counts only**.
4. **Flag off by default** (`FREEDA_MPESA_IOS_BACKUP`). A flag-off regression test
   proves `sync()` writes nothing. A cursor
   (`~/.freeda/mpesa_ios_backup.json`, keyed by backup name + highest `ROWID`)
   makes re-runs idempotent and re-reads from the start when the phone changes.

## Consequence

- Shipped with `tests/test_mpesa_ios_backup.py`, which builds a synthetic
  **encrypted** backup in a temp folder and exercises unlock, unwrap, decryption,
  import, idempotency, wrong/absent passphrase, unencrypted backups, newest-backup
  selection, cursor reset and a >1 MiB chunk-boundary round-trip.
- **Not yet verified against a real backup** (none exists on this Mac). The
  keybag layout must be confirmed on the owner's iOS version on the first live
  run; the reference library warns the manifest `Size` can differ from the real
  decrypted size, so the reader trusts the decrypted bytes and ignores `Size`.
- A `freeda mpesa import-backup` CLI subcommand is not added yet; the module has
  its own `--list` / import CLI (`python mpesa_ios_backup.py`).
