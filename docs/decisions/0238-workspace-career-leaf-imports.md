# 0238: Workspace career leaf imports

- Date: 2026-12-20
- Status: confirmed
- Source: PR static-check failure and local regression validation

## Question

Why did the PR Python static check fail in `app/freeda_app/surfaces/wsapi_career.py` even though the workspace career tests passed locally?

## Finding

- The extraction of the career surface into `wsapi_career.py` left two runtime dependencies undeclared: `json` was used when reading `form.json` and when parsing a JSON override string, and `Optional` was used in the `_career_action` annotation.
- The local tests passed because they did not exercise a cached `form.json` or a JSON-string override, and `from __future__ import annotations` postponed evaluation of the annotation. Ruff correctly reported the three undefined names as F821 errors.
- The missing imports were restored. Regression tests now cover a cached `form.json` in `career_role_detail` and a JSON override string in `career_apply_start`.
- Verification on 2026-12-20: `tests/test_career_home.py` **25 passed**; exact CI-style command `.venv/bin/python -m ruff check .` passed; full suite **1,842 passed** against the immediately preceding branch state of **1,840 passed**; `eval_memory` **41/41** and `eval_recall` **11/11**.

## Consequence

- Treat the exact CI static command, not only lint of files touched in the current slice, as part of final validation for repository-wide extraction work.
- The career flags and runtime gates are unchanged: `FREEDA_CAREER` and `FREEDA_CAREER_APPLY` remain required for their existing behaviour.
- An already-running workspace process must be restarted by the owner before it uses the fixed module; no restart was performed by the agent.
