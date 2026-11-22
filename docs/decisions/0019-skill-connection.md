# 0019: Skills are matched per turn, measured by outcomes, and only proposed

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §6 M6; tiers doc §3.4, §11.5 (P1–P4)

## Question
How do the three memory tiers connect to procedural memory without letting a
failed or guessed recipe become trusted, and without adding a model call before
every turn?

## Finding
The catalog already had draft/active/used flow, an always-loaded index of
`id` + "use when", and an outcome log. Three gaps remained: matching was
all-or-nothing (the index is loaded but nothing points at the right skill for
*this* input), outcomes were written but never read back, and nothing noticed a
procedure being repeated across sessions. Four constraints decide the design:

- **P2 wants a hint, not a recipe.** The turn adds at most two
  `[Skill match: <id>, use when: ...]` lines; the model still calls `skill_read`.
  This keeps the system prompt stable and bounds the cost.
- **P3 forbids silent edits.** Two consecutive failures are a *proposal* to
  revise; the active recipe is never rewritten by a background pass. Approval,
  and therefore any new draft, stays with the owner.
- **P1 forbids auto-activation.** A repeated procedure is a *candidate* with
  evidence pointers; saving it still goes through `skill_add`'s approval card.
- **P4 is a scope rule.** Only the current project's catalog is read, so another
  project's skill can never be offered.

## Decision
- New `freeda_core/skill_match.py` (stdlib only):
  - `match(query, limit=2)` and `lines(query)` compare the input's significant
    words with each active skill's "use when" line and offer at most two.
  - `stats()` / `uses()` read `skill_tools.HISTORY` back into per-skill uses,
    successes, failures, partials and last-used.
  - `failure_proposal(id)` returns a revision proposal when the last two runs
    both failed (with the evidence); `proposals()` lists every such skill.
  - `repeated_procedures(principal, min_repeats=3)` recovers ordered tool calls
    from the archive, keeps runs that recur in three or more sessions, drops
    runs contained in a longer kept run, and returns candidates with the episode
    pointers that evidence each occurrence.
  - `suggest(task)` combines matches, matching drafts and candidates.
- `freeda_core/archive.py` gains `tool_calls(principal)`, the per-session
  ordered tool list (`source='tool:<name>'`) the detector reads.
- `retrieve.candidates` now delegates skill matching to `skill_match.match`, so
  the tier keeps one ranking and never emits more than two skill lines.
- New `skill_connection_tools.py` exposes `skill_suggest(task)` and
  `skill_stats(id?)`. Both are read-only; neither writes the catalog. They are
  registered in `select_tools` and in the `chat`/`plan` gates (`freeda_tools.json`
  and `context.DEFAULT_MODE_TOOL_NAMES`).
- `consolidate.consolidate` now returns `skill_candidates` alongside
  `proposals`; `WorkingDoneTool` lists them once (a batch line, not per-item
  nagging). Candidates are never written as skills.
- `tests/conftest.py` `isolated_transcripts` also redirects
  `skill_tools.HISTORY`, so stats never read the live outcome log.

## Consequence
M6 satisfies P1 (candidate + evidence, approval still required), P2 (≤ 2 match
lines, then `skill_read`), P3 (two failures produce a proposal, the active
recipe is untouched) and P4 (project catalog only). Tests:
`tests/test_skill_match.py` (7) and `tests/test_skill_stats.py` (8). Verified:
`pytest` 261 passed; `eval_memory.py` 27/27; `eval_recall.py` 11/11; phase4
live smoke 8/8; every root harness `FAILURES: none`.