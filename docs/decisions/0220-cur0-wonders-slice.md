# 0220: CUR0 — the first curiosity slice (proposal-only wonders)

- Date: 2026-12-17
- Status: confirmed (proposed slice; owner: "do both")
- Source: the owner asked to scope the smallest next self-development slice after
  decision 0219.

## Question

What is the smallest useful first step toward the self-research engine, and how is
it gated so today's behaviour is unchanged?

## Finding

- The plan puts curiosity inside **S5** (`curiosity.py`: wonders, gap detection,
  prioritisation, budgets; `FREEDA_SELF_DEVELOPMENT_PLAN.md` §11.1 and §17), which
  depends on S0 (scheduler) and S3. S0 is not built.
- The gap *signals* already exist cheaply, so a first slice needs no model, network
  or new store of truth:
  - open goals/tasks — `freeda_core/tasks.py` (decision 0157);
  - unresolved reflection open items — `reflection.read()` (decision 0027).
- A wonder is a proposal, so it fits the "jobs propose; they do not ask" invariant
  and needs no approval card and no research run.

## Consequence — the scoped slice (CUR0)

- **`freeda_core/wonders.py`** — a per-principal store at
  `<principal>/wonders.json` (0600, stdlib only), owner-only: `add`, `list` (ranked),
  `park`, and `generate` (deterministic gap detection). A wonder is
  `{id, question, why, source, kind, priority, status, created, updated}`; `kind` is
  `unknown|uncertain|contradictory|incomplete` (§11.1), `status`
  `open|parked|done`. `generate` dedupes by a normalised question, so a second pass
  does not duplicate.
- **`wonders_tools.py`** — `wonder_add`, `wonder_list`, `wonder_park` (owner-only,
  side-effect policy class); registered in `agent.py` only when the flag is on.
- **Gap sources for CUR0 (proposal-only):** open tasks/goals
  (`tasks.items(include_done=False)`) and reflection open items. **No** low-confidence
  capture, watchlist, or model — those wait for later phases.
- **Flag:** `FREEDA_CURIOSITY` (default **off**). Off ⇒ no store read/write, no tool
  registered, byte-for-byte today's behaviour.
- **No scheduler loop in CUR0** (owner-triggered via the tool); a loop waits for S0.
- **Invariants:** proposes only; never writes memory, self, tasks or files outside
  its own store; owner-only; nothing fetched, so no taint; never opens a card.
- **Tests:** add/list/park; ranking; dedupe on a second `generate`; owner-only
  refusal; flag-off leaves the store untouched and registers no tool.
- **Acceptance:** one open goal and one reflection open item each yield a ranked
  wonder; a second `generate` adds none; with the flag off nothing changes.

## Deviations from the plan

- A JSON store rather than the `wonders` table in `archive.db` (§5.2) — simpler,
  tested like `notifications`/`reminders`; migrate later if the plan needs SQL joins.
- Runs ahead of the plan's S0-first order (S0 scheduler is not built).

## Owner decision

- **DI1:** accept CUR0 ahead of S0 (owner-triggered, no loop), or build S0 first and
  keep CUR0 behind it. Default: accept CUR0 now.

Highest decision was 0219.