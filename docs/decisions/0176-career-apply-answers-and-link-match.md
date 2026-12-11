# 0176: the apply flow drafts the form's own answers; links match by kind

- Date: 2026-12-08
- Status: confirmed
- Source: second live apply attempt (Canonical "Senior Web Engineer"); `career_browser.start`, `freeda_core.career.answers`; commits `bb300e4`, `1984c9d`

## Question
The apply form's own free-text questions were left blank, and a LinkedIn-only
profile was pasted into both the GitHub and Website fields. Should apply draft
answers, and how should a link field pick its link?

## Finding
- `plan_fill` fills only values matched from `profile.json`, the tailored
  documents and card #1; a form question has no approved value, so it was listed
  blank and filled with nothing. The career contact block was also empty, so the
  first attempt prefilled nothing (that is data, seeded from the master CV).
- The Canonical form is a custom React form. Its visible questions are either
  plain text/textarea inputs or custom **comboboxes** (`role=combobox`,
  `aria-haspopup`, tag `<input type=text>`); the twelve "required" flags sit on
  hidden `field-N` companion inputs. So "required" was the wrong selector, and
  the visible question text lives in a plain `<label for>`, not `aria-label`.
- `_match_value` sent every `website`/`github` field to `_first_link(values)`
  with no filter, so the first link (LinkedIn) was typed into both. Separately,
  a combobox question whose label contained "…international locations" matched
  the location branch, which is why a demographic/relocation dropdown picked up
  the city.

## Consequence
- New `freeda_core/career/answers.py`: after the snapshot, `start` drafts the
  still-blank **plain-text** questions from `cv.md` in one `main`-tier call
  (`use_tools=False`, `ephemeral=True`). It is reorder/rephrase only; every
  answer goes through `tailor.check`, and a flagged or empty answer is dropped.
  `is_sensitive` refuses eligibility, salary, visa/sponsorship, demographic,
  legal, national-id and referral questions; a question with no readable text or
  a short/link-like label is skipped, never guessed.
- The drafted answers are filled, written to `applications/<job_id>/answers.json`
  (0600), and listed on card #2. Card #2's **Leave open for me** is the edit
  path: the tab stays open with the answers filled so the owner can change any
  of them by hand before submitting. Inline editing on the card is not built.
- `_field_entry` now prefers the page's `<label for>` text and marks a custom
  combobox as type `combobox`, so `plan_fill` leaves dropdowns blank
  ("a dropdown the owner picks by hand") instead of filling the wrong value.
- `_match_value` matches `github` to a GitHub link, `linkedin` to a LinkedIn
  link, and `website`/`portfolio`/`homepage` to the first non-social link
  (`SOCIAL_LINKS`); `country`/`nationality` match only an exact short label or a
  `country`-like id, so an essay that mentions "country" is not the country
  field. No matching link means blank, never the wrong link.
- Flag-off behaviour is unchanged: drafting runs only inside
  `career_browser.start`, behind `FREEDA_CAREER_APPLY` (default off). The draft
  call is injectable, so tests never touch a model or Playwright.

## Live pre-check (2026-12-08, headless, read-only)
Against the real Greenhouse posting the plan now fills **6** fields (first/last
name, email, phone, résumé, LinkedIn) — GitHub and Website stay blank with no
GitHub link, and nothing picks up the location. It selects **5** free-text
questions to draft (open-source experience, JS/TS/SCSS, degree result, grading
rationale, high-school rationale) and leaves **17** dropdowns for the owner.
The twelve "required" flags are the hidden companions of those dropdowns, so
they cannot be auto-filled by a text action.

## Evidence
- `tests/test_career_apply.py` **30 passed** (19 before; +11: link kinds, blank
  when LinkedIn-only, country, an essay that mentions country, a dropdown left
  alone, a drafted answer, sensitive skip, flagged-answer drop, the checked
  draft call, question selection, label preference).
- Career suite `pytest -k career`: **110 passed**.
- Full suite (2026-12-08): **1,416 passed, 5 failed** (the same 5 pre-existing;
  the growth is the new apply tests).