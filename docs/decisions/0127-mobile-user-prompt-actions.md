# 0127: Mobile user prompts have copy and edit actions

- Date: 2026-11-30
- Status: accepted
- Source: request to add the improved workspace's user-prompt actions to mobile.

## Question

How should a user copy or revise a prompt already shown in a mobile chat,
including a prompt restored from a live turn?

## Finding

- The improved workspace's `appendUser()` renders Copy and Edit controls below
  each user prompt. Its delegated click handler copies the visible prompt or
  places that prompt in the composer and focuses the input.
- The mobile transcript rendered user messages from `messages.map()` and the
  recovered live-turn prompt separately. Neither path exposed prompt actions.
- The mobile app already uses `expo-clipboard` for response copying, and the
  composer is controlled by `inputText` state.

## Consequence

- Add a compact, right-aligned Copy/Edit row under each mobile user prompt.
- Copy uses the existing Expo Clipboard integration and briefly changes to a
  checkmark confirmation.
- Edit puts the visible prompt text in the composer and focuses the composer
  input. It does not send the prompt or alter the saved transcript.
- Render the same actions for ordinary history messages and the separately
  recovered live-turn prompt. Attachments continue to display as their existing
  chips; the controls act on the visible prompt text.
- Add source-level regression checks for copy, composer editing, and both
  rendering paths. No dependencies, bridge methods, or transcript formats
  change.

## Verification

- `npx tsc --noEmit`: passed.
- `npx expo lint`: passed with no warnings.
- Focused Python regression tests: **3 passed**.
- Full Python suite on 2026-11-30: **1098 passed, 11 failed**, compared with
  the prior baseline of **1095 passed, 11 failed**. The same existing failures
  remain in `test_codex_adapter_result_and_usage_recording`, six movie relay
  tests, `test_gateway_notifies_once_for_a_new_transaction`,
  `test_continue_starts_the_turn_once_in_the_failed_turns_mode`, and three
  improved-workspace assertions. The three added mobile prompt-action tests
  passed.
- A live device preview was not opened; visual spacing and touch behavior
  remain UNKNOWN until the mobile app is reloaded on a device.
