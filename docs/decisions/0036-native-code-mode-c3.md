# 0036: Native code mode — C3 pre-checks and design (all three backends)

- Date: 2026-11-24
- Status: accepted
- Source: spec §22; owner's C3 brief; C3 pre-checks 0a–0c

## Question

C3 puts the Codex and Copilot adapters on the native `code_task` path, so all
three backends (OpenCode, Codex, Copilot) are reachable under
`FREEDA_CODE_NATIVE=1`, with flag 0 still byte-identical to C2. Three unknowns
had to be settled first: per-backend cancellation through `code_task` (0a), the
real event payloads each backend sends with the flag on (0b), and where recall
is injected, to avoid injecting it twice (0c).

## Finding

### 0a — each backend can be stopped from `code_task`

- **OpenCode** (unchanged from C2): `_TaskHost.abort()` posts
  `POST /api/session/{id}/interrupt` through `freeda_core/opencode_abort.py`.
  The adapter's `cancel()` is a first-class stop.
- **Codex**: `host.abort()` is an OpenCode-only helper and was a no-op for
  Codex. The real stop is `_stop(runner)` → `future.cancel()` → `_run_once`'s
  `turn/interrupt` request. Verified live on a scratch repo: the outgoing
  `turn/interrupt` was sent, the turn reported `status:"interrupted"`, and a
  `sleep 60` was reclaimed in ~6 s. C3 therefore tracks the in-flight `submit`
  future on the adapter and cancels it from `cancel()`, with the existing
  `_stop(runner)` kept as the backstop.
- **Copilot**: the same shape, one level down — a cancelled future ends
  `_run`'s `await turn.done`, which calls `session.abort()`. Live verification
  was blocked because the logged-in account is out of monthly quota (`HTTP
  402`); the code path is the SDK's documented abort and is covered by a fake
  in tests.

### 0b — real payloads with the flag on (one trivial read-only task)

- **Codex** (live, scratch repo): `item/started` / `item/completed` with
  `item.type` ∈ `userMessage`, `commandExecution`, `agentMessage`;
  `thread/tokenUsage/updated` carrying
  `{tokenUsage: {total, last, modelContextWindow}}`; `item/agentMessage/delta`;
  `turn/completed`. This is exactly what `codex_agent._on_notification` already
  consumes, so the token cap can use `last.totalTokens` and the context window
  from the same event.
- **Copilot** (no live run — authenticated as `OmolloTheFredrick` but `HTTP
  402` for the month): the SDK's `PermissionRequest` exposes exactly 12 kinds —
  `shell`, `write`, `read`, `mcp`, `url`, `memory`, `custom-tool`, `hook`,
  `extension-management`, `workflow`, `extension-permission-access`,
  `extension-env-access`. Copilot's streamed events (`assistant.usage`,
  `tool.execution_start/complete`, `session.*`) match
  `copilot_agent._on_event`; spend arrives on `assistant.usage.cost`, which is
  where the cost cap reads it.

### 0c — recall is injected once, before `code_task`

Only the OpenCode adapter has `injects_recall=True`; Codex and Copilot never
inject recall. In native mode the orchestrator does retrieval itself and hands
`code_task` a self-contained brief, which the sub-agent receives as its user
message. There is no second injection and no change was needed.

## Consequence

- **Grant plumbing.** `CodeTask` gains `grant`, `max_tokens`, `max_cost`
  (defaults `None`/`0`/`0`). `base.py` provides the shared helpers:
  `grant_allows`, `grant_can_write`, `grant_can_shell`, `codex_sandbox`,
  `codex_approval_policy`, `permission_tool` (all 12 Copilot kinds) and
  `status_extra` (the `needs_approval`/`limit` payload keys).
- **Codex.** A narrowed grant compiles to `read-only` unless it can write, in
  which case `workspace-write`; approval policy is `on-request`. With no grant
  the strings stay empty and `FREEDA_CODEX_SANDBOX`/`FREEDA_CODEX_APPROVALS`
  apply, so flag 0 is untouched. `danger-full-access` is never derived from a
  grant (explicit owner override only). Account rotation and `CODEX_HOME` are
  unchanged. The adapter tracks its `submit` future for `cancel()`.
- **Copilot.** `_on_permission` consults the grant for every kind: a denial
  rejects the request and records `turn.denied` (reported as
  `needs_approval`); an allowed ask goes to the approval broker with the grant
  lineage in `ApprovalRequest.meta` as the `chain` label. The seven unhandled
  kinds stay default-deny (C1), `FREEDA_COPILOT_PERMISSIONS=auto` and the
  no-UI read auto-approve only apply when there is no grant, and a native run
  with no UI denies an ask. The adapter tracks its `submit` future; a spent
  cost cap (from `assistant.usage.cost`) sets `limit="cost"` and aborts the
  session.
- **`code_task`.** Accepts `agent=` (`opencode`/`codex`/`copilot`/`auto`);
  `backend` stays an alias. `auto` tries the selected backend first, then the
  remaining installed backends in `BACKENDS` order. A quota/us-age-limit failure
  moves to the next agent **only before any tool ran** (`tools_ran == 0`);
  never after an edit began. The grant, `max_tokens` and `max_cost` are
  threaded into each attempt; a payload `needs_approval` or `limit` becomes
  `TaskRun.status` (`needs_approval` / `limit`) and is stated in the rendered
  result. There is no automatic re-run (C4).
- **Taint and one-task-per-tree** are unchanged and now exercised across all
  three agents; the tree lock is keyed by realpath, so a second task on the
  same tree is refused whichever agent it names.
- **Flag 0 is byte-identical to C2**: every new payload key is gated on a grant
  or a reported cap, `status_extra` returns `{}` without them, and the
  `code_task` family is only registered when `FREEDA_CODE_NATIVE=1`.