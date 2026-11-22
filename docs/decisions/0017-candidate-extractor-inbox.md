# 0017: The M4 candidate extractor runs after each turn; proposals wait in the inbox

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §4.1 step 9, §5, §7, §11.3 L3/L4/X1/X3

## Question
How does the rule-based extractor turn an owner turn into long-term and working
candidates, and how are proposals reviewed without nagging?

## Finding
The tiers doc §4.1 step 9 specifies the signals the extractor must recognise.
Two rules keep it safe:

- **Only the owner's turn is read**, never the assistant's answer or tool output,
  so injected content or a model's paraphrase cannot become memory (X1).
- A **tainted turn** (X1: content from fetched sources) may propose but can
  never commit; every write is `proposed` and flagged, so injected content
  cannot auto-promote.

An **explicit** request ("remember that ...", "don't forget ...") is
`owner_explicit + untainted → active`. A **correction** ("no, I meant ...",
"moved to ...") supersedes the item retrieval showed in the same turn; the new
value is active. A **decision** ("let's use ...") and a **constraint**
("do not ...") land in the working notebook (Decisions/Constraints). An
**off-hand statement** ("I always seem to ...", "my X is Y") is a `proposed`
item for the inbox. A plain **instruction** ("keep replies short") is
owner-explicit and active. All commits are **best-effort, never blocking the
reply**, and are logged.

The inbox is a batch review: `memory_inbox_list` shows every `proposed` item
with its id, kind, tainted flag and what it would supersede; the owner calls
`memory_inbox_resolve(id, accept=true|false, text?)` once per item. Accepting
applies any pending supersede and marks the item `active`; rejecting marks it
`rejected`. The tools are registered in both visibility gates (`chat`/`plan`).

## Decision
- New `freeda_core/extract.py`: `detect(text)` returns the candidate signals;
  `from_turn(principal, *, user_text, session, tainted, recalled, turn_id, ...)`
  applies the write policy and writes to `mem` (or working for decisions/
  constraints). Supersession target is stored in `mem_sources.note` as
  `supersedes:<id>` so acceptance can apply it.
- New `mem` helpers: `proposed(principal)` lists the inbox; `pending_supersede`,
  `accept`, `reject` drive the review.
- New tools in `memory_tier_tools.py`: `memory_inbox_list`,
  `memory_inbox_resolve`.
- `retrieve.last_shown(principal, session)` gives the extractor the items that
  were injected on the previous turn, so a correction can target the one the
  user actually saw (not just the best FTS match).
- `_apply_turn_blocks` in `local_qwen_client.py` preserves the owner's raw
  input before appending the working/memory blocks, so the extractor sees only
  the owner's own words.
- Post-turn hook `_extract_after_turn` runs in `_remember_context` (the existing
  non-blocking point after every persistent turn).
- Policy gate `tainted=True` now blocks **every** tool on a tainted turn; the
  extractor respects it by writing only `proposed` items flagged `tainted=1`.

## Consequence
M4 satisfies L3 (correction supersedes, history kept), L4 (inferred → proposal),
X1 (tainted turn never commits, proposals flagged), X3 (newest owner statement
wins). Tests: `test_extract.py` (16), `test_inbox.py` (6), extend
`test_policy.py` (taint). Verified: pytest 228 passed; harnesses `FAILURES:
none`; `eval_recall.py` 11/11; `eval_memory.py` 24/24; phase4 live smoke 8/8.