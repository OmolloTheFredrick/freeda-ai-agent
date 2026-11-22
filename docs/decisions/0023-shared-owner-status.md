# 0023: A shared owner status line for partner and family

- Date: 2026-11-23
- Status: accepted
- Source: request — "Tasha/Bryan should be able to ask what Fred is doing"

## Question
Every store is deliberately per principal (memory DB, working file, sessions,
archive, live turn), so a partner or family member asking "what's Fred doing?"
hits a wall: the owner's own remarks ("going to bed") are not theirs to read.
How can a partner/family member get a real answer without opening owner-scoped
memory or Tasha's private data?

## Finding
There was no shared surface at all. `freeda_core/mem.py` keys rows by principal
and filters reads by the reader's `memory_scopes`; sessions and the archive are
likewise per principal. Reading the owner's memory to answer the question would
be exactly the leak those layers prevent — and would also risk exposing
partner-scoped rows to family.

## Decision
Add one small, explicitly-shared line the owner sets himself:

- `freeda_core/status.py` stores one 0600 JSON file at `<home>/global/status.json`
  (global on purpose; every other store stays per principal).
- Only `role == "owner"` may set or clear it — enforced in `status.set_status` /
  `clear_status`, not only by tool policy. Setting empty text clears it.
- It is visible only to the roles in `visible_to` (default `["partner",
  "family"]`); `for_role` fails closed for any other role.
- It expires after `ttl_minutes` (default 720 = 12h; `0` = never), so a stale
  "going to bed" does not linger. Text is redacted, collapsed to one line and
  capped at 280 chars.
- `status_tools.py` exposes `status_set` (owner) and `status_get` (read).
  `local_qwen_client._identity_block` appends the line to a non-owner Telegram
  prompt via `status.block_for_role(role)`, so partner/family can just ask.
- Access is a named group: `status = ['status_get']`, added to the family and
  partner `allow` lists in the live `~/.freeda/config/access.toml`; the
  `friend` role is left out by default.

## Consequence
Partner and family can answer "what's Fred doing?" from the owner's own line;
friends and everyone else get "no status is set". Owner-scoped memory, Tasha's
private data and every per-principal store are untouched. The status is the only
global file, so a privacy review has one place to look.
`tests/test_status.py` covers set/clear, the owner-only rule, role filtering,
expiry, the 0600 file and the tools; `tests/test_identity_prompt.py` covers the
prompt injection (partner/family see it, friend does not, local owner
unchanged). Full suite 367 passed (was 352).
