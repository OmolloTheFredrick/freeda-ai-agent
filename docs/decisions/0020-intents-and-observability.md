# 0020: Intents fire once, and observability explains rather than guesses

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §6 M7; tiers doc §4.1, §11.6 (L6, X5, X6)

## Question
How does prospective memory (an intent that should surface on its own later) work
without nagging, and how does Freeda answer "why did you say that" from storage
rather than a guess — without a model call and without writing content to a log?

## Finding
Three gaps remained after M6:

- **Intents never fired or retired.** `mem` stored `kind='intent'` items with a
  `trigger`, and `retrieve.candidates` already selected the ones whose trigger
  was due (project/keyword/date), but nothing recorded that one had been shown,
  and nothing distinguished a one-shot reminder from a standing one, so the same
  intent would be injected on every turn forever.
- **`memory_inspect` stopped short.** It returned the item, its sources and its
  event history, but not when it was added or last used, and it printed a source
  as a bare `turn:<id>` instead of the owner's own words and the episode pointer
  the archive already holds.
- **Reads and the other writes were invisible.** Only `forget` left an audit
  record; `remember`, inbox decisions, intents firing and inspections wrote
  nothing, so a change could not be traced from `audit.jsonl`.

## Decision
- `mem.fire_intent(principal, id, *, keep=None, ts=None)` bumps `use_count` and
  `last_used`, writes a `fired` event, and — unless the item was written with
  `repeat=True` or `keep=True` is passed — sets `status='done'`. It returns
  `None` for a non-intent, so it can never retire an ordinary item.
- The store gains a `repeat` column (idempotent `_migrate` for existing
  databases), `done` joins `STATUSES`, and `_row` exposes `repeat`. `done` items
  are outside `DEFAULT_STATUSES`, so a retired intent is never recalled again.
- `retrieve.candidates` tags an intent candidate with `trigger`, `repeat` and a
  `why` string; `for_turn` collects the intents it **actually injected** and
  fires them *after* the block is assembled, so an intent retires only once it
  was shown and stays active when its trigger does not fire.
- `mem._why(item, query)` gives every `mem.search` hit a short reason
  (`kind`, status, trigger, use count, taint, the matched text). `RecallTool`
  appends `[why: ...]` to long-term and episode lines; `recall.session_recall`
  stamps `why` on both its summary and raw-turn results.
- `MemoryInspectTool` now reports added/last-used dates, use/shown counts, the
  intent trigger and whether it repeats, the superseding id, and — for each
  source — the episode pointer and the owner's own words, via the new
  `archive.get_turn(principal, turn_id)`.
- `mem` records audit events `remember`, `inspect`, `inbox_accept`,
  `inbox_reject` and `intent_fired`, passing ids, counts and flags only. Content
  is never written, matching the `forget` rule in `freeda_core/audit.py`.
- `RememberTool` gains a `repeat` argument; its description states that an
  intent needs a trigger and fires once unless `repeat=true`.

## Consequence
M7 satisfies **L6** (inspect shows the item, its source, the owner's words and
the use count), **X5** (an intent fires once in its project, then is `done`,
unless kept) and **X6** (across two compactions the approved decision and the
pinned constraint answer a week later, the rejected proposal stays gone, and the
episode pointer and matching skill are offered). Tests:
`tests/test_intents.py` (6) and `tests/test_observability.py` (10); `eval_memory`
grows to 35 checks covering L6, X5, why-matched search and the audit log.
Verified: `pytest` 277 passed; `eval_memory.py` 35/35; `eval_recall.py` 11/11;
phase4 live smoke 8/8; every offline root harness `FAILURES: none`.
