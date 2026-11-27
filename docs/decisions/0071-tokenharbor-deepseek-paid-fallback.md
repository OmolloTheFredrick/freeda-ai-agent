# 0071: Use the paid DeepSeek route only while every free key is at least 99%

- Date: 2026-11-27
- Track: model routing
- Status: confirmed
- Source: user request and live TokenHarbor key/model checks

## Question
How should Freeda move from TokenHarbor's free DeepSeek route to
`deepseek-v4.1-flash-1017` when every configured key's free allowance is nearly
exhausted, then return to free as soon as any key has headroom again?

## Finding
- A live check found ten configured TokenHarbor keys. The account identified
  for the paid route was key 7 of 10; its free allowance read 100%, and a
  minimal request to `deepseek-v4.1-flash-1017` succeeded (HTTP 200, 8 prompt
  tokens and 1 completion token). The key is referenced through local secrets
  metadata, not by a credential value or account email.
- The other tested keys could not use that paid model because they had no
  active plan or enough wallet balance. The model check stopped at the first
  successful key; later keys were not tested against the paid model.
- Freeda's usage probe reads the TokenHarbor free allowance through the
  `deepseek-v4.1-flash:free` route and stores usage by provider/key hash in
  `~/.freeda/brain-usage-cache.json` (`freeda-cli/freeda_cli_usage.py`). This
  is a key/account allowance signal, not a separate percentage for each free
  model.
- `brains.quota_blocked()` currently applies the cached TokenHarbor allowance
  to every model candidate using that provider key. A paid candidate using the
  same key would therefore also be filtered when the free allowance reaches
  100%; the selection logic must distinguish the free route from its paid
  fallback.
- `brains.chain()` now recognizes the local `deepseekPaidFallback` metadata
  marker for the known paid key. It checks the shared free allowance for every
  configured key, selects one available key for the free route if any reading
  is below 99%, and selects the marked paid key only if all keys are at least
  99%. Unknown readings do not count as exhausted.
- `brains.tokenharbor_usage_candidates()` supplies one probe candidate per
  configured key. The CLI and turn-time refresh use these for allowance
  readings; model requests still use only one selected candidate, not a key
  cycle. Near-threshold and failed readings are refreshed instead of trusted
  until the regular cache expires.
- `brains._live_usage_blocked()` and `brains._recorded_quota_blocked()` keep
  free-allowance readings from blocking the paid candidate. A fresh reading
  below 99% moves the route back to the free model/key on the next selection.
- `LocalLMClient._run_chat()` refreshes the chain after the usage probe and
  retries the paid candidate in the same turn when the free route explicitly
  reports quota exhaustion. `report_failure()` stores a generic message for
  this route so provider text cannot leak credential fragments into state.

## Decision
Use one DeepSeek free/paid route. Mark the one key verified for paid access
with `deepseekPaidFallback` in local secrets metadata:

1. Primary: `tokenharbor/deepseek-v4.1-flash:free`.
2. Temporary fallback: `tokenharbor/deepseek-v4.1-flash-1017`, using the marked
   key.

Before selecting a model, check the allowance for all configured TokenHarbor
keys. If any key is below **99.0%**, use the free model on one such key (lowest
known usage first; then the first unknown key). If every key is at least 99.0%,
use the paid model with the marked key. Unknown usage is not proof that all
free keys are exhausted. Resolve the marked key from local secrets metadata;
never put the credential value or account email in code or documentation. If
the marker is missing or ambiguous, do not silently run the paid route.

The paid route is temporary. As soon as any configured key reads below 99%,
switch back to the free model on that key. A free request explicitly rejected
for quota exhaustion updates that key's reading and immediately reselects the
route in the same turn. Do not use the paid route for unrelated network,
server, authentication, or context errors.

Allowance probes read the free route once per configured key and are cached;
they do not make a sequence of model requests. The free allowance gate only
excludes free candidates. It does not mark the paid 1017 candidate unavailable
just because both routes use the same TokenHarbor account. The paid fallback
remains subject to the provider's ordinary authorization and balance checks,
and can consume paid allowance or wallet balance.

## Consequence
Freeda makes one model request per selected route; it does not attempt the same
model serially across all keys. When every configured free allowance is at
least 99%, it temporarily uses the verified paid key. A newly available free
key returns the route to the free model on the next usage refresh/selection.

The live verification was a minimal request, not a full conversation or an
estimate of ongoing spend. The regression tests use fake credentials and never
call TokenHarbor.
