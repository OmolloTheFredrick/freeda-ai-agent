# 0179: the shortlisted-role cards render inside the briefing widget

- Date: 2026-12-09
- Status: confirmed
- Supersedes: 0177 (placement only)
- Source: owner correction; `workspace_home.html`; commit `cccbf12`

## Question
Where should the per-role briefing cards for shortlisted roles live on Home?

## Finding
- 0177 added a **separate** "Shortlisted roles" widget
  (`#career-shortlisted-card`) next to the briefing and pipeline cards.
- The owner meant the cards go **into the career briefing widget** itself; the
  standalone widget was the wrong placement.

## Consequence
- Removed `#career-shortlisted-card`. The `<!--FREEDA_CAREER_CARDS-->` and
  `<!--FREEDA_CAREER_ACTIVE_BADGE-->` placeholders now sit inside
  `#career-briefing-card` in a `#careerShortlisted` block, before its
  Review matches / View pipeline action row. The briefing widget's own content
  (score, count, top role, drawer) is unchanged; Home returns to its previous
  widget set (briefing + pipeline + the other cards).
- `_career_html()` and `career_role_detail()` are unchanged; only the placement
  moved. The cards still appear when a role is shortlisted and keep their
  "+ About This Role" modal button.
- Also recorded for CA8.3: **draft edits stay per-job** (the master CV is never
  modified), and the edited draft **must pass the fact check before Apply**.

## Evidence
- `tests/test_career_home.py` **14 passed**, including that the card block sits
  between `#career-briefing-card` and `#career-pipeline-card` and that no
  `#career-shortlisted-card` remains.
- Live `home_html()`: `briefing < shortlisted < pipeline` is true; 5 cards.
- Full suite (2026-12-09): **1,424 passed, 5 failed** (the same 5 pre-existing).