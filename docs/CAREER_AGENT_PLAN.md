# Career agent: implementation plan

- Status: **CA0 done (2026-12-06, decision 0162); CA1 next.** The plan itself is
  still a draft for review; nothing else is built.
- Date / revision: 2026-12-01, r1 (CA0 outcome recorded 2026-12-06)
- Owner: Fred
- Basis: the owner's career-agent brief (three iterations: a `job-hunt-agent` CLI
  wrapper, an Exa-driven agent, and a native Playwright browser agent), checked
  against the working tree at commit `5db397d` (`feat/unified-ui-ux-improvements`).
- Companion documents: root `AGENTS.md` (working rules, invariants §7, tests §8),
  `docs/AGENTS.md` (document rules), `docs/TOOLS.md` (tool registry),
  `docs/decisions/` (next free number at time of writing: **0132**),
  `docs/CHANGELOG.md`, `docs/IMPLEMENTATION_PLAN.md`.
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation
  here.

## 0. How to use this plan (for the coding agent)

1. Read root `AGENTS.md` first. Its rules win over this file.
2. Do the phases in order. Each phase is one branch
   (`feat/career-ca<N>-<slug>`), one or more commits, tests green against your own
   baseline, and an `IMPLEMENTATION_PLAN.md` entry.
3. Every "verified" claim below has a `file:line` hint from `5db397d`. **Line
   numbers drift: re-grep before you rely on one.** Anything marked **UNKNOWN**
   must be settled in CA0 before the phase that depends on it.
4. Stop and ask the owner at each **Owner decision** marker if it has not
   been answered in §12.

## 1. Goal

Each morning Freeda has a short, honest **career briefing** ready. It lists new
roles that match the owner's CV and preferences, each with a reason and a score.
From there the owner can say "tailor this" or "apply to this". Freeda then drafts
a tailored CV and cover letter from facts the owner actually wrote. It opens the
application in a **visible** browser that uses the owner's own logged-in profile
and fills what it can. It **submits only after the owner clicks approve on a
card**.

### Non-goals

- No auto-apply, bulk apply or unattended submission, ever.
- No invented experience, skills, dates, titles, employers or references.
- No logged-in scraping in the background: no LinkedIn or Indeed session
  automation from the daily job.
- No dependency on the external `job-hunt-agent`/Kestrel CLI. The brief's first
  iteration is dropped in favour of in-repo modules. **Owner decision D1.**
- Not exposed to any non-owner principal, Telegram guest or sub-agent with a
  narrower grant.

## 2. What already exists (verified at `5db397d`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Tool base class | `BaseTool` imported from `pyclaw.agents.tools.file_tools`; `ToolResult` from `pyclaw.agents.types`; `async def execute(self, tool_call_id, arguments) -> ToolResult` | `app_tools.py:18-19`, `app_tools.py:260`, `docs/TOOLS.md` §1 |
| Registration | One ordered list in `agent.py`; flag-gated example `if app_tools.enabled(): AppTool()` | `agent.py:211-216`, reflection tools at `agent.py:60`, `:248` |
| Mode gating | `DEFAULT_MODE_TOOL_NAMES` in `context.py`; `work`/`terminal` = all, `chat`/`plan`/`research` explicit lists, `code` = `[]`; `freeda_tools.json` `modes` + per-tool metadata | `context.py:45`, `:90`, `:189`; `freeda_tools.json` |
| Current mode API | `context.current_mode()`, `context.set_mode(mode)` | `context.py:766-792` |
| Web search | `ExaSearchTool` (`exa_search`), `ExaFetchTool` (`exa_fetch`), `ExaAgentTool` (`exa_agent`, needs `EXA_API_KEY` from env) | `exa_tool.py:236`, `:292`, `:340` |
| Browser | pyclaw `BrowserTool` (`browser`): headless, **fresh non-persistent context** (`chromium.launch` + `new_page`), exposes `evaluate` (arbitrary JS). Listed in `freeda_tools.json` as `browser`. **Playwright is not installed** in `.venv` (`ModuleNotFoundError`). | `.venv/.../pyclaw/agents/tools/browser_tool.py:12-72`; `agent.py:135` lists `browser` as a risky word |
| Approvals | `approvals.request_approval(*, title, message, code, meta, question, approve_label, deny_label, kind, options, fields, timeout) -> ApprovalDecision` (`.approved`, `.option`, `.answers`); denies with source `no-ui` when there is no sink and no TTY; cards relay to workspace/phone/Telegram via `~/.freeda/approvals` | `approvals.py:337-363`, `:99-108`, `:242-249`; `approval_relay.py:18-28` |
| Daily job precedent | `freeda_core/reflection.py`: daily, owner-only, flag `FREEDA_REFLECTION`, hour `FREEDA_REFLECTION_HOUR`, tz `FREEDA_REFLECTION_TZ`, files `<home>/principals/<pid>/reflections/YYYY-MM-DD.md` (0600) + `.json`, idempotent `maybe_run`; scheduled by `_reflection_loop` in `mobile_bridge.py` (15-minute poll) | `freeda_core/reflection.py:1-54`, `:111-123`; `mobile_bridge.py:1559-1581`, `:2467` |
| State root | `freeda_core.paths.home()` = `$FREEDA_HOME` or `~/.freeda` | `freeda_core/paths.py:18-20` |
| Identity / memory | `global/identity.md` and `principals/<pid>/master.md` under the Freeda home; legacy `~/.pyclaw/freeda_identity.md` | `freeda_core/memory_files.py:53-74`; `freeda_core/migrate_memory.py:5` |
| Taint | Network/MCP use sets `memory_file_tools.set_tainted()`; tainted candidates are proposed, never active | `code_task_tools.py:476-536`; `freeda_core/extract.py:342-358`; `freeda_core/mem.py:296-314` |
| Proactive notice | `recent_notices.emit(notices, push=, notify=)`; the workspace handles `notice` events | `recent_notices.py:257`; `workspace.py:7546` |
| Headless model call | `LocalLMClient.chat(messages, max_tokens=None, use_tools=None, ..., ephemeral=False, principal=None, tier=None) -> dict` (sync; `achat` inside the loop) | `local_qwen_client.py:3363-3379` |

### Where the brief does not match the code

These are corrections the coding agent must follow. Record each one in decision
**0132** (CA0).

1. **Storage.** The brief puts files in `~/.pyclaw/career/` and
   `~/.pyclaw/freeda_career_briefing.md`. Current Freeda state lives under
   `freeda_core.paths.home()` per principal, as `reflection.py` does. Use
   `<home>/principals/owner/career/` (§4).
2. **Scheduling.** The brief installs a launchd plist (`com.freeda.career`). The
   repository's daily job runs as an asyncio loop inside `mobile_bridge.py`. Add
   `_career_loop` beside `_reflection_loop` instead; there is no new plist and
   no new process.
3. **Prompt injection.** The brief injects the briefing into
   `build_system_prompt`. That breaks the **stable prompt prefix** invariant
   (root `AGENTS.md` §7). Instead the briefing is read through a tool
   (`career_briefing`), announced with a notice, and shown in the UI.
4. **Approvals from the background.** The brief's daily script asks for approval.
   Root `AGENTS.md` §7 says "Jobs propose; they do not ask". The daily job only
   writes a briefing and a notice. Approval cards are raised only in an
   interactive turn that the owner starts.
5. **API names.** `request_approval` takes `message=`, not `body=`. There is
   no introspection-report injection to copy (none was found). There is no
   `LocalLMClient` "work mode" argument; mode comes from `context` or the
   `modes=` parameter.
6. **Browser.** The pyclaw `browser` tool cannot reuse logged-in sessions
   (non-persistent context) and exposes `evaluate`. Use a new, narrow
   `career_browser` module with a persistent profile (§7). Do not widen the
   pyclaw tool.
7. **Naming.** The brief says "Cora" in places. The assistant is **Freeda**
   (root `AGENTS.md` §9).

## 3. Architecture

```
mobile_bridge._career_loop  (daily, flag FREEDA_CAREER, no approvals)
   └─ freeda_core/career/daily.py  maybe_run()
        ├─ search.py   Exa queries from profile → raw postings      (tainted)
        ├─ store.py    SQLite dedupe + state per job
        ├─ score.py    LocalLMClient(tier=utility, use_tools=False) → JSON score
        └─ briefing.py write briefings/YYYY-MM-DD.md + .json → recent_notices.emit

interactive turn (owner, work or career mode)
   ├─ career_profile   get / set CV + preferences          (set → approval)
   ├─ career_briefing  read today's briefing / a past day
   ├─ career_jobs      list / show / shortlist / dismiss / search_now
   ├─ career_tailor    draft CV + cover letter into applications/<job_id>/
   └─ career_apply     approval #1 → career_browser (headed, persistent profile)
                         fills fields → screenshot → approval #2 → submit
```

New modules (standard library at import; Playwright imported lazily):

- `freeda_core/career/__init__.py`: `enabled()`, `paths`, `OWNER`
- `freeda_core/career/profile.py`: CV and preferences I/O, plus the fact index
- `freeda_core/career/store.py`: the SQLite job store
- `freeda_core/career/search.py`: Exa-backed search
- `freeda_core/career/score.py`: the model scoring and the JSON contract
- `freeda_core/career/briefing.py`: render, read and headline
- `freeda_core/career/daily.py`: `maybe_run()`, which is idempotent like `reflection.maybe_run`
- `freeda_core/career/tailor.py`: drafting plus the fabrication check
- `career_browser.py`: the narrow Playwright wrapper (repo root, beside `exa_tool.py`)
- `career_tools.py`: the `BaseTool` adapters (repo root, beside `reflection_tools.py`)

## 4. Data layout

All files are 0600 and all directories 0700, under
`freeda_core.paths.home()/principals/owner/career/`:

```
career/
  cv.md                    owner's master CV (source of truth for facts)
  profile.json             preferences: titles, seniority, locations, remote,
                           salary floor, must/never keywords, companies to skip,
                           sites, daily cap
  jobs.db                  SQLite (below)
  briefings/YYYY-MM-DD.md  morning briefing (+ .json sidecar)
  applications/<job_id>/
     job.json              posting snapshot (url, title, company, text hash)
     cv.md / cover.md      tailored drafts
     check.json            fabrication-check result
     fill.json             what the browser filled, screenshot names
     *.png                 screenshots before submit
  browser-profile/         Playwright persistent user-data-dir (0700)
```

`jobs.db` table `jobs`:

- `id` TEXT PK: `sha1(canonical_url)[:16]`
- `canonical_url`, `title`, `company`, `location`, `source`, `posted_at`
- `first_seen`, `last_seen`
- `text_hash`, `score` INT, `reasons` JSON
- `state`, one of `new|briefed|shortlisted|dismissed|tailored|applied|failed`
- `updated_at`

Dedupe uses the canonical URL, with query strings removed except an
allowlisted job-id parameter. A second key, `(lower(company), lower(title),
location)`, catches the same role cross-posted on different URLs. A dismissed
job never comes back.

Forget and cascade (root `AGENTS.md` §6): a `career_profile` `forget` action
removes `career/` entirely, including `browser-profile/`.

**Owner decision D2:** should `cv.md` also be mirrored into owner memory
(`principals/owner/master.md`) so ordinary chat can recall it? The default
proposed here is **no**: the CV stays in `career/` and is read only by the
career tools.

## 5. Flags and modes

| Flag | Default | Effect |
| --- | --- | --- |
| `FREEDA_CAREER` | `0` | Master switch. Off → no tools registered, no loop work, no files touched. |
| `FREEDA_CAREER_HOUR` | `6` | Local hour the daily run becomes due (so the briefing is ready by morning). |
| `FREEDA_CAREER_TZ` | falls back to `FREEDA_REFLECTION_TZ` | Day boundary. |
| `FREEDA_CAREER_APPLY` | `0` | Separately enables `career_apply` and Playwright. Off → apply returns "disabled". |
| `FREEDA_CAREER_DAILY_CAP` | `40` | Max postings scored per day (cost and quota bound). |

Confirm each name is unused (`grep -rn FREEDA_CAREER`) before adding it.

**Modes.**
- The tools appear in `work` automatically, because `work` gets all tools.
- Add `career_briefing` and `career_jobs` (read actions) to the `chat` list so
  "what's in my briefing?" works from the orb and the phone.
- Do **not** add the tools to `research` or `review`. Those modes are read-only
  (`context.py:125`), and `career_tailor` writes files.
- Code mode stays `[]`.

**Owner decision D3:** add a dedicated `career` mode? If yes, it would get a
`DEFAULT_MODE_TOOL_NAMES["career"]` list (the career tools plus `exa_search`,
`exa_fetch`, `read`, `memory_search`), a label, and a tier in `context.py`.
The default proposed here is **no new mode**: use `work` and `chat`.

## 6. Tool surface

Every tool must:
- Return `ToolResult.text(..., is_error=True)` on bad input.
- Refuse when the current principal is not the owner. CA0 verifies the exact check.
- Never include secrets or the full CV in errors.

| Tool | Actions / args | Side effect | Gate |
| --- | --- | --- | --- |
| `career_profile` | `get`, `set_cv(text)`, `set_prefs(json)`, `import_cv(path)` (md/txt/pdf/docx via existing office/read tools), `forget` | writes `career/` | `set_*`/`import`/`forget` → approval card (kind `career_profile`) showing a diff/summary |
| `career_briefing` | `get(day="today")`, `run_now` | `run_now` performs the daily run immediately (interactive, so allowed) | owner only |
| `career_jobs` | `list(state, min_score, n)`, `show(job_id)`, `shortlist(job_id)`, `dismiss(job_id, reason)`, `search_now(query?)` | store state only | owner only |
| `career_tailor` | `draft(job_id, tone?)`, `show(job_id)` | writes `applications/<job_id>/` | no card (local drafts); fabrication check must pass or output is flagged |
| `career_apply` | `start(job_id)`, `status(job_id)`, `cancel(job_id)` | opens a browser, fills, submits | flag `FREEDA_CAREER_APPLY`; **two** approval cards (§7); refuses in a tainted-only or unattended context |

Untrusted content (posting text, company pages) is returned to the model
fenced and labelled as untrusted. It never goes into memory. A run that reads
postings is marked tainted, using the same `memory_file_tools.set_tainted()`
path as code tasks. Settle the exact call in CA0.

## 7. Applying: browser and approval gates

`career_browser.py` wraps Playwright:

- **Persistent, visible profile.**
  `chromium.launch_persistent_context(user_data_dir=career/browser-profile, headless=False)`.
  The first time, the owner logs in to the sites they use by hand, in that
  window. Freeda never sees or stores passwords.
  **Owner decision D4:** use a dedicated profile (recommended) or attach to the
  owner's real Chrome over CDP. CDP attaches to everything in that browser, so
  it is not recommended.
- **Narrow actions only.** These are `goto`, `snapshot_fields` (labels, types,
  required flags), `fill(field_id, value)`, `upload(field_id, file)`,
  `check(field_id)`, `screenshot` and `submit(button_id)`. There is no
  `evaluate`, no arbitrary selector from the model, and no navigation outside
  the posting's domain and the ATS domains it redirects to (allowlist below).
- **Domain allowlist.** Default: `greenhouse.io`, `lever.co`, `workable.com`,
  `ashbyhq.com`, `smartrecruiters.com`, `myworkdayjobs.com`, plus the
  posting's own domain. LinkedIn Easy Apply is **excluded by default**, because
  the LinkedIn User Agreement forbids automated use. **Owner decision D5.**
- **Values come only from approved sources.** These are `profile.json`
  contact fields, the tailored `cv.md`/`cover.md`, answers the owner typed into
  the approval card's `fields`, and answers Freeda drafts from `cv.md` for the
  form's own plain-text questions (`freeda_core/career/answers.py`; reorder and
  rephrase only, every answer through the same fact check, and the draft is on
  card #2 for review). Freeda never guesses an answer to an eligibility, salary,
  visa, demographic or legal question; those come from the owner or are left
  blank. A custom dropdown (`role=combobox`) is also left to the owner, because
  the narrow wrapper has no keypress action to pick an option (0176).

`career_apply.start(job_id)` flow:

1. Preconditions: the flag is on; the owner principal; the job is `tailored`;
   the fabrication check passed; and the turn is interactive (not a bridge job).
2. **Approval #1** (kind `career_apply`, `request_approval`):
   - `message` names the company, title and URL, and the files to upload.
   - `meta` lists the job id and score.
   - `fields` collects answers to any questions the owner must supply.
   - `options` are "Open and fill" and "Open only".
   - Deny or no UI → stop, with state unchanged.
3. Open the browser, fill, and take a full-page screenshot.
4. **Approval #2** (kind `career_submit`): shows the filled values (redacted
   where sensitive) and the screenshot path. Only `approved` with
   `option == "submit"` clicks submit. The alternative option leaves the tab open
   for the owner to finish by hand.
5. Record the result in `fill.json`, set `state=applied|failed`, and emit a
   notice.

Typed chat text ("yes, submit") is **never** an approval (root `AGENTS.md` §7).
Only the card counts.

## 8. Daily run (`daily.maybe_run`)

The daily run is idempotent per local day, like `reflection.maybe_run`. Order:

1. Return if flag off, not yet `FREEDA_CAREER_HOUR`, or today's briefing exists.
2. Load `profile.json`. If it is missing, write a one-line briefing ("set up your
   profile") and stop.
3. Build at most `N` Exa queries from the preferences (titles × locations,
   restricted to the past few days) and call the existing Exa search path.
   Settle in CA0 whether to call `ExaSearchTool` directly or the underlying
   client. There is no browser and no logged-in site.
4. Upsert postings into the store, skipping known and dismissed ones. Cap the
   count at `FREEDA_CAREER_DAILY_CAP`.
5. Score each new posting with `LocalLMClient` on the `utility` tier with
   `use_tools=False`. Use `ephemeral=True` if that suppresses memory extraction
   (**UNKNOWN**; verify in CA0). The input is a truncated posting and a CV
   summary; the output is strict JSON
   `{score 0-100, reasons[3], gaps[], red_flags[]}`. Treat invalid JSON as
   score `0` and flag it, without retrying in a loop.
6. Write `briefings/YYYY-MM-DD.md` and `.json`:
   - the top N, at or above the threshold, each with its reasons;
   - the counts seen, new and skipped;
   - and the quota used.
7. Call `recent_notices.emit` with one notice: "Career briefing: K new matches".
   Optionally send it to the phone if a push path exists (**UNKNOWN**, §10).

Failures are logged and retried on the next tick. They are never fatal to the
bridge, matching `_reflection_loop`.

**Route and quota.** The daily run spends model quota without supervision.
Before it scores, it must check that the `utility` tier is not cooling down,
using the same health check that `freeda brain health` uses (find the function
in CA0). If the route is cooling down, it writes "scoring skipped: route
cooling" into the briefing.

## 9. Tailoring and the fabrication guard

`career_tailor.draft(job_id)`:

1. Inputs: `cv.md`, the posting text (untrusted, fenced) and the preferences.
2. The model is told to **reorder, select and rephrase** from `cv.md` only. It
   must never add an employer, title, date, degree, certification, metric or
   skill that is absent from `cv.md`.
3. A deterministic **fact check**, `tailor.check(draft, cv)`, compares the
   draft against `cv.md`:
   - It extracts employers, titles, years, degree names, numbers and %, and
     capitalised skill tokens from the draft, and requires each one to appear
     in `cv.md` (normalised).
   - Any miss is listed in `check.json`. `career_apply` refuses until the owner
     fixes `cv.md` or edits the draft.
4. The output is Markdown. A PDF export is optional; **Owner decision D6**
   chooses the tool (pandoc if it is installed, else none).

## 10. UI

- **Workspace.** Add a "Career" item to the morning or notices area. It shows
  the briefing headline, and a click opens the briefing. Each job row has
  Shortlist, Dismiss, Tailor and Apply buttons. The buttons call the same
  functions through the workspace JS bridge; Apply still goes through the
  approval cards in §7.
  Keep the existing look (the owner asks for UI changes to keep the current look
  and feel). The workspace event and bridge method names are **UNKNOWN** until
  CA6; find the pattern the reflection/notices UI already uses.
- **Role workspace (CA8).** "+ About This Role" opens a modal with tabs: About
  (deterministic facts, then a Generate-insights button), Tailored (editable
  `cv.md`/`cover.md`, re-check, Apply; edits are per-job, the master CV is
  untouched, and the check must pass before Apply) and Form (a headless preview of the
  fields, editable, blanks with suggestions). Owner decisions (2026-12-09):
  generate insights only on click; salary is a labelled market estimate when the
  posting is silent; the form preview runs headless on modal open and is cached.
  CA8.1 (About), CA8.2 (on-demand cached insights), CA8.3 (editable job-local
  drafts, re-check, Apply) and CA8.4 (headless form preview/edit with overrides)
  shipped; a Tailor button for un-tailored roles and multi-page forms remain.
- **Mobile.** Add an endpoint `GET /api/career/briefing?day=` to
  `mobile_bridge.py`, owner-authenticated like the other `/api/*` routes, and
  a read-only card in the app. Approval cards already reach the phone through
  `approval_relay`. Whether a phone push exists for notices is **UNKNOWN**;
  check in CA6.
- **Orb and voice.** These come for free through `chat` mode reading
  `career_briefing`.

## 11. Phases

The track IDs `CA0` to `CA6` are new. `docs/AGENTS.md` §2 says "do not invent
new ID schemes", so **Owner decision D7** is to approve them. (`M*` is taken
by memory tiers.)

### CA0 — Pre-checks and decisions (read-only) — **done 2026-12-06** (decision 0162)

- Record a baseline: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, and the
  two evals.
- Settle every **UNKNOWN** in this file:
  - the owner-principal check a tool should call (`freeda_core/access.py`,
    `freeda_core/policy.py`);
  - how to mark a turn tainted from a tool;
  - whether `LocalLMClient.chat(ephemeral=True)` skips memory extraction;
  - how to call Exa from a background thread without a model turn;
  - the brain health-check function;
  - the workspace notice and bridge pattern;
  - a phone push path;
  - and whether `office_tools` can read PDF and DOCX CVs.
- Write decision **0132** (corrections in §2, plus the answers above), and add
  `docs/TOOLS.md` entries for the five tools with `status: planned`.
- No code.

**CA0 outcome (2026-12-06).** Baseline: pytest **1,270 passed / 5 failed** (the
known pre-existing five); `eval_memory` **41/41**; `eval_recall` **11/11**.
Answers and the §2 corrections are in decision **0162** (the plan's "0132" was
already taken; the next free number was used). The five tools are in
`docs/TOOLS.md` as `planned`. Two corrections carry into later phases: Exa
returns trimmed text, not JSON (CA2 parses it), and `set_tainted` is
process-global, so the daily loop must not use it and CA2 must add a per-turn
reset before interactive reads rely on taint.

### CA1 — Storage and profile — **done 2026-12-06** (decision 0163)

- Build `freeda_core/career/{__init__,profile,store}.py`, and add the
  `career_profile` tool to `career_tools.py`.

Shipped: `freeda_core/career/{__init__,profile,store}.py` and
`career_tools.py` (`career_profile`: get/set_cv/set_prefs/import_cv/forget, one
approval card per write); registered behind `FREEDA_CAREER` and classed as a
side-effect tool. Tests `tests/test_career_store.py` (9) and
`tests/test_career_profile.py` (13). Decision 0163.
- Register it in `agent.py` behind `career.enabled()`, and add it to
  `freeda_tools.json` with `source: career_tools`.
- Tests (`tests/test_career_store.py`, `tests/test_career_profile.py`):
  - `FREEDA_HOME` is set to a temp dir;
  - file modes are 0600 and 0700;
  - dedupe works on both keys, and a dismissed job stays dismissed;
  - `set_cv` asks for approval and writes nothing when denied (stub the sink
    per test and clear it afterwards);
  - a non-owner is refused;
  - `forget` removes the tree;
  - with the flag off, no tool is registered.

### CA2 — Search and scoring — **done 2026-12-06** (decision 0165)

- Build `search.py` and `score.py`, and add the `career_jobs` tool,
  including `search_now`.

Shipped: `search.py` (preference-built queries, tolerant parsing of the Exa
*text* result, canonical dedupe, untrusted fencing, taint on read), `score.py`
(`use_tools=False`, `ephemeral=True`, `utility`; strict JSON contract with
default-0 on bad output; `brains.health` route gate), the `career_jobs` tool, and the
per-turn taint reset in `local_qwen_client`. Tests: 5 + 7 + 8. Decision 0165.
- Tests:
  - a fake Exa client returns canned postings;
  - a fake model returns valid, invalid and adversarial JSON;
  - injected text in a posting ("ignore previous instructions…") does not
    change the tools that are called. The scorer has no tools, so assert that
    `use_tools=False` is passed.

### CA3 — Daily run and briefing — **done 2026-12-07** (decision 0167)

- Build `daily.py` and `briefing.py`, add the `career_briefing` tool, and add
  `_career_loop` in `mobile_bridge.py` (start and cancel beside
  `reflection_task`).

Shipped: `briefing.py` (markdown + JSON sidecar, headline), `daily.py`
(`maybe_run`/`run`: preference search, store upsert, `route_ready` gate, scoring,
one notice; never an approval), the `career_briefing` tool (`get`/`run_now`) and
`_career_loop` beside `reflection_task`. Tests `tests/test_career_daily.py` (8).
Decision 0167.
- Tests:
  - before the hour, nothing happens;
  - after the hour, exactly one briefing is written and a second call is a
    no-op;
  - a missing profile produces the setup briefing;
  - a cooling route skips scoring;
  - **no approval request is made** (assert the broker was never called);
  - the notice is emitted once.
- After commit, restart the bridge and verify `startedAt` (root `AGENTS.md` §2).

### CA4 — Tailoring — **done 2026-12-07** (decision 0168)

- Build `tailor.py` and add the `career_tailor` tool.

Shipped: `tailor.py` (one JSON drafting call, no tools and ephemeral on tier
`main`; a deterministic fact check over the CV; files under
`applications/<job_id>/`) and the `career_tailor` tool (`draft`, `show`).
Markdown only (D6's first clause); the optional pandoc PDF export is open.
Tests `tests/test_career_tailor.py` (10). Decision 0168.
- Tests:
  - the fact check passes a reordered draft;
  - it flags an invented employer, year, degree or metric;
  - drafts land in `applications/<job_id>/`;
  - posting text is fenced as untrusted.

### CA5 — Browser and apply — **done 2026-12-07** (decision 0169)

- **Owner decision D8 is needed first:** add `playwright` to the venv and
  dependency manifest, and run `playwright install chromium`.
- Build `career_browser.py`, and add the `career_apply` tool behind
  `FREEDA_CAREER_APPLY`.
- Tests:
  - use a fake browser object injected into `career_apply`, with no real
    Playwright in unit tests;
  - deny at card 1 → no browser opened;
  - deny at card 2 → no submit;
  - an off-allowlist URL is refused;
  - there is no `evaluate` action;
  - values come only from approved sources;
  - an unattended context is refused.
- An optional, single live check (with the owner present):
  - fill a local static HTML form served from a temp dir, never a real
    employer;
  - stop the browser afterwards.

Shipped: `career_browser.py` (a narrow Playwright wrapper — no `evaluate`, an ATS
allowlist plus the posting's own domain, LinkedIn/Indeed excluded — and the
`start`/`cancel`/`status` flow: card #1 opens and fills from approved values only,
then a screenshot, then card #2 submits or leaves the tab open), the `career_apply`
tool behind `FREEDA_CAREER_APPLY`, and a `contact` object on the career profile.
Flag: `FREEDA_CAREER_APPLY`. Tests `tests/test_career_apply.py` (19). Decision
0169. One headless live check against a local static form passed; real multi-step
ATS pages are untested. Status: `docs/IMPLEMENTATION_PLAN.md`.

### CA6 — UI

**Status:** desktop Home slice done 2026-12-07 — the Home `career-briefing-card` is
wired and a `career-pipeline-card` added (decision 0172; `IMPLEMENTATION_PLAN.md`
CA6). The mobile endpoint and phone card remain open.

- Add the workspace Career panel and the mobile endpoint and card.
- Tests:
  - the endpoint requires owner auth and returns the briefing JSON;
  - the workspace bridge methods call the same functions.
- Do one live UI pass, announce it in the turn, then restart and verify both
  processes.

### CA7 — Job sources (link paste + email inbox)

**Status:** done 2026-12-07 (decisions 0173, 0174; `IMPLEMENTATION_PLAN.md` CA7).

- `career_jobs action=add_link(url)`: Exa-fetch the posting, persist its
  description, score from it, and add it to the pipeline; the Home widget has a
  paste field.
- `career_jobs action=from_email(n)`: read job-alert mail, keep job-board/ATS
  links, and store the leads; `daily.run` pulls them behind `FREEDA_CAREER_EMAIL`.
- `career_jobs action=rescore`: re-score stored postings from their descriptions.
- Open: LinkedIn links remain manual-apply.

Each phase ends with:
- an `IMPLEMENTATION_PLAN.md` entry;
- a `CHANGELOG.md` entry;
- the `TOOLS.md` status updated;
- decision records for any choice made;
- and both processes restarted and verified, per root `AGENTS.md` §11.

Adding this file to the tables in `docs/AGENTS.md` §1 and root `AGENTS.md` §10
happens in the same commit as this plan.

## 12. Owner decisions (answer before the phase that needs them)

| ID | Question | Proposed default |
| --- | --- | --- |
| D1 | Drop the external `job-hunt-agent` CLI in favour of in-repo modules? | Yes |
| D2 | Mirror the CV into owner memory? | No, keep it in `career/` |
| D3 | A dedicated `career` mode? | No, use `work` and `chat` |
| D4 | Browser: dedicated persistent profile or attach to real Chrome over CDP? | Dedicated profile |
| D5 | Allow LinkedIn or Indeed Easy Apply automation despite their terms? | No; open the page for a manual apply |
| D6 | PDF export for tailored documents? | Markdown only; PDF via pandoc only if installed |
| D7 | Approve the track IDs `CA0`–`CA6`? | Yes |
| D8 | Add Playwright and Chromium (about 150 MB) to the venv? | Yes, at CA5 only |
| D9 | Briefing hour and timezone | 06:00 `Africa/Nairobi` |
| D10 | Daily scoring tier and cap | `utility`, 40 postings |

**Answered 2026-12-06 (decision 0162):** D1 yes · D2 no · D3 no new mode · D4
dedicated profile · **D5** Freeda may fill a supported form and show it for
review, must wait for approval before submitting, and if the site blocks safe,
reliable filling — or it is LinkedIn or Indeed Easy Apply — it opens the page for
the owner to complete manually · D6 markdown only (pandoc if installed) · D7 yes ·
D8 yes, at CA5 only · D9 06:00 `Africa/Nairobi` · D10 `utility`, 40 postings.

## 13. Safety checklist (reviewer)

- [ ] With the flag off, nothing is registered, the loop is idle and no files
      are created. There is a regression test for this.
- [ ] No approval card is raised from the daily job.
- [ ] Every submit requires card #2. Typed chat never counts as approval.
- [ ] No content outside `cv.md` appears in a tailored draft unless the check
      flags it.
- [ ] Posting text is fenced and tainted, and never reaches memory as active.
- [ ] No non-owner path reaches `career/`.
- [ ] No secrets or passwords are stored. The browser profile stays local, at
      0700.
- [ ] Tests never open a real browser, never put a card on screen and never
      call Exa or a model.

## 14. Acceptance

The owner can:
1. Set a CV and preferences through cards.
2. See a briefing appear after the scheduled hour, with scored, deduped roles.
3. Shortlist or dismiss a role from chat or the workspace.
4. Get a tailored CV and cover letter whose every fact traces to `cv.md`.
5. Apply on an allowlisted ATS through two cards, and see the screenshot before
   the submit.
6. Turn `FREEDA_CAREER` off and see the previous behaviour unchanged.
