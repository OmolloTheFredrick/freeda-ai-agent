# 0152: Which modes offer the `notifications` tool, and its policy class

- Date: 2026-12-05
- Status: confirmed
- Source: owner request — "add this tool to freeda_tools.json and give it to all
  modes."

## Question

Which modes should the `notifications` tool be available in, and does it count as
a side-effect tool?

## Finding

- Mode → tool mapping has two sources: `freeda_tools.json` `modes` (config) and
  `context.DEFAULT_MODE_TOOL_NAMES` (defaults). `work`/`terminal` are `*` (all
  tools); `voice` is a copy of `chat`.
- `research`/`review` are **read-only**, enforced by `freeda_core.policy` Gate 0
  via `is_side_effect(tool)` (`policy.py:82-86`). But `SIDE_EFFECT_PATTERNS`
  (`policy.py:30-40`) matched neither `notifications` nor any `*_set`-style part
  of it, so `is_side_effect("notifications")` was **False** — listing it in a
  read-only mode would have let its writes through.
- `combined_tools` returns an exclusive mode's own list unchanged
  (`context.py:625-628`), so chat cannot widen a read-only mode.

## Consequence

- Added `notifications` to `plan` (`freeda_tools.json` and the `chat`/`plan`
  defaults in `context.py`); it is in `chat` (0150), and `work`/`terminal`
  (all tools) and `voice` (chat copy) already have it.
- Added `"notifications"` to `SIDE_EFFECT_PATTERNS`, so it is correctly a
  side-effect tool and **never runs in `research`/`review`**, even if a config
  lists it there.
- Deliberately not added to `guest`/`ambient` (non-owner isolation / unattended:
  "jobs propose; they do not ask") or `code` (`[]` by design — the code backend
  owns its tools, so a PyClaw tool there is inert).
- Files: `context.py`, `freeda_core/policy.py`, `freeda_tools.json`,
  `tests/test_new_modes.py`. Committed `c58f06b`.