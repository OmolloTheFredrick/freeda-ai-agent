# 0163: Career agent CA1 — profile and job store

- Date: 2026-12-06
- Status: accepted
- Source: `docs/CAREER_AGENT_PLAN.md` CA1; owner said "Proceed with CA1"

## Question
How should the career profile and job store be laid out so later phases can
search, score, brief and tailor without reworking the foundation?

## Finding / choices
- **Package, not modules at the root.** `freeda_core/career/{__init__,profile,
  store}.py`, with `career_tools.py` at the repo root beside `reflection_tools.py`,
  matching the plan's layout and the repository's tool-adapter convention.
- **State root.** `freeda_core.paths.principal_root("owner") / "career"` (0700),
  files 0600 via `paths.write_private`. `FREEDA_HOME` moves the tree, so tests
  never touch the real one, exactly as `reflection.py` does.
- **The CV is stored verbatim, not redacted.** Redaction would mangle the contact
  details the apply phase must fill in; the CV is the owner's own document and is
  never mirrored into memory (D2). It is capped at 200 000 characters.
- **Preferences are a merged object with defaults.** `write_prefs` accepts a
  partial update, cleans each known key (lists, ranges, booleans), and reports the
  changed keys for the approval card.
- **Job identity.** `id = sha1(canonical_url)[:16]`; the canonical URL drops the
  query string except job-id parameters (`gh_jid`, `job_id`, `jobId`,
  `currentJobId`, `lever-origin`, `job`). A second key
  `(lower(company), lower(title), lower(location))` folds the same role when it is
  cross-posted on another URL. **A dismissed job is never resurrected**: a match
  updates `last_seen` only and is reported `dismissed`.
- **Approval on every write.** `career_profile` raises one `career_profile` card
  per write (set_cv, set_prefs, import_cv, forget) with a summary — size, hash and
  changed keys, never the full CV. With no sink the broker denies (`no-ui`) and
  nothing is written.
- **Reads are free, writes are not.** `get` returns the CV (capped) and the
  preferences. Ownership is enforced with the repository's pattern: `access.current()`
  → `OWNER_LOCAL` fallback → `role != "owner"` refuses (decision 0162).
- **Registration.** `CareerProfileTool` is appended only when
  `freeda_core.career.enabled()` (`FREEDA_CAREER`, default off) in
  `select_tools`, so with the flag off no mode can offer it. It is added to
  `SIDE_EFFECT_PATTERNS` in `freeda_core/policy.py` so read-only modes can never
  run it. Per the plan it is **not** in the `chat` list; `work`/`terminal` get it
  through `*`.
- **Import formats.** `.md`/`.txt` read directly; `.pdf`/`.docx` go through the
  pyclaw `ReadPdfTool`/`ReadDocxTool` (awaited, not run in a fresh loop); anything
  else is refused. CA0 finding 7.

## Consequence
- New: `freeda_core/career/__init__.py`, `freeda_core/career/profile.py`,
  `freeda_core/career/store.py`, `career_tools.py` (`career_profile`).
- Changed: `agent.py` (gated registration), `freeda_tools.json` (tool metadata),
  `freeda_core/policy.py` (side-effect class).
- Tests: `tests/test_career_store.py` (9) and `tests/test_career_profile.py` (13)
  cover file modes, both dedupe keys, dismissed-stays-dismissed, score/list
  filters, state validation, approved/denied/no-UI writes, import formats,
  `forget`, non-owner refusal and the flag gate.

## Open questions / UNKNOWN
- Nothing is scored or briefed yet (CA2/CA3); `score` and `reasons` are written by
  the store API but no caller fills them.
- `career.root()/browser-profile` does not exist until CA5.
- The Exa result format is still the CA2 unknown (decision 0162).