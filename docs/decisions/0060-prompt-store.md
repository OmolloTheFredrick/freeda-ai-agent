# 0060: Every Freeda prompt lives in one `freeda.prompts.json`

- Date: 2026-11-26
- Status: accepted
- Source: the owner asked to isolate all of Freeda's system prompts into one
  `freeda.prompts.json` so they can be seen and managed in one place

## Question

Where do Freeda's system prompts live, and should one JSON be the runtime source
of truth or only a readable export?

## Finding

Prompts were scattered and duplicated across the tree (excluding the vendored
`pyclaw/` package):

- Core persona: `agent.py` `build_system_prompt` (tool path), `local_qwen_client.py`
  `PLAIN_SYSTEM` / `OPENCODE_SYSTEM` / `NO_TOOLS_NOTICE` / `TITLE_SYSTEM` /
  `COMPACT_SYSTEM`, `assistant.py` `S`, `freeda.py` `SYSTEM_PROMPT` (a
  byte-identical copy of `S`), `context.py` `MODE_NOTES`, `ide.py`
  `SYSTEM_PROMPT`, `terminal.py` `TERMINAL_PROMPT`, `session_summary_prompt.py`
  `SUMMARISER_PROMPT`.
- Identity: `local_qwen_client._identity_block` and
  `mobile_bridge._principal_note` built prose inline in if/elif chains.
- Widgets: the terse news editor was defined **four times** (`freeda.py`,
  `news_widget.py`, `main.py`, and inline in `local_qwen_client.summarize`); the
  music prompts are `song_info.py` `INFO_PROMPT` / `UPGRADE_PROMPT` / `ASK_PROMPT`.

The repo already has the convention: `freeda_tools.json` holds editable config
with a code default and a loader (`context.reload_tool_config`).

## Decision

1. `freeda.prompts.json` (root, version 1) is the **single store** for every
   Freeda-authored system prompt — 20 keys under `prompts`, each with a
   `description` and either `text` or `values` (for the `mode.notes`,
   `identity.blocks` and `identity.notes` mappings). Templates keep their
   `{placeholders}` and record them in a `placeholders` list.
2. `prompts.py` is the loader (`get`, `values`, `render`, `keys`, `reload`,
   `path`, `PromptsError`). It is **authoritative at runtime**: modules bind
   their constants from it (`S = prompts.get("assistant.desktop")`). The path can
   be overridden with `FREEDA_PROMPTS_FILE`.
3. A missing or malformed file, or a missing key, raises `PromptsError` naming
   the file and key rather than silently sending an empty system prompt.
4. **Boundary (deliberately excluded):** the vendored `pyclaw/` package; the
   per-turn harness notes (`_model_note`, `surface.turn_note`) and the
   user-role strings (`CODE_CONTINUE`, `FAILOVER_CONTINUE`,
   `IMAGES_UNSEEN_NOTE`) — these are live telemetry assembled from the turn, not
   persona prompts.

## Consequence

- The move is **byte-identical**: the pre-change rendered output was frozen for
  every static prompt and for the four identity roles, and re-checked equal after
  the refactor (identity builders now `format_map` over `IDENTITY_BLOCKS` /
  `PRINCIPAL_NOTES`, so the exact wording is unchanged).
- The **stable-prompt-prefix invariant is untouched**: no wording changed, only
  where the text is stored. Editing a prompt is a deliberate JSON edit.
- Constants are import-bound, not live-reloadable, so a JSON edit applies on the
  next **surface restart** (the loader re-reads on mtime change, but a module
  that captured the value at import keeps it until it re-imports).
- Tests: `tests/test_prompts.py` pins the key set, the loader behaviour and the
  per-surface binding. Suite 782 → **799 passed** (the single pre-existing
  failure, below, is unchanged); evals 41/41 and 11/11; `ruff` clean.
- **Known, pre-existing, not caused by this change:** the full suite shows 1
  failure, `tests/test_snapshot.py::test_the_tools_render_a_snapshot_and_chronicle`,
  only after `tests/test_bridge_auth.py` has imported `mobile_bridge`. That
  import runs a module-level `LocalLMClient()` and `assistant.configure(...)`
  (`mobile_bridge.py:247-249`), so `snapshot.default_summariser()` later returns a
  **live** summariser and the test makes a real model call. It reproduces on
  clean HEAD (`3375568`) with the same environment, and passes when the file is
  run alone. Left as-is (unrelated to prompts); the fix is to stop
  `mobile_bridge` wiring a live client at import time.
