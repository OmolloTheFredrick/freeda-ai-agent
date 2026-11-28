# Turn failure recovery and next-step UX

- Date: 2026-11-28
- Status: proposed; documentation only, no runtime behavior changed
- Scope: desktop workspace, mobile app/bridge, chat and code turns
- Related: incident 009 (turn activity outlives its finished UI state), incident 005
  (interrupted turns), decisions 0092, 0105, 0115, and proposed decision 0116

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

## Current behavior and seams

- `live_turn.py` records terminal `complete`, `error`, and `stopped` states,
  partial streamed text, blocks, and an error string. It does not currently
  provide a typed recovery recommendation or track recovery attempts.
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

### Proposed action matrix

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
`configuration`, `tool_failure`, `cancelled`, `interrupted`, `unknown`.
Keep the public category stable even if provider wording changes.

## Implementation sequence

### Phase A — inventory and error taxonomy

- Enumerate actual terminal paths for assistant, OpenCode, Copilot, Codex,
  desktop, mobile, restart, timeout, cancel, and route exhaustion.
- Map typed exceptions, HTTP status, retry-after/reset values, stop reasons,
  cleanup acknowledgements, and partial output into a sanitized backend
  classifier.
- Decide how to represent “remote outcome unknown” separately from a definite
  failure. Add no UI actions until cleanup ownership from incident 009 is
  implemented or verified sufficient.

### Phase B — backend recovery API and journal

- Add versioned recovery metadata and linked attempt IDs to the canonical turn
  journal/snapshot.
- Add one idempotent recovery endpoint for `retry`, `continue`, and where
  supported `refresh_quota`; validate that the referenced turn belongs to the
  caller's current logical session and is terminal.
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

- Add scripted tests before wiring live UI actions. Test all error categories,
  partial responses, cleanup pending/confirmed, quota reset, deduplication,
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
  context exhaustion, quota exhaustion, auth/config errors, stop, restart,
  unknown outcome, process cleanup, duplicate actions, and a successful retry
  and continue attempt.

## Open questions for implementation

1. Should Retry be available for `unknown/interrupted` after the old process is
   confirmed dead, or should that state offer only **Inspect and continue** for
   code mode to reduce duplicate side effects?
2. Which desktop and mobile settings screens can be linked for auth/config
   errors without inventing a new settings route?
3. Should `refresh_quota` be an explicit button action or happen automatically
   when the user clicks Retry on a quota error?
4. What retention period should linked failed attempts and recovery metadata
   have? Existing conversation retention should remain authoritative unless a
   separate decision changes it.

No implementation is approved or included in this proposal. The next step is to
agree on these interaction choices and sequence backend lifecycle safety with
the UI work.
