# 0183: headless form preview, owner overrides, and apply (CA8.4)

- Date: 2026-12-09
- Status: confirmed
- Source: owner request; `career_browser.preview`, `_apply_overrides`, `WorkspaceApi`; commit `ae3ed03`

## Question
How can the role modal show the application form's fields for review/editing,
and make the owner's edits the values that are actually typed?

## Finding
- `career_browser.start` computed its own plan at apply time; there was no way to
  inspect the form or correct a value before the flow ran.
- The owner approved a **headless** preview (no window, cached) and wants user
  edits to win.

## Consequence
- `career_browser.preview(job_id, *, opener=None, refresh=False)` opens a
  **throwaway headless** context (temp profile, so it never locks the owner's
  persistent browser), snapshots the fields, plans the fill from the profile and
  tailored files, and caches `applications/<id>/form.json` (0600). It never
  fills or submits. LinkedIn/Indeed return `manual: true` and are not opened.
- `_apply_overrides(plan, fields, overrides)` lets a typed value replace the plan
  for exactly that field; unknown fields, empty values, files, passwords, hidden
  inputs and dropdowns are ignored.
- `start(job_id, ..., overrides=None)` applies the overrides after planning, so
  the owner's edits are what gets typed; the two approval cards still gate open
  and submit.
- `WorkspaceApi.career_preview_form(job_id, refresh)` returns the refreshed role
  detail with the cached `form`; `career_role_detail` also carries any cached
  form so opening the tab shows it. `career_apply_start(job_id, overrides)` takes
  the edited values (a dict or JSON string) and passes them into the background
  flow.
- The role modal gains a **Form** tab (shown for tailored roles): **Preview
  form** / **Refresh form**, an editable input per field, and **Run
  application**. Replies keep the modal open (the 0180 rule). Editable fields are
  `<input>`, not a textarea, so the static Home stays display-only as its test
  requires.
- **Deviation:** the preview runs on the **Preview form** click, not
  automatically on modal open as the earlier decision 3 allowed. This keeps the
  live headless step explicit; switching to auto-on-open is a small change.

## Evidence
- `tests/test_career_form.py` **5 passed** (snapshot+plan+cache 0600, cache reuse
  without a browser, refresh, failure result, LinkedIn refused);
  `tests/test_career_apply.py` **+2** (`_apply_overrides`, start types an
  override); `tests/test_career_home.py` **+1** (preview returns the detail) and
  the apply-start fake accepts `overrides`.
- Full suite (2026-12-09): **1,449 passed, 5 failed** (the same 5 pre-existing).
  `node --check` on the Home script OK; the static Home has no `<textarea>`.
- Live (headless, read-only, cached): the Canonical form snapshots **42 fields**,
  plans **6 fills** (name, email, phone, résumé, LinkedIn), **12 blank**,
  **24 skipped**, and writes `form.json`.

## Open items
- Multi-page forms (the wrapper has no next/previous step yet).
- Model-drafted suggestions for the blank free-text fields (a click-gated call).
- Auto-running the preview on modal open, if desired.