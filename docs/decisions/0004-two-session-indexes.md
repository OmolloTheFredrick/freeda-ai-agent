# 0004: Two session indexes, opaque keys (C5)

- Date: 2026-11-21
- Status: accepted
- Source: spec C5 / §10.1 / Appendix F / §21

## Question
Is there a single session index, and can "one chat per principal" be done by
renaming keys to logical ids like `owner-chat`?

## Finding
- `~/.freeda/sessions.json` — 13 entries keyed by an opaque 12-hex id
  (`b672cce290a0`); fields `{title, updated, provider, first_prompt, created}`
  (+ `context` after `set_context`).
- `~/.freeda/code_sessions.json` — 21 entries keyed `c-<ts>-<hex>`, value
  `{backends: {<engine>: {session, cwd, updated}}, folder}`.
- `copilot_sessions.json` — a third, narrower index.

## Consequence
Extend **both** `sessions.json` (chat master) and `code_sessions.json` with the
new fields; `copilot_sessions.json` follows where relevant. Keys stay opaque —
"one chat per principal" is a **principal→session_id mapping** held in a small
sidecar (`{"owner": {"chat": "b672cce290a0"}}`), never a rename of keys to
logical names. Decision recorded here before Phase 3.
