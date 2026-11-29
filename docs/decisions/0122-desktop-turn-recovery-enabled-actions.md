# 0122: desktop turn recovery enables Continue and Retry after a status check

- Date: 2026-11-29
- Status: confirmed
- Source: owner report that a timed-out turn could only be resumed by typing
  "Proceed"; supersedes the status-only limit in 0118 for the desktop host.

## Question

Can the desktop recovery card let the owner continue or retry a failed turn
without retyping "Proceed", and what must be true before either button starts a
turn?

## Finding

- `turn_recovery.enabled()` gates the whole presentation on
  `FREEDA_TURN_RECOVERY_UI` (`turn_recovery.py`).
- `live_turn.snapshot` reconciles a turn whose driver exited, so `status` is
  `active` only while work still runs; `complete`, `error` and `stopped` mean
  the stream's caller returned (`live_turn.py`).
- `turn_recovery_component.render_extra_actions` already disables the
  `_REQUIRES_STOPPED` actions (`continue`, `retry`, `fresh_session`) unless
  `cleanup == "confirmed_stopped"`; the host supplies the action list.
- `WorkspaceApi.turn_recovery_action` previously refused every action but
  `check_status` with "Retry and Continue are not enabled in this rollout".
- `assistant.ask` refuses a second turn while one is busy, so a starter must
  re-check the busy state immediately before it launches.
- The host click gate is `if (!action || !turnId) return`, and
  `_action_button` read only `action["turn_id"]`. `planned_actions()` and
  `after_status()` return `id`/`label` only, so the first build left every
  button with `data-turn-id=""` and silently dropped **every** click, Refresh
  status included — the exact dead end the owner hit.

## Consequence

- `check_status` now re-reads the journal and returns the **same** block
  re-rendered: `turn_recovery.after_status` sets `cleanup=confirmed_stopped` and
  the failure category's planned actions only when the newest turn is not
  `active` and `WorkspaceApi._turn_running()` is false. Otherwise the card keeps
  only the status button and says the previous work is still running or not
  confirmed stopped.
- `continue` launches a normal turn in the failed turn's mode with the saved
  continuation text (`local_qwen_client.CODE_CONTINUE`, with a fixed fallback);
  `retry` reuses the saved prompt; `fresh_session` starts a new session. Each
  re-validates the turn id, status, session and busy state, and runs at most once
  per turn id (`WorkspaceApi._recovered`).
- A refusal changes nothing. This is equivalent to the owner typing "Proceed"
  themselves, so it adds no new capability, only a button for the same request.
- Each button is stamped with the block's `turn_id` when its action carries
  none (`_action_button(..., default_turn_id=...)`), so a planned action stays
  clickable without every caller repeating the id.
- Scope is the desktop host: it can see the canonical `live_turn` snapshot for
  its session. Mobile keeps the status-only card from 0119.
- The flag stays `FREEDA_TURN_RECOVERY_UI` (default off). With it off the page
  injection, the card, and both actions are unchanged/absent.
- Supersedes the "do not offer Retry or Continue" limit in 0118. Backend cleanup
  acknowledgement is still per-host, not uniform across every backend, which is
  why this ships behind the existing flag and not as a default.