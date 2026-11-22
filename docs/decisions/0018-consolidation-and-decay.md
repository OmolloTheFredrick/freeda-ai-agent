# 0018: Task-end consolidation proposes, and decay never deletes

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §6 M5; tiers doc §6

## Question
What happens to the working notebook when a task ends, and what does an idle
pass do to memory that is no longer useful?

## Finding
W5 asks for one summary at `working_done`, one batch of proposals (no per-item
nagging), one `event` memory carrying a segment pointer, and archiving plus
clearing the notebook — with **no silent long-term writes**. Two constraints
shape it:

- **Consolidation must not guess contradictions.** A correction ("no, it is
  18800") is the owner's own turn, and M4's extractor already supersedes the
  item retrieval showed. Consolidation only sees notebook items, so treating
  "shares terms but reads differently" as a contradiction would supersede
  unrelated findings. Supersession therefore stays in M4.
- **Decay must not silently delete or rewrite meaning.** The tiers doc says
  near-duplicate items are merged "after a diff for owner-written items", i.e.
  the owner sees the diff. Auto-merging in a background pass would be a silent
  data loss, so this phase only *detects* the pairs.

## Decision
- New `freeda_core/consolidate.py`.
- `consolidate(principal, session, *, summary, segment, ...)` promotes pinned
  Decisions/Constraints, done Open items (as findings) and Findings/Refs. A
  near-duplicate of an active item of the same kind bumps that item's salience
  and adds a `consolidated:<source>` source; anything else is written with
  `explicit=False`, so it lands as a **proposed** inbox item and never enters
  recall on its own. It writes exactly one `event` memory (note
  `segment:<file>` when a segment is known) and then archives and clears the
  working file. Empty notebooks and `FREEDA_MEMORY=off` are no-ops.
- `WorkingDoneTool` calls consolidation best-effort after archiving and prints
  the proposals once, with a pointer to `memory_inbox_list`/`_resolve`. A
  failure is logged and never breaks the tool.
- `decay(principal, *, now, dry_run)` runs the idle pass: salience decay for
  items unused 180 days, `stale` for active items below salience 0.3 unused
  180 days, expiry of `date:`-triggered intents, and a count of active
  near-duplicate pairs per kind. `dry_run` reports the same counts and writes
  nothing. The owner-gated merge of those pairs is deferred.
- `python -m freeda_core.consolidate` exposes `consolidate --session`,
  `decay` and `dry-run`.

## Consequence
M5 satisfies W5: one summary, one batch of proposals, one event with a
pointer, archive + clear, and no silent active write. Tests:
`tests/test_consolidate.py` (9, including the decay pass); the M5 rows were
added to `scripts/eval_memory.py`.