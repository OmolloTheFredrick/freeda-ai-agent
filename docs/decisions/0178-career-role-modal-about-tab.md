# 0178: a role modal for Home, with a deterministic About tab (CA8.1)

- Date: 2026-12-09
- Status: confirmed
- Source: owner request for a role workspace; `workspace._career_html`, `WorkspaceApi.career_role_detail`, `workspace_home.html`, `workspace_improvements.html`; commit `14d56a5`

## Question
The "+ About This Role" expander was a small inline block. Should role detail
open in a modal, and what can CA8.1 show without a model or a browser?

## Finding
- The inline `<details>` had no room for tabs, editable drafts or an apply flow.
- The store holds the deterministic facts: title, company, location, score,
  state, source, `posted_at` and `reasons` (the match/pros). `tailor.read_check`
  holds the draft pass/flag, and `applications/<id>/` holds the files.
- Nothing stores `gaps`, `red_flags`, a salary, a day-in-the-role or learning
  suggestions; those are model work and are not fabricated here. The parent
  (`workspace_improvements.html`) already routes iframe messages to
  `WorkspaceApi`, but only as fire-and-forget actions; a detail reply needs a
  `postMessage` back.

## Consequence
- `WorkspaceApi.career_role_detail(job_id)` returns the About payload only:
  identity, score, state, source, posted, reasons (pros), draft check, tailored
  flag and the file list. No model call, no browser, flag-gated
  (`FREEDA_CAREER`), owner widget.
- `+ About This Role` is now a button (`data-career-role`) opening a modal in
  `workspace_home.html` (tab bar + About tab). The iframe sends
  `{freeda:'career', action:'detail', id, req}`; the host calls
  `career_role_detail` and posts `{freeda:'career_detail', req, data}` back.
- The About tab shows: score/state/tailored, company, location, source, posted,
  "deadline: not stated", link, "Why this matches" (reasons), "Gaps and cons"
  (empty until generated), "Draft check" (pass/flagged), and the files.
- A disabled **Generate insights** placeholder marks the next slice. Owner
  decisions recorded for it: generate only on click; salary is a labelled market
  estimate when the posting is silent; the apply preview runs headless on modal
  open and is cached.
- Tailored/Apply tabs, editable drafts and the form preview are CA8.3/CA8.4.
- Flag-off behaviour is unchanged: the off fragment renders the same empty state
  and the modal is inert (the detail call refuses).

## Evidence
- `tests/test_career_home.py` **14 passed** (10 before; +4: the card buttons,
  the modal shell, the deterministic detail, the host route).
- Full suite (2026-12-09): **1,424 passed, 5 failed** (the same 5 pre-existing).
- `node --check` on the Home inline script: OK.
- Live: 5 cards / 5 About buttons / 0 inline details; the Canonical job returns
  `tailored: true`, check passed, files `cv.md`, `cover.md`, `job.json`.