# 0035: Native code mode — C2 pre-checks and design (Phase 15 C2)

- Date: 2026-11-24
- Status: accepted
- Source: spec §22; owner's C2 brief; C2 pre-checks 0a–0c

## Question

C2 makes code mode run on PyClaw natively behind `FREEDA_CODE_NATIVE=1` (the
OpenCode adapter only), adds jailed direct tools and a `code_task` family, and
gates code turns through policy, audit, recall and taint. Three unknowns had to
be settled first: how OpenCode is actually supervised (0a), whether cancellation
reaches a tool inside Freeda's real turn path (0b), and how Freeda registers
tools (0c).

## Finding

### 0a — OpenCode runs a shared background server; there is a server abort

- `opencode run --help` (v2.3.2): `--standalone` = "Run with a private server
  instead of the background service"; `--server <url>` connects elsewhere.
  `opencode --help` lists `service` (start/stop/status), `reload`, `api` and
  `serve`. A persistent `opencode serve --hostname 127.0.0.1 --port 4096` process
  is running on this machine. **So the default `opencode run` attaches to the
  shared background service, not its own server.**
- Freeda's current invocation (observed live) is
  `opencode run --model … --format json --thinking --session … --server
  http://127.0.0.1:<proxy> --auto …` — the `--server` is Freeda's permission
  proxy, which fronts the same background service. Killing the `opencode run`
  child kills only the client; the server is a separate long-lived process.
- The v2 API (dumped from a scratch `opencode serve`, `/openapi.json`, auth
  `Basic opencode:<password>`) exposes
  **`POST /api/session/{sessionID}/interrupt`** (operation `session.interrupt`:
  "Interrupt active execution owned by this OpenCode process… returns
  interrupted=true when an active execution was interrupted"). That is the
  server-side abort. Permission replies likewise go through
  `/api/session/{id}/permission/{req}/reply`.
- `--standalone` works: a run with it produced normal JSON events and left
  `opencode service status` = `stopped` (no shared service touched). A private
  server reads config at start; the shared service needs `opencode reload`.

### 0b — cancellation reaches a Freeda tool, and it kills its child

A temp probe patched `pyclaw.agents.runner.stream_llm`, ran the real
`run_agent` on a loop thread with a tool that spawns `sleep 30`, and cancelled
the scheduled future exactly as `LocalLMClient.abort()` does
(`future.cancel()`). Observed:

```
started pid=36798
cancelling
cancelled
finally child_alive=False
```

So `CancelledError` propagates through the real runner into the awaiting tool's
`execute`, the `finally` block runs, and the child process is dead. C0's
cancellation result therefore holds on the full path, with a child process.

### 0c — how Freeda registers tools

- Tools are `pyclaw.agents.tools.base.BaseTool` subclasses (class attrs `name`,
  `description`, `parameters`; `async execute(self, tool_call_id, args) ->
  ToolResult`). Freeda's own live in flat root modules (`memory_file_tools.py`,
  `status_tools.py`, …) and are **manually appended** in
  `agent.py:select_tools()`'s `ordered.extend([...])` chain, then filtered by
  `context.MODE_TOOL_NAMES[mode]` (`agent.py:265-276`).
- `policy.decide(tool, mode=, principal=, config=, mode_tools=, tainted=,
  agent=) -> Decision(allowed, gate, reason)`; gate 4 is the agent grant.
  `policy.filter_tools(...)` returns `(allowed_names, blocked)`.
- `freeda_core/agents.py`: `load_policy()`, `root_grant(policy, groups)`,
  `spawn(policy, parent, tier, groups)`, `AgentGrant.allows/denial_reason`,
  and `SpawnRefused`.
- `approvals.BROKER.request(ApprovalRequest(...), timeout=300)` →
  `ApprovalDecision(approved, reason, source, option, answers)`; no UI denies
  (`source="no-ui"`). `ApprovalRequest.meta` carries the chain label.
- `live_turn.begin/event/finish/…`; `event(turn_id, name, payload)` accepts
  arbitrary payload keys — the place for `parent_call_id`/`agent`/`child_session`.
- Taint is `memory_file_tools.set_tainted(bool)` / `_tainted()`, read by
  `memory_files.write_entry(..., mode=DIRECT, tainted=)` and by `extract`.

## Consequence

- **Abort path first.** New `freeda_core/opencode_abort.py` posts
  `/api/session/{id}/interrupt` to the background service (URL from
  `opencode service status`, Basic auth from `~/.config/opencode/service.json`,
  reusing `opencode_permissions.background_service_url`/`_service_auth`). The
  OpenCode adapter's `cancel()` now, in addition to `host.abort()` (which kills
  the child), interrupts the tracked session server-side. Called only by
  `code_task`, so flag-0 is untouched. When a task runs `--standalone` there is
  no shared session to interrupt and the kill is sufficient.
- **`freeda_core/codetools.py`** — a `ProjectRoot` jail (realpath, reject `..`
  and symlink escapes, no writes under `.git` or to secret files, size caps) and
  the read-only tools `code_read`, `code_search`, `code_diff`, `git_status`,
  plus approval-gated `code_patch`. No shell tool.
- **`code_task` / `code_status` / `code_cancel`** (new root module
  `code_task_tools.py`, matching `*_tools.py`): build a `CodeTask` with a
  phase-8a narrowed grant and a sub-agent principal, record HEAD/dirty state,
  refuse a second concurrent task on the same tree, enforce a wall-clock
  timeout, cap the result, stream events through `live_turn` with the three
  provenance keys, and on cancel call `adapter.cancel()` (kill + interrupt).
- **Native routing** behind `FREEDA_CODE_NATIVE=1`: `_resolve` keeps code on the
  PyClaw route with a code toolset instead of OpenCode's private tool loop;
  `context.combined_tools("code")` returns the native code toolset only when the
  flag is set, so flag-0 stays byte-identical.
- **Taint**: a `code_task` that used a network or MCP tool returns a tainted
  result and sets the process taint flag so long-term memory writes queue.
- Decision follows from 0a: C2 uses the **shared server + explicit
  `/interrupt`** rather than `--standalone`, because changing the invocation
  would alter flag-0 behaviour. `--standalone` per-task isolation is deferred to
  C4 (worktree isolation), where the grant compile needs it.
