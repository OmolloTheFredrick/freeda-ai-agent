# 0110: Telegram shows the live turn phase in an editable message

- Date: 2026-11-28
- Status: accepted
- Source: owner request from the phone — bring the mobile app's live turn
  status to Telegram, which only shows "… typing"

## Question

Can Telegram show the same live phase the phone shows (`Reading a file`,
`Running a command`, `Reasoning`, `Responding`, …) instead of only the "typing"
chat action, and can it be done without changing the app?

## Finding

- Telegram's `sendChatAction` accepts a fixed set (`typing`, `upload_photo`, …);
  there is no custom status text. The only way to show a changing label is to
  edit a message.
- The bridge already produces the labels: `mobile_bridge.run_turn` emits a
  `status` frame per phase change (from `live_turn.phase_for`), but
  `telegram_bridge._run_turn` called `run_turn` without `emit`, so it received
  none — only `_keep_typing`'s chat action ran.

## Consequence

- `telegram_bridge._run_turn` now passes `emit=status.emit` to `run_turn`.
  `_StatusMessage` sends one silent (`disable_notification`) bubble and edits it
  as the phase changes, then deletes it before the answer is sent. The phone's
  `assistant._to_html` / status bar are untouched.
- Labels and emoji come from the same `status` frames the phone uses (🧠
  thinking/reasoning, 🧭 routing, ⚙️ tool, 💬 responding, 🔔 notice, 🔀
  brain switch). Terminal frames (`complete`, `error`, `stopped`) are ignored so
  the bubble is never left saying "Completed…".
- Two guards: the first send waits `_STATUS_DELAY` (0.7 s) so a fast turn never
  flashes a bubble, and edits are throttled to `_STATUS_INTERVAL` (1.3 s) to
  respect Telegram's edit rate limit. `_keep_typing` still runs for immediate
  feedback.
- Telegram only; a bridge restart is enough. No mobile or flag change.
- Verification: `test_telegram_bridge.py` checks the bubble names the step, is
  silent, is deleted, and that a terminal phase shows none
  (`FAILURES: none`); full suite `1034 passed` on 2026-11-28. A live Telegram
  pass is **UNKNOWN** until the bridge reloads.