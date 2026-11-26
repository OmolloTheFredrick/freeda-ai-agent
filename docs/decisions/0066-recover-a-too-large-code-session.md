# 0066: Recover a code session the provider rejects as too large, in a fresh session

- Date: 2026-11-26
- Status: accepted
- Source: incident `docs/INCIDENTS.md` 006 — a code session outgrew TokenHarbor's
  4 MB request cap and OpenCode could not replay or compact it.

## Question

When the provider rejects an OpenCode request because the saved session is too
large (HTTP 413 / "This request is larger than 4 MB"), what should the OpenCode
adapter do? Rotation cannot help — every key on the code chain shares
TokenHarbor's per-account cap — and OpenCode cannot compact its way out, because
the compaction request is over the cap too. Should this go behind a feature flag?

## Finding

- A fresh session on TokenHarbor key 1/10 (the key `freeda brain` marks active)
  answers in seconds, so the key is healthy: a raw `opencode run … "Reply with
  exactly: FREEDA_PROBE_OK"` returned `FREEDA_PROBE_OK` in 6.5 s, and Freeda's
  own `agent.stream_opencode` returned `session`/`text`/`turn_done` in 2.3 s.
- A request body just over 4 MB to `https://tokenharbor.ai/v1/chat/completions`
  with key 1/10 returns `HTTP 413` with `This request is larger than 4 MB, the
  most a free account can send …`.
- OpenCode's log records the same cap on the saved sessions, e.g. session
  `ses_e8b4d0082ffeNO4a9aY7EXoo5X` (`~/.local/share/opencode/log/opencode.log`):
  `WARN "provider rejected the request as too long; compacting"` then
  `ERROR "Failed to drain Session" cause="AI.Error: This request is larger than
  4 MB …"`. That session holds 17.5 MB / 658 messages in
  `~/.local/share/opencode/opencode.db`; others in this repo reach 34.5 MB and
  112.8 MB.
- `agent.stream_opencode` surfaces the failure as an error event (`opencode
  error: …` or `opencode failed: …`). The adapter only retried in a fresh session
  when the error text contained "session" (a *vanished* session) or after
  `FREEDA_OPENCODE_SESSION_TURNS` (25) turns (`local_qwen_client.py:132`); the
  4 MB wording contains neither, so the turn failed with no recovery.

## Consequence

- `agent.opencode_request_too_large(text)` (`agent.py:400`) recognizes the
  size-cap wording — "larger than 4 MB"/"larger than 100 MB", "request too
  large", "request entity too large", "payload too large". It matches "Failed to
  drain Session" only next to a size hint, because the same wording also reports
  a rate limit (which is a rotation problem, not an oversize one).
- The OpenCode adapter, when the stored session returns nothing and the error is
  a size rejection, retries once in a fresh session seeded with the compact
  hand-over — the same recovery a vanished session already used
  (`freeda_core/coding_agents/opencode.py:339`). It sets a distinct notice label
  so the reason is not reported as "Could not resume OpenCode session"
  (`opencode.py:205`, `:340`), and the existing `attempt > 0` pin move
  (`opencode.py:344`) points the conversation at the fresh session so later turns
  do not walk back into the oversized one.
- **No new flag.** This is a defect fix with no new user-facing behaviour: a
  stored session the provider cannot accept is replaced by a fresh one seeded
  with the compact hand-over, exactly as a vanished session already was. The
  flag-off rule in `AGENTS.md` §7 covers phases shipped behind a flag; there is
  no phase here. Regression tests are
  `tests/test_opencode_session_too_large.py` (the predicate's truth table, the
  fresh-session recovery on both error surfacings, and the fail-loudly guard when
  the fresh attempt is also rejected).

## Verification (live, 2026-11-27)

After merging this branch into `feat/orb-smoother-fan` and restarting the
mobile bridge and the desktop workspace:

- A fresh live turn through `agent.stream_opencode` on
  `tokenharbor/deepseek-v4.1-flash:free` returned `FREEDA_RECOVERY_OK` in 2.9 s
  (session `ses_de63a734...`), so the key and route are healthy.
- The recovery branch was driven through the real adapter with the stored
  session answering with the provider's real 413 wording. The adapter emitted
  "OpenCode session too large for the provider", then the *fresh* retry — a real
  `opencode run` on the real model — answered `FREEDA_RECOVERY_OK` in 3.2 s, the
  conversation pin moved to the fresh session, and no error event was surfaced.
  Only the 413 response was scripted (independently reproduced as a real HTTP
  413); the retry was a real model call.
- The full 17.5 MB replay was **not** run live: OpenCode spends minutes
  compacting before it reports the failure, so the adapter can only react late.
  This is the reason the "size trigger beside the 25-turn trigger" item below is
  worth doing — it would avoid the wait rather than only recover after it.
- Verification gotcha: `code_backend` hard-codes `Path.home()/.freeda` and
  ignores `FREEDA_HOME`, so a recovery test written to look "isolated" still
  writes the live conversation/registry. The scratch entry this produced was
  removed afterwards.

## Open

- Which surfacing OpenCode 2.3.2 uses per case (`opencode error:` JSON event with
  exit 0, vs `opencode failed:` stderr with exit 1) is not pinned; the predicate
  matches either and both are tested.
- Whether a 413 can arrive *after* partial text is UNKNOWN; if it can, the
  adapter's existing "no output ⇒ retry" guard would not fire and the partial
  answer would stand (see incident 006, "What is UNKNOWN").
- Longer term, keeping code sessions under the cap (a size trigger beside the
  25-turn trigger) or a TokenHarbor Pass/paid model (100 MB) would reduce how
  often this recovery is needed.
