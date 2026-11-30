# 0126: Mobile response actions and page-style answers

- Date: 2026-11-30
- Status: accepted
- Source: request to improve response presentation and provenance in the mobile app.

## Question

How should the mobile app present a completed answer and its response controls,
and how should historical turns show their model, completion time, and output
speed without storing response text in feedback records?

## Finding

- `freeda-mobile/expo-freda-mobile/src/app/index.tsx` rendered assistant answers
  in the same rounded message bubble used for conversational content. Its
  `TurnMeta` component showed model, local time, and Copy only.
- `mobile_bridge.chat_history()` built a `turn` object for each assistant row
  through `_history_turn()`. That object retained model and row timestamp when
  present, but the mobile response did not expose a normalized response time or
  tokens-per-second value.
- `freeda_sessions._attach_turn_metrics()` already demonstrates how the shared
  `usage_metrics.turns()` ledger is matched by session and timestamp. The mobile
  bridge can use the same ledger without changing transcript storage.
- `response_feedback.save()` already writes only a response identifier, rating,
  session, mode, model, and timestamp. It deliberately excludes prompt,
  response, and attachment content. The desktop workspace exposes this store;
  the mobile bridge had no feedback methods.
- The Expo app already depends on `expo-clipboard`; the React Native core
  `Share` module can present the platform share sheet without adding a package.

## Consequence

1. Assistant final answers render as page-style formatted content on the
   transcript, after the turn fold. User messages remain in their existing
   bubbles. HTML answers keep their existing formatted HTML renderer, now on a
   transparent background; plain answers use the page text style. Error notices
   remain visually distinct.
2. A completed response footer provides Helpful, Not helpful, Copy, and Share
   actions. Copy retains its confirmation checkmark. Sharing invokes the
   platform share sheet with the answer text and model as its title when known.
3. Ratings use a stable content-free identifier derived from the current
   session, mode, response timestamp, and an FNV-1a digest of the displayed
   answer. Only the identifier and rating metadata are sent to the bridge. The
   bridge delegates to `response_feedback.save()` and
   `response_feedback.get_many()`; it never persists answer or prompt text.
4. History metadata now carries `model`, `response_at`, `tps`, and
   `tps_estimated`. The bridge matches usage ledger records to the active
   session and assistant response timestamp, consuming each match once. If a
   matching rate is unavailable, it derives an explicitly estimated rate from
   the response token estimate and the preceding user/assistant timestamps.
   A missing timestamp or duration leaves the rate unavailable rather than
   fabricating one.
5. After a local turn completes, the phone refreshes history so it can replace
   a temporary local footer with the persisted metadata when available.
6. No database schema, transcript format, third-party package, or desktop
   workspace UI changes are required. Older rows remain readable; metadata
   fields are optional and a row without them continues to render.

## Verification

- Baseline on 2026-11-30 before edits: full Python suite **1091 passed, 11
  failed**. The failures were in pre-existing coding-agent event, movie relay,
  recent notice, turn recovery, and improved-workspace assertions; see the
  post-change comparison below.
- Added isolated tests for exact session metric matching, clearly labeled rate
  estimation, response-time serialization, and content-free feedback storage;
  focused mobile/bridge/feedback tests: **11 passed**.
- Full suite after edits on 2026-11-30: **1095 passed, 11 failed**. The same
  11 test names failed as in the baseline; the four added tests passed. The
  unchanged failing tests were `test_codex_adapter_result_and_usage_recording`,
  `test_link_movie_hands_out_a_watch_page`, `test_play_keeps_the_relayed_master`,
  `test_relay_rebase_repoints_a_cached_host`, `test_watch_page_is_served_as_html`,
  `test_warm_movie_relay_starts_only_with_a_public_base`,
  `test_gateway_notifies_once_for_a_new_transaction`,
  `test_continue_starts_the_turn_once_in_the_failed_turns_mode`,
  `test_a_project_session_transcript_is_rendered`,
  `test_an_approval_card_sends_its_option_and_fields`, and
  `test_a_mode_change_card_is_the_live_workspace_one`. Existing failures remain
  outside this change.
- `npx tsc --noEmit`: passed. `npx expo lint`: passed with no warnings after
  removing the now-unused width calculation.
- `git diff --check`: passed.
- Expo SDK is major 58 and the installed React Native version is 0.88.1. The
  SDK 58 Clipboard documentation was checked; no package was added. Sharing
  uses React Native's built-in platform share module.
- Live state check: `mobile_bridge.py --restart` reported that no bridge was
  running (stale or missing pidfile), so the mobile bridge was not started.
  `freeda wake workspace restart` found no open workspace and opened one
  (reported PID 90729); it did not restart an existing workspace. The code-mode
  turn snapshot was idle before this live step. No device bundle was opened.
  Mobile bridge behavior and on-device rendering therefore remain UNKNOWN.
