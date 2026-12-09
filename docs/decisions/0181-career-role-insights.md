# 0181: role insights are generated on demand and cached (CA8.2)

- Date: 2026-12-09
- Status: confirmed
- Source: owner request; `freeda_core/career/insights.py`, `WorkspaceApi`, role modal; commit `f1b92c8`

## Question
How are the role modal's salary, "day in the role", gaps, learning and pros/cons
produced, and when?

## Finding
- Nothing stored these; they are advisory analysis of the CV against the posting.
- The owner's decisions: generate **only on click** (quota), and show a
  **labelled market estimate** for salary when the posting is silent.

## Consequence
- New `freeda_core/career/insights.py`: one `utility`-tier call
  (`use_tools=False`, `ephemeral=True`) returns a validated payload — a salary
  `{range, basis}` (basis `stated` only when the posting gives a range, else
  `estimate`), a `day_in_life`, up to six `gaps`, six `learn`, six `pros` and six
  `cons`. The CV is the only source of facts about the candidate and the posting
  is fenced as untrusted. Items are trimmed and de-duplicated; a bad reply is
  `valid: False`, never an exception.
- The payload is cached in `applications/<job_id>/insights.json` (0600) with a
  `source_hash` of the posting + CV and a `generated_at`.
- `WorkspaceApi.career_generate_insights(job_id)` runs the call **only when
  invoked** (the modal's Generate/Regenerate button), writes the cache, and
  returns the refreshed role detail. `career_role_detail` carries any cached
  `insights` so the modal shows them on open. Both are `FREEDA_CAREER`-gated and
  refuse for a missing job.
- The button posts `{freeda:'career', action:'generate', id, req}`; the host
  calls the method and replies with the role detail, **returning before** the
  `home_html` re-render (read-only, so the modal stays open — the 0180 lesson).
- The Salary line is labelled "from the posting" or "market estimate"; empty
  sections are omitted. No separate flag: the click is the gate.

## Evidence
- `tests/test_career_insights.py` **6 passed** (validation, bad reply, salary
  estimate/stated, fencing, cache round-trip 0600, invalid write ignored);
  `tests/test_career_home.py` **18 passed** (cached insights in the detail,
  generate caches + returns, failure path, flag-off, and the host route returning
  before the re-render).
- Full suite (2026-12-09): **1,434 passed, 5 failed** (the same 5 pre-existing).
- `node --check` on the Home script: OK. Live detail returns `insights: null`
  (no cache yet) with no error.
- **UNKNOWN:** the live model output quality was not exercised (no live call —
  route/quota guard); the drafting is verified with a fake client.