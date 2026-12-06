# 0169: Career agent CA5 — the browser, apply and the two-card gate

- Date: 2026-12-07
- Status: accepted
- Source: `docs/CAREER_AGENT_PLAN.md` CA5; owner said "Proceed with CA5 all
  prerequisites approved" (covering owner decision D8: add Playwright + Chromium
  and the dependency manifest)

## Question
How should Freeda open a job application in a real browser, fill only values the
owner approved, and submit only after a second, explicit approval — without ever
letting the model drive the page or guess an answer?

## Finding / choices
- **Playwright, added at CA5 only (D8).** Installed `playwright==1.65.3` (pulling
  `greenlet==3.5.6`) into the venv and pinned both in `requirements.txt`, then ran
  `playwright install chromium`. Nothing existing changed versions. Playwright is
  imported lazily inside `CareerBrowser.open`, so importing the module (and the
  tests) needs no browser and never downloads anything at import time.
- **`career_browser.py` at the repo root**, per plan §3 (beside `exa_tool.py`).
  The narrow wrapper is `CareerBrowser`: `open`, `goto`, `snapshot_fields`,
  `snapshot_buttons`, `fill`, `upload`, `check`, `screenshot`, `submit`, `close`.
  **There is no `evaluate`**, no method takes a selector from the model, and the
  field/button ids the flow fills come only from a snapshot the wrapper took
  itself. Verified live: the wrapper read a real local form, filled it, wrote a
  screenshot and submitted (see below).
- **Allowlist.** `domain_allowed(url, posting_url)` permits only the posting's own
  domain or `ATS_ALLOWLIST` (`greenhouse.io`, `lever.co`, `workable.com`,
  `ashbyhq.com`, `smartrecruiters.com`, `myworkdayjobs.com`), plus http/https.
  `goto` refuses anything else before touching the page. `EXCLUDED_DOMAINS`
  (`linkedin.com`, `indeed.com`) are opened for the owner to finish by hand, never
  filled or submitted (owner decision D5).
- **Two cards, fail closed.** `start()` checks: the flag, the master flag, the
  owner, `state == "tailored"`, `tailor.passed()` (the fabrication check), and an
  **interactive** context (`approvals.BROKER.has_sink()`, the same gate
  `code_task_tools._ask_rerun` uses). Only then does card #1 ask, and the browser
  opens only after card #1 is approved. **Card #2 shows the filled values and the
  screenshot path, and submit happens only when card #2 is approved with the
  approve button or the `submit` option; the `leave` option and any denial leave
  the tab open.** This is the plan's `option == "submit"` gate, with the approve
  button (labelled "Submit application") counting as submit; a plain denial never
  submits.
- **Approved values only.** `plan_fill(fields, values, files)` matches a field to a
  value from `profile.json` contact fields, the tailored
  `applications/<job_id>/{cv,cover}.md`, and the answers the owner typed into card
  #1. A field with no match is skipped; a required one is listed under `blank` on
  card #2. **Password inputs are never filled.** Eligibility, salary, visa,
  demographic and legal questions have no source and are left blank — never
  guessed. `profile.json` therefore gained a `contact` object (`name`, `email`,
  `phone`, `location`, `links`), set through the existing `career_profile
  set_prefs` merge.
- **Live check (one, headless).** The real `CareerBrowser` served a static form
  from a temp dir and drove it end to end: it snapshotted the fields, matched
  `first_name`/`last_name`/`email`/`phone`/`resume`, left the unmatched visa
  question blank, wrote `apply-before-submit.png` (21 KB), found the submit button
  by its visible label and submitted (the page navigated with the values). Two
  honest findings came out of it and are fixed: field matching must treat `_`/`-`
  as spaces (real forms expose `name="first_name"`, not `"First name"`), and a
  `<button type="submit">`'s visible text is its label. It also confirmed the
  page's own HTML validation blocks a submit when a required field is blank — the
  safe outcome; the tab stays open for the owner.
- **State and record.** A submit sets `state=applied` and writes
  `applications/<job_id>/fill.json` (filled values, blanks, screenshot names,
  status). A tab left open is kept in a process-local registry so `career_apply
  cancel` can close it; `status` reads `fill.json`. Owner-only, and the
  `career_apply` tool is registered only when both `FREEDA_CAREER` and
  `FREEDA_CAREER_APPLY` are on; it is side-effect classed, so it is kept out of
  `research`/`review` and out of `chat`.

## Consequence
- New: `career_browser.py` (the wrapper and the `start`/`cancel`/`status` flow),
  the `career_apply` tool in `career_tools.py`, and `tests/test_career_apply.py`
  (19).
- Changed: `freeda_core/career/profile.py` (the `contact` object and accessors),
  `agent.py` (registers the tool behind both flags), `freeda_tools.json`
  (metadata), `freeda_core/policy.py` (side-effect class), `requirements.txt`
  (`playwright`, `greenlet`).
- Tests: with a fake browser and a fake asker (no Playwright, no card on screen):
  the allowlist and the excluded domains; no `evaluate`; approved-values-only with
  a password skipped and a visa question left blank; card #1 denied opens no
  browser; card #2 denied never submits; the submit path; the first card names the
  files and offers "Open and fill"/"Open only"; a card answer overrides the
  profile; LinkedIn is opened but never filled; an unattended context is refused;
  a not-yet-tailored job is refused; status/cancel; the flag gate and the
  non-owner refusal. Plus a contact merge/clean test.

## Open questions / UNKNOWN
- **Real ATS live apply is untested.** Only a local static form was driven; real
  Greenhouse/Lever/Workday pages have multi-step flows, iframes and file-type
  rules that this narrow wrapper may not complete. When it cannot, the safe
  outcome is a tab left open, or a blank required field on card #2 — never a
  guessed answer or a blind submit.
- **Uploads are Markdown.** The tailored documents are `.md` (D6); an ATS that
  requires PDF will reject them. The optional `pandoc` PDF export (D6's second
  clause) is still open.
- The contact fields are filled from `profile.json`; the owner sets them through
  `career_profile set_prefs contact` (an approval card). The workspace/phone UI
  for reviewing an apply is CA6.
