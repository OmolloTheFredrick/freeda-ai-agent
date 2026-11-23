# 0026: A failed OpenCode run reports the provider's error, not the version warning

- Date: 2026-11-23
- Status: accepted
- Source: report — a code turn failed with
  `opencode failed: Warning: Server ... has version 2.3.0; this client is 2.3.2.
  Continuing anyway.`, which names a version mismatch instead of the fault

## Question
Why does a failed code-mode turn show a version-mismatch *warning* as the
error, and why did "didn't we fix this?" not hold?

## Finding
Two things were reported as one.

1. **The message was the stderr tail, not the fault.** `opencode run` exits
   nonzero when the model call fails, but its stderr can hold only the
   server/client version warning (which it appends "Continuing anyway." to).
   The provider's own error arrives as a JSON event on **stdout**
   (`{"type":"error","error":{"type":"...","message":"..."}}`). `stream_opencode`
   turned the stdout event into `opencode error: ...`, then the `rc != 0` branch
   reported `opencode failed: {stderr}`, and that later message overwrote the
   real one. Reproduced directly: `opencode run --model <bad>` exits `1`, stderr
   is the warning alone, stdout is `Model unavailable: ...`.
2. **The real cause was an upstream throttle.** `~/.local/share/opencode/log`
   for the failing turn (2026-11-23T00:33Z, session `ses_dfb4e3226ffe…`) shows
   `AI.Error.RateLimit: Provider returned error` from OpenRouter's free
   `inclusionai/ling-3.2-flash:free`. But `_is_rate_limit_error` matched
   `"rate limit"` with a space, and OpenCode writes the name joined
   (`AI.Error.RateLimit`), so the code brain never recognised the throttle and
   never rotated.

The earlier fix only stopped `brains.account_cap_reached` treating the warning
as a *key* failure; it did not change either of these.

## Decision
- Clearly separate the warning from the failure: `agent.OPENCODE_STDERR_NOISE`
  matches an OpenCode "Continuing anyway." warning, and
  `agent.opencode_stderr_detail()` returns stderr with those lines removed.
- In `stream_opencode`, remember the last stdout error event. On `rc != 0`:
  report a real stderr line when there is one; otherwise keep the already
  streamed provider error; only raise `OpenCodeProcessError` when neither
  exists (still the fresh-session recovery path).
- `local_qwen_client._is_rate_limit_error` also matches the joined form
  (`ratelimit`), so `AI.Error.RateLimit` rotates the brain like any other 429.

## Consequence
A failed code turn now reports the provider's message (e.g.
`opencode error: Model unavailable: ...` or `AI.Error.RateLimit: Provider
returned error`), and a named OpenCode throttle rotates the brain instead of
looking like a version mismatch. Verified live: a bad model through the real
CLI yields `opencode error: Model unavailable: tokenharbor/no-such-model:free`.
Tests: `tests/test_opencode_error_detail.py` (4), plus two cases in
`tests/test_rate_limit_header.py`. Full suite 394 passed (was 388).
