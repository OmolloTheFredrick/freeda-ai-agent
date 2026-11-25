# 0056: M-PESA ecosystem balances, and reference-based transaction dedupe

- Date: 2026-11-25
- Status: accepted
- Source: the owner asked Freeda to read the KCB M-PESA and M-Shwari messages too

## Question

The Mac Messages reader stored transactions but ignored two things the owner
cared about: the balance messages (M-PESA, Pochi, KCB M-PESA, M-Shwari, Lock
Savings, ZIIDI) and every message without the literal word "M-PESA". It also
double-counted one event — the 650.00 receipt reported by both Safaricom and KCB.

## Finding

Against the owner's real `chat.db`, 35 forwarded rows held 12 M-PESA-ecosystem
messages from six senders (`MPESA`, `KCB`, `M-Shwari`, `SAFARICOM`, `ZIIDI`, and
a personal number). The M-Shwari and KCB-balance messages carry no "M-PESA"
token, so the old body gate dropped them. The double count came from
`mpesa_parser` keying on reference + text: two senders quote the same reference
(`UKP2530DLM`) with different wording, so both rows inserted.

## Decision

1. **Scan the ecosystem, not the keyword.** A non-outgoing SMS/MMS row is passed
   to both parsers; each decides. The sender name is not used as a gate.
2. **Track balances** in a new module `mpesa_balances.py` and table `balances`
   (account, balance, reference, as_of, sender, dedupe_key). `latest()` returns
   one row per account; the `mpesa_transactions` tool gains `action=balances`
   and reports the tracked account count in `summary`.
3. **Dedupe transactions on the reference alone.** `mpesa_parser.dedupe_key`
   hashes `ref:<reference>`. `mpesa_store` migrates once on open: it deletes the
   duplicate rows, re-keys the survivors, and records `dedupe_scheme=ref` in a
   `meta` table so the migration does not run again.

## Consequence

- Live: the store holds 6 transactions (KES 1,960.74 — it was 7 / 2,610.74
  before the double was removed) and 7 account balances.
- The migration is local and one-time; a store that was never double-counted only
  has its dedupe keys rewritten.
- Still deferred: spending by period, a running balance and top counterparties;
  a `freeda mpesa sync` CLI and the bridge background poller.
