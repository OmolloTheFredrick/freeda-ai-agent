# 0024: TokenHarbor free models back up OpenRouter in chat, and a fallback stays last

- Date: 2026-11-23
- Status: accepted
- Source: request — chat mode failed when every OpenRouter free key was throttled

## Question
When OpenRouter's free `inclusionai/ling-3.2-flash:free` is throttled upstream,
every key in the base chain cools at once, so chat mode has no remote model.
How do we add a second free provider without changing which model answers
first?

## Finding
The base chain was OpenRouter → `mlx/qwen/qwen3.5-9b` only. TokenHarbor already
carries four `:free` models (all `tool_call: true`, $0, ~1M ctx):
`deepseek-v4.1-flash:free`, `deepseek-v4-flash:free`, `mimo-v2.6-flash:free`,
`mimo-v2.5:free`. But `brains.order` ranked the whole pool by a single
`_usage_rank`, so a provider's keys faced each other's usage figures — an
OpenRouter `free_used/50` against a TokenHarbor 7-day plan percentage. Adding a
provider therefore let its lower-used keys jump ahead of the primary.

## Decision
- Append the four TokenHarbor free models to the base chain, after OpenRouter
  and before `mlx` (which stays the local last resort). `think`/`code` are
  unchanged. Applied with `brains.save_chain("base", ...)`; the live
  `~/.freeda/config.json` is the only copy (backup
  `config.json.bak-base-20261123032005`).
- `brains._rank_blocks` replaces the flat `sorted(live, key=_usage_rank)` in
  `order`: it keeps the chain's provider/model block order and picks the
  healthiest key *within* each block. A later entry is a fallback and cannot
  preempt an earlier entry that still has a healthy key.
- The "soonest to recover first" path (every key cooling) is unchanged.

## Consequence
Chat mode stays on OpenRouter's `ling-3.2-flash:free` while any OpenRouter key
is healthy, falls to a TokenHarbor free model when they are all cooling, and to
the local `mlx` model only if both remote pools are dry — 32 base candidates in
all. All are free and tool-capable, so the fallback costs nothing and keeps
tools working. `tests/test_brain_order.py` covers block order, that a
lower-usage fallback still waits, and that a cooling primary yields;
`test_brain_rotation.py` (single-provider) is unaffected. Full suite 377 passed
(was 373).
