# 0252: PR integration order and the calendar agenda test clock

- Date: 2026-12-27
- Status: confirmed
- Source: merge validation for PRs #1-#4

## Question

In what order should PRs #1-#4 be integrated without losing newer branch
behaviour, and was the calendar-agenda failure seen during validation a merge
regression?

## Finding

- The dependency order was PR #1 (`feat/repo-structure`, head `dab0882`), then
  PR #2 (`feat/ihsan-persona-controlbook`, head `dc7a166`), then PR #3
  (`feat/turn-lifecycle-plan`, head `e8ea547`), then PR #4
  (`feat/ihsan-controlbook-rev03`, head `b89a4d4`). PRs #3 and #4 were each one
  independent commit on the same older Ihsan controlbook base, so their relative
  order did not change code semantics.
- The GitHub squash commit for PR #1 (`70ddddb`) was tree-identical to the local
  PR #1 integration merge (`eea8da4`): `git diff eea8da4 70ddddb` had zero
  files. Add/add conflicts when merging the updated `origin/main` therefore used
  the integration side, which contained the same restructure plus later PR #2-#4
  changes.
- The one code content conflict in `app/freeda_app/surfaces/workspace-improved.py`
  was whitespace-only at the conflict boundary; the PR #2 side was kept because
  it strictly added the item-panel methods and exports on top of the same
  startup/facade ordering.
- `docs/CHANGELOG.md` conflicts were append-only ledger collisions and were
  resolved as unions, not by dropping entries.
- The calendar failure was pre-existing test time sensitivity, not a merge
  regression. The home calendar intentionally drops ended events
  (`app/freeda_app/surfaces/workspace_homefeed_cal.py`, `_calendar_event_over`
  filter), while the test used today's fixed noon event. After 12:30 local time
  that event is correctly absent. The test now pins the clock to 09:00 before
  creating the noon event (`tests/test_workspace_improved_home.py:234-241`).

## Consequence

- Preserve the integration order PR #1 -> PR #2 -> PR #3 -> PR #4 and the union
  ledger resolutions.
- Keep the calendar test clock deterministic; no runtime calendar behaviour
  changes.
- Validation on the integrated tree on 2026-12-27: full suite 1,865 passed;
  evals 41/41 and 11/11; Ihsan acceptance harness 17/17; phases 0-9 complete;
  Ruff, compileall, file-length check and `git diff --check` clean.
