# 0184: One `freeda.modes.json` owns modes and models; tool meta stays put

- Date: 2026-12-11
- Status: accepted
- Source: UI/UX config cleanup (branch `feat/config-modes-json`)

## Question

Where should "all modes and models" live? Today they are spread across four
places, so the mode dropdown, the tier badges and the tool allowlists can drift.

## Finding

The config is split:

- **Modes** — `context.py` holds the defaults (`DEFAULT_MODE_TOOL_NAMES`,
  `DEFAULT_MODE_TIERS`, `MODE_LABELS`, `HIDDEN_MODES`, `DEFAULT_MODE`), and
  `freeda_tools.json` overrode them under `modes`/`tiers`/`router`/`budget`/`ui`.
- **Models** — the brain/tier chains live in `~/.freeda/config.json` (falling
  back to the repo `freeda.config.json`); provider tables in
  `~/.pyclaw/pyclaw.json` and `~/.config/opencode/opencode.json`; keys in
  `freeda.secrets.json`.
- **Model metadata** — `freeda_core/models.py`.

`context.reload_tool_config()` already had the loading mechanics worth reusing:
env → `~/.freeda` → repo precedence (`_config_candidates`), a stat-stamp cache,
in-place mutation of `MODE_TOOL_NAMES` (agent.py imports the object), and
keep-the-last-good-config on a parse error.

The workspace also carried a second, shorter label map
(`workspace.py` `_MODE_LABELS = {"chat": "Chat", "plan": "Plan", …}`), which
disagreed with `context.MODE_LABELS` (`"plan": "Brain Mode"`).

## Consequence

Add a committed `freeda.modes.json` at the repo root as the single source for
modes and models, loaded by `reload_tool_config()`:

- top level `default_mode`, `hidden_modes`, `models` (the brain/tier names the
  modes reference), `router`, `budget`, and `modes` — each mode a tool list or an
  object `{label, tier, escalate_to, tools, note}`. The old top-level
  `tiers`/`labels`/`modes` list shapes are still accepted, so the previous tests
  and a hand edit keep working.
- `freeda_tools.json` is trimmed to its new role: the **tool-meta home**
  (`version`, `tools`).
- `freeda.config.json` keeps the local-server settings; the chains stay there and
  the modes file only names them (per the owner's decision), so no keys or chains
  enter the modes file.
- Mode labels become data-driven: `MODE_LABELS`/`HIDDEN_MODES`/`DEFAULT_MODE`/
  `VISIBLE_MODES` are (re)bound by the loader, and `workspace.py`'s `_MODE_LABELS`
  now reads `context.MODE_LABELS` (re-labelled).
- Absent file → the old `freeda_tools.json` keys / built-in defaults, unchanged.

Verified: `tests/test_modes_config.py` (5 new) plus the updated tier/router/cost/
models/new-modes suites, 63 passed; full suite **1,388 passed, 5 failed** (the
same five pre-existing). The committed file reproduces the previous effective
values exactly (chat tier `base`, `plan` label "Brain Mode", `ambient` hidden,
work `*`, code `[]`, 62 chat tools).

Branch `feat/config-modes-json` (off `main`). The global highest decision number
was 0183, so this is 0184.
