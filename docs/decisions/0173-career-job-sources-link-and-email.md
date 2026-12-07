# 0173: career job sources — a pasted link and the email inbox

- Date: 2026-12-07
- Status: confirmed
- Source: CA6 UI follow-up; `gmail_client`, `exa_tool`, `freeda_core.career.{link,inbox}`

## Question
How should the career agent take job leads from a URL the owner pastes, and from
the owner's job-alert email, without a second storage path or guessed fields?

## Finding
- The pipeline already stores postings via `store.upsert` and scores them on the
  `utility` tier; `search.fence` accepts a `snippet`, though today's scoring uses
  only title/company/location (`daily._score_blocking`).
- A posting page gives a title, and for Greenhouse the company sits in `<title>`
  ("… at Canonical_managed_posts") with the location in `og:description`. Plain
  HTTP works; the Exa fetch tool (`exa_fetch`) is the fallback for bot walls.
- The inbox is dominated by LinkedIn job alerts (`jobalerts-noreply@…`) whose
  links are `linkedin.com/jobs/view/…`; a few ATS mails (Lever, SmartRecruiters)
  link to applyable boards. A naive Gmail query also matches LinkedIn
  *notifications*, so both the query and the link path must be narrowed.

## Consequence
- New tool actions `career_jobs add_link(url)` and `from_email(n)`; new modules
  `freeda_core/career/link.py` and `inbox.py`; the Home career-pipeline widget
  gains a "paste a job link" field (same postMessage path as shortlist/dismiss).
- Fetch is plain HTTP with an Exa fallback; scoring passes the fetched snippet so
  the model sees the description. Company is tidied from the board token
  (`Canonical_managed_posts` → `Canonical`); missing fields stay empty.
- LinkedIn links are stored for scoring but remain **manual-apply** (the CA5 ATS
  exclusion). Verified live: the Canonical Greenhouse link scored 72 (`briefed`);
  the inbox produced 19 leads. Tests: `tests/test_career_link.py`,
  `tests/test_career_inbox.py`; commit `6ec0ed6`.