# 0175: tailoring reads the stored description; the check ignores generic words

- Date: 2026-12-08
- Status: confirmed
- Source: first live tailor run (Canonical, shortlisted); `freeda_core.career.tailor`

## Question
The first live tailor run flagged a clean draft — why, and should tailoring see
the actual posting text?

## Finding
- `draft_documents` built the posting from title/company/location only, so a
  7,101-char stored description never reached the model; the draft targeted the
  role title, not the posting.
- The deterministic check flagged `Hiring` (the salutation "Dear … Hiring Team")
  and `Canonical's` (a possessive of an allowed word) — generic cover-letter
  words, not invented facts. `Women's` is genuinely in the CV, but its stem was
  not a token, so a possessive-only match was another false positive.

## Consequence
- `build_messages` passes the stored description into the fence (body up to
  `MAX_POSTING_CHARS`); `draft_documents` copies `job["description"]` to
  `snippet`, so the draft targets the posting.
- `STOPWORDS` gains generic recruiting/salutation words (`hiring`, `recruiter`,
  `manager`, …); `candidate()` strips a possessive `'s` and accepts either the
  possessive or the stem when the CV carries that token.
- Test isolation: `FREEDA_CAREER_EMAIL` is pinned off in the daily tests (and in
  `conftest`) so a module importing `.env` with `override=True` cannot make the
  suite reach Gmail.
- Verified live: the Canonical "Senior Web Engineer" draft now passes (0 flags)
  and the job is marked `tailored` (`tailor.passed` true). Tests:
  `tests/test_career_tailor.py` (14); commit `8fe03cb`.