# Turn failure recovery and next-step UX

- Date: 2026-11-29 (expanded from the 2026-11-28 draft)
- Status: phased implementation; desktop and mobile status-only slices shipped
  behind `FREEDA_TURN_RECOVERY_UI` (default off). Retry/Continue remain
  unavailable until backend-wide cleanup can be confirmed.
- Scope: desktop workspace, mobile app/bridge, chat and code turns
- Related: incident 009 (turn activity outlives its finished UI state), incident 005
  (interrupted turns), decisions 0092, 0105, 0115, 0116, and proposed decision
  0117

## Goal

When a turn ends without a completed answer, Freeda should tell the user what
happened in plain language and offer only actions that are safe and meaningful
for that failure. A recoverable provider timeout should not look like a dead end;
a non-recoverable authentication error should not offer a misleading Retry; and
a timed-out coding agent must not be launched a second time while its first
process can still change files.

The same turn status and recovery choices should appear on desktop and mobile.
The user must be able to read any partial answer and progress before choosing
what to do next.

## Implementation status

The first live slice is intentionally smaller than the full plan:

- `turn_recovery.py` maps common failure text to stable categories and
  sanitized user guidance. It does not copy raw provider text into recovery
  details.
- The canonical `live_turn` snapshot carries this metadata only for terminal
  `error` turns when `FREEDA_TURN_RECOVERY_UI=1`.
- The PyWebView workspace can show the Extra actions block on a failed turn.
  Its only enabled action refreshes that turn's status; Retry and Continue are
  not offered because the live journal does not provide a cleanup acknowledgement
  covering every driver and side effect.
- The flag defaults off, so existing desktop and phone behavior is unchanged.
  When enabled, the same sanitized card appears on desktop and mobile for chat,
  plan, work, research, review, voice, guest and code turns. It acknowledges
  that Freeda's local request handler exited, but explicitly leaves process
  cleanup and remote outcomes unknown. Only status refresh is available.
  Backend retry/continue, idempotency, and failure-specific actions remain
  future phases.
- Cleanup acknowledgement is deliberately scoped: a terminal error records
  that the local request handler returned. `cleanup` stays `unknown` because
  that does not prove a provider request, subprocess tree, or external side
  effect has stopped. The UI states this distinction and does not enable
  Retry/Continue.

This is a reversible UI/metadata slice, not completion of the recovery plan.

## Current behavior and seams

- `live_turn.py` records terminal `complete`, `error`, and `stopped` states,
  partial streamed text, blocks, and an error string. With the opt-in UI flag it
  now carries a sanitized recovery category; it still does not track recovery
  attempts or provide a retry/continue API.
- The desktop workspace has a generic error card (`workspace.py:errorCard`) and
  adopted turns can show `Turn error: <error>`. A streamed `error` event is
  appended to the turn and `finish()` closes the composer state. There are no
  turn-level Retry or Continue actions.
- The mobile app keeps a local turn and displays streamed errors in the chat;
  the bridge returns a failed `chat.send` response and closes the live turn as
  `error`. Its error presentation does not offer a turn-scoped recovery action.
- `local_qwen_client.py` already retries some provider failures internally,
  applies model/key fallbacks, and distinguishes rate-limit errors. The UI
  should appear only after those existing retries and route choices are
  exhausted or the turn is otherwise terminal.
- `live_turn.py` has enough history to show partial progress, but terminal UI
  status is not proof that every child process has stopped. Incident 009
  documents the need to verify process-tree cleanup before a retry or a second
  code turn can safely begin.

These are code-level seams, not evidence that every failure is currently
misreported. The implementation should preserve the existing successful,
internal-retry, fallback, stop, and restart behavior.

## Broader turn-ending and interruption inventory

“The turn ended” is not one failure type. The backend should classify the
observable event and how certain it is that the work stopped before deciding
what the UI should offer. In particular, loss of a screen or socket must not be
mistaken for completion or cancellation.

| Scenario | What may actually be happening | Correct UI treatment |
| --- | --- | --- |
| User presses Stop / Cancel | The request was intentionally cancelled, but a tool child may still be cleaning up. | Show **Stopping…** until cancellation is acknowledged. Then close neutrally as **Stopped by you**, preserving partial work. No Retry prompt unless the user chooses it later. |
| User submits from another device or changes session while a turn is active | Existing turn may still belong to the old conversation/session; another device may be watching it. | Keep the turn attached to its original session. Prevent overlapping turns in the same locked workspace; explain which turn is active. Never silently transfer or duplicate it. |
| Desktop window closes, reloads, or loses its bridge connection | The backend may still be running and streaming; only the UI connection is gone. | Show **Reconnecting** and re-adopt the canonical turn. Do not mark the turn failed or offer Retry until the backend confirms a terminal state and cleanup. |
| Phone app backgrounds, sleeps, loses network, or WebSocket drops | Bridge-owned work may continue, finish, or fail while the app is unavailable. | Reconnect to the same logical session and hydrate the existing turn. Keep progress state; do not create a new turn just because the app resumed. |
| Bridge or desktop service restarts gracefully | The service may finish the active turn before restarting, or stop it at a documented deadline. | If it finishes, show the answer. If it stops, use a neutral restart note. Continue only after the old process tree has been reaped and a saved handover is available. |
| App/bridge/worker crashes, OS kills process, machine sleeps/reboots, or power is lost | The remote provider/tool outcome may be unknown; local subprocesses may have died or orphaned children may remain. | Show **Checking what finished…** and reconcile journal plus process ownership first. State clearly when completion is unknown. Do not auto-retry code or external side effects. |
| User approval is pending, denied, or expires | Pending approval is a waiting state, not a failed model turn. A denial is a deliberate authorization decision. | While pending, show **Waiting for approval** and the existing approval controls. On denial/expiry, explain that the action was not approved/was not approved in time; do not show Retry for the same privileged action. A revised request may be sent explicitly. |
| Individual tool returns an error, times out, is denied, or produces malformed output | The agent may recover and finish the answer; a failed tool step does not by itself mean the whole turn failed. | Keep tool failure in the timeline. Offer turn-level recovery only if the agent itself terminates without a completed answer. For retry/continue, inspect side effects and approval state first. |
| Provider connect/read/overall timeout, including the 600-second API timeout | The request may have failed locally, or the remote model may have completed without the client receiving the result. | Distinguish definite failure from unknown remote outcome. Wait for local cleanup; for code/tools, inspect resulting state before Continue and avoid repeating work automatically. |
| Provider 429/rate limit with `Retry-After` | This is a temporary pacing limit; other model candidates may already have been tried. | Show the delay only after built-in fallback is exhausted. Enable Retry after the deadline and route through the existing selection logic again. |
| Free allowance exhausted, paid allowance/balance exhausted, or all configured candidates exhausted | No candidate may currently serve the request. A cached quota reading can also be stale. | Show which kind of allowance is blocked without exposing account identity. Offer **Check availability** to refresh, show a known reset, and offer another model only where the surface supports it. Do not run rapid repeat requests against an exhausted pool. |
| Authentication, permission, disabled account, invalid API key, or missing provider setup | Retrying unchanged will usually fail again. | Explain the required account/settings action in plain language. Show **Open settings** only if a real settings route exists; enable Retry after config changes or explicit user intent. Never show secret values or raw headers. |
| Model missing, retired, unavailable for the plan, or malformed request/options | The selected model or request configuration cannot be served. | Name the safe model/config category, not private provider details. Offer model/settings correction where available. Retry unchanged only if the failure is transient. |
| Context limit, compaction failure, session too large/corrupt, or handover failure | The prompt/history cannot be resumed as constructed; some earlier turns may still be readable. | Keep the old session and transcript. Offer **Continue in a fresh session** only if a compact, validated handover can be made; otherwise explain how to start a fresh session manually. Do not loop the same oversized request. |
| Output-token cap or provider `finish_reason=length` | The model produced a valid but incomplete answer, not necessarily a transport failure. | Mark the answer **Incomplete**. Offer **Continue answer** using the partial text and remaining context; offer **Retry with a shorter request** only when appropriate. Avoid presenting the truncated answer as complete. |
| Safety/content refusal or policy rejection | The model deliberately declined some or all of the request. | Show the refusal as the answer, not a retryable infrastructure error. A new prompt can be sent if the user changes the request. |
| Attachment missing, too large, unsupported, unreadable, or upload failed | The model may never have received one or more files. | Identify the attachment by its visible filename and explain the issue. Offer **Remove attachment** or **Try attachment again**; do not retry the entire turn with a missing file silently omitted. |
| Local model server stopped, wrong endpoint, model not loaded, or local runtime unavailable | No response may have reached the model. | Explain that the local model service is unavailable and show the endpoint/service status without exposing credentials. Offer **Check connection** or a configured alternative model if the user has one. |
| Cost/budget cap, turn limit, or local resource limit reached | The request was stopped by Freeda's own guard or host resource limits. | State which limit was reached and whether any work already ran. Do not retry automatically; offer a settings action only if one exists and is safe. |
| Empty/malformed provider response or stream ends before a final marker | Some partial output may exist; the response may have completed upstream. | Treat as incomplete/unknown rather than success. Preserve the partial stream and reconcile backend state before offering actions. |
| Transcript/journal write or hydration failure after model response | The model may have answered, but the UI may not be able to save or display it reliably. | Distinguish persistence/display failure from model failure. Do not re-run the model immediately; first recover the recorded response or report that it could not be saved. A history-page fetch failure should offer **Reload history**, not Retry turn. |
| Duplicate send, lost acknowledgement, or reconnect resubmits the same request | The original request may already exist and be running or complete. | Use a client request id/idempotency key to find/adopt the original turn. Never create a second turn just because the send acknowledgement was lost. |
| TTS/audio playback, orb animation, or a completion sound continues after the model turn | Speech or presentation can outlive response generation by design; it is not proof that a previous model/tool turn is active. | Report model-turn and speech/playback states separately. Let the user stop playback independently; do not offer Retry or Continue for presentation-only activity. |
| Error cannot be classified or cleanup cannot be confirmed | The cause and/or whether work remains is unknown. | Show **Checking previous work…** if reconciliation is still possible. Otherwise state that Freeda cannot confirm what finished and require explicit user choice; do not offer a one-click retry in code mode. |

Only the **turn-level terminal failure** should create the recovery card. Tool,
approval, socket, audio, history-loading, and UI errors remain their own status
unless they actually cause the turn to end. This prevents misleading error cards
and duplicate turn actions.

## User-facing behavior

Render a recovery card inline with the affected turn. Keep the original prompt,
partial answer, reasoning/tool timeline, and terminal status visible. The card
contains:

1. A short title, such as **Request timed out**, **Free allowance exhausted**,
   **Connection interrupted**, or **Could not authenticate**.
2. A plain-language explanation of what Freeda knows and what it could not
   confirm. Never imply that a timed-out code action did not happen unless the
   backend confirms it.
3. An optional expandable **Details** area with sanitized category, provider
   status/code, reset or retry delay, and turn identifier. Do not show API keys,
   authorization headers, raw provider bodies, local secret paths, or unfiltered
   exception text.
4. Contextual buttons. Do not render a generic Retry button for every error.

### Proposed terminal-failure action matrix

| Terminal condition | User explanation | Appropriate next options |
| --- | --- | --- |
| Transient network failure or provider 5xx; original work confirmed stopped | Freeda could not reach the service / the service failed temporarily. | **Retry**. If the service supplied a retry delay, show it and disable Retry until then. |
| Rate limit with a known `Retry-After` | The provider asked Freeda to wait. | Show the wait time and enable **Retry** after it. If an existing fallback already succeeded, do not show an error card. |
| All eligible free/paid candidates exhausted or quota-blocked | No configured route can serve this request now; show the next known reset when available. | **Check availability** to refresh usage and retry only if an eligible candidate appears; optionally **Choose another model** where the surface supports it. Do not repeatedly submit against a known exhausted route. |
| Context window exceeded | The request or saved conversation no longer fits. | **Continue in a fresh session** using a compact handover, or **Retry shorter** after editing the request. Keep the old transcript intact. |
| Authentication/permission/configuration error | Freeda cannot access the selected provider/tool until settings or permissions change. | Explain the fix; offer **Retry** only after the user changes configuration or explicitly asks. Offer **Open settings** only where an existing safe settings route exists. |
| User stop or explicit cancel | The turn was stopped at the user's request. | No error/retry prompt by default. Preserve partial progress; allow a new prompt normally. |
| Planned restart | The turn ended because Freeda restarted. | Neutral end note; no failure banner. A **Continue** option may be shown only when a safe saved continuation exists and all old work is confirmed stopped. |
| Process crash, bridge disconnect, or orphaned active turn | Freeda lost contact with the turn; completion may be uncertain. | First show **Checking previous work…**. Offer Continue/Retry only after process cleanup and turn reconciliation confirm the prior driver and descendants are stopped. |
| Unknown, malformed, or unclassified error | Freeda could not finish and cannot safely classify why. | Show sanitized explanation and **Try again** only when prior work is confirmed stopped; otherwise explain that Freeda is checking. Preserve details for support. |

### Retry versus Continue

- **Retry** means a new attempt at the same original user request, in the same
  logical conversation, mode, and attachment set. It does not resume a half-run
  tool call. The backend creates a new turn id linked to the failed turn and
  routes through the existing model fallback/usage logic again.
- **Continue** means a new turn with an explicit continuation prompt built from
  the failed turn's partial answer and completed progress. In code mode it must
  first inspect the working tree and current session state; it must not blindly
  repeat the original file edits or shell commands. The handover marks earlier
  work as historical, states what did and did not finish, and asks the agent to
  continue from the current state.
- Never allow both actions at once. Disable actions while a recovery request is
  pending and deduplicate repeated taps/clicks by `(failed_turn_id, action)`.
- Preserve the original failed turn and append the recovery attempt. Do not
  rewrite a failed turn to `complete` when a later attempt succeeds.

## Safety and lifecycle requirements

1. **Cleanup before retry.** A timeout or UI error may be returned while the
   driver or a spawned tool is still alive. Reuse the process-tree ownership and
   termination acknowledgement planned by incident 009. The action API must
   return `cleanup_pending` and keep buttons disabled until the prior process
   tree is reaped. A UI timeout is not proof of process termination.
2. **One active turn per conversation/workspace.** Acquire the existing scoped
   turn/folder lock before accepting a recovery action. If another turn is
   active, explain that and do not start another attempt.
3. **Stable request identity.** Store the failed turn id, recovery action,
   attempt id, logical conversation/session, mode, attachment references, and
   timestamps. Never store a second copy of secret-bearing headers or raw
   provider payloads in recovery metadata.
4. **Accurate certainty.** Distinguish `complete`, `error`, `stopped`, and
   `unknown/interrupted`; a provider timeout can mean the remote request may
   have completed even if the response did not arrive. For tool/code work,
   require state inspection before Continue.
5. **Partial output.** Keep partial streamed text and completed tool results,
   clearly labeled as incomplete when the turn failed. Do not present a partial
   answer as the final response.
6. **Redaction.** Classify and sanitize at the backend boundary. Map known
   exceptions/statuses into stable public fields; redact bearer/API-key-like
   strings and provider response bodies before persisting or emitting details.
7. **Cross-device consistency.** Both clients consume the same recovery
   recommendation in the live-turn snapshot or a shared recovery endpoint.
   A retry started on one device should become visible on the other as the same
   new linked turn, not as a duplicate.

## Suggested contract

Keep exception interpretation in Python, not duplicated in desktop JavaScript
and mobile TypeScript. Add a versioned, sanitized recovery object to terminal
turn snapshots/events, for example:

```json
{
  "recovery": {
    "schema": 1,
    "category": "rate_limited",
    "title": "Provider asked Freeda to wait",
    "message": "Try again in about 2 minutes.",
    "retryable": true,
    "retry_after_seconds": 120,
    "continue_available": false,
    "cleanup": "confirmed_stopped",
    "suggestions": ["retry_after_delay"]
  }
}
```

This is a shape proposal, not a committed API. Avoid exposing raw exception
strings as structured UI instructions. A single backend operation such as
`recover_turn(turn_id, action, attempt_id)` is preferable to separate ad hoc
methods, provided it validates ownership, conversation identity, current
terminal status, cleanup state, and deduplication before starting work.

Candidate categories: `timeout`, `network`, `server`, `rate_limited`,
`quota_exhausted`, `context_limit`, `authentication`, `permission`,
`configuration`, `model_unavailable`, `tool_failure`, `approval_denied`,
`attachment_failure`, `local_runtime_unavailable`, `budget_exhausted`,
`incomplete_output`, `persistence_failure`, `cancelled`, `interrupted`,
`unknown`. Non-terminal UI states should be modeled separately (for example
`reconnecting`, `waiting_approval`, `stopping`, `cleanup_pending`,
`hydrating_history`, `playing_audio`). Keep public categories stable even if
provider wording changes.

## Implementation sequence

### Phase A — inventory and error taxonomy

- Enumerate terminal and non-terminal paths for assistant, OpenCode, Copilot,
  Codex, desktop, mobile, bridge restarts, app disconnects, cancel, approval,
  tool failures, route exhaustion, context/output limits, attachment and storage
  errors, and audio playback after completion.
- Map typed exceptions, HTTP status, retry-after/reset values, stop reasons,
  approval outcomes, stream finish reasons, local runtime state, persistence
  acknowledgements, cleanup state, duplicate-send identity, and partial output
  into a sanitized backend state/classifier.
- Decide how to represent “remote outcome unknown” separately from a definite
  failure. Add no UI actions until cleanup ownership from incident 009 is
  implemented or verified sufficient.

### Phase B — backend recovery API and journal

- Add versioned recovery metadata and linked attempt IDs to the canonical turn
  journal/snapshot.
- Add one idempotent recovery endpoint for supported actions (`retry`,
  `continue`, `refresh_quota`, `retry_attachment`) and validate that the
  referenced turn belongs to the caller's session, is terminal, and is safe to
  act on. Do not put history reload, approval responses, playback controls, or
  connection recovery through this endpoint.
- Retry the original request only after the old process is stopped; refresh
  quotas and use existing route selection, never a new key cycle.
- Build Continue from retained structured turn blocks and tool outcomes, then
  inspect code/workspace state before further side effects.

### Phase C — desktop and mobile surfaces

- Extend the shared error card/turn fold with title, explanation, expandable
  sanitized details, and only the backend-approved actions.
- Keep visual language aligned across desktop and phone; preserve partial
  response and turn timeline. Include loading/disabled state, retry countdown,
  and confirmation feedback when a new linked attempt starts.
- Recover the same card after reconnect/restart from the canonical turn journal.

### Phase D — validation and rollout

- Add scripted tests before wiring live UI actions. Test all listed terminal
  categories and non-terminal states, partial responses, cleanup
  pending/confirmed, quota reset, attachment retry, duplicate-send idempotency,
  approval expiry/denial, history recovery, audio/model-state separation,
  cross-device visibility, and restart/reconnect hydration.
- Use fake provider and process executables; tests must not call paid routes or
  require real credentials.
- Manually inspect one desktop and one phone error/recovery flow using a safe
  fake backend. Do not trigger real destructive code tools for UX verification.
- Keep successful turns, silent internal model fallback, ordinary explicit
  user stop, and planned restart notes unchanged.

## Acceptance criteria

- Every terminal turn has one accurate terminal status and, when applicable, a
  stable error category plus sanitized explanation.
- The user can distinguish a definite failure from an unknown remote outcome.
- Retry and Continue are only offered when their preconditions are met; neither
  can race an active or un-reaped previous turn.
- Retrying preserves the original request and creates a linked new attempt;
  continuing preserves partial output and inspects current state before code
  side effects.
- Quota errors show a reset/refresh path when known and never spin retries
  against known exhausted candidates.
- Desktop and phone display the same recovery state, and it survives hydration.
- No credentials, raw authorization-bearing responses, or unredacted exception
  payloads appear in UI, logs, or persisted recovery metadata.
- Scripted tests cover timeout (including 600 seconds), provider/network errors,
  server errors, rate limits, free/paid quota exhaustion, context and output
  limits, auth/permission/config errors, model/local-runtime unavailability,
  tool errors, approval denial/expiry, attachments, storage/hydration errors,
  user stop, planned restart, crash, app/socket disconnect, duplicate send,
  unknown outcome, TTS after completion, process cleanup, duplicate recovery
  actions, and successful retry/continue flows.

## Open questions for implementation

1. Should Retry be available for `unknown/interrupted` after the old process is
   confirmed dead, or should that state offer only **Inspect and continue** for
   code mode to reduce duplicate side effects?
2. Which disconnect/crash cases can reliably distinguish an active turn from an
   orphaned turn on each surface, and what reconciliation timeout is acceptable?
3. Which desktop and mobile settings screens can be linked for auth/config
   errors without inventing a new settings route?
4. Should `refresh_quota` be an explicit button action or happen automatically
   when the user clicks Retry on a quota error?
5. Should attachment repair retry just the affected attachment upload or create
   a new user turn, and how should missing/expired temporary files be explained?
6. What retention period should linked failed attempts and recovery metadata
   have? Existing conversation retention should remain authoritative unless a
   separate decision changes it.

No implementation is approved or included in this proposal. The next step is to
agree on these interaction choices and sequence backend lifecycle safety with
the UI work.
