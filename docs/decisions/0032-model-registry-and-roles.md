# 0032: Model registry and roles

- Date: 2026-11-24
- Status: accepted
- Source: Phase 7 review ("model registry and utility role", a new workstream)

## Question

Phase 7 left the snapshot summariser injectable but unwired, and named a
follow-up: "wire a cheap utility model into snapshot generation". A single
injected model would have been a one-off. What is the right shape for choosing
*which* model does background work, so the snapshot, the compaction summaries
and any future model-backed extractor agree, and a large-window model does not
let context grow unbounded before it rotates?

## Finding

- Windows live in `context_utils.py` (`CONTEXT_WINDOWS`, `get_context_window`),
  prices in `cost.py` (`budget.prices`), chains in `brains.py`
  (`chain`, `TIER_NAMES`). No single place answers window + endpoint + tools +
  vision + cost + speed per model.
- A model that a provider's `/models` list advertises may need a different
  endpoint than the one every client here speaks (`/chat/completions`). The Luna
  family (`gpt-6-luna`, `gpt-5.6-luna`, and their `-fast` variants) is the
  concrete case the owner named: "Luna models are needed", and the Responses API
  adapter is the piece that is missing.
- Compaction sized itself purely as a percentage of the window, so a 1M-token
  model compacted at ~700k tokens (70% of 1,048,576). The owner asked for an
  absolute cap so this stays bounded.
- Fact extraction is **rule-based today** (`freeda_core/extract.py` makes no
  model call), so "point extraction at utility" cannot mean a live model call
  yet.

## Consequence

- New `freeda_core/models.py`: a `Model` record (`id`, `provider`, `endpoint`,
  `tools`, `vision`, `cost_in`/`cost_out` USD per Mtok, `speed`, `window`,
  `available`, `note`), a small curated `MODELS` catalog, and the roles
  `main`, `fast`, `deep`, `utility`, `vision`, `code`. A role resolves through
  `brains.chain` (so tiers keep inheriting), and `pick(role)` returns the first
  candidate that is actually usable — its endpoint must have a wired adapter, so
  a model whose endpoint is not implemented is **skipped**, not mis-called.
- Windows stay authoritative in `context_utils`; `models.window` defers to it and
  only uses the catalog's own number when `context_utils` does not know the
  model. `compaction._window` now goes through `models.window`.
- The `utility` role is wired into the summariser everywhere:
  `compaction._default_summariser` prefers `models.utility_summariser()`
  (`FREEDA_COMPACT_MODEL` still overrides), and the snapshot tools pass
  `snapshot.default_summariser()`. Extraction records the intent as
  `extract.EXTRACTION_ROLE = "utility"` with `extract.extraction_model()`; it
  stays rule-based and the binding is honest about that.
- `compaction.should_compact` and `note_context` gain an absolute ceiling
  (`FREEDA_COMPACT_ABS_TOKENS`, default 120,000; `0` disables), so a huge window
  compacts on live size, not on a percentage that is reached far too late.
- **Deferred, recorded here:** the Responses API adapter. The Luna models are
  registered with `endpoint="responses"` and `available=False`, so pointing a
  role at one degrades to the next candidate until the adapter is written. The
  owner's evidence (`scripts/probe_models.py`, untracked) shows the chat path
  answers for `gpt-6-luna`; flipping a Luna entry to `endpoint="chat"` is a
  one-line change when the owner wants that path before the adapter lands.
