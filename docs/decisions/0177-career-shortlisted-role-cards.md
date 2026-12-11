# 0177: a briefing-style card per shortlisted role, with About This Role

- Date: 2026-12-09
- Status: superseded by 0179 (the cards render inside the briefing widget, not a separate one)
- Source: owner request on the Home Career view; `workspace._career_html`, `workspace_home.html`; commit `e1ef460`

## Question
The Home view showed one briefing card (the top match) and the pipeline as plain
rows. Should each shortlisted role get its own briefing-style card, and where
should more detail about a role live?

## Finding
- `_career_html()` filled a single `career-briefing-card` (score ring, "N new
  matches · M shortlisted", top role) and a `career-pipeline-card` of rows with a
  state chip and Shortlist/Dismiss.
- The briefing rows and the pipeline were both driven by `career.store`, and the
  Home re-renders after a career action, so a store-driven card list would pick
  up a role the moment it is shortlisted.
- The briefing card already carries the pieces the owner wants repeated: the
  score ring, the role title and a short state subtext.

## Consequence
- `_career_html()` returns a new `cards` fragment: one briefing-style block per
  job whose state is `shortlisted`, `tailored` or `applied`, ordered by score.
  Each block reproduces the ring (score arc), the title and a state subtext, and
  ends with a collapsed **`+ About This Role`** `<details>` holding what the
  store knows (company, location, source, score reasons, posting link). The
  details are a hook to extend later; nothing is invented for a missing field
  (it shows "—").
- `workspace_home.html` gains a **Shortlisted roles** widget
  (`#career-shortlisted-card`, placeholder `<!--FREEDA_CAREER_CARDS-->`) between
  the briefing and pipeline cards, with a live count badge. A role appears as
  soon as it is shortlisted and keeps its card through tailored/applied.
- Flag-off behaviour is unchanged: the off fragment returns the same muted empty
  message and touches no career file.
- The single top-match briefing card and the pipeline rows are unchanged; this
  is additive.

## Evidence
- `tests/test_career_home.py` **10 passed** (6 before; +4: one card per
  shortlisted+ role with About, shortlisting adds the card, the Home placeholders
  fill, flag-off shows no cards).
- Full suite (2026-12-09): **1,420 passed, 5 failed** (the same 5 pre-existing).
- Live fragment on the real store: **5 cards**, top = the Kopo Kopo 82-match role
  (the card in the request image), each with one `+ About This Role`.