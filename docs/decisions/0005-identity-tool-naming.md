# 0005: The `identity_*` naming collision (Phase 2)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §9.1, §9.4

## Question
§9.1 gives Freeda's own self the tools `identity_get`/`identity_set` over
`global/identity.md`, while §9.4 says to keep `identity_add`/`identity_get` as
deprecated aliases for the owner profile (now `master.md`). A single name cannot
mean both at once.

## Finding
`identity_get` and `identity_add` are already live: they are listed in
`freeda_tools.json`, in `context.py`'s mode allowlists, and in the system
prompt rule about saving a lasting preference. Repurposing `identity_get` would
silently change what every existing prompt means and break the owner's current
use — the opposite of the phase's compatibility goal.

## Consequence
- `identity_get` / `identity_add` stay the **owner-profile** tools, now backed
  by `master.md`, and log each use to `state/audit.jsonl`. They are the
  deprecated aliases for one release.
- Freeda's own self uses **`self_get` / `self_set`** over `global/identity.md`
  (spec §9.1's identity file). `self_set` always queues a proposal for the
  owner's approval.
- Revisit when the deprecated aliases are removed.
