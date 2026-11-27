# Key rotation with approvals and descriptive errors

Date: 2026-11-25 (rev 2: adds quota pools, headroom and the preflight gate, §4.10 and §4.11)
Status: plan, not built. Written for the implementing coding agent.
Companions: `docs/MODEL_ROUTING_PLAN.md` (tiers, router, cost cap that already uses the broker),
`docs/IMPLEMENTATION_PLAN.md` (C-track, Codex account rotation), `docs/LIVE_STEERING_PLAN.md`
(cards that appear during a live turn), `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` (order).
Authority: Spec v3 for principals, policy and taint. Where this plan and the code disagree on
fact, the code wins and the finding goes into a decision record.

Grounding rule (same as the master plan): every "exists today" claim carries a file or command
you observed. Anything you did not observe is **UNKNOWN**, with what you checked. The
`file:line` references below come from earlier surveys and may have drifted. Re-verify them.

---

## 0. Goal

Rotation today is silent and mechanical: a key or model is skipped on certain errors, a cooldown
starts, and the user sees at most a terse error such as `APIError: request timed out after 600s`.
The user cannot tell what failed, what was tried, what Freeda switched to, what it costs, or what to
do next.

The goal is a rotation system that:

1. **Explains** every incident in plain, specific language (what failed, on which route, what was
   tried, what happens next).
2. **Automates** the safe cases (same provider, same model, same data policy, nothing at stake)
   and only notifies.
3. **Asks** through `approvals.py` before anything that changes quality, cost, data handling or
   risk, and **offers choices** when it genuinely needs direction ("what next?").
4. **Never strands the user**: a failed turn always ends with a clear message and next options, and
   unattended work never blocks on a question nobody can answer.

## 1. Non-goals

- No LLM decides rotation. The decision engine is deterministic code. Provider error text is
  untrusted data and never reaches a model as an instruction.
- No automatic key creation, editing of `freeda.secrets.json`, or change to provider configuration.
  Only the owner CLI (`freeda brain ...`) edits those.
- No new provider integrations.
- No change to how Codex or Copilot authenticate.

## 2. What the earlier documents say exists (verify each)

| Fact | Source | To verify |
| --- | --- | --- |
| `brains.py` holds chains of `{provider, model, key}` with cooldown, rotation and persistence in `~/.freeda/config.json` | routing plan §1 | Read `brains.py`: how a candidate is chosen, what starts a cooldown, how long it lasts |
| `brains.classify_error` classifies by message string; it is a category classifier, not a parser for every protocol | survey, `brains.py:618-660` | Read it. List the categories it returns and what each does |
| A request timeout is **not** treated as rotate-eligible; the retry reuses the same key and model | survey and the screenshots (`APIError: request timed out after 600s`) | Trace a timeout through `local_qwen_client._guarded`; where does it retry, and on which candidate? |
| Timeout-retry knobs: `FREEDA_TIMEOUT_RETRIES` (default 1), legacy `FREEDA_CODE_TIMEOUT_RETRIES`, `FREEDA_OPENCODE_RETRIES`; OpenCode 600 s hard and 180 s idle; Codex and Copilot 3600 s | survey | Confirm |
| Codex rotation lives in `codex_agent.py` (alias chain, cooldowns, restart under another `CODEX_HOME`) and rotates only if no answer and no tools ran | survey, `codex_agent.py:522-531, 583-595` | Read it |
| Copilot has no rotation (one account) | survey | Confirm |
| `approvals.py`: `ApprovalRequest` has `id, kind, title, message, code, meta, question, approve_label, deny_label, options, fields`; default timeout 300 s; with no UI and no TTY it denies at once; with a TTY it prompts | C0 probe, `approvals.py:54-95, 156-191, 242-249` | Read it. **How is an `options` answer returned? Is it a choice, an index, or a string?** UNKNOWN |
| `cost.py` already uses the broker to ask when a turn is over budget, and cancels with a clear `APIError` on denial | routing plan §4.3 | Use it as the reference pattern |
| `notice` events exist and show as a step label in the fold | live-turns doc | Confirm the event shape and that mobile and desktop render it |
| `approval_relay.py` relays cards to the phone | routing plan §1 | Confirm; does it work when the phone app is closed |
| `freeda brain` has `show`, `health`, `rotate`, `check`, `keys`, `reset` | routing plan §5 | Confirm |
| The model registry (`freeda_core/models.py`) has **no** `data_policy` field (`may-train`, `no-train`) | master plan §0.1 | Confirm |
| Background chores use `tier="utility"` (summaries, news, song info) | routing plan P4 | List every caller |
| `freeda brain` prints live per-key usage (cached 5 minutes; `--fresh` re-reads, `--no-usage` skips) and `freeda codex [chain|check|rotate|reset]`, `freeda copilot [--json]`, `freeda brain rotate <provider> [--next|--key K] [--dry-run]`, `prune` exist | observed output of `freeda brain` on 2026-11-25 | Find where usage is fetched and cached per provider (`brain-usage-cache.json`, `freeda_core/status.py`?). **UNKNOWN** |
| TokenHarbor quota is **per key, shared by every model on that key** (the same `% of 7-day used` appears on each model); OpenRouter free is `N/50 today` per key; Codex shows `% used`, a reset time and an `(as of ...)` age that can be days old, and `cooling` accounts; Copilot shows a reset time only | observed output of `freeda brain` | Confirm in code how each figure is obtained and how stale it can get. **UNKNOWN** |
| Typed chat text can never answer a broker card | Spec v3 | Confirm |

## 3. R0: read-only investigation (do first, report before coding)

Write nothing. Answer each with evidence or UNKNOWN:

1. **Every place a provider call can fail and what happens next.** Trace chat (`_run_chat`),
   the PyClaw route, background callers with `tier=...`, OpenCode, Codex, Copilot. For each: which
   exception or event, which classifier, which retry, which rotation, what the user sees.
2. **Error inventory.** Collect the real error strings your providers return (tokenharbor,
   openrouter, mlx, others in your chains) for: 429, quota, 401/403, 5xx, overloaded, timeout,
   context length, model not found, content filter, connection reset. Take them from logs and tests
   only; never print keys. Which of them does `classify_error` miss?
3. **Timeout anatomy.** For a timeout, can you tell hard cap from idle timeout from a provider
   that never sent a first token? What timing data exists (request start, first token, last event)?
4. **Cooldown model.** How long, per what key, persisted where, shared across processes (bridge and
   desktop)? Are quota hits inside a worker and on the orchestrator separate counters for the same
   account?
5. **Where the incident can be shown.** The `notice` event, the fold's step label, the error block,
   and `approval_relay`. Which surfaces show which?
6. **`approvals.py` end to end.** Options answers, `meta` limits, timeout behaviour per surface,
   what the TUI shows, and whether a request can carry a "remember this choice" field.
7. **Unattended runs.** Which code paths run with no UI (ambient, background chores, scheduled
   jobs, Telegram)? What does the broker do there today?
8. **Data handling.** Which chains include `:free` or other routes with unknown data handling?
   Does anything today stop owner-private memory going to them?
9. **Quota data.** For each provider (tokenharbor, openrouter, mlx, Codex accounts, Copilot): where
   does the usage figure come from (a provider endpoint, response headers, a local counter)? How is
   it cached and invalidated, what does `--fresh` do, and what is the worst-case staleness shown for
   Codex (the listing showed ages of days)? Does one key's quota truly apply to all models on that
   key for tokenharbor? What does a provider do when a key is at 100%: error, throttle or hang
   (relevant to the 600 s stalls)? Which figures are missing (Copilot usage)?
10. **Baselines.** `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, `scripts/eval_memory.py`,
   `scripts/eval_recall.py`. Record today's counts (the master plan says 692 passed; re-measure).

Write the answers into a decision record (check the highest existing number first; the steering plan
uses the next free one, so coordinate and do not collide).

## 4. Design

### 4.1 Structured incidents

Replace string-only errors with a small structured object, `ProviderIncident`, built where an error
is first classified. It carries only safe fields:

```
ProviderIncident
  id            short id (for the card, the log and the audit row)
  category      rate_limit | quota | auth | timeout_no_first_token | timeout_stalled
                | timeout_hard_cap | overloaded | server_error | network | context_length
                | model_not_found | content_filter | unknown
  provider, model, route_label      e.g. "tokenharbor / deepseek-v4.1-flash:free"
  key_label     alias or last four characters ONLY, never the key
  status        HTTP status or backend code if present
  provider_msg  provider's message, redacted and truncated (shown quoted, never interpreted)
  retry_after_s if the provider gave one
  elapsed_ms, first_token_ms
  context_tokens, context_pct           size of the request that failed
  phase         before_first_token | streaming | tool_running | after_tools
  tools_ran     bool; edits_made bool (for code work)
  attempt, keys_tried, keys_total
  turn_id, session, principal, mode, tier
```

Build it in a new `freeda_core/provider_errors.py` that wraps `brains.classify_error` (keep its
categories; add the missing ones from R0). Never log the full request, only these fields.

### 4.2 Descriptive messages

Every user-facing line comes from a template keyed by category. Templates answer, in order: what
happened, on which route, what Freeda did or will do, what the user can do. Keep the **first line
of every existing error unchanged** (tests and parsers may match on it) and append detail lines.

Examples (final wording is yours to tune):

- Timeout with a large context:
  `request timed out after 600s` (unchanged first line)
  `Route: tokenharbor / deepseek-v4.1-flash:free, key ...bjzcxz (3 of 4). No first token arrived.`
  `This request carried 132k tokens (51% of the window), which is slow on a shared free route.`
  `Switched to key ...LI_oWN (same model). Compacting first would shorten the wait.`
- Rate limit with `retry_after`: `Key ...8gra5G is rate limited for 42 s. Trying ...wzn_z8.`
- Auth failure: `Key ...bjzcxz was rejected (401). It will stay out of rotation until you replace it:
  freeda brain keys tokenharbor ...`
- All keys exhausted: a card (§4.4), not a bare error.

A timeout message must always say **which** timeout fired (no first token, stalled mid-stream, hard
cap) and the context size, because those point to different fixes.

### 4.3 Rotation policy: the autonomy ladder

A deterministic engine, `freeda_core/rotation.py`, maps (incident, context, user policy) to one
action. It never improvises and never calls a model.

| Level | Action | When |
| --- | --- | --- |
| **L0 notify** | Informational only | Cooldown cleared, key recovered, usage nearing a limit, a rotation that already happened and was safe |
| **L1 auto + notify** | Switch and tell the user in one line | Same provider, same model, same data policy, same or lower cost, no tools yet ran or the call is idempotent. Typical triggers: rate limit on one key, quota on one key, a timeout on one key after one retry |
| **L2 ask** | Card with options; the turn waits for an answer or a timeout | Anything that changes **quality, cost, data handling or risk**, or after tools ran |
| **L3 fail with guidance** | Stop, explain, offer next steps | Auth failure with no other key, ask denied or unanswered, rotation limit reached, no UI and no safe auto action |

**What forces L2 (ask):**

- Moving to a **different model**, or a different provider, even in the same tier.
- Moving from a **paid** route to a **free** one, or any route whose data handling is unknown or
  weaker when the context holds owner-private memory (see §4.7).
- Moving to a route that is **more expensive** than the current one by more than `cost_factor`
  (default 1.5), or whose price is unknown.
- The **last key** in a pool, or **all keys cooling**.
- A failure **after tools ran** or after edits were made: never retry blindly (duplicate work risk).
  Return a partial state and ask what next.
- **Repeated incidents**: more than `max_auto_per_turn` (default 3) automatic switches in a turn, or
  `max_auto_per_hour` (default 8).
- A switch that would cross the cost cap in `cost.py`.

**What can never be automatic:** adding or editing keys, changing chains, using a provider not in
the user's chain, and any decision driven by text found in an error message.

User preference, in config and settable by the owner CLI only: `rotation.autonomy`:

- `ask_always`: every switch is L2 except pure notifications.
- `balanced` (default): the ladder above.
- `auto`: L1 also for model and provider changes within the same data policy and a cost no higher than
  `cost_factor`; L2 remains for data-policy, cost and after-tools cases. Never for unknown data
  handling.

### 4.4 Cards through `approvals.py`

Use the broker; add a `kind` such as `rotation`. Build card text only from allowlisted incident fields.
Put the incident id and the route in `meta`; never put keys, prompts or provider text outside the
quoted, truncated `provider_msg`. The broker's existing 300 s timeout and no-UI denial stay as they
are.

Cards carry **options** (not just approve and deny) when the user must choose. Suggested option sets
(the engine only offers the ones that make sense for the incident):

| Incident | Options |
| --- | --- |
| Timeout, large context | Compact context and retry on the same key; Try the next key; Switch to `<next route>` (shows cost and data handling); Wait 2 minutes and retry; Stop |
| Rate limit or quota, other keys available | Use the next key; Wait `<retry_after>`; Stop |
| All keys on this route cooling or exhausted | Switch to `<fallback route>` once; Switch for this session; Wait and retry; Stop |
| Failure after tools ran (code or multi-step) | Resume on the next key; Hand the rest to `<other agent>`; Keep partial work and stop |
| Auth failure, no other key | Open instructions to replace the key; Switch to `<fallback route>` once; Stop |
| Cost: next route is more expensive | Switch once; Stay and wait; Stop |

Each card shows, in plain language: what failed, the context size, what was tried, and what each
option will do, including any change in cost and data handling.

**Remembering a choice.** Each card may offer: *this once*, *for this session*, or *always for this
case* (always writes a narrow rule to `~/.freeda/rotation_rules.json`, for example "tokenharbor free
to tokenharbor paid, same session"). Rules are created only by the owner's click on a card or by the
owner CLI. **Freeda's own tools can never edit the rules file** (no self-escalation). Rules are listed
and revoked with `freeda brain rules`. Every rule creation is audited by id.

**Defaults when no answer comes.** After the broker timeout, take the safe action only: stop retrying
and leave the turn failed with the descriptive message. Never default to a switch that costs money or
changes data handling.

### 4.5 Notifications (L0 and L1)

- One `notice` event per incident, not per retry. Coalesce a burst ("rotated 3 times in the last
  minute, now on ...LI_oWN").
- Show it in the turn fold as a step with a status dot, and in the error block if the turn fails.
- When no surface is watching a long or unattended run, relay a notice through `approval_relay` to the
  phone, if R0 confirms that works with the app closed. Do not spam: a per-hour cap.
- Proactive notices: a key recovered; a provider's usage past 80% of a known limit (only where the
  provider reports it); a pool down to its last healthy key.

### 4.6 Unattended and background work

Background chores (`tier="utility"` summaries, news, song info, scheduled jobs, ambient) **never ask**.
They get L1 within the same provider and model, otherwise L3: fail quietly, log the incident, and show
a single notice the next time the user is present. No background job may open a card.

### 4.7 Data handling

The model registry has no `data_policy`. Add an optional field to `freeda_core/models.py`:
`data_policy`: `no-train | may-train | unknown` (default `unknown`), settable by the owner CLI. The
engine uses it as follows:

- A move to a route with a **weaker or unknown** data policy than the current route is L2 whenever the
  turn's context includes owner-private memory, working notes or code. A card must say so in plain
  words.
- The owner may set a global rule, for example "never send owner-private memory to `may-train` routes",
  which turns that L2 into a hard refusal, not a prompt.
- Free tiers are labelled `unknown` until the owner says otherwise. Do not assume.

### 4.8 Codex and Copilot

- **Codex.** Keep the existing alias rotation unchanged. Before tools ran, rotation within the same
  paid or free class is L1 with a notice. Moving from a paid alias to a free-tier alias, or the reverse,
  is L2 only when the task weight and the user's autonomy setting say it matters. After tools ran:
  return the partial result with `status=quota` and ask (resume on another alias, hand to another
  agent, or stop). Never auto-retry. If the C3 addendum is already built, reuse its status.
- **Copilot.** One account, so there is nothing to rotate. On quota, show the descriptive message and the
  options: wait, hand the task to Codex or OpenCode, or stop. Leave the extension point for future
  accounts.
- **OpenCode and the PyClaw route.** Same ladder, through the shared `rotation.py` engine.

### 4.9 Records

- Incident log `~/.freeda/rotation_log.jsonl`: id, time, category, provider, model, key label, action,
  who decided (`engine` or `user`), outcome. Never keys, prompts or full provider text.
- Audit rows by id and counts only. Redaction applies as everywhere else.
- `freeda brain events [--since ...]` prints the recent incidents in a readable form, with the same
  descriptive messages. `freeda brain health` gains the last incident per key.
- Incidents are not ingested into the archive as conversation content. They may feed the later
  self-development track as signals; do not build that here.

### 4.10 Quota pools and headroom

The engine must reason about **real quota pools**, not chain entries. A chain with four models over
eight keys is eight pools if the provider meters per key (observed for TokenHarbor, where every model
on a key shows the same percentage). A fallback model on an exhausted key adds no headroom.

`freeda_core/quota.py` (new) normalises what R0 finds into one record per pool:

```
QuotaPool
  provider, key_label       key_label is a position or alias, never an email or key
  models                    models that share this pool
  kind                      daily_requests | weekly_percent | monthly_percent | local | unknown
  used, limit               as reported (50-per-day count, or percent)
  remaining                 normalised: requests, percent, or None if unknown
  resets_at                 when it refills, if reported
  as_of                     when the figure was read
  state                     usable | low | exhausted | cooling | unknown
  stale                     true if older than max_staleness_s
```

Rules:

- **Staleness.** A figure older than `max_staleness_s` (default 900) is **stale**. Stale is never
  treated as healthy. Before an L1 or L2 decision, or a preflight (§4.11), re-read stale pools
  (the equivalent of `--fresh`); if the re-read fails, the pool is `unknown`.
- **States.** `exhausted` at 100% or at the request limit; `low` at or above `low_pct` (default 80%)
  or below `low_requests` (default 10 requests); `cooling` when a cooldown is active; `unknown` when
  no figure exists (for example Copilot usage today).
- **Dedupe.** Count pools, not entries, when answering "how much is left".
- **Reset awareness.** A pool that resets soon (for example in under two hours) can be offered as
  "wait until HH:MM" in a card.
- **Headroom for a task.** `headroom(provider-route, task_estimate) -> ok | tight | insufficient |
  unknown`, where the estimate is expected model requests (for a code task: planned tool steps plus a
  margin) and, where the unit is tokens, expected tokens. It is a conservative estimate and says so.
- Pools feed incidents (§4.1): the card for a rate limit or quota error shows remaining pools and
  their reset times in plain words ("2 of 8 TokenHarbor keys have quota left; key 4 resets in 2 h").

### 4.11 Preflight headroom gate

A deterministic check before long work, and a periodic check during it, so the user is never left
discovering a dead route through a 600 s timeout.

- **When.** Before a `code_task`, a multi-step plan or an autonomous job starts; at each phase
  boundary of a long task; after any incident; and every `preflight.interval_s` (default 1800) on a
  long-running turn. Not before every chat message.
- **Check.** For the tier the work will use: re-read stale pools (§4.10), then compute headroom for the
  task estimate. Also check context size against the window and the compaction cap
  (`FREEDA_COMPACT_ABS_TOKENS`), since a large context on a slow shared route was a likely cause of
  the observed stalls.
- **Outcomes.**
  - `ok`: proceed silently.
  - `tight`: proceed and show a one-line notice ("about 40 requests left on this route today").
  - `insufficient` or `unknown` with a long task: **stop before starting** and ask with a card. Options
    include: use a named route with enough headroom (with cost and data handling shown), wait until the
    reset, split the task, compact first, or proceed anyway once.
  - During a task: finish the current safe unit, never abandon mid-edit, then stop and ask. The
    existing after-tools rule applies: no blind retry.
- **Unattended jobs** never ask. An `insufficient` or `unknown` preflight defers the job to the next
  window and leaves one notice for when the user returns.
- The gate reads pools; it never changes keys, chains or config.

## 5. Configuration

Flag `FREEDA_ROTATION_ASK` (default `0`). In `freeda_tools.json` (override `~/.freeda/tools.json`),
a `rotation` block:

```json
"rotation": {
  "enabled": false,
  "autonomy": "balanced",
  "max_auto_per_turn": 3,
  "max_auto_per_hour": 8,
  "cost_factor": 1.5,
  "timeout_retry_before_rotate": 1,
  "notify": {"coalesce_s": 60, "relay_to_phone": true, "relay_per_hour": 6},
  "card_default_on_timeout": "stop",
  "quota": {"max_staleness_s": 900, "low_pct": 80, "low_requests": 10},
  "preflight": {"enabled": true, "interval_s": 1800, "min_task_steps": 5}
}
```

With the flag off, behaviour matches today. The one exception allowed ungated is **R1** (better
messages with the original first line preserved).

## 6. Phases

Each phase ships alone, keeps the baselines green, and is described in a decision record.

### R1: structured incidents and descriptive messages (no behaviour change)

- `freeda_core/provider_errors.py`: `ProviderIncident`, message templates, key masking, redaction.
- Extend the classifier with the categories R0 found missing, including the three timeout kinds.
- Capture timing (request start, first token, last event) and the request's context size at the
  failure site.
- Emit a `notice` for a handled incident, and use the new text in error blocks, keeping the first
  line unchanged.
- Tests: templates per category; key values never appear in any output (assert with a planted fake
  key); provider text is truncated and quoted; the first line is unchanged for every existing error;
  the three timeouts are told apart from fake timing data.

### R2: policy engine and safe automation (L0, L1, L3)

- `freeda_core/rotation.py`: the ladder, the limits, the counters, the incident log.
- Treat provider request timeouts as rotate-eligible after `timeout_retry_before_rotate` attempts,
  within the same provider and model (L1) and only before tools ran.
- `freeda_core/quota.py`: `QuotaPool`, normalisation per provider, staleness, dedupe by pool, `headroom()`.
  Use it to pick the next key (prefer the usable pool with the most remaining) and to refuse an L1
  switch onto an exhausted, cooling or unknown pool.
- L3 messages with next steps; no cards yet.
- Tests: a fake provider drives each category; L1 only when provider, model, data policy and cost are
  unchanged; counters stop automatic switching at the limits; fallback models on an exhausted key are not counted as headroom; a stale figure is re-read before use and treated as unknown if the re-read fails; the unattended path never opens a
  card; a switch after tools ran is never automatic.

### R3: asking through `approvals.py` (L2)

- Cards with option sets, `kind="rotation"`, the remember-choice scopes, and the rules file with its
  CLI (`freeda brain rules`).
- "Compact context and retry" option using the existing compaction.
- The `data_policy` field and the cost-factor and data-policy gates.
- The preflight gate (§4.11) with its card: a long task that would start on an insufficient or unknown route
  stops before it begins and asks.
- Tests: a model or provider change always asks (unless a matching rule exists); a paid to free move
  asks when the context holds private memory; typed text never answers a card; no UI denies and the
  turn ends with the descriptive message; the broker timeout takes the safe default; a rule created by
  a click is honoured, listed and revocable; Freeda's tools cannot write the rules file; unanswered
  cards never run a costly default; a long task on an exhausted pool never starts silently; an unattended
  job with an insufficient preflight defers and never opens a card.

### R4: tools, code backends and Codex/Copilot

- After-tools failures return a partial state and ask. Codex alias rotation goes through the engine
  while keeping its own cooldown logic. Copilot gets the descriptive quota message and options.
- Tests with the C1 fakes: Codex quota before tools rotates and notifies; after tools it returns
  `status=quota` and asks; Copilot quota offers a hand-off; no automatic retry after edits.

### R5: health, proactive notices and history

- `freeda brain events`, last incident in `freeda brain health`, recovery notices, the low-quota notice
  (from `QuotaPool.state == low`, reset times included), the periodic preflight during long turns, the
  phone relay with a per-hour cap.
- Tests: coalescing, rate caps, relay disabled when no surface is available.

### R6: tuning

- Review real incidents from the log. Adjust the templates, the option sets and the thresholds.
  Consider an eval that replays recorded incidents (scrubbed) through the engine and checks the chosen
  level.

## 7. Acceptance summary

- Flag off: identical behaviour (R1 messages excepted, with the first line unchanged) and unchanged
  baselines.
- Every handled incident produces one specific, plain message that names the route, the failure kind,
  what was tried and what happens next. A timeout always says which kind and the context size.
- A model, provider, cost or data-handling change never happens without the user's answer or a rule the
  user created.
- After tools ran, nothing retries blindly.
- Keys, prompts and raw provider text never appear in messages, cards, logs, audit rows or `meta`.
- Unattended work never blocks on a question, and never switches to something costlier or weaker.
- A long task never starts on a route whose real quota pools are exhausted, stale or unknown without telling the user first.
- Headroom is computed per quota pool, so fallback models on an exhausted key are not mistaken for capacity.
- A card with no answer ends safely; the user always gets a clear message and options.
- Freeda's tools cannot edit rotation rules or provider settings.

## 8. Risks

| Risk | Mitigation |
| --- | --- |
| Alert fatigue from too many cards | Coalescing, per-turn and per-hour limits, `balanced` default, remembered choices |
| An error message tries to instruct the model | The engine is deterministic; provider text is quoted, truncated and never fed to a model |
| Rotation hides a real outage | Incident log, repeated-incident ask, `freeda brain events` |
| Silent weaker data handling | `data_policy`, L2 for weaker or unknown, optional hard refusal |
| Blind retry duplicates edits | After-tools rule, partial state, ask |
| Wrong default on timeout | The safe default is always stop, never a costly switch |
| Two processes (bridge, desktop) disagree on cooldowns | R0 question 4; if shared state is not already atomic, use the same atomic write helper the snapshot work used |
| Stale or wrong usage figures lead to a bad decision | Staleness limit and forced re-read, `unknown` is never healthy, conservative estimates, the card says how fresh the number is |
| Provider behaviour at 100% is unknown (error, throttle or hang) | R0 question 9; until known, treat 100% as unusable and prefer other pools |
| Several free accounts may breach provider terms and a ban could remove many keys at once | Owner decision; the plan never creates or edits keys, and counts pools honestly so it does not hide how little capacity is real |
| Changed error text breaks tests or parsers | First line of every existing error stays unchanged; test it |

## 9. Working agreements

- Use `.venv/bin/python`. Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- Decisions go in `docs/decisions/` using its template; number from the highest existing.
- After committing code the bridge loads, run `.venv/bin/python mobile_bridge.py --restart` and verify
  with `bridge.info` (`startedAt`/`uptime`; the PID does not change). Also restart the desktop workspace
  process and verify it; queue the restart if it would cut a streaming turn.
- Leave the pre-existing untracked files alone (`freeda-cli/build/`, `scripts/probe_models.py`,
  `probe_models.json`). `probe_models.json` has account emails and key prefixes: never commit it, and
  add it to `.gitignore`.
- Another process may edit the same files while you work (it happened in C2). Check `git status` and
  recent changes before large edits, and say in the report if you saw concurrent edits.

## 10. Report format for every phase

1. Files changed. 2. Test counts versus the recorded baseline. 3. Any behaviour difference with
`FREEDA_ROTATION_ASK=0`. 4. Anything marked UNKNOWN and what you checked. 5. A sample of the new
messages and one card, with keys shown only as aliases. 6. The commit and the restart verification.
