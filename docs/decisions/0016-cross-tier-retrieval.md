# 0016: One ranked retrieval pass feeds the turn, and intents fire on their trigger

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §4.1 steps 3–4, §6 M3; tiers doc §4.1–4.2

## Question
How do the four tiers combine into the one ``[Relevant memory]`` block, and how
does an intent surface when the user's wording does not match its text?

## Finding
Phase 4 already shipped a pre-turn block (``recall.retrieve_for_turn``) that
searched only the archive and filled a budget. M3 has to add the long-term
store, intents and skills without changing where the block goes (the client
already appends it at the end of the user input, in both the chat path and the
code path through ``_run_opencode.build_prompt``). Two things are not obvious:

- **Intents are prospective memory**: the tiers doc says "any intent whose
  trigger fires (project open, keyword, date due)". A text-only FTS pass never
  finds an intent whose wording differs from the question, so intents must be
  listed separately and gated on their trigger.
- **All-stopword questions** (e.g. "what is due?") produce no useful FTS terms;
  the aimemory rewrite returns the input verbatim, which FTS5 rejects. The store
  must degrade to "no match", never an error.

## Decision
- New `freeda_core/retrieve.py` owns the pass. `candidates()` gathers long-term
  (`mem.search`), intents (all active intents, trigger-gated), episodes
  (summaries first) and skills ("use when" overlap), each tagged with a tier
  weight (`long 1.0`, `intent 0.95`, `episodes 0.7`, `skill 0.6`), and ranks
  with one score `match × recency × usefulness × tier weight`.
- `for_turn()` fills the budget (`FREEDA_MEMORY_BUDGET`, default 0.08, plus a
  200 ms wall-clock ceiling and a 320-char per-line cap so one item cannot blow
  the block), marks tainted items "(tainted, unverified)", counts injected
  long-term items as *shown*, and returns `""` on any failure.
- `recall.retrieve_for_turn` becomes a thin delegate to `retrieve.for_turn`, so
  the Phase 4 call sites and tests do not change.
- `mem._match_expr` returns `None` for an unmatchable query (no terms survive)
  and sanitises the fallback, so FTS5 never sees punctuation.
- `FREEDA_MEMORY=off` disables automatic retrieval entirely (the M2 tools still
  work explicitly).

## Consequence
M3 satisfies E1/E2 (episodes are ranked beside long-term items and keep their
pointers), X4 (the block shrinks to its budget on a small window) and the §12
metric rows (p95 latency under 200 ms; zero over-budget blocks). `scripts/eval_memory.py`
runs these checks offline. Tests: `tests/test_retrieve.py`, plus the isolation
change to the `isolated_transcripts` fixture so retrieval never reads the real
`~/.pyclaw` skill catalog.
