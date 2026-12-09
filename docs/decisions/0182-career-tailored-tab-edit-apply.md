# 0182: edit job-local drafts, re-check and Apply from the role modal (CA8.3)

- Date: 2026-12-09
- Status: confirmed
- Source: owner decisions + request; `freeda_core/career/tailor.py`, `WorkspaceApi`, role modal; commit `10b8c28`

## Question
How does the role modal let the owner edit the tailored CV/cover, re-check them,
and apply — without touching the master CV?

## Finding
- `tailor` could read the drafts (`read_draft`, `read_check`) but had **no
  writer** for them; only the master CV (`profile.write_cv`) was writable.
- The owner's rule: edits stay **per-job**, the master CV is untouched, and an
  edited draft must **pass the fact check before Apply**.

## Consequence
- `tailor.write_draft(job_id, name, text)` writes one job-local draft
  (`cv.md`/`cover.md` only, non-empty, 0600) under `applications/<job_id>/`; the
  master CV is never touched.
- `tailor.recheck(job_id)` re-runs the deterministic check on the stored drafts,
  rewrites `check.json`, and updates state: a pass marks the job `tailored`; a
  fail on a previously tailored job drops it back to `shortlisted`, so
  `career_apply` refuses until it passes again.
- `WorkspaceApi.career_save_drafts(job_id, cv, cover)` writes the non-empty
  drafts and re-checks once, returning the refreshed role detail.
- `WorkspaceApi.career_apply_start(job_id)` launches the existing
  `career_browser.start` two-card flow in a background thread (so the bridge call
  returns at once) and requires `FREEDA_CAREER_APPLY`. The approval cards reach
  the workspace window through the broker; the outcome lands in `fill.json`.
- The modal gains a **Tailored** tab (shown once the job is tailored): editable
  CV and cover, **Save & re-check**, and **Apply** (enabled only when the check
  passed). The editors are built with `createElement`, so the static Home page
  keeps no `<textarea>` and stays display-only. Save/Apply/generate replies
  return before the `home_html` re-render, so the modal stays open (0180).
- Flag-off behaviour is unchanged: the methods refuse without `FREEDA_CAREER`
  (and Apply needs `FREEDA_CAREER_APPLY`).

## Evidence
- `tests/test_career_tailor.py` **+3** (write stays job-local; recheck keeps
  `tailored`; a flagged edit drops it to `shortlisted`; unknown name refused);
  `tests/test_career_home.py` **+4** (drafts in the detail, save keeps tailored,
  a bad edit flags and refuses, Apply gates then starts a fake-started thread —
  no browser).
- Full suite (2026-12-09): **1,441 passed, 5 failed** (the same 5 pre-existing).
  `node --check` on the Home script OK; the static Home has no `<textarea>`.
- Live: the Canonical detail carries both `cv.md` and `cover.md`.

## Open item
- A **"Tailor this role"** button for a not-yet-tailored role (run
  `career_tailor draft` from the modal) is **not** built; for now the owner runs
  it from chat. Tracked in `IMPLEMENTATION_PLAN.md` CA8.