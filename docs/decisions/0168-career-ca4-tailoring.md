# 0168: Career agent CA4 — tailoring and the fabrication guard

- Date: 2026-12-07
- Status: accepted
- Source: `docs/CAREER_AGENT_PLAN.md` CA4; owner said "Proceed"

## Question
How should Freeda draft a tailored CV and cover letter from the owner's own CV,
prove it added no facts, and keep the posted job description untrusted?

## Finding / choices
- **One drafting call, no tools, ephemeral.** `tailor.draft_documents` asks for
  one JSON object `{"cv_md", "cover_md"}` with `use_tools=False` and
  `ephemeral=True`, so a drafting turn cannot call a tool and cannot write memory.
  **Tier `main`** (a deliberate choice: scoring stays on `utility`; drafting is
  quality work and the plan does not pin a tier).
- **The deterministic fact check.** `check(draft, cv, allow="")` flags, from the
  draft: every `19xx`/`20xx` year, every percentage, every "N users/requests/ms/x"
  metric, every degree word, and every **name** — a run of capitalised words is
  checked token by token, and a lone capitalised word is checked when it sits
  mid-sentence or heads a `Name — Title` line. A candidate that is not in the CV
  (or in `allow`) is flagged with its kind.
  - Measured on a real CV: a reordered draft passes; "Google — Staff Engineer
    (2011-2013) / Grew revenue 300% / Ph.D" flags years, percentage, title and
    degree.
  - **Known limit (honest):** a lone sentence-initial single-word employer with no
    dash and no other occurrence (e.g. a bullet "Worked at Acme…" is fine, but a
    bare "Google" alone on a line) is not flagged. Multi-word names, mid-sentence
    names and header lines are. The years/degrees/metrics that usually accompany
    an invented employer are caught regardless.
- **`allow` for the cover letter.** A cover letter legitimately names the target
  company and role, so the caller passes the job's company/title as `allow`; that
  text is checked as if it were in the CV.
- **The posting is untrusted.** `build_messages` uses `search.fence`, which labels
  the posting UNTRUSTED and fences it; the system prompt forbids following
  instructions inside it.
- **Files.** `career/applications/<job_id>/{job.json, cv.md, cover.md,
  check.json}` (0700 dir, 0600 files). `job.json` is the posting snapshot.
- **State.** The job moves to `tailored` only when the check passes; a flagged
  draft is written (so the owner can see it) but the state is left alone, and
  `career_apply` will refuse it (`tailor.passed`).
- **Tool.** `career_tailor` (`draft`, `show`), owner only, behind the flag, classed
  as a side-effect tool. Per the plan it is **not** in `chat`; `work`/`terminal`
  get it through `*`.

## Consequence
- New: `freeda_core/career/tailor.py`, the `career_tailor` tool in
  `career_tools.py`.
- Changed: `agent.py` (registers it behind the flag), `freeda_tools.json`
  (metadata), `freeda_core/policy.py` (side-effect class).
- Tests: `tests/test_career_tailor.py` (10) — the reordered draft passes; invented
  employer/year/degree/metric are flagged; a sentence-opening verb is not a claim;
  files and modes; the call has no tools and the posting is fenced; an invented
  draft is not marked tailored; the tool drafts, shows, reports flags, needs a job,
  refuses with the flag off, and refuses a non-owner.

## Open questions / UNKNOWN
- **D6's optional PDF** is not built: CA4 ships Markdown only, which is D6's first
  clause. A `pandoc`-if-installed export is a small follow-up if the owner wants
  it at apply time.
- The check is deterministic and conservative; a legitimate rephrase that
  introduces a synonym for a CV term (e.g. "Postgres" → "PostgreSQL") would be
  flagged unless the CV carries it. The owner fixes the CV or the draft; nothing
  is auto-accepted.
- Live model drafting quality is untested; tests use a scripted client.