# 0207 — Giant-file splitting is safe only when leaf state access routes through the facade

- **Date:** 2026-12-20
- **Track:** repo robustness (PYTHON_ROBUSTNESS_PLAN R4, file-length rule)
- **Status:** confirmed

## Question

Can a stateful module (shared mutable module globals, giant classes, by-path
loading) be split into facade + leaf modules without changing behaviour, when
the test suite monkeypatches module attributes on the facade?

## Finding

Yes, but only under a strict discipline, and the failures are silent when it is
violated. Evidence from the R4 phase-3 splitting session (commit `be1a586`):

- The suite patches facade names (`mini_orb` window state, `code_backend`'s
  `_sessions_lock`, `brains.chain`). A leaf that binds or rebinds the name
  locally diverges silently: reads see stale values, writes never reach the
  patch. One instance deadlocked the full suite because the leaf used the
  owner's real file lock while the test thought it had patched locking out.
- Every leaf access — reads *and writes* — must go through the facade module
  object (`_facade().NAME`), including same-leaf internal calls to patched
  helper functions.
- Surfaces loaded by path never register in `sys.modules`, so the resolver
  falls back to a globals-backed shim reading the facade module's own dict.
- `_facade().CONST` as a default argument evaluates at import time and
  re-creates the circular-import failure the lazy pattern exists to avoid.
- Regex-based rewriting corrupts string literals: docstring prose, user-facing
  messages and model-prompt f-string text absorbed `_facade().`/`_cb().`
  prefixes in six modules. Repair required an AST/tokenize scan limited to
  string tokens.
- Verifying only extracted-family tests is insufficient: a shadowed `_facade()`
  in `workspace_homefeed` passed every workspace family test but broke every
  home page render — 46 failures, found only by the full suite.

## Consequence

- The extraction checklist in `docs/PYTHON_ROBUSTNESS_PLAN.md` (execution log,
  2026-12-20 phase 3 entry) items 7–15 is mandatory practice for any future
  split: write-through-facade state access, per-leaf resolver helpers, no
  facade constants in default arguments, decorator-preserving delegates,
  string-literal corruption scan, and a full-suite run before committing —
  never family tests alone.
- Future stateful modules should keep mutable state behind accessor functions
  from the start, which makes them trivially splittable.
