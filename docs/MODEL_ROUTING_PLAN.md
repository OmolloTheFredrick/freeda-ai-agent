# Freeda Model Tiers & Router — Grounded Implementation Plan

Date: 2026-11-23 (rev 1)
Basis: an external design proposal ("the proposal") arguing that Freeda should separate *capability* (which tools a mode may use) from *routing* (which model serves the turn), via named model roles, per-turn escalation, a cost cap, and new modes.
Companion: `docs/IMPLEMENTATION_PLAN.md`, `docs/MEMORY_TIERS_PLAN.md`. This plan is independent of, and composes with, both.
Related routing policy: `docs/decisions/0071-tokenharbor-deepseek-paid-fallback.md` records the per-key threshold for switching DeepSeek between TokenHarbor's free and temporary paid routes.
Authority: this document overrides the proposal where the code says otherwise. "Today" claims below carry `file:line` evidence.

> Naming guard: the proposal calls the model-selection concept a **"role"**. In Freeda, **"role" already means a person's role** — `owner` / `partner` / `family` — in `freeda_core/access.py` and `freeda_core/status.py` (`for_role` `:136`, `block_for_role` `:166`). This plan therefore calls the model-selection concept a **tier**. Do not add a `roles.py`.

## 0. Verdict

The proposal's diagnosis is **directionally right** — model choice is coarse and hardcoded, background work shares the main model, and there is no escalation or cost cap. But **most of the machinery it asks for already exists** under the name *brains*, so the real delta is much smaller than the proposal implies. Build it as **four small, independently shippable phases**, not a rewrite:

1. A **tier table** (named chains) — extends `brains.py`, which already gives us chains, rotation, cooling and persistence.
2. A **per-turn router** — one new module that picks a tier for the turn.
3. A **cost cap** — reuses `approvals.py`.
4. **Background chores pinned to a `utility` tier** — small call-site changes.

The proposed new modes (`research`, `review`, `ambient`, `voice`, `guest`) are a **separate, later track** (§4.5) — they depend on the tier work but are not required by it.

## 1. What exists today — verified

| Capability the proposal asks for | Verified reality | Gap |
| --- | --- | --- |
| Capability per mode, editable without code | Already config-driven: `context.py:40` `DEFAULT_MODE_TOOL_NAMES`, `:82` `MODE_TOOL_NAMES`, `:509` `tools_for_mode`, `:226,:256` `reload_tool_config`. Editable via `freeda_tools.json` (modes `chat/plan/work/terminal/code`) with a `~/.freeda/tools.json` override; edits apply live. | None — this is done. |
| A named model abstraction | `brains.py`: `BRAIN_NAMES = ("base","think","terminal","code")` (`:72`), `_INHERITS` (`:77`), `_LEGACY_BRAINS` (`:81`). Each brain is an ordered **chain** of `{provider, model, key}` with cooldown, rotation and persistence to `~/.freeda/config.json`. | Only 4 names; no finer tiers. |
| Mode → model routing | Single source of truth `context.brain_for_modes()` (`context.py:387`): code→`code`, terminal→`terminal`, plan/work→`think`, else→`base`. Consumed at `local_qwen_client.py:2941`; resolved to a provider by `_brain_provider` (`:1188`), `_candidate_provider` (`:1167`), `_active_provider` (`:1121`). | Hardcoded; no per-turn choice; no escalation. |
| Approvals for cost/risky actions | `approvals.py` broker + inline cards; used by the bridge (`mobile_bridge.py:940`) and relay (`approval_relay.py`). | Not used for cost. |
| Usage telemetry | `~/.freeda/brain-usage-cache.json`, `~/.freeda/brain_state.json`; `freeda_core/status.py` `for_role`/`block_for_role`. | Not used to gate spend. |
| A CLI to set models | `freeda brain` — `show`, `base|think|code <provider> <model>`, `--chain`, `--key`, `keys`, `health`, `reset`, `rotate`, `check`, `import-pyclaw`, `import-opencode` (`freeda-cli/freeda_cli_brain.py:330`, usage `:1-33`). Writes `~/.freeda/config.json`. | Works; only 3–4 names. |

## 2. Corrections to the proposal

- **2.1 "roles.py" → "tiers".** See the naming guard above. A `roles.py` for models would collide with the principal-role vocabulary already shipped and tested in `freeda_core/access.py` and `freeda_core/status.py`.
- **2.2 `agents.toml` → `freeda_tools.json`.** Freeda's per-mode tool config is JSON (`freeda_tools.json`, override `~/.freeda/tools.json`). The only TOML in the tree is `config/access.toml` (principals). Recommend keeping JSON; add the tier table there.
- **2.3 `context.py` already exists.** The proposal implies a new module; `context.py` already owns the mode→capability map and `brain_for_modes`. Extend it; do not create a parallel one.
- **2.4 "local_qwen_client conflates capability and routing" — imprecise.** Capability is `context.py`; routing is `context.brain_for_modes()` + `brains.py`. The client merely calls both. The only true coupling is that `brain_for_modes` hardcodes the mapping.

## 3. Target design

**Tier** = a named chain in `brains.py`, defaulting to inherit an existing brain's chain:

```
main    -> inherits think
deep    -> inherits think        (escalation target)
fast    -> inherits base
utility -> inherits base         (background chores)
vision  -> inherits base         (image-capable)
code    -> existing code brain
```

**Mode policy table** in `context.py` (overridable from `freeda_tools.json`):

```json
"tiers": {
  "chat": {"tier": "fast"},
  "plan": {"tier": "main", "escalate_to": "deep"},
  "work": {"tier": "main", "escalate_to": "deep"},
  "code": {"tier": "code"}
}
```

**Router** (`router.py`): `choose_tier(modes, text, prior_failures) -> str`. Default = the mode's own tier; escalate to a mode's `escalate_to` once `router.escalate_after` (default 2) consecutive turns have ended with a failed tool call; drop a plainly trivial prompt to `fast` only when `router.downgrade_trivial` is on. Both knobs are config; nothing escalates or downgrades by default. `brain_for_modes` becomes a thin shim over the table (`mode_policy`), so nothing else changes.

**Cost cap** (`cost.py`): with a per-turn budget (`budget.usd`, or `FREEDA_TURN_BUDGET`) and a `budget.prices` table (USD per 1k tokens per `provider/model` or `provider`), estimate the turn's spend from the tier's cheapest **priced** chain candidate × estimated tokens; if it exceeds the budget, ask via `approvals.BROKER`. No budget, or no price on the chain → every turn is allowed (today's behaviour).

## 4. Phased plan

Each phase ships alone, behind config, defaulting to **today's behavior**.

### 4.1 P1 — Tiers as named chains (no behavior change)
- `brains.py`: add `main`, `deep`, `fast`, `utility`, `vision` to `BRAIN_NAMES`, each inheriting an existing chain via the `_INHERITS` mechanism. Defaults reproduce the current base/think/code behavior exactly.
- `context.py`: move the mode→brain mapping out of `brain_for_modes` into a `MODE_TIERS` table seeded from `freeda_tools.json`'s new `tiers` block.
- `freeda-cli/freeda_cli_brain.py`: accept the new tier names wherever a brain name is accepted (automatic, since the CLI validates against `BRAIN_NAMES`; `_show` prints an unconfigured tier as "inherits …").
- Test: `tests/test_model_tiers.py` — asserts each tier resolves to the chain it inherits and that the default mode→tier map is unchanged.

### 4.2 P2 — Router
- New `router.py`: `choose_tier(modes, text, prior_failures)` — the mode's tier, escalating to a configured `escalate_to` after a run of failed turns, with an opt-in trivial-prompt downgrade to `fast`.
- Config in `freeda_tools.json`: `tiers.<mode>` may be `{"tier": ..., "escalate_to": ...}`, plus a `router` block (`escalate_after`, `downgrade_trivial`). `context.MODE_ESCALATE` holds the escalation map; `context.winning_mode`/`mode_policy` expose the chosen mode and tier.
- Wire into `local_qwen_client` where the brain is chosen: `_resolve` now takes the turn's user text and asks `_route_brain` (the router), which also feeds `_brain_name` so the model note names the tier actually used. `_run_pyclaw` records each turn's tool-failure run for the next turn's decision.
- Test: `tests/test_router.py` — plain turn → mode default; two consecutive tool failures → `deep`; a configured `escalate_after` is honoured; a trivial prompt → `fast` only when the downgrade is enabled. All inert by default.

### 4.3 P3 — Cost cap
- New `cost.py`: `budget_usd()`, `price_for()`, `estimate_tokens()`/`estimate_usd()`, `cheapest_candidate()` (the lowest `in + out` price on the tier's chain), `check_turn()` (no question) and `gate()` (asks when over). Config in `freeda_tools.json` under `budget` (`usd`, `prices`); `context.BUDGET` holds it; `FREEDA_TURN_BUDGET` overrides `usd`.
- Wire into `local_qwen_client._run_chat`: before spending, the turn is checked against the cap and, on a denial, cancelled with a clear `APIError`. Code/OpenCode turns are left alone (their own ledger); a missing/broken cap is skipped, never fatal.
- Test: `tests/test_cost.py` — no budget or no price is inert; under budget proceeds; over budget asks and proceeds on approve / cancels on deny; the `FREEDA_TURN_BUDGET` override works; and `_run_chat` is shown to consult the cap and cancel an over-budget turn.

### 4.4 P4 — Pin background work to `utility`
- `local_qwen_client`: an explicit `tier=` override threads through `chat`/`achat`/`chat_no_think` → `_guarded` → `_guarded_body` → `_run_chat` → `_run_chat_once`, and `_resolve` uses it instead of the mode map/router. It is passed as an argument (not turn state), so a concurrent background thread cannot pick up a chat turn's tier.
- `session_tools.py` (summaries), `news_widget.py` (story summaries) call `chat_no_think(..., tier="utility")`.
- `song_info.py` derives its chain from `brains.chain("utility")` (filtered to providers it can call), keeping `FREEDA_SONGINFO_MODELS` and the fixed `DEFAULT_CHAIN` as fallbacks.
- Test: `tests/test_background_tier.py` — explicit tier beats the mode map; code stays code; `chat_no_think` forwards it; `_run_chat` re-resolves with it; and each of the three call sites is shown to ask for `utility`.

### 4.5 P5 — New modes (separate track)
- `context.DEFAULT_MODE_TOOL_NAMES` gains `research`, `review`, `guest`, `ambient`, `voice`, with `MODE_LABELS` and `DEFAULT_MODE_TIERS` entries:
  - `research` — read-only web + read-only recall/file reads; tier `main`.
  - `review` — read-only code review; tier `deep`.
  - `ambient` — hidden, tool-less; tier `utility`.
  - `voice` — chat's surface plus a short-reply note; tier `fast`.
  - `guest` — no tools, no memory; tier `base`.
- Read-only is a real gate, not only an allowlist: `freeda_core/policy.py` gains gate 0 (`READ_ONLY_MODES`, `is_side_effect`) so `research`/`review` deny any side-effect tool even if a config adds one back. Stricter than "no side effect after a fetch", and simpler to reason about.
- `context.EXCLUSIVE_MODES` makes those modes own the turn: the bridge always adds `chat` to the active set, so without this a read-only or guest turn would inherit chat's write tools.
- `context.HIDDEN_MODES` / `VISIBLE_MODES` keep `ambient` out of the switchers; `mode_tool` and the workspace tool list use `VISIBLE_MODES`.
- Second registration seam: `local_qwen_client._dominant_mode` now delegates to `context.winning_mode`, so `agent.select_tools` sees a new mode instead of falling back to chat's allowlist. `assistant` uses the same helper for its mode label.
- Tests: `tests/test_new_modes.py` — registration, tiers, hidden, exclusive read-only/guest tool sets, precedence, the policy gate, memory gating, the voice note, and `agent.select_tools`.
- Phone: `mobile_bridge.PHONE_MODES` offers every visible mode (research/review/voice/guest join chat/plan/work/code); the app's `ModeId`/`MODE_NAMES` gained the same ids and the selector falls back to the server label, so a new mode renders even on an older app build. `ambient` stays hidden and `terminal` remains its own surface (both deliberately not on the phone).

## 5. How you set the models you want to use (the ask)

**Today — already one command per brain. No code edits.**

```bash
freeda brain                       # show every brain and its chain
freeda brain think tokenharbor gpt-6-luna        # set the head of the think chain
freeda brain base  mlx qwen/qwen3.5-9b
freeda brain code  tokenharbor/claude-haiku-5.5
freeda brain think --chain tokenharbor,openrouter # candidate order (fallbacks)
freeda brain keys  tokenharbor k1 k2 k3           # key pool for rotation
freeda brain health [brain]        # availability + cooldowns
freeda brain rotate tokenharbor    # promote the first usable key
```

This writes `~/.freeda/config.json` (chains) and reads keys from the git-ignored `freeda.secrets.json`. `freeda brain code …` also rewrites `~/.config/opencode/opencode.json` so OpenCode runs the chosen model.

**After P1 — same mechanism, more names.** A tier is just a brain, so setting a model stays one command (`freeda brain`, which validates against `BRAIN_NAMES` and so accepts every tier):

```bash
freeda brain deep    tokenharbor gpt-6-luna
freeda brain utility tokenharbor mimo-v2.6-flash:free
freeda brain fast    tokenharbor muse-ember
```

or, equivalently, edit the tier's `chain` in `~/.freeda/config.json` (an unset tier inherits its parent — `deep`/`main` → `think`, `fast`/`utility`/`vision` → `base`). Which mode uses which tier is one line in `freeda_tools.json`:

```json
"tiers":  {"chat": "fast", "plan": {"tier": "main", "escalate_to": "deep"}},
"router": {"escalate_after": 2, "downgrade_trivial": false},
"budget": {"usd": 0.05, "prices": {"tokenharbor/gpt-6-luna": {"in": 3.0, "out": 15.0}}}
```

**How easy is it?** Setting models is already a *config* change, not a code change — one CLI command or one JSON block, applied live. The tier work does not make model-setting harder; it gives you **more slots** (fast/main/deep/utility/vision/code) instead of four, each still set with a single command. The only prerequisite is P1 landing; after that, choosing "which model for which kind of work" is a one-line edit per tier. The cost cap is the same story: set `budget.usd` (and a price per model you care about) and it acts; leave it at `0` and it never does.

## 6. Acceptance

- Defaults byte-identical to today until a config value is flipped (P1, P2, P3).
- `pytest tests/` green, including the new `tests/test_model_tiers.py`, `tests/test_router.py`, `tests/test_cost.py`, `tests/test_background_tier.py` and `tests/test_new_modes.py`.
- Per `AGENTS.md`: restart the mobile bridge after the change (`.venv/bin/python mobile_bridge.py --restart`) and verify with `bridge.info` `startedAt`/`uptime`.
