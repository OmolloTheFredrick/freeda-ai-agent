# 0034: Code mode as coding agents (Phase C1)

- Date: 2026-11-24
- Status: accepted
- Source: spec §22 (Phase 15 design); C1 pre-checks 0a–0c; owner's ordered brief

## Question

Spec §22 wants PyClaw to run code mode natively, with OpenCode, Codex and Copilot
as coding sub-agents behind one interface. Before that can be built, C1 does the
mechanical, behaviour-preserving half: extract the three inline turn paths into
`CodingAgent` adapters, add the reserved event provenance slots, pass the
principal and tier to the OpenCode child, and default-deny the Copilot
permission kinds Freeda never grants. It also had to answer the three unknowns
left open by §22.11 (0a installed PyClaw, 0b OpenCode server/cancel, 0c mobile
watchers).

## Finding

### 0a — the installed PyClaw is the runtime one

- `pyclaw.__file__` is
  `.venv/lib/python3.12/site-packages/pyclaw/__init__.py`; `pyclaw.agents.types`
  and `pyclaw.agents.runner` resolve there too. The vendored checkout only ships
  `pyclaw/agent/` (singular) and `import pyclaw.agent` raises
  `ModuleNotFoundError: No module named 'pyclaw.config.config'`. **The vendored
  copy is broken and unused at runtime.**
- `AgentTool` (`pyclaw/agents/types.py:167`) is a `runtime_checkable` Protocol
  with only `name`, `description`, `parameters` and
  `execute(tool_call_id, arguments) -> ToolResult` (`:180`).
- The runner executes tools with a bare `await tool.execute(...)`
  (`pyclaw/agents/runner.py:300`): **no per-tool timeout and no result cap** in
  the protocol or the loop. Built-in tools self-cap individually.
- Progress is not part of `AgentTool`: `pyclaw/agents/progress.py`
  (`ProgressEvent`, `add_progress_listener`, `emit_progress`) is a Gateway-global
  broadcast. A `code_task` tool therefore cannot rely on a per-tool progress
  channel (§22.3) — the adapter's side channel is the design.

### 0b — OpenCode run is killed, not server-aborted

- `agent.stream_opencode` (`agent.py:443`) runs one `opencode run` per turn via
  `asyncio.create_subprocess_exec`; `opencode` v2.3.2 is on PATH.
- Cancel/timeout/Stop calls `proc.kill()` on the `opencode run` child
  (`agent.py:655-666`), with the comment that killing the child is required or
  the run keeps working in the background.
- **No server-side abort call exists in the repo** (only
  `LocalLMClient.abort()`). Whether a shared server keeps working after the child
  dies, and whether `--standalone` isolates a per-task grant, remain open and are
  deferred to C2 (§22.4, §22.11.2).

### 0c — no watcher for Codex/Copilot events outside `assistant.ask`

- `mobile_bridge.py` imports `codex_agent`/`copilot_agent` only for backend
  selection and model listing (`:351-379`). Code events reach it solely through
  the turn's `on_event` (`chat_kwargs = {"modes": modes, "on_event": forward}`,
  `:1213`). There is **no watcher** for Codex or Copilot events outside
  `assistant.ask`; native mode removes the need for one (§22.7).

### The extraction itself

- The three paths had no callers outside `_run_code`, so they moved wholesale.
  Behaviour is preserved: timeouts, retries, timeout carry-over, account
  rotation, usage recording, hand-off, OpenCode recall injection and event
  normalization are the same code, moved verbatim (not retyped).
- `LocalLMClient` still owns the per-turn state (resume carry-over, fail-over
  session, streamed text, principal); the adapter receives it as `task.host`, and
  module-level names are resolved through `import local_qwen_client as lqc`.

## Consequence

- New package `freeda_core/coding_agents/`:
  - `base.py` — `Capabilities`, `CodeTask`, `CodeResult` (dict pass-through via
    `.payload`), `stamp_events`, `CodingAgent` Protocol (`run`/`cancel`/
    `capabilities`).
  - `opencode.py` / `codex.py` / `copilot.py` — the extracted paths, with
    `OpenCodeAgent` (`injects_recall`), `CodexAgent` (`reports_usage`),
    `CopilotAgent` (`permission_prompts`, `reports_usage`).
  - `__init__.py` — `BACKENDS`, `adapter_for(name, host)`, `code_native()`.
- `local_qwen_client._run_code` now builds a `CodeTask` and returns
  `(await adapter.run(task)).payload` — byte-identical to the old return dict.
- Every event payload gains `parent_call_id`, `agent`, `child_session` (default
  `None`); nothing consumes them yet.
- **Flag.** `FREEDA_CODE_NATIVE` (default `0`) is defined and read; **C1 does not
  branch on it**. The existing path stays live.
- `agent.stream_opencode` now always builds `env = dict(os.environ)` and sets
  `FREEDA_PRINCIPAL`/`FREEDA_TIER` when given — for the child's own logs only
  (§22.4); enforcement stays in the adapters.
- **The one intentional behaviour change** (requirement 5):
  `copilot_agent.DEFAULT_DENY_PERMISSIONS` denies `custom-tool`,
  `extension-env-access`, `extension-management`, `extension-permission-access`,
  `hook`, `memory` and `workflow` before any prompt or
  `FREEDA_COPILOT_PERMISSIONS=auto`. `read`/`write`/`shell`/`url`/`mcp` keep
  their existing behaviour.
- Tests: `tests/test_coding_agents.py` (23) — scripted-exe OpenCode, fake
  Codex/Copilot modules, cancel delegation, principal/tier env, Codex quota
  classification and rotation, Copilot default-deny. `pytest` 574 passed (was
  551); `eval_memory` 41/41; `eval_recall` 11/11.
- Deferred: `code_task`, jailed direct tools, native code mode, the Codex/Copilot
  adapters on the native path, grant compile, worktree isolation, archive
  ingestion and the nested timeline (C2–C6).
