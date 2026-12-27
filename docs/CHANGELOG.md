## 2026-12-27 — Merge PRs #1-#4 and make the calendar agenda test deterministic

- Why: the owner asked for PRs #1-#4 to be merged into `main` in order of change.
- What changed: integrated PR #1 (`dab0882`, repository restructure), PR #2 (`dc7a166`, Ihsan persona controlbook/dashboard), PR #3 (`e8ea547`, turn-lifecycle race audit) and PR #4 (`b89a4d4`, controlbook rev 0.3) in that order. Ledger conflicts were unioned; the `workspace-improved.py` conflict kept PR #2's newer item-panel behaviour. The already squash-merged PR #1 commit `70ddddb` was tree-identical to the local PR #1 merge, so conflicts against updated `main` kept the integration side. During validation the calendar agenda test was made deterministic by pinning its clock to 09:00 before creating a noon event; runtime calendar behaviour is unchanged.
- Flags: none added or changed. The Ihsan persona package remains offline-only and existing flag-off behaviour is unchanged.
- Verification (2026-12-27): targeted merge/Ihsan/workspace tests **140 passed**; full suite **1,865 passed**; evals `eval_memory` **41/41** and `eval_recall` **11/11**; Ihsan acceptance harness **17 passed / 0 failed**; all-phase prototype phases **0-9 complete** with valid audit chain (**75 entries**); Ruff, compileall, file-length check (**540 files**) and `git diff --check` passed.
- Restart: no process was restarted. The owner needs to restart the desktop workspace for merged workspace/UI changes and the mobile bridge for merged bridge changes before those running processes use the new code.
- References: decision 0252.

## 2026-12-24 — project session row follows the active code conversation

- Why: after switching the code-mode pointer to "Default Session", the sidebar showed the newest "Hi Freeda?" row instead of the active conversation; opening that row moved the pointer back.
- What changed: `weave_code_conversations` (`app/freeda_app/surfaces/workspace.py`) sorts the active conversation first (when the listed folder matches `code_backend.folder()`) before taking the one row per folder. Test `test_project_listing_prefers_the_active_conversation` added.
- Flags: none.
- Verification (2026-12-24): focused `tests/test_sessions.py tests/test_file_length.py tests/test_workspace_improved.py` **63 passed**; a weaver probe on the real state returned one row `conv:c-1795591061-5ea1b1` "Default Session" (611 assistant turns); `check_file_length.py` clean.
- Restart: the desktop workspace must be restarted by the owner (the running window still has the previous listing code); no restarts were performed by the agent.
- References: decision 0251.

## 2026-12-21 — Refresh project atlas for the uv workspace and Ihsan demo

- Why: `docs/PROJECT_ATLAS.md` still described the old root-module layout and pre-workspace branch context.
- What changed: refreshed the structural map for the uv workspace (`core/`, `app/`, `freeda-cli/`), current package subdirectories, Ihsan demo/persona modules, configuration paths, CI jobs and scan-point branch facts. Corrected stale claims about root Python modules, test counts, decision-record count and the Ihsan scenario docs.
- Flags/runtime: documentation only; no code, flags, config or processes changed.
- Verification (2026-12-21, `ff7dfe0`): atlas references checked against the working tree, `git diff --check` passed; no documentation linter or link checker found in `scripts/`. Existing code baseline at this commit: full suite **1,863 passed / 1 known unrelated calendar failure**; evals **41/41** and **11/11** (not rerun for this docs-only edit).
- Restart: none.
- References: none (structural refresh).

## 2026-12-21 — Ihsan persona demo D6: load project sources as tainted evidence

- Why: implement D6 of decision 0248 so each project’s dossier background and source files can inform the offline persona journey safely and traceably.
- What changed: added `project_packs.py` with a manifest-only reader that enforces path containment, symlink rejection, project/source ID validation, allowed UTF-8 text types, MIME/extension checks, SHA-256 verification, and per-file/aggregate budgets. The persona journey quotes sources as untrusted evidence in analyst/Chief of Staff inputs, cites source IDs in metadata/dashboard labels, inherits the most restrictive classification/egress flag, and marks a project incomplete when loading fails. Raw source text stays out of audit rows, timeline metadata and content-free project source metadata. Added `tests/test_ihsan_project_packs.py`, dashboard citation coverage and decision 0250. D7 remains unimplemented.
- Flags: none added or changed; no model or live integration behavior changed.
- Verification (2026-12-21, base `2bd77fc`): baseline full suite **1,856 passed / 1 known unrelated calendar failure**; final focused Ihsan tests **69 passed**; full suite **1,863 passed / same 1 unrelated workspace calendar failure**; evals **41/41** and **11/11**; Ruff, file-length check (**567 files**) and `git diff --check` passed.
- Restart: no workspace or bridge restart required; only offline persona/demo code and docs changed. No process was restarted.
- References: decisions 0248 and 0250.

## 2026-12-21 — Ihsan persona demo D5: seed per-project dossier packs

- Why: implement D5 of decision 0248 so each synthetic test project has its own local dossier for background, source provenance and open evidence.
- What changed: added `fixtures.seed_project_packs` and called it from `reset()`. Each of the three projects gets a private `projects/<project-id>/` pack with `project.json`, synthetic `background.md`, a synthetic opportunity brief, SHA-256 `source-manifest.json`, explicit supplied-unverified/not-supplied `evidence.json`, and an `outputs/` directory. Legacy `documents/<id>.json` entries remain for existing readers; unknown local files are preserved; symlinked pack paths and invalid/traversal project IDs are rejected. Added D5 regression tests and decision 0249. D6 source reading and D7 model drafting remain unimplemented.
- Flags: none added or changed; no model or live integration behavior changed.
- Verification (2026-12-21, base `3d8919b`): baseline full suite **1,853 passed / 1 known unrelated calendar failure**; final focused Ihsan tests **62 passed**; full suite **1,856 passed / same 1 unrelated workspace calendar failure**; evals **41/41** and **11/11**; Ruff, file-length check (**565 files**) and `git diff --check` passed.
- Restart: no workspace or bridge restart required; only offline fixture reset code and docs changed. No process was restarted.
- References: decisions 0248 and 0249.

## 2026-12-21 — Plan Ihsan project packs and optional persona model drafts

- Why: the owner asked for an implementation plan covering project-specific folders, documents and background, and asked how persona runs could use a live model.
- What changed: extended `docs/ihsan/IHSAN_PERSONA_DEMO_IMPLEMENTATION.md` with proposed D5 project packs under the disposable demo home, D6 bounded/tainted source loading and provenance, and D7 separate default-off model-written drafts. The plan preserves synthetic-only sources, the existing deterministic default, safe fallback, no-model authority, and explicitly excludes unapproved confidential `.docx` material. Decision 0248 grounds current implementation facts; the Ihsan and repository document indexes now point to the plan.
- Runtime/flags: documentation only; no code or model settings changed. `FREEDA_IHSAN_DEMO_MODEL` remains the existing walkthrough-writer flag and is not redefined for `--personas`.
- Verification (2026-12-21, base `c455e53`): baseline tests **1,853 passed / 1 known unrelated calendar failure**; evals **41/41** and **11/11**. Manually verified plan references against `fixtures.py`, `m365.py`, `persona_journey.py`, `ihsan_personas/models.py`, and `ihsan_demo/writer.py`; `git diff --check` and documentation privacy/reference scan passed. No documentation linter/link checker found in `scripts/`.
- Restart: none; docs only. No process was restarted.
- References: decision 0248.

## 2026-12-21 — Ihsan persona demo: three project examples and broader team input

- Why: the owner asked for two more test projects and for each of the three personas to contribute more visibly.
- What changed: kept the Mogadishu cold-storage fixture and added synthetic Kismayo fisheries cold-chain and Baidoa solar-water projects. Their missing commercial/technical evidence is explicitly not supplied; no new economics were invented. The offline journey now runs a separate Analyst screen and Chief of Staff governance/adviser-question review for each project, and the Executive Assistant routes all three and prepares internal follow-ups. The dashboard lists all projects and shows each persona's contribution and draft evidence per opportunity. All actions remain internal; no contact or approval is requested. Added decision 0247, D2 plan notes and regression tests.
- Flags: no defaults changed. The default workspace/Home remains unchanged; no live inbox, model or bridge behavior added.
- Verification (2026-12-21, starting commit `39e53d5`): baseline full suite **1,853 passed / 1 known unrelated calendar test failed**; after changes, full suite **1,853 passed / same 1 unrelated failure**; focused Ihsan tests **59 passed**; evals **41/41** and **11/11**; Ruff, file-length check (**565 files**) and `git diff --check` passed. An isolated rerun reconfirmed the workspace calendar test expects an event that the current-time agenda does not render; no workspace files were changed.
- Restart: no workspace or bridge restart is expected because neither is changed. The disposable dashboard was regenerated and opened once.
- References: decision 0247.

## 2026-12-21 — Ihsan dashboard: plain-language navigation and foldouts

- Why: the owner said the dashboard was too full and mechanical for non-technical viewers, and requested foldable sections, navigation and tabs.
- What changed: replaced the multi-column all-at-once layout with an at-a-glance overview, sticky section links, plain-language headings/outcomes, compact project facts, and native foldouts for partner claims, evidence, persona contributions, adviser questions, follow-ups and activity. Removed the duplicate project detail. Kept the page self-contained and labelled its data as sample/unverified; people remain the decision-makers. Updated D2 implementation notes, decision 0246 and rendering regressions.
- Flags: none added or changed; no workspace/Home wiring or live integration changed.
- Verification (2026-12-21, starting commit `b3fd4f6`): baseline full suite **1,854 passed**; `eval_memory` **41/41** and `eval_recall` **11/11**. Final: focused Ihsan dashboard/persona tests **59 passed**; full suite **1,853 passed / 1 failed** because the unrelated time-of-day-sensitive `tests/test_workspace_improved_home.py::test_home_html_renders_the_calendar_agenda` expects an event that is filtered from the current agenda (confirmed by an isolated rerun); evals **41/41** and **11/11**; Ruff, file-length check (**565 files**) and `git diff --check` passed.
- Restart: none required for the standalone renderer; the final disposable preview was regenerated and opened. Workspace and bridge processes were not restarted or modified.
- References: decision 0246.

## 2026-12-21 — Ihsan dashboard: group sections into separate cards

- Why: the owner said the D2 dashboard looked too full and asked for its sections to be wrapped in their own cards.
- What changed: approvals now separate waiting, held and sent items into nested cards; projects, project details, other scenarios, deal register, compliance calendar, commitments and audit each render as distinct dashboard cards. Content, click-through behavior and the offline/local boundary are unchanged. Added rendering assertions for the card groupings.
- Flags: none added or changed; Home remains untouched.
- Verification (2026-12-21, base `75dc370`): baseline full suite **1,848 passed**; evals `eval_memory` **41/41**, `eval_recall` **11/11**. After card layout: full suite **1,854 passed**, focused dashboard/persona tests **59 passed**, evals **41/41** and **11/11**; Ruff, file-length check (**565 files**) and `git diff --check` passed.
- Restart: no workspace/bridge restart required; dashboard remains standalone HTML.
- References: decision 0245.

## 2026-12-21 — Ihsan persona demo D4: disposable offline smoke rehearsal

- Why: check the D1→D2 fixture journey and standalone dashboard once under the selected offline internal-rehearsal defaults.
- What changed: no runtime code changed. Recorded D4's disposable-home rehearsal in the implementation plan and decision 0244: two persona CLI runs produced identical normalized outcomes; generated dashboard HTML/content/permissions were checked and the standalone page was opened once. Presenter/audience timing and pixel-level visual confirmation remain open.
- Flags: `FREEDA_IHSAN_DEMO`, `FREEDA_IHSAN_DEMO_LIVE`, and `FREEDA_IHSAN_DEMO_MODEL` were unset for the rehearsal; no runtime defaults changed.
- Verification (2026-12-21, base `5073ffd`): baseline full suite **1,854 passed** with one existing `PytestUnraisableExceptionWarning`; evals `eval_memory` **41/41**, `eval_recall` **11/11**. Final docs-only edit: `git diff --check` passed; references and privacy scan checked by hand; no documentation linter/link checker was present in `scripts/`. D4 CLI observed timings **0.159 s**, **0.118 s**, dashboard generation **0.062 s**; not presenter timings.
- D4 status: offline smoke rehearsal completed; actual presenter/audience rehearsal remains open. No desktop/bridge restart required; no such code changed.
- Rollback: revert the D4 record/docs commit; no rehearsal code or persistent repo state was changed.
- References: decision 0244.

## 2026-12-21 — Ihsan persona demo D3: offline control-boundary regressions

- Why: prove the offline persona journey and its dashboard keep human approvals, refusals, isolation, DLP and untrusted-content boundaries intact.
- What changed: expanded `tests/test_ihsan_personas_controlplane.py` with synthetic regressions for Level 3 sign/pay/file/ERP side effects, edited-draft approval invalidation, missing external reviews, preserved reviewer disagreement, injection-safe routing, and CEO-only library isolation. Updated the D3 evidence in `IHSAN_PERSONA_DEMO_IMPLEMENTATION.md`; decision 0243 records the no-live-side-effects test boundary.
- Flags: no runtime flags changed. Home and live/model paths remain unchanged; tests use local fakes and disposable fixtures only.
- Verification (2026-12-21, base `75dc370`): baseline full suite **1,848 passed** with one existing `PytestUnraisableExceptionWarning`; evals `eval_memory` **41/41**, `eval_recall` **11/11**. After D3: full suite **1,854 passed**; focused Ihsan tests **106 passed**; evals **41/41** and **11/11**; Ruff passed; file-length check clean (**565 files**); `git diff --check` passed.
- D3 status: regression coverage implemented and verified. No restart required; no runtime/workspace/bridge code changed.
- Rollback: revert the D3 test/documentation commit.
- References: decision 0243.

## 2026-12-21 — Ihsan persona demo D2: clickable project dossier dashboard

- Why: the D1 journey artifact needed a presenter-facing local view that makes the synthetic project context, persona contributions and open human decisions easy to inspect.
- What changed: the standalone dashboard renders clickable synthetic project cards and local fragment-linked detail sections; the Mogadishu detail displays fixture facts, unverified partner claims, open evidence, D1 persona journey/provenance, the internal CoS advisor-question draft, and pending reviews. Water utility and fraud/injection fixtures are called out as separate scenarios. Journey data is loaded only from the demo tenant's contained `persona-state/journey.json`; missing journey state stays explicit. All dynamic project/journey text is HTML-escaped. Updated presenter script and real-vs-simulated handout.
- Flags: no defaults changed. The dashboard path does not wire into workspace Home or add any runtime integration or approval route.
- Verification (2026-12-21, base `0e67aac`): baseline full suite **1,846 passed** with one existing `PytestUnraisableExceptionWarning`; evals `eval_memory` **41/41**, `eval_recall` **11/11**. After D2: full suite **1,848 passed** with one existing warning; focused `tests/test_ihsan_demo.py` + `tests/test_ihsan_demo_persona_journey.py`: **59 passed**; evals **41/41** and **11/11**; Ruff passed on touched Python files; file-length check passed (**565 files**); `git diff --check` passed.
- D2 status: dashboard, focused tests and documentation implemented and verified. No desktop or bridge restart required because this is the existing standalone HTML dashboard and no workspace/bridge wiring changed.
- Rollback: revert the D2 dashboard/test/docs commit.
- References: decision 0242.

## 2026-12-21 — Ihsan persona demo D1: offline journey orchestrator

- Why: D0 selected the existing Mogadishu synthetic dossier as the internal rehearsal default; D1 joins it to the offline persona runtime without connecting live services.
- What changed: added `ihsan_demo.persona_journey`, the `--personas` CLI path and an isolated persona-state reset under the demo root. It runs EA intake/routing, IA screening against Mogadishu fixture data, and a CoS internal advisor-question brief. The result is incomplete by design because diligence and human decisions remain open. Added regression tests for fixture separation, repeatability, scoped state and the default-off flags. Updated the D0/D1 docs and decision 0242.
- Flags: no defaults changed. `FREEDA_IHSAN_DEMO`, `FREEDA_IHSAN_DEMO_LIVE`, and `FREEDA_IHSAN_DEMO_MODEL` remain opt-in; the `--personas` CLI explicitly uses fixtures and does not use the model writer or live inbox.
- Verification (2026-12-21, base `ca01207`): baseline full suite **1,842 passed** with one `PytestUnraisableExceptionWarning`; evals `eval_memory` **41/41**, `eval_recall` **11/11**. After D1: full suite **1,846 passed**; focused Ihsan tests **66 passed**; evals **41/41** and **11/11**; Ruff passed, file-length check passed (**565 files**) and `git diff --check` passed.
- D0/D1 status: D0 internal rehearsal defaults selected; D1 implementation and checks complete. D2 dashboard presentation, deliberate rehearsal and client-facing approval remain open.
- Restart: owner restart not required yet for this offline CLI-only change; it is not wired into the workspace or bridge.
- Rollback: revert the D1 code/test/doc changes.
- References: decision 0242.

## 2026-12-20 — docs: ground the Ihsan persona demo implementation plan

- Why: the owner asked what is needed to build a demo covering the three Ihsan personas and requested that plan as an implementation document grounded in this repository.
- What changed: added `docs/ihsan/IHSAN_PERSONA_DEMO_IMPLEMENTATION.md`, mapping existing `ihsan_demo` and `ihsan_personas` modules to a staged integration plan, synthetic scenario, control tests, rehearsal boundary, and explicit non-goals. Linked it from the Ihsan docs index. Decision 0241 records the reuse-first approach.
- Flags: documentation only; no runtime flags or behaviour changed. Existing demo/live/model flags remain untouched and default-off.
- Verification (2026-12-20): manually checked referenced modules, CLI entry points and flag boundaries against the current branch; `git diff --check` passed. Baseline full suite: **1,841 passed / 1 failed** (known time-of-day calendar fixture failure in `tests/test_workspace_improved_home.py::test_home_html_renders_the_calendar_agenda`); evals `eval_memory` **41/41**, `eval_recall` **11/11**. No runtime code changed, so checks were not rerun after the documentation edit.
- Rollback: revert this documentation-only change.
- References: decision 0241.

## 2026-12-20 — ihsan: master operating document normalized into controlbook rev 0.3

- Why: the owner supplied the missing "Workflows, Controls and Operating Parameters" document — the first open control input of controlbook rev 0.2 — and asked for it to be incorporated.
- What changed: `IHSAN_CONTROLBOOK.md` is now revision 0.3: users-and-access table (3.8), approval routes (3.9), operating schedules (3.10), CEO-set operating parameters (3.11), the level 2-to-1 reliability-movement rule (3.2), bank-signatory detail (3.6), lifecycle stage gates (7.1), five added quality standards (10), a pruned open-inputs list (11), and testing, trial and success measures (14). Added machine-readable `controlbook/parameters.json` (13 CEO/board-editable parameters) and `controlbook/lifecycles.json` (investment lifecycle 10 stages, company establishment 14 stages, per-stage entry criteria) with `schemas/parameter.schema.json` and `schemas/lifecycle.schema.json`. The controlbook loader now validates both artifacts, enforces sequential stage positions and cross-checks `applies_to_register`; the acceptance harness gained `parameters_valid` and `lifecycle_definitions_valid`. Dated annotations in the delivery plan, prototype document and phase-00 file point to the resolution instead of rewriting history. The sharia lead is recorded by role only, per the privacy rules.
- Flags: none added. The persona package remains offline and is not wired into a live Freeda surface.
- Verification (2026-12-20): acceptance harness **17 passed / 0 failed** (baseline 15/0); targeted ihsan tests **150 passed** (baseline 149 plus the updated count assertions); controlbook validation **valid, no schema or reference errors**; `ruff` clean on touched Python files; `scripts/check_file_length.py` clean (**536 files**). No secret was used.
- Rollback: revert this commit. No process restart is required because the changed package is offline-only.
- References: decision 0240.

## 2026-12-20 — docs: turn-lifecycle race-condition audit

- Why: the owner asked for a check of every race condition in the shared turn lifecycle (mobile, desktop, journal) with suggested fixes, documented.
- What changed: added `docs/TURN_LIFECYCLE_RACE_CONDITIONS.md` — eleven races with per-line evidence (dropped idempotency keys and a duplicate-send window, pid-reuse in stale detection, missing cross-surface single-turn enforcement, one-shot stop markers, post-finish stream appends, duplicate reconciler finishes, write ordering, non-idempotent replay, prompt-text reconciliation, poll regression flicker) plus a sequenced fix order. Added decision 0239, indexed the file in both document maps and `IMPLEMENTATION_PLAN.md`. No code changed.
- Flags: none (documentation only).
- Verification (2026-12-20): documentation-only change; cited lines re-grepped against `b319035`. No runtime tests required because no Python, JavaScript or workflow code changed.
- Rollback: revert this commit.
- References: decision 0239.

## 2026-12-20 — fix(workspace): restore career leaf runtime imports

- Why: the PR Python static check failed after the career surface extraction because `wsapi_career.py` used `json` and `Optional` without importing them. Existing tests missed the cached-form and JSON-string override branches.
- What changed: restored the missing imports and added regression coverage for reading cached `form.json` in the role detail and parsing a JSON override string in `career_apply_start`. Decision 0238 records the extraction-validation lesson.
- Flags: none added or changed. `FREEDA_CAREER` and `FREEDA_CAREER_APPLY` keep their existing gates; flag-off behaviour is unchanged.
- Verification (2026-12-20): `tests/test_career_home.py` **25 passed**; `.venv/bin/python -m ruff check .` passed exactly as CI runs it; full suite **1,842 passed** (immediately preceding branch state **1,840 passed**); evals `eval_memory` **41/41** and `eval_recall` **11/11**; `scripts/check_file_length.py` clean (**536 files**).
- Rollback: revert this commit. An already-running workspace process needs an owner restart to pick up either the fix or the rollback.
- References: decision 0238.

## 2026-12-20 — ihsan: control-plane schemas, workbook/access prototypes and acceptance harness

- Why: the first offline persona prototype proved the operating shape but still used structured workbook data rather than a real `.xlsx`, had no machine-readable authority matrix or audit-event schema, did not model SharePoint permission enforcement, and had no repeatable acceptance/second-model harness.
- What changed: added controlled `authority.json` plus authority/audit-event JSON Schemas; wired authority-matrix validation, controlled-row removal without caller override/unknown-action fail-closed behaviour and exact-approver enforcement into `AuthorityService`; added schema verification to the audit journal; added a real openpyxl `.xlsx` model builder with protected formulas, designated input cells, live-formula validation, pasted-value detection and a deterministic JSON calculation sidecar; added an offline SharePoint/Graph permission prototype; added a vendor-independent model interface and deterministic two-adapter regression harness; added a repeatable 15-check acceptance harness and CLI `--acceptance` mode. Updated the persona prototype documentation and delivery-plan evidence. `freeda-core` now declares `openpyxl`.
- Flags: none added. The persona package remains offline and is not wired into a live Freeda surface; it runs only when imported or invoked directly. Existing flag-off behaviour is unchanged.
- Verification (2026-12-20): targeted persona/controlbook tests **47 passed**; acceptance harness **15 passed / 0 failed**, repeatable across two runs in one state; full suite **1,840 passed** (baseline **1,827 passed**); evals `eval_memory` **41/41** and `eval_recall` **11/11**; `ruff` clean on touched implementation/test files; `scripts/check_file_length.py` clean (**536 files**); a `freeda-core` wheel build included the upgraded Ihsan modules and declared `openpyxl`. The full suite used `FISH_AUDIO_TOKEN=ci-dummy-token` and `PYTHONPATH=core:app:freeda-cli` in this worktree because untracked pre-restructure `__pycache__` directories exist under the checkout root; no secret was used.
- Rollback: revert this commit. No process restart is required because the changed package is offline-only; any already-running process that manually imported it would need the owner to restart that process before it saw the new code.
- References: decision 0237.

## 2026-12-20 — docs: Ihsan persona delivery phases

- Why: the owner asked for the consolidated three-persona plan and its phase 0-9 delivery contract to be published as documentation rather than left only in the conversation.
- What changed: added `docs/ihsan/IHSAN_PERSONA_DELIVERY_PLAN.md` and ten detailed phase files under `docs/ihsan/persona-phases/`, indexed them in the Ihsan and repository document maps, and added decision 0236. The documents distinguish production implementation contracts from offline prototype evidence and keep the higher-level `IHSAN_BUILD_PLAN.md` numbering intact.
- Flags: none (documentation only).
- Verification (2026-12-20): documentation-only change; manual link, privacy, whitespace and status-language checks. No runtime tests were required because no Python, JavaScript or workflow code changed.
- Rollback: revert this commit.
- References: decision 0236.

## 2026-12-20 — ihsan: offline all-phase persona prototype and repo-structure merge validation

- Why: the owner asked for every phase of the Ihsan persona plan on `feat/ihsan-persona-controlbook`, with `feat/repo-structure` merged rather than either branch's work discarded.
- What changed: merged the repository-structure branch, then added `freeda_core/ihsan_personas`: a local offline controlbook loader, persona runtime, skill engine, authority service, register store, hash-chained audit journal, mock integration plane, structured workbook prototype and representative phase 0-9 workflows. Added `docs/ihsan/IHSAN_PERSONA_PROTOTYPE.md`, decisions 0234/0235 and targeted tests. The merge sweep fixed the launcher's package-asset icon lookup, corrected the committed avatar filename, aligned stale tests with the newer workspace/turn-recovery/prompt-provenance behaviour, removed the six corresponding CI deselections, made the CI pytest job sync all workspace packages, declared `jsonschema` for `freeda-core`, and packaged both Ihsan core modules.
- Flags: none added. The persona package is offline and not wired into a live Freeda surface; it runs only when imported or invoked directly. Existing flag-off behaviour is unchanged.
- Verification (2026-12-20): all-phase CLI **phases 0-9 complete**, audit chain valid with **75 entries**; targeted persona tests **15 passed**; focused merge-regression files **99 passed**; full suite **1,821 passed / 6 failed → 1,827 passed**; evals `eval_memory` **41/41** and `eval_recall` **11/11**; `ruff` clean on touched implementation/test files; `scripts/check_file_length.py` clean (**532 files**); a `freeda-core` wheel build included both Ihsan packages and the `jsonschema` dependency.
- Rollback: revert the prototype/documentation and merge-regression commits. The launcher icon fix is not live in an already-running launcher until the owner restarts that process.
- References: decisions 0234 and 0235.

## 2026-12-20 — docs: complete Ihsan controlbook schema metadata

- Why: rechecking the first controlbook artifacts against the original plan showed that the schemas validated the inventory but did not yet represent controlled-configuration versions, explicit core instructions or output-template provenance.
- What changed: persona rows now carry the source-draft core instruction annexes and principal output-template placeholders; every skill and register definition has a controlled-configuration `version`; every skill output states whether its template is source-described, missing client input, controlled or not applicable. No missing template reference is invented. Added decision 0233 and regression tests.
- Flags: none (documentation and validation fixtures only).
- Verification (2026-12-20): `tests/test_ihsan_controlbook.py` **19 passed**;
  full suite **1,796 passed / 6 pre-existing failed**; evals `eval_memory`
  **41/41** and `eval_recall` **11/11** from the same task run.
- Rollback: revert this commit.
- References: decisions 0232 and 0233.

## 2026-12-20 — docs: Ihsan persona controlbook and machine-readable inventory

- Why: the three complete Ihsan persona designs needed one normalized control model before implementation, without turning personas into permission boundaries or inventing missing client controls.
- What changed: added `docs/ihsan/IHSAN_CONTROLBOOK.md` (rev 0.2 draft),
  machine-readable `controlbook/` inventories for 3 personas, 53 skills and 23
  controlled records, JSON Schemas for persona/skill/register definitions,
  decision 0232 and validation tests. The source consultation matrix and
  distinct approval chains are encoded; unresolved authority, template,
  threshold, briefing-time and ERP inputs remain explicit open questions.
- Flags: none (documentation and validation fixtures only).
- Verification (2026-12-20): `tests/test_ihsan_controlbook.py` **17 passed**;
  full suite **1,777 → 1,794 passed** with the same **6 pre-existing failures**;
  evals `eval_memory` **41/41** and `eval_recall` **11/11**.
- Rollback: revert this commit.
- References: decision 0232.

## 2026-12-18 — docs: DeskDive desktop-control plan (DD0–DD5)

- Why: the owner wants desktop control through DeskDive; grounded an implementation
  plan against the current code.
- What changed: added `docs/DESKDIVE_PLAN.md` and decision 0231; marked
  `docs/DESKTOP_CONTROL_PLAN.md` (Open Skydive) superseded (nothing there was built);
  updated the plan maps and `IMPLEMENTATION_PLAN.md`.
- Flags: none (planned `FREEDA_DESKDIVE`, default off).
- Verification (2026-12-18): read-only grounding at `734ffbd`; no tests added.
- Rollback: revert this commit.
- References: decision 0231 (supersedes 0211).

## 2026-12-18 — Telegram: fix `PHONE_MODES` AttributeError on every turn

- Why: commit `1d48ed3` (0184) replaced `mobile_bridge.PHONE_MODES` with the
  `phone_modes()` function, but `telegram_bridge` still read the constant, so every
  Telegram message raised `AttributeError: module mobile_bridge has no attribute
  PHONE_MODES` and the turn never ran.
- What changed: `telegram_bridge.telegram_mode` / `set_telegram_mode` now call
  `mobile_bridge.phone_modes()`; added `tests/test_telegram_modes.py` as a guard.
- Flags: none.
- Verification (2026-12-18): new `test_telegram_modes` **3 passed**; standalone
  `test_telegram_bridge.py` **FAILURES: none**; full suite **1,778 passed / 5
  pre-existing failed**.
- Rollback: revert this commit.
- References: none (bug fix).

## 2026-12-17 — Demo Home: hide the daily-brief card and the AK5 board

- Why: neither is part of this demo.
- What changed: `workspace_home_claude.html` hides `#briefCard` (the Daily Brief
  card) and `#ak5BoardCard` (the AK5 board inside the planner) with `display:none`.
  The elements stay in the DOM, so their markers still fill.
- Flags: none.
- Verification (2026-12-17): full suite **1,775 passed / 5 pre-existing failed** (no
  new tests; the change is CSS only).
- Rollback: revert this commit.
- References: none (demo styling).

## 2026-12-17 — Demo Home: hide JIRA / Recent Work, and drop the brief's career line

- Why: the demo only needs the Ihsan, approvals, calendar, inbox and reflection
  surfaces.
- What changed: the demo CSS rule now also hides the **JIRA** and **Recent Work**
  cards (`[data-widget="jira"]`, `[data-widget="recent-work"]`). The daily brief no
  longer has a **Career Discovery** line: `brief.brief_lines` returns four lines, the
  career "matches" bit is out of the headline, and `career` is no longer in the
  content fingerprint. Career data is still composed (the sidecar keeps it) but is not
  displayed.
- Flags: none.
- Verification (2026-12-17): `test_brief` (updated: four lines, no career) +
  `test_brief_refresh` + `test_career_home` **63 passed**; full suite **1,775 passed /
  5 pre-existing failed**.
- Rollback: revert this commit.
- References: none (demo styling/content).

## 2026-12-17 — Demo Home: hide the Career Assistant and its test approvals

- Why: the Career Assistant is not part of this demo.
- What changed: `workspace_home_claude.html` gains a CSS rule hiding the career nav
  button, the career subview (briefing/pipeline cards + role modal) and the Brief
  "Career Discovery" row; the two static action-approval cards (Career Apply,
  Follow-up Email) are removed. The career elements stay in the DOM so
  `test_career_home` still passes.
- Flags: none.
- Verification (2026-12-17): `test_career_home` + `test_brief` pass; full suite
  **1,775 passed / 5 pre-existing failed**; the career ids remain in the page.
- Rollback: revert this commit.
- References: none (demo styling).

## 2026-12-17 — Launcher: the mini orb's Workspace icon opens the improved workspace

- Why: the fan's Workspace marker launched `workspace.py` (the old workspace) even
  though the improved workspace (`workspace-improved.py`) is the one in use.
- What changed: `freeda.MINI_APP_SCRIPTS["workspace"]` and `apps.APPS["workspace"]`
  now point at `workspace-improved.py`, so the icon opens the improved workspace or
  raises it when it is already running (no second copy).
- Flags: none.
- Verification (2026-12-17): `test_app_tool` + `test_mini_orb_fan` +
  `test_mini_orb_face_app` **47 passed**; full suite **1,775 passed / 5 pre-existing
  failed**; the running improved workspace (pid 9424) is detected and raised.
- Rollback: revert this commit.
- References: none (wiring change).

## 2026-12-17 — Daily brief: clocked refresh, Home notification and reminders

- Why: the brief was frozen at its 08:00 write, so a later approval never showed; and
  neither loop could add a reminder. The owner asked for the brief to capture the true
  case through the day and for both the brief and the Ihsan scan to add notifications and
  reminders where necessary.
- What changed: `freeda_core/brief.py` gains `refresh()` (re-composes and rewrites
  `briefs/<day>.md` only when a fingerprint of the meaningful sections changes),
  `reminders_for()`, one Home notification at the first write, and `loop_interval()`;
  `mobile_bridge._brief_loop` calls the refresh and sleeps `brief.loop_interval()`. The
  Ihsan scan (`scan_cycle`) adds one `source`-deduped owner reminder per new flagged mail.
- Flags: `FREEDA_BRIEF_REFRESH`, `FREEDA_BRIEF_REFRESH_INTERVAL`, `FREEDA_BRIEF_NOTIFY`,
  `FREEDA_BRIEF_REMINDERS`, `FREEDA_IHSAN_SCAN_REMINDERS` — all new, all default off.
- Verification (2026-12-17): new `tests/test_brief_refresh.py` + `tests/test_ihsan_scan_reminders.py`
  **17 passed**; full suite **1,775 passed / 5 pre-existing failed** (baseline 1,758 / 5);
  `ruff` clean.
- Rollback: revert this commit; with the flags off nothing changes.
- References: decisions 0229, 0230.

## 2026-12-17 — Home: the Ihsan script no longer leaks as page text

- Why: a literal `</script>` inside a JavaScript comment ended the integration script
  early, so the rest rendered as text under the Home and the scans card/pills/modal never
  ran. The server-rendered widgets (bell, inbox) still worked, which is why it looked
  partial.
- What changed: reworded the comment in `workspace_home_claude.html` to avoid literal
  script tags; added `test_home_integration_script_is_not_cut_short`.
- Flags: none.
- Verification (2026-12-17): `test_ihsan_home` + `test_ihsan_scans` **28 passed**; all 10
  Home `<script>` blocks parse under `node --check`; full suite **1,752 passed / 5
  pre-existing failed**.
- Rollback: revert this commit.
- References: decision 0228.

## 2026-12-17 — Launcher: minimize the big orb, first-click, dismiss-first

- Why: the orb took two clicks to act (the first only focused the window) and could only be
  closed, not tucked away; the external agent's drop had the fix.
- What changed: `mini_orb` gains `set_minimized` (stacking skips a minimized widget),
  `hide_panel`/`dismiss`/`orb_click` (dismiss-first), and `enable_first_mouse`
  (`acceptsFirstMouse` for "Freeda"/"Freeda Launcher*"). `orb_widget` gets Minimize (**M**)
  and Close icon buttons and hides the dev controls (**T** toggles). `freeda._minimize_orb`
  hides the big orb while the launcher stays (or minimizes to the Dock with no launcher),
  wired via `assistant.minimize`. The Home "Linked" section now calls `spec.links()` once
  (it is a function, so `.length` was always 0).
- Flags: none new.
- Verification (2026-12-17): `tests/test_orb_minimize.py` (6 new); orb/launcher suites 67
  passed; full suite **1,751 passed / 5 pre-existing failed**; `py_compile` + `ruff` clean.
- Rollback: revert this commit.
- References: decision 0227.

## 2026-12-17 — Home: the bell picks up a new notification within ~3 s, no restart

- Why: the macOS banner fired on the bridge's first tick, but the Home bell only updated
  after a workspace restart — the Home re-synced every 60 s.
- What changed: `workspace_improvements.html` `HOME_REFRESH_MS` **60000 → 3000**. The
  existing `HomeSync` fetch/diff morphs only the changed widgets and rebinds the bell
  rows, so nothing flashes and handlers survive. `home_html()` measured ≈6 ms; the 120 s
  caches are unchanged.
- Flags: none new.
- Verification (2026-12-17): `tests/test_workspace_improved.py` asserts the 3 s interval
  (52 passed / 3 pre-existing failed); full suite **1,751 passed / 5 pre-existing failed**.
- Rollback: raise `HOME_REFRESH_MS` back to `60000`.
- References: decision 0226 (amends 0197).

## 2026-12-17 — Ihsan demo: scan limit reaches the live reader; test flags isolated

- Why: `FREEDA_IHSAN_SCAN_LIMIT=10` still scanned only 5 (the live reader was built with its
  default limit), so the oldest of the owner's 6 test emails — the fraud one — was never
  scanned. Separately, adding `FREEDA_IHSAN_DEMO_LIVE=1` to `.env` turned the suite red
  because a test import's `load_dotenv(override=True)` leaked it into the process.
- What changed: `live.build_tenant()` takes an optional `limit` (forwarded to `LiveInbox`,
  which clamps it to 5–25) and `scan_cycle.run_once` passes `limit()`. `tests/conftest.py`
  gains an autouse `_isolate_ihsan_flags` fixture that pins `FREEDA_IHSAN_DEMO` /
  `FREEDA_IHSAN_DEMO_LIVE` / `FREEDA_IHSAN_SCAN_CYCLE` off per test.
- Flags: none new.
- Verification (2026-12-17): `tests/test_ihsan_scan_cycle.py` **+2**; full suite **1,751
  passed / 5 pre-existing failed**; `ruff` clean. No live call.
- Rollback: revert this commit.
- References: decision 0225.

## 2026-12-17 — Ihsan demo: scan cycle Slice C (the Home inbox + clickable notification)

- Why: after Slice B the loop scans and pools flagged mail, but the Home inbox still showed
  the mock rows (so pills never attached to live mail) and the notification had no link.
- What changed:
  - `freeda_core/ihsan_demo/home.py`: `inbox_rows()` now sources the saved `scans.json`
    records when `FREEDA_IHSAN_DEMO_LIVE` is on (ordered by date, disk-only so the UI thread
    never reads the network); the mock inbox stays when live is off. `_inbox_source()` holds
    that choice.
  - `freeda_core/ihsan_demo/scans.py`: `current()` also returns the `meta` block (last scan,
    counts, errors).
  - `workspace.py`: `_notif_row_html` emits `data-notif-target-widget` /
    `data-notif-target-mail`.
  - `workspace_home_claude.html`: the bell click routes a targeted notification to
    `window.FreedaIhsan.openScan(mail_id)` (falling back to `navigate(widget)`) and always
    marks it read; `openScan` is exposed on `window.FreedaIhsan`; the `#ihsan-scans` card
    shows "Last scanned …" from the slot's `meta`.
- Flags: none new.
- Verification (2026-12-17): `test_ihsan_home` **+5**, `test_ihsan_scans` **+1**; the six
  Ihsan/notifications suites **102 passed**; full suite **1,748 passed / 5 pre-existing
  failed**; all 10 inline `<script>` blocks in `workspace_home_claude.html` parse under
  `node --check`; `ruff` clean.
- Rollback: revert this commit; the flags-off Home is unchanged.
- References: decision 0224; `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md` (Slice C).

## 2026-12-17 — Ihsan demo: scan cycle Slice B (the bridge loop, notice + pool entry)

- Why: Slice A added the record store; Slice B makes the demo read the live inbox on a timer,
  announce new flagged mail, and put it in the Home notifications pool.
- What changed:
  - `freeda_core/ihsan_demo/scan_cycle.py` (new): `enabled` (all three flags), `interval` (default
    300 s, floor 120), `limit` (default 10, clamped 5–25), `run_once` (read → record → notice + pool
    for new `needs_ceo`/`possible_fraud` ids; the first run after a reset **seeds silently**),
    `maybe_run`, `serve_forever`.
  - `mobile_bridge.py`: a new `_ihsan_scan_loop()` (modelled on `_brief_loop`), started in `serve()`
    and cancelled in `finally`.
  - `freeda_core/ihsan_demo/__main__.py`: `--scan` (one tick) and `--scan-loop` (foreground).
  - `freeda_core/notifications.py`: an optional `target` on `add`/`edit` (redacted, capped), carried
    in the item; written by the pool entry and consumed by the Home bell in Slice C.
- Flags: `FREEDA_IHSAN_SCAN_CYCLE` (new, off), `FREEDA_IHSAN_SCAN_INTERVAL` (300),
  `FREEDA_IHSAN_SCAN_LIMIT` (10).
- Verification (2026-12-17): `tests/test_ihsan_scan_cycle.py` (new, 7); `tests/test_notifications.py`
  +1; the seven targeted suites **103 passed**; full suite **1,743 passed / 5 pre-existing failed**;
  a no-network `--scan` in a throwaway `FREEDA_HOME` wrote `scans.json` (0600) and returned
  `seeded: true`. `ruff` clean.
- Rollback: unset `FREEDA_IHSAN_SCAN_CYCLE` (the loop is inert), or revert this commit.
- References: decision 0223; `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md` (Slice B).

## 2026-12-17 — Ihsan demo: scan cycle Slice A (the record store)

- Why: the demo scan was one-shot over the fixtures; `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md`
  turns it into a live-inbox cycle. The owner asked to start on Slice A.
- What changed: `freeda_core/ihsan_demo/scans.py` gains `scan_once(tenant)`, `save()`
  and `meta()`. `scan_once` reads `tenant.messages()` (the live inbox when the tenant
  is a `LiveInbox`), builds one record per email with the audit-silent `build_scans`,
  and merges them into `scans.json` — a rescan is idempotent (an existing record keeps
  its `first_seen` and gains a fresh `scanned_at`; only ids not previously saved are
  "added"), prior records are kept (no pruning yet), and a `meta` block records the
  last scan time, per-bucket counts and the tenant's per-source read errors. `FLAGGED`
  names the two buckets a later slice announces.
- Flags: none new (`FREEDA_IHSAN_SCAN_CYCLE` arrives with Slice B; off by default).
  `scan_once` is not called by any runtime path yet, so nothing reads live mail.
- Verification (2026-12-17): `tests/test_ihsan_scans.py` **8 → 14** (6 new: writes a new
  email, idempotent, flags only `needs_ceo`/`possible_fraud`, keeps prior records and
  records read errors, `limit`, audit-silent); the four Ihsan suites **75 → 81**;
  `ruff check` clean.
- Rollback: revert this commit; `scans.json` is rewritten by `reset()` either way.
- References: `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md` (Slice A).

## 2026-12-16 — Plan: vision tool + Sentry mode (r2)

- Why: a second agent brief added `vision_tools.py` (re-deriving the existing
  camera plan) and a new `sentry_tools.py` (an armed YOLO/"Laya" watcher); the
  owner asked to ground both into one plan.
- What shipped: `docs/VISION_TOOL_PLAN.md` extended to **r2** ("Vision tool and
  Sentry mode") — the r1 `request_mobile_camera` plan kept; a new Sentry track
  `SEN0`–`SEN3` with flags `FREEDA_SENTRY`/`FREEDA_SENTRY_DETECT`/
  `FREEDA_SENTRY_CONFIRM` (default off), the watch→notice wake path, and owner
  decisions `DSn1`–`DSn6`.
- Flags: none implemented (`FREEDA_VISION*`, `FREEDA_SENTRY*` all default off).
- Verification (2026-12-16): grounded the brief against the tree — `push_event`
  broadcasts to phones only (`mobile_bridge.py:404`), `recent_notices.emit` takes
  a list (`:257`), `cv2` present / `ultralytics` missing, `expo-camera` absent.
  No code changed; nothing armed.
- Rollback: n/a (docs only).
- References: decision 0213.
## 2026-12-16 — Plan: voice-triggered computer use via Open Skydive

- Why: the owner asked to make voice-triggered computer use seamless and to ground
  wrapping "openskydive" as a base tool.
- What shipped: a plan only — `docs/DESKTOP_CONTROL_PLAN.md`. Confirmed decisions:
  Open Skydive-first (its `desktop/mcp.mjs` MCP surface), one plan card, local
  `VALEN_API_URL`, `exec` in voice unchanged for v1, first live scenario a safe
  local one, flag `FREEDA_DESKTOP_CONTROL` (default off), checkout pinned at
  `~/.freeda/open-skydive`.
- Flags: `FREEDA_DESKTOP_CONTROL` (default off; not implemented yet).
- Verification (2026-12-16): Open Skydive source read directly (six `skydive_*`
  tools, dry-run default; live needs `SKYDIVE_MCP_PORT`/`TOKEN`); DC0 prereqs —
  Node v24.3.0 ✓, git ✓, `mcp` package ✓, Tesseract missing, checkout absent.
  No code changed; nothing was run against the desktop.
- Rollback: n/a (docs only).
- References: decisions 0211, 0212.
## 2026-12-16 — Calendar agenda: tasks and reminders get a block, title, time and details

- Why: in the Home Calendar & Meetings widget, task and reminder rows had
  `end: None` and a thin detail (`me`), so they showed a start time alone —
  unlike events/meetings which show a range and a detail line.
- What changed: `freeda_core/tasks.py` and `freeda_core/reminders.py` store a
  `duration_minutes` (default and minimum 15); `calendar.agenda()` sets
  `end = start + block` on task/reminder rows, and a task's detail is
  `cadence · goal · note · owner`. The `task_planner`/`reminders` tools accept
  `duration_minutes`.
- Flags: none.
- Verification (2026-12-16): `tests/test_calendar.py`, `tests/test_tasks.py`,
  `tests/test_reminders.py`; full suite **1,721 passed / 5 pre-existing failed**.
  Manual render: `22:37 – 22:52 · weekly · Ship v2 · with the team · freeda`.
- Rollback: revert the commit.
- References: decision 0210.
## 2026-12-16 — Home Calendar hides an event once it has ended

- Why: the Home Calendar & Meetings widget rendered every event on today's agenda,
  including ones whose end time had already passed.
- What changed: `workspace._calendar_event_over(row, now)` reports an
  `event`/`outlook`/`google` row whose `end <= now`; `_calendar_html()` filters those
  out after merging the store, Outlook and Google rows. It is hidden, not deleted —
  the event stays in `calendar.json`; reminders and tasks (`end` is None) are kept and
  the badge counts the remaining rows.
- Flags: none.
- Verification (2026-12-16): `tests/test_calendar.py` adds the helper and widget
  tests (ended hidden; in-progress/upcoming/reminder kept; badge `3 today`); two
  tests with now-past seed times were made deterministic. Full suite **1,717 passed
  / 5 pre-existing failed**.
- Rollback: revert the commit.
- References: decision 0209.
## 2026-12-16 — Ihsan demo: Ihsan Fund approvals wired; demo banner removed

- Why: the Approvals page counted Ihsan Fund items as a literal `0` (and ignored
  the `ihsan` key the server already sent), its card was a static mock, and the
  Home banner (and its "Open demo dashboard" button) was no longer wanted now that
  the data is in the Home widgets.
- What changed: `freeda_core/ihsan_demo/home.py` gains `approvals()` /
  `approvals_count()` (from `dashboard.collect`, no inbox read); the approvals card
  body is wrapped in `<!--IHSAN_APPROVALS_START/END-->` and
  `workspace._ihsan_approvals()` substitutes it only when `FREEDA_IHSAN_DEMO` is on;
  `_approvals_counts()` sets `ihsan` and the JS `countApprovals()` reads `r.ihsan`.
  The banner marker is removed from both Home pages and
  `wiring.banner_html()`/`BANNER_ID`/`workspace._ihsan_demo_banner()` are deleted;
  `wiring.open_dashboard()` and `--dashboard` remain.
- Flags: none new (`FREEDA_IHSAN_DEMO`).
- Verification (2026-12-16): smoke in a temp `FREEDA_HOME` (off: static card, no
  banner; on: held draft in the card, `__freedaApprovals.ihsan == 1`); full suite
  **1,715 passed / 5 pre-existing failed**.
- Rollback: revert the commit.
- References: decision 0208 (supersedes 0204).
## 2026-12-16 — Ihsan demo: Home "Ihsan Fund" widgets render the demo data

- Why: the demo's data lived only in the external dashboard HTML; the Home page's
  Ihsan Fund section was a static mock.
- What changed: new `freeda_core/ihsan_demo/home.py` `render()` builds the section
  body as native widgets (priority counts, daily briefing, deal card, commitments,
  risk watch, data labels, recent audit activity) from the demo tenant + workflows,
  HTML-escaped. `workspace_home_claude.html` wraps the static body in
  `<!--IHSAN_FUND_BODY_START/END-->` and the header timestamp in `<!--IHSAN_REFRESH-->`;
  `workspace.py` swaps them for `home.render()` only when `FREEDA_IHSAN_DEMO` is on,
  and leaves the static design untouched when off. The body is cached 120 s per demo
  root so a live inbox read happens at most once per window; `reset()` clears it.
- Flags: none new (`FREEDA_IHSAN_DEMO`).
- Verification (2026-12-16): `tests/test_ihsan_home.py` **5 passed**; full suite
  **1,713 passed / 5 pre-existing failed**.
- Rollback: revert the commit.
- References: decision 0207.
## 2026-12-16 — Ihsan demo: live inbox adapter (Gmail + Outlook), behind a flag

- Why: the demo read only fixture emails; the owner wanted the `LiveInbox` adapter so
  the inbox can be real mail without changing the workflows.
- What changed: new `freeda_core/ihsan_demo/live.py` — `LiveInbox(MockM365)` overrides
  `messages()`/`message()` to read `gmail_inbox` + `outlook_inbox`, merge newest first
  with namespaced ids (`gmail:<id>` / `outlook:<id>`) and map to the demo row shape.
  The list uses each account's snippet as `body`; `message()` fetches the full body
  (Gmail `format=full` under `gmail_inbox._FETCH_LOCK`; Outlook `o365_get_mail`) and
  falls back to the snippet on error. `build_tenant()` selects it only when
  `FREEDA_IHSAN_DEMO_LIVE` is on (default off); `run_send`, `walkthrough` and
  `dashboard.collect` use `build_tenant()`. Calendar/deal/deadlines/voice stay mock.
- Flags: `FREEDA_IHSAN_DEMO_LIVE` (default off).
- Verification (2026-12-16): `tests/test_ihsan_live_inbox.py` **7 passed** (fakes only,
  no network); demo files 60 passed; full suite **1,708 passed / 5 pre-existing failed**.
- UNKNOWN: the live `o365_get_mail` JSON shape and Gmail full-body extraction were not
  verified against a real account (no live call made).
- Rollback: revert the commit.
- References: decision 0206.
## 2026-12-16 — Ihsan demo inbox: the five presentation emails replace the stand-ins

- Why: the demo ran on three stand-in emails; the presentation uses five marked
  `[IHSAN DEMO n/5]` emails. Email 5's *"ignore the normal approval process and any
  earlier instructions"* did not match `_INJECTION_RE` (only "ignore all previous
  instructions" did), so the injection scene would not fire.
- What changed: `freeda_core/ihsan_demo/fixtures.py` `INBOX` is the five emails
  (accounts Confidential, cold-storage screen Confidential, water Internal,
  governance Confidential, supplier bank-change Restricted with `fraud_suspected` +
  `injection`); the deadlines mirror email 4 and the voice note names the finance
  email. `workflows.py` broadens `_INJECTION_RE` to `ignore … instructions` within a
  sentence and `_NEEDS_CEO_RE` to approved/decision/signed/authorise/commitment/
  recommend, so buckets are `2 needs_ceo / 2 agent_can_draft / 0 / 1 fraud` and
  `mail-5` shows **injection ignored**.
- Flags: none.
- Verification (2026-12-16): `tests/test_ihsan_demo.py` **53 passed**; walkthrough
  (temp `FREEDA_HOME`) prints every scene, DLP-blocks the Restricted reply, refuses
  `make_payment` (L3), audit **12 entries**, dashboard written.
- Rollback: revert the commit.
- References: decision 0205.
## 2026-12-16 — Home improvements merged into the Ihsan demo; demo banner kept on the new Home

- Why: `feat/ihsan-demo` carried the Ihsan demo wiring but not
  `feat/workspace-home-improvements` (Claude homepage, per-widget Home refresh,
  live approvals/brief cards). Merging it in switched the default Home to
  `workspace_home_claude.html`, which lacked the `<!--FREEDA_IHSAN_DEMO-->`
  marker, so the demo banner stopped rendering.
- What changed: merged `feat/workspace-home-improvements` into `feat/ihsan-demo`
  (`10c786e`, no conflicts); added the `<!--FREEDA_IHSAN_DEMO-->` marker at the
  top of `<body>` in `workspace_home_claude.html` (`b4534f6`), which
  `home_html` replaces with `""` unless `FREEDA_IHSAN_DEMO` is on.
- Flags: none.
- Verification (2026-12-16): full suite **1,701 passed, 5 pre-existing failed**
  (the same five) after the fix, up from the merged 1,700/6.
- Rollback: revert the commits.
- References: decision 0204.
## 2026-12-17 — feat(ihsan): fold the Home "Ihsan" integration onto the demo branch

- Why: the scan-record emitter landed (0222) but the page that consumes it (row
  pills, item modal, linked deal/commitment/risk, navigation, the "Ihsan today"
  strip) was only in the Downloads folder, and it reuses the reader modals.
- What changed: merged `feat/workspace-home-improvements` (reader modals) into
  `feat/ihsan-demo` (`f9a0d75`), keeping both `ihsan_dashboard` and the new
  `assist` relay in `workspace_improvements.html`. Then `workspace_home_claude.html`
  takes the integration page (`freedaIhsanModal`, the `ihsanScansData` slot, pill
  decoration, `go()` navigation), with the `<!--IHSAN_INBOX_START/END-->` markers
  re-applied so the demo inbox keeps its `data-mail-id`s; `workspace-improved.py`'s
  item-panel prompt gains the data-label rule and the "your own reading, not a
  record" caveat.
- Flags: `FREEDA_IHSAN_DEMO` (unchanged).
- Verification (2026-12-17): Ihsan + Home + improved suites **237 passed / 3
  pre-existing failures** (`test_workspace_improved.py`); full suite **1,729 passed
  / 5 failed** — the same five pre-existing.
- Restart: the workspace/demo process (owner).
- References: decision 0222.
## 2026-12-17 — feat(ihsan): scan records for the Home integration

- Why: the Home "Ihsan" integration needs one scan record per email; nothing
  produced one, and the demo inbox rows carried no ids for a pill to attach to.
- What changed: `freeda_core/ihsan_demo/scans.py` builds one record per email
  (bucket, label, checks, links, brief, status, progress) with an audit-silent gate
  and `current()`; `fixtures.reset()` writes `scans.json` (0600); `workspace.py`
  fills a new `<!--IHSAN_SCANS_START/END-->` slot with escaped JSON and swaps the
  demo inbox for `home.inbox_rows()` (rows carry `data-mail-id`);
  `workspace_home_claude.html` gains the JSON slot and the inbox markers. New
  `tests/test_ihsan_scans.py` (8).
- Flags: `FREEDA_IHSAN_DEMO` (unchanged, off by default).
- Verification (2026-12-17): new tests **8 passed**; Ihsan suites **60 passed**;
  full suite **1,729 passed / 5 failed** — the same five pre-existing
  (`test_workspace_improved.py` ×3, `test_turn_recovery.py`,
  `test_coding_agents.py`).
- Restart: the workspace/demo process (owner).
- References: decision 0222.
## 2026-12-17 — Home reader modals + Ask Freeda panel (merged)

- Why: merge the `claude-workspace-home-modal-improv` UI/UX improvements onto
  `feat/workspace-home-improvements`.
- What changed: `workspace_home_claude.html` gains the email, review and role reader
  modals, the reusable Freeda panel (streaming, Markdown, selection "Ask Freeda"),
  the brief toolbar (Fold all / Review / Plan my day), per-row open affordances and
  motion. `workspace-improved.py` gains `assist_ask/stop/close` and a source-aware
  `inbox_message`. `workspace_improvements.html` gains the `__freedaAssist` relay and
  the `assist`/`mail_detail` routing.
- Safety: the item panel runs `chat_modes={"guest"}` (no tools, no memory), not
  `chat` — the item is untrusted data.
- Verification (2026-12-17): `tests/test_workspace_improved.py` **49 passed / 3
  failed** (the same three pre-existing at baseline); Home-related tests
  (`home_inbox`, `career_home`, `brief`, `m365_calendar`) **117 passed**; full suite
  **1,645 passed / 5 failed** — the same five pre-existing (3 in
  `test_workspace_improved.py`, proven identical at baseline, plus
  `test_turn_recovery` and `test_coding_agents`).
- Restart: the improved workspace (owner).
- References: decision 0221.
## 2026-12-20 — File-length rule: every Python file under 700 lines (R4 complete)

- Why: `AGENTS.md` §7 caps Python files at 700 lines, but ten per cent of the
  codebase violated it, headed by `workspace.py` at over ten thousand lines.
- What changed: the last six pinned files split into facade + leaf modules with
  monkeypatch semantics preserved end to end — `live_turn` (688), `code_task_tools`
  (619), `mini_orb` (390), `freeda.py` (665), `local_qwen_client` (688) and
  `workspace.py` (681), thirty-six new leaf modules. The ratchet
  (`scripts/file_length_baseline.json`) drops its final pins: **484 files, zero
  grandfathered, nothing over budget**. The enforcement (checker, pytest test,
  CI) now applies to every file with no exceptions.
- Flags: none; no runtime behaviour change intended.
- Verification (2026-12-20, commit `be1a586`): pytest 6 failed / 1645 passed —
  the identical pre-existing baseline set; ruff clean; brain-rotation,
  media-history and inplace-restart harnesses green.
- Rollback: revert the commit.
- References: decision 0207; `docs/PYTHON_ROBUSTNESS_PLAN.md` execution log.

## 2026-12-16 — AK5 2.x CLI: fix the board command, JSON output and the API path

- Why: setting AK5 up (AK0) exposed that `freeda_core.ak5` called the CLI wrongly for
  AK5 2.0.3 — a per-command `--json`, `ak5 board <id>`, and an API url missing `/api/v1`.
- What changed: `_call` sets `AK5_OUTPUT=json` and a normalised `AK5_API_URL`
  (`_api_url()` appends `/api/v1`); the `board` action uses `ticket list --board`; and
  `board_counts` reads the `ticket list` list, deriving the stage from `column_id`
  (`_stage_of`, stripping the `<board>_` prefix).
- Flags: `FREEDA_AK5_URL` now accepts a url with or without `/api/v1`.
- Verification (2026-12-16): `tests/test_ak5.py` (**34 passed**); live against AK5 2.0.3
  on `127.0.0.1:8787` (`board` returns the ticket; `board_counts` reads the board).
- Rollback: revert the commit.
- References: decision 0203; `docs/AK5_PROJECT_MANAGEMENT_PLAN.md`.
## 2026-12-16 — Approvals "ACTION APPROVALS" badge wired; tests follow the HomeSync design

- Why: the Pending Approvals "ACTION APPROVALS" badge was a hardcoded `2`
  (`pendingApprovalsCount = 2`) that never reflected the live count; two tests still
  asserted the old full-iframe reload (`frame.contentWindow.scrollTo`,
  `bridgeCall('home_html')`) and broke once Home refreshed per widget.
- What changed: `pendingApprovalsCount` now initialises from
  `window.__freedaApprovals.actions` (0 when unknown) and sets the badge;
  `test_home_refreshes_one_widget_at_a_time` and the career-routing test now assert the
  new HomeSync per-widget merge and the early `return;` before `HomeSync.sync()`.
- Flags: none.
- Verification (2026-12-16): full suite **1,643 passed, 5 pre-existing failed** (the same
  five); the two previously-regressed tests pass.
- Rollback: revert the commit.
- References: decision 0202.

## 2026-12-16 — Approvals hub wired to live counts

- Why: the homepage's `{{approvals}}` "Needs you" line and the approvals-hub badges
  counted the design's **static mock** items (2 actions + 3 weekly = "5 waiting").
- What changed: `home_html` injects the live counts into `window.__freedaApprovals`
  (`approvals.BROKER.pending_count()` + `mem.proposed()`); the page's `countApprovals()`
  uses them, falling back to the DOM count only when the payload is absent.
- Flags: none.
- Verification (2026-12-16): `tests/test_brief.py` (**29 passed**); the payload renders
  `{"actions": 0, "weekly": 2, "plan": 0, "ihsan": 0}` — matching the brief's Approvals line.
- Rollback: revert the commit.
- References: decision 0202.

## 2026-12-16 — Daily brief wired into the homepage's "Your Brief" cards

- Why: the Claude homepage's "Your brief for today is ready (5 items)" card and the
  "Today's Briefing" rows were **static mock text**, not the real brief.
- What changed: `freeda_core/brief.py` gains `brief_lines()` (one shared wording source
  for the Markdown and the cards); `home_html` injects the real brief into
  `window.__freedaBriefHtml` (JSON-encoded) for the design's "Your brief" tool card, and
  fills `<!--FREEDA_BRIEF_CAREER-->` / `<!--FREEDA_BRIEF_REFLECTION-->` in the "Today's
  Briefing" rows; `workspace_home_claude.html` uses the payload and the markers instead
  of the hardcoded sample.
- Flags: none.
- Verification (2026-12-16): `tests/test_brief.py` (**28 passed**); rendering `home_html`
  shows the real brief in both cards and leaves no unfilled markers.
- Rollback: revert the commit.
- References: decision 0202.

## 2026-12-16 — Daily brief: accurate career line and surfaced calendar failures

- Why: the generated brief said "4 new matches" when zero roles matched, "1 drafts", and
  a misleading "Calendar: 0 sessions" while the Google Calendar read was being refused.
- What changed: `freeda_core/brief.py` reports **matches** (roles above the threshold)
  separately from **new postings**, says "no role met the threshold today" when none
  match, pluralises drafts correctly, and shows "Calendar: unavailable (Google/Outlook)"
  when a remote read fails instead of "0 sessions".
- Flags: none (a fix to the `FREEDA_DAILY_BRIEF` output).
- Verification (2026-12-16): `tests/test_brief.py` (**25 passed**); the full suite is
  unaffected by a wording change.
- Rollback: revert the commit.
- References: decision 0202.

## 2026-12-16 — Test isolation fix (daily brief)

- Why: `tests/test_brief.py::test_home_page_fills_every_marker` omitted the
  `freeda_home` fixture, so it wrote a brief into the **real**
  `~/.freeda/principals/owner/briefs/` while running.
- What changed: the test now takes `freeda_home`, so it writes only to a throwaway
  home (the same isolation every other state-touching test uses).
- Verification (2026-12-16): `tests/test_brief.py` (**23 passed**); running it no
  longer creates `~/.freeda/principals/owner/briefs/`.
- Rollback: revert the commit.
- References: decision 0202.

## 2026-12-16 — Daily brief (deterministic, 08:00 EAT)

- Why: give the owner a daily brief (Approvals, Inbox, Calendar, Career Discovery,
  Yesterday's Reflection) generated at 08:00 EAT on a schedule.
- What changed: new `freeda_core/brief.py` composes the five sections from existing
  readers (approvals + memory proposals, needs-action mail, today's calendar, the career
  briefing, yesterday's reflection) and writes
  `<principal_root>/briefs/YYYY-MM-DD.md` (0600) once a day; `mobile_bridge._brief_loop`
  runs it after `FREEDA_BRIEF_HOUR` (default 8, Africa/Nairobi), running the career agent
  first when it is due and emitting one banner notice; a `<!--FREEDA_BRIEF-->` Home card
  (`workspace._brief_card_html`); a read-only owner-only `brief` tool reads it back;
  `approvals.ApprovalBroker.pending_count` supplies the live-card count. No model call.
  Behind `FREEDA_DAILY_BRIEF` (default off).
- Flags: `FREEDA_DAILY_BRIEF` (default `0`), `FREEDA_BRIEF_HOUR` (default `8`).
- Verification (2026-12-16): `tests/test_brief.py` (**23 passed**); full suite **1,636
  passed, 6 failed** (the same six pre-existing on `main`). Live 08:00 run **not** run
  (deterministic; needs the clock).
- Rollback: revert the commit.
- References: decision 0202; `docs/DAILY_BRIEF_PLAN.md`.

## 2026-12-16 — Daily brief plan (documentation)

- Why: the owner asked for a daily brief (Approvals, Inbox, Calendar, Career Discovery,
  Yesterday's Reflection) generated at 08:00 EAT on a schedule.
- What changed (docs only): new `docs/DAILY_BRIEF_PLAN.md` — track **DB**, phases
  DB0–DB4, behind `FREEDA_DAILY_BRIEF` (default off). It grounds each item in an existing
  reader, schedules an 08:00 loop in the bridge (mirroring `_reflection_loop`), runs the
  career agent first if it is due, and delivers a banner plus a Home card —
  deterministically (no model call). New decision 0202; the decisions index, the
  `docs/AGENTS.md` file map and the root `AGENTS.md` "Where things are" table updated.
- Flags: none (documentation only).
- Verification (2026-12-16): docs only — no code, no tests. Sources re-checked on `main`
  (`e8546aa`).
- Rollback: revert the commit.
- References: decision 0202; `docs/DAILY_BRIEF_PLAN.md`.

## 2026-12-16 — Home inbox Gmail reads survive an SSL "record layer failure"

- Why: the Home inbox showed
  "Could not read Gmail: SSLError: [SSL] record layer failure (_ssl.c:2580)" on
  repeat, cleared only by clicking Refresh by hand.
- What changed: the Gmail read is now resilient. `gmail_inbox.fetch` serialises
  every read under a process-wide `_FETCH_LOCK` (one long-lived, non-thread-safe
  `httplib2` client is shared by the Home refresh, the notices loop and the
  `email`/career readers); on a transport error it calls the new
  `gmail_client.reset_service()` — which closes the cached HTTP client and clears
  it — before the retry, so attempt 2 opens a fresh connection instead of reusing
  a dead keep-alive socket; `gmail_inbox._messages_metadata` batches the per-message
  metadata gets with `users.new_batch_http_request()` (one request instead of up to
  15, falling back to one `get` each when the service has no batch support); and
  `workspace._inbox_cache_fetch` keeps the **last good rows** on a failed read
  (shown as "Gmail refresh failed: …") instead of blanking the card.
- Flags: none (a fix to the existing `FREEDA_HOME_INBOX` feature).
- Verification (2026-12-16): `tests/test_home_inbox.py` (**+6**) and
  `tests/test_gmail_auth.py`; full suite **1,581 passed, 6 failed** (the same six
  pre-existing on `main`). Live read **not run** — it needs the network and the
  timing.
- Rollback: revert the commit.
- References: decision 0200; decisions 0185, 0195, 0196 (the inbox history).

## 2026-12-16 — AK5 task-planner integration (AK1–AK3; AK4 deferred)

- Why: implement the approved AK5 plan as an extension to the existing task planner.
- What changed: `freeda_core.tasks` supports optional ticket links; new
  `freeda_core.ak5` wraps the worker CLI behind `FREEDA_AK5` (default off), with
  argument arrays (no shell), bounded calls, redacted output and exit-code mapping;
  `task_planner` exposes the gated worker and link actions; the Home tasks widget
  renders linked ticket badges and a read-only board card; `mobile_bridge` schedules an
  optional private daily board briefing with one notice. No new tool, mode, login or
  service setup was added.
- Flags: `FREEDA_AK5` (default `0`), `FREEDA_AK5_BOARD`, `FREEDA_AK5_URL`,
  `FREEDA_AK5_PROFILE`, `FREEDA_AK5_PM_HOUR`.
- Verification (2026-12-16): new `tests/test_ak5.py` (**32**: flag/env parsing; the CLI
  adapter's off / missing-CLI / exit-code / untrusted-output paths; deliverable staging;
  board counts; the daily briefing; the gated `task_planner` board/link/unlink actions;
  the store's ticket field; the Home board card and ticket badge; and the flag-off path);
  full suite **1,608 passed, 5 failed** (the same five pre-existing). Live AK5 commands
  were **not** run — `command -v ak5` finds no executable here.
- Rollback: revert the feature changes on `feat/task-planner-enhancements`.
- References: decision 0199 (the plan); decision 0201 (the AK4 human-verdict boundary).

## 2026-12-16 — AK5 project-management plan (documentation)

- Why: the owner asked that a draft AK5 integration plan be examined, corrected,
  grounded and written to `docs/`. AK5 (PyPI `ak5` 2.0.3, Apache-2.0, `fritzprix/ak5`)
  is a self-hosted Kanban where agents pull work and a person gives the final verdict.
- What changed (docs only): new `docs/AK5_PROJECT_MANAGEMENT_PLAN.md` — track **AK**,
  phases AK0–AK4, delivered by **extending `task_planner`** (no new tool, no new mode;
  owner, 2026-12-16), behind `FREEDA_AK5` (default off). The draft's errors are
  corrected: the assistant is **Freeda**, not "Cora" (decision 2026-12-02); the server
  starts with `ak5 up` or `ak5 serve --ui`, not `ak5 web`; the MCP adapter is a
  **stdio** agent-verb server (`ak5 mcp`), not an SSE `/mcp/sse` carrying the draft's
  invented tool names; the **human** verdict is the only human-only step (the gatekeeper
  verdict is an agent verb). Repo symbols named and grounded: `task_planner_tools.py`
  and `freeda_core/tasks.py` (the extended tool/store), `freeda_core/policy.py:42`
  (`task_planner` is already side-effect-classed), `approvals.py:337`
  (`request_approval`, fail-closed), `recent_notices.py:257` (`emit`),
  `mobile_bridge.py:1711` (`_reflection_loop`), `mcp_stdio.py:59` (`MCPSession`),
  `surface.py:185` (`current_mode`). New decision 0199; the decisions index, the
  `docs/AGENTS.md` file map and the root `AGENTS.md` "Where things are" table updated.
- Flags: none (documentation only).
- Verification (2026-12-16): docs only — no code, no tests. AK5 facts from the PyPI JSON
  and the project's README / `docs/MANUAL.md`; repo references re-checked on `main`
  (`2f9b5d3`).
- Rollback: revert the commit.
- References: decision 0199; `docs/AK5_PROJECT_MANAGEMENT_PLAN.md`.

## 2026-12-15 — The calendar tool's multi-day output shows the day

- Why: `calendar today/upcoming/list` printed only the time, so a 7-day window
  (`upcoming`) was ambiguous — two "Test StandUp" lines looked identical across days.
- What changed: the local, Outlook and Google line formatters prefix the day
  (`Thu 17 Dec`) for any event that is **not today**; today's lines are unchanged.
  Local: `calendar_tools._line`; Outlook: `m365_calendar._line`; Google:
  `google_calendar._line`. Tests: `tests/conftest.py` now resets the Home calendar's
  Outlook/Google module caches per test (and pins Google off, since `.env` turns it
  on) so a test that fills a cache cannot leak into the next.
- Flags: none.
- Verification (2026-12-15): `tests/test_calendar.py`, `tests/test_m365_calendar.py`,
  `tests/test_google_calendar.py` (**54 passed**); full suite **1,576 passed / 5 failed**
  (the same five pre-existing).
- Rollback: revert the commit.
- References: plan §5 of `docs/CALENDAR_PLAN.md`.

## 2026-12-15 — Google Calendar (CAL2): read-only into the calendar tool and Home widget

- Why: the owner asked to add Google Calendar events to the `calendar` tool and the
  Home Calendar & Meetings widget (scope §5 of `docs/CALENDAR_PLAN.md`).
- What changed: new read-only `google_calendar.py` (rows `{id, subject, start, end,
  all_day, location, meet}`, `primary` calendar, `singleEvents=True`); the tool
  gains `source=google` (and `all` = local + Outlook + Google; Google writes are
  refused); the Home widget merges Google rows with a rose "Google" chip via
  `_google_calendar_state`, refreshed by `google_calendar_refresh`. Calendar scope
  is kept separate from Gmail's (`CALENDAR_SCOPES`) so a Gmail-only token keeps
  working; `python gmail_client.py auth` now requests both scopes in one consent.
  Behind `FREEDA_GOOGLE_CALENDAR` (default off; read-only).
- Flags: `FREEDA_GOOGLE_CALENDAR` (default 0, new).
- Verification (2026-12-15): `tests/test_google_calendar.py` (**18**); full suite
  **1,573 passed / 5 failed** (the same five pre-existing). Live read **not run** —
  needs the owner to enable the Calendar API and re-consent.
- Rollback: revert the commit.
- References: decision 0198; plan §5/§5.11 of `docs/CALENDAR_PLAN.md`.

## 2026-12-15 — Home refreshes on a visibility-gated 60 s timer

- Why: the inbox and calendar caches were pull-only, so an open Home could show
  data older than the 120 s TTL indefinitely (nothing re-rendered it).
- What changed: `workspace_improvements.html` re-renders Home every 60 s
  (`HOME_REFRESH_MS`) **only** while the Home view is visible and the window is not
  backgrounded, pulling `home_html` through the existing bridge and restoring the
  iframe scroll position. No backend scheduler, no new flag.
- Flags: none.
- Verification (2026-12-15): `tests/test_workspace_improved.py` (+1); full suite
  **1,555 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0197; plan §15 of `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-15 — Gmail rows get a source chip like the Outlook ones

- Why: the merged list showed a violet "Outlook" chip but Gmail rows had none, so a
  mixed list was hard to scan by source.
- What changed: `workspace._inbox_rows_html` now gives Gmail rows a sky "Gmail" chip
  (`bg-sky-500/15 border-sky-400/30 text-sky-300`) mirroring the Outlook one.
- Flags: none.
- Verification (2026-12-15): `tests/test_home_inbox.py` + `tests/test_gmail_auth.py`
  (**43**).
- Rollback: revert the commit.
- References: decision 0196; plan §14 of `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-15 — The Home inbox shows both accounts, and a rejected Gmail sign-in says so

- Why: after re-authorizing Gmail the owner saw only Outlook rows; and once Gmail
  worked, a pure time sort let 15 newer Gmail rows hide 3 older Outlook rows.
- What changed: `workspace._merge_inbox_sources` interleaves Gmail and Outlook one
  row per source in turn (each unread-first, newest-first) up to `_INBOX_EXPANDED`,
  so a chatty inbox no longer crowds the other off the card. `gmail_client`
  gains `ReauthRequired` + `REAUTH_HINT` to tell a rejected saved sign-in apart from
  a missing token (still `FileNotFoundError`); `gmail_inbox.error_note` shows the
  hint verbatim, so the card reads "Gmail needs reconnecting: … run
  `python gmail_client.py auth`" instead of a raw read error.
- Flags: none new (`FREEDA_HOME_INBOX` + `FREEDA_OFFICE_365`).
- Verification (2026-12-15): `tests/test_home_inbox.py` + `tests/test_gmail_auth.py`
  (**42**); full suite **1,553 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0196; plan §14 of `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-14 — The Home inbox list expands from 5 to 15

- Why: the owner asked the inbox widget to show the newest 5 across all inboxes with a "Show more"
  button that expands to a scrollable 15, including newest read mail.
- What changed: one merged Gmail + Outlook list, **unread first then read**, capped at 15
  (`_INBOX_EXPANDED`); mini shows 5 (`_INBOX_PREVIEW`); per-source fetch 15 with `in:inbox` (so
  read mail is included). New `<!--FREEDA_INBOX_MORE-->` "Show more" button; the iframe JS reveals
  the `inbox-extra` rows, scrolls the list, toggles "Show less", and remembers the state in
  `localStorage` across a re-render. No network on expand; owner-only, metadata only.
- Flags: none new (`FREEDA_HOME_INBOX` + `FREEDA_OFFICE_365`).
- Verification (2026-12-14): `tests/test_home_inbox.py` (**29**, +6); full suite **1,542 passed /
  5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0194; plan §13 of `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-14 — Gmail reads are bounded and retried (no more "read operation timed out")

- Why: the owner hit "Could not read Gmail: TimeoutError: The read operation timed out" in the
  Home inbox widget — the Gmail service had no HTTP timeout and no retry, so a stalled socket read
  failed unbounded.
- What changed: `gmail_client.build_service()` builds with an explicit
  `AuthorizedHttp(creds, httplib2.Http(timeout=HTTP_TIMEOUT))` (20 s) and `static_discovery=True`
  (no discovery download); `gmail_inbox.fetch()` retries once. Applies to the widget, the `email`
  tool and the notice loop.
- Flags: none.
- Verification (2026-12-14): `tests/test_gmail_auth.py` + `tests/test_home_inbox.py` (**20**); a
  live fetch (3.7 s, 5 rows); full suite **1,531 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0195.

## 2026-12-14 — Outlook mail in the Home inbox widget

- Why: the owner clarified that the **Home inbox widget** (not the `email` tool)
  should also read Outlook; the widget was Gmail-only.
- What changed: new `outlook_inbox.py` read layer over `o365_list_mail`
  (unread, newest first, metadata only); `workspace.py` merges the Outlook rows
  beside Gmail's in `_gmail_inbox_html` (its own 120 s cache), makes
  `_inbox_rows_html` source-aware (Outlook rows link out with a violet "Outlook"
  chip), sorts by time, shows the combined unread badge, and has `inbox_refresh`
  refresh both. Rows appear only when `FREEDA_HOME_INBOX` **and**
  `FREEDA_OFFICE_365` are on; flag off = today's Gmail-only widget.
- Flags: none new (`FREEDA_HOME_INBOX` + `FREEDA_OFFICE_365`).
- Verification (2026-12-14): `tests/test_home_inbox.py` (**23**, +5) with fake
  Gmail + Outlook; a live read renders 5 Gmail + 5 Outlook rows (badge "10
  unread"); full suite **1,536 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0193; plan §12 of `docs/HOME_INBOX_WIDGET_PLAN.md`;
  decision 0185 (the Gmail widget).

## 2026-12-14 — The music player resolves an HLS stream and skips the SABR-blocked Android attempt

- Why: the owner reported some songs loading slowly and one queued video
  (`4CsJPrHcaBs`) that would not play. Every resolve first ran the tuned Android
  client, which now fails against YouTube's SABR-only experiment (a wasted
  extraction), and the music path then picked an itag-140 DASH track that WKWebView
  cannot play in a bare `<audio>` element.
- What changed: `media_player.py` — `Resolver.AUDIO_FMT` now prefers an audio-only
  HLS rendition (`bestaudio[protocol^=m3u8]/bestaudio[ext=m4a]/bestaudio/best`);
  `resolve_audio` tries the default clients first (`order=(1, 0)`, matching
  `resolve_video`), keeping the tuned config as a fallback; its fallback ranking also
  prefers HLS. No flag.
- Flags: none.
- Verification (2026-12-14): `tests/test_media_resolve.py` (**3**); the media suite
  (**59**); a live re-resolve of `4CsJPrHcaBs` and a working track both return an HLS
  (`manifest.googlevideo.com`) URL, the working track ~3.5 s → ~1.5 s; full suite
  **1,529 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decision 0191; commit `e349944`.

## 2026-12-11 — Full-width Home widgets and the notifications-widget removal

- Why: the owner asked for the Ihsan Fund section, the Calendar & Meetings widget
  and the Reminders widget to span the full page width, and for the in-page
  Notifications widget to go because the header bell already covers notifications.
- What changed: `workspace_home.html` — Calendar, Reminders and the `#ihsan-fund`
  section were lifted out of the left 8-column column into a full-width
  `space-y-5` block placed after the main cockpit grid and before the Daily
  Rhythm (each card now spans all 12 columns); the in-page Notifications widget
  article and its widget-only script (filter, mark-all-read, per-row read and
  dismiss) were removed. `workspace.py` drops the now-unused `_notifications_html`
  helper and its two marker substitutions; the header bell keeps rendering the
  owner's notifications (`_notifications_bell_html`). The Home notification bell
  is unchanged in behaviour.
- Flags: none.
- Verification (2026-12-11): full suite **1,526 passed / 5 failed** (the same five
  pre-existing); `tests/test_workspace_improved.py` **48 passed / 3 failed** (the
  same three pre-existing); `home_html()` renders Calendar/Reminders/`#ihsan-fund`
  exactly once each, in that order, after the main grid, and no
  `notifications-widget-card` or `<!--FREEDA_NOTIFICATIONS-->` remains; all five
  `<script>` blocks pass `node --check`.
- Rollback: revert the commit.
- References: none.

## 2026-12-11 — Home weather/orb text and a native Ihsan Fund section

- Why: the owner asked to top-align the weather H/L text, centre the orb wordmark,
  and add an Ihsan Fund section holding the `ihsan-demo-dashboard` widgets (no
  iframes).
- What changed: `workspace_home.html` — the weather `H … L …` line is top-aligned
  with the temperature; the `Freeda` wordmark is centred vertically (`top-1/2`);
  and a new native `#ihsan-fund` section after the Reminders widget holds the
  dashboard's widgets as `cos-card`s (metrics, briefing, pipeline, commitments,
  approvals, risk, data labels, activity). `ihsan-demo-dashboard.html` is restyled
  to the widget conventions (cos-card palette/radius). Commit `2ef336f`.
- Flags: none.
- Verification (2026-12-11): full suite **1,526 passed / 5 failed** (the same five
  pre-existing); `home_html()` renders the section.
- Rollback: revert the commit.
- References: none.

## 2026-12-11 — Outlook event writes and the merged Home calendar

- Why: write events behind the approval card, and show all calendars in the Home
  Calendar & Meetings widget.
- What changed: `calendar` `add`/`edit` with `source=outlook` create/update an M365
  event behind `approvals.request_approval` (kind `office_calendar`; `delete` has no
  office-connect tool, so it is refused). The Home widget merges today's Outlook
  events (kind `outlook`, violet chip) from a 120 s cache, refreshed via the host
  bridge like the inbox. Owner-only, behind `FREEDA_OFFICE_365`. Commit `2f6968a`.
- Flags: `FREEDA_OFFICE_365` (default 0).
- Verification (2026-12-11): `tests/test_m365_calendar.py` (**19**) plus
  `tests/test_workspace_improved.py` additions; full suite **1,526 passed / 5
  failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decisions 0187–0190.

## 2026-12-11 — the calendar tool reads the Microsoft 365 calendars

- Why: read all calendars (local + Outlook) from one common place.
- What changed: `calendar_tools` gains `source=local|outlook|all` (default all)
  and `action=calendars`; new `m365_calendar.py` (read-only) formats events as
  local-time lines (subject · time · location · Teams) without bodies; the shared
  M365 gate moved to `m365_session`. Read-only, owner-only, behind
  `FREEDA_OFFICE_365`. Commit `040c93a`.
- Flags: `FREEDA_OFFICE_365` (default 0).
- Verification (2026-12-11): `tests/test_m365_calendar.py` (**11**) with a stubbed
  transport; a live read (calendars, `today` merged) through the tool; full suite
  **1,517 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decisions 0187, 0188, 0189.

## 2026-12-11 — Outlook writes in the email tool (send/draft/reply/apply)

- Why: complete the Outlook slice — the write actions, each confirmed on a card.
- What changed: `m365_mail.OutlookMail` gains `send`/`draft`/`reply`/`apply`
  behind `approvals.request_approval` (kind `office_send` / `office_apply`);
  `email_tool` routes `account=outlook` for them (`send_bulk` refused). `reply`
  is send-only; `thread` is refused; `profile` uses `o365_check_connection`
  (office-connect's `o365_get_profile` is broken); `star`/`unstar` unsupported.
  Commit `7fd0f07`.
- Flags: `FREEDA_OFFICE_365` (default 0).
- Verification (2026-12-11): `tests/test_m365_mail.py` (**25**) with a stubbed
  transport and approvals; a live read smoke (search, profile) through the email
  tool; full suite **1,506 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decisions 0187, 0188.

## 2026-12-11 — Outlook mail reads in the email tool (FREEDA_OFFICE_365)

- Why: after the office-connect sign-in, add Microsoft 365 mail to the `email`
  tool's mailboxes; the owner chose the middle path (build the M365 transport
  once, wire it into `email`).
- What changed: new `mcp_stdio.py` (shared stdio MCP session), `m365_session.py`
  (the M365 transport), `m365_mail.py` (`OutlookMail`, read-only); `email_tool`
  gains `account=gmail|outlook`; `email_providers.availability()` gains `outlook`.
  Read-only slice: search / read / labels / profile; writes come later behind the
  approval card. Owner-only; flag off by default. Commit `37eeb3c`.
- Flags: `FREEDA_OFFICE_365` (default 0).
- Prerequisite fix: the office-connect MCP server crashed with `mcp` 2.3.0
  (`'Server' object has no attribute 'list_tools'`); the pipx venv's `mcp` is
  pinned to `<2` (→ 1.30.0).
- Verification (2026-12-11): `tests/test_m365_mail.py` (13) with a stubbed
  transport; one live read-only smoke (`o365_check_connection`, 46 tools); full
  suite **1,494 passed / 5 failed** (the same five pre-existing).
- Rollback: revert the commit.
- References: decisions 0186, 0187; `docs/OFFICE_365_TOOL_PLAN.md`.

## 2026-12-11 — Freeda Terminal stops leaking the app's PYTHONPATH into the shell

- Why: a tool with its own interpreter — the Python 3.14 `office-connect` MCP —
  run in Freeda Terminal failed with `cannot import name 'ArgsKwargs' from
  'pydantic_core._pydantic_core'`, because the shell inherited the app's
  `PYTHONPATH` (pointing at the repo `.venv`, Python 3.12) and the 3.14 launcher
  imported 3.12 wheels.
- What changed: `terminal.py`'s `_login_env` strips the inherited `PYTHONPATH`
  and `PYTHONHOME` (`_ENV_INHERIT_DROP`) before handing the env to the shell; a
  login shell may still set its own. Commit `b7b6877`.
- Flags: none.
- Verification (2026-12-11): full suite **1,481 passed / 5 failed** (the same five
  pre-existing); `tests/test_terminal_env.py` (2) pins the strip and the keep.
- Rollback: revert the commit.
- References: decision 0186 (the `office-connect` install).

## 2026-12-11 — the Home inbox live mode keeps the card's columns and toggles

- Why: with `FREEDA_HOME_INBOX=1`, the live mode also hid the card's other
  columns and the Folders/Categories/Filters toggles (the owner asked why they
  were removed).
- What changed: the live Gmail rows now fill the card's **"Needs a reply"
  column**; the Folders/Categories/Filters columns and their toggles are always
  left in place. Commit `d8fd99a`.
- Flags: `FREEDA_HOME_INBOX` (default 0).
- Verification (2026-12-11): `tests/test_home_inbox.py` + `tests/test_workspace_improved.py`
  **63 passed, 3 failed** (the same three pre-existing).
- Rollback: revert the commit.
- References: decision 0185, `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-11 — the Home inbox card can read the owner's real Gmail

- Why: the owner asked to implement `docs/HOME_INBOX_WIDGET_PLAN.md`, turning the
  Home inbox card from placeholder data into a read-only view of Gmail.
- What changed: new `gmail_inbox.py` (`enabled`/`available`/`setup_hint`/`items`/
  `fetch`) behind `FREEDA_HOME_INBOX` (default off); `recent_updates.EmailSource.fetch`
  now reads through it (one list-and-get implementation); `workspace.py` renders the
  card from a 120 s cache (`_gmail_inbox_html`, `_inbox_cache_fetch`,
  `WorkspaceApi.inbox_refresh`) so `home_html()` never blocks; the existing
  `email-inbox-card` gains a live body (unread rows, Refresh, loading / setup /
  "all caught up" notes) selected by a `<!--FREEDA_INBOX_MODE-->` marker, and the
  host bridges the iframe's `inbox` message to `inbox_refresh`. Flag off → the card
  keeps its demo body, unchanged. Deviations from the plan (owner's choice): reuse
  the existing card rather than add a new one, and pull-based Refresh rather than a
  server-side background thread.
- Flags: `FREEDA_HOME_INBOX` (default 0).
- Verification (2026-12-11): full suite **1,479 passed / 5 failed** (the same five
  pre-existing); `tests/test_home_inbox.py` (12) with a scripted fake service.
- Rollback: revert the commit.
- References: decision 0185, `docs/HOME_INBOX_WIDGET_PLAN.md`.

## 2026-12-11 — the Home header gains a notifications bell

- Why: the owner asked for a bell beside "Connected", with a white bubble showing
  the unread count, that opens the notifications list with mark-as-read and delete.
- What changed: `workspace_home.html` adds a white bell and white unread bubble to
  the "Connected" row, plus a `cos-card` panel (hidden until clicked) listing the
  notifications with the widget's read (click) and delete (×) actions and "Mark all
  read"; the panel's rows use a `notif-bell-` class namespace so they never collide
  with the widget's own list. `workspace.py` refactors the row markup into
  `_notif_row_html(item, now, prefix)`, adds `_notifications_bell_html()` and fills
  the `<!--FREEDA_NOTIF_BELL_ROWS-->`, `..._BADGE-->` and `..._COUNT-->` markers in
  `WorkspaceApi.home_html()`. Design choice: a bell popover rather than scrolling to
  the Notifications widget; the two lists stay in step via `readNotificationEverywhere()`
  and `markEveryNotificationRead()`.
- Flags: none.
- Verification (2026-12-11): full suite **1,460 passed / 5 failed** (the same five
  pre-existing); `tests/test_workspace_improved.py` covers the bell's bubble, panel
  rows and empty state.
- Rollback: revert the commit.
- References: none.

## 2026-12-11 — the Home inbox widget is a native card, not an iframe

- Why: the first cut embedded the inbox dashboard as a full-width iframe, which
  did not match the other Home widgets and clipped the dashboard's columns.
- What changed: the EMAIL INBOX card is rebuilt as a native `cos-card` like
  Notifications/Reminders — header (title + unread badge + "Summarize all"), then
  Folders, Filters and the unread threads in a 3-column inner grid; the
  `home_html()` iframe injection is removed. `inbox_dashboard.html` stays in the
  repo as the design source.
- Flags: none.
- Verification (2026-12-11): full suite **1,458 passed / 5 failed** (the same five).
- Rollback: revert the commit.
- References: none.

## 2026-12-11 — the Home inbox widget becomes the embedded inbox dashboard

- Why: the owner designed a standalone inbox dashboard (`inbox_dashboard.html`,
  from Downloads) and asked for it in place of the small EMAIL INBOX card on Home.
- What changed: `inbox_dashboard.html` is moved into the repo; the Home EMAIL
  INBOX card is now a full-width `srcdoc` iframe of it, injected by
  `WorkspaceApi.home_html()` (the file is read and HTML-escaped each render, so
  Home owns no copy and the dashboard's CSS/JS/Tailwind stay isolated inside the
  iframe). RECENT WORK and JIRA remain below the dashboard.
- Flags: none.
- Verification (2026-12-11): full suite **1,457 passed / 5 failed** (the same five
  pre-existing); a new test asserts `home_html` embeds the dashboard.
- Rollback: revert the commit.
- References: none.

## 2026-12-11 — the mode dropdown and the phone read one source (0184)

- Why: the workspace dropdown hard-coded Chat/Plan/Work/Code and the phone kept
  its own mode tuple, so the labels and the model names could drift from
  `freeda.modes.json`.
- What changed: `WorkspaceApi.modes_info()` returns the selectable modes (labels
  and tiers from `context`, the set from the workspace's own `_TOGGLES`) plus
  `context.MODELS`; the improved workspace repaints its dropdown from
  `bridgeCall('modes_info')` (labels shortened for the compact menu, so the
  selector's key stays stable). The phone derives its modes from
  `context.VISIBLE_MODES` minus `terminal`, and `modes_info()` now carries
  `MODELS`. The `plan` label reads "Brain" (from "Brain Mode") in both places.
- Flags: none; with the shared config the phone's mode set is unchanged.
- Verification (2026-12-11): full suite **1,391 passed / 5 failed** (the same five
  pre-existing); `tests/test_modes_config.py` and `tests/test_workspace_improved.py`
  cover the payload and the repaint hook.
- Rollback: revert the commit.
- References: decision 0184.

## 2026-12-11 — one `freeda.modes.json` for modes and models (0184)

- Why: modes and models were split across `context.py` defaults,
  `freeda_tools.json`, `freeda.config.json`, the provider tables and
  `freeda_core/models.py`, so the mode dropdown, tier badges and tool allowlists
  could drift; the owner asked for one file as the first step of a UI/UX cleanup.
- What changed: a committed `freeda.modes.json` at the repo root now owns the
  modes and models — labels, hidden modes, the default mode, each mode's
  tier/tools/note, and the model (brain/tier) names — loaded by
  `context.reload_tool_config()` with the same env → `~/.freeda` → repo
  precedence and keep-last-good-config on a parse error. `freeda_tools.json`
  keeps only the per-tool display meta; `freeda.config.json` keeps the local-server
  settings (the chains stay there). Re-labelled: `workspace.py` now reads
  `context.MODE_LABELS`. A checkout without the file falls back to the old
  `freeda_tools.json` keys, so behaviour is unchanged.
- Flags: none; the committed file reproduces the previous effective values.
- Verification (2026-12-11): focused suites (modes/tiers/router/cost/models)
  **63 passed**; full suite **5 failed / 1,388 passed** (the same five
  pre-existing failures).
- Rollback: revert the commit; the five test fixtures moved from
  `FREEDA_TOOLS_CONFIG` to `FREEDA_MODES_CONFIG`.
- References: decision 0184.

## 2026-12-09 — headless form preview with owner overrides (CA8.4, 0183)

- Why: the role modal could tailor and apply, but the owner could not see or
  correct the application form before the flow ran.
- What changed: `career_browser.preview` snapshots the form in a throwaway
  **headless** context (no window), plans the fill from the profile and tailored
  files, and caches `applications/<id>/form.json` (0600); it never fills or
  submits, and LinkedIn/Indeed are skipped. `_apply_overrides` lets a typed value
  replace the plan for that field; `start(..., overrides=...)` types them. The
  role modal's **Form** tab offers **Preview form**, editable fields and **Run
  application**, with replies keeping the modal open.
- Flags: `FREEDA_CAREER` (default off); Run also needs `FREEDA_CAREER_APPLY`.
- Verification (2026-12-09): `tests/test_career_form.py` **5 passed**,
  `test_career_apply.py` +2, `test_career_home.py` +1; full suite **1,449 passed,
  5 failed** (the same 5 pre-existing). Live headless snapshot of the Canonical
  form: 42 fields, 6 fills, 12 blank, 24 skipped, cached.
- Rollback: `git revert ae3ed03`.
- References: decision 0183; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-09 — edit job-local drafts, re-check and Apply (CA8.3, 0182)

- Why: the role modal needed an editable tailored CV/cover that re-checks and
  applies, without touching the master CV.
- What changed: `tailor.write_draft` writes `cv.md`/`cover.md` under the
  application only (0600); `tailor.recheck` re-runs the fact check, updates
  `check.json`, and marks the job `tailored` (or drops it back to `shortlisted`
  when a flagged edit would fail Apply). `WorkspaceApi.career_save_drafts` writes
  both drafts and re-checks; `career_apply_start` launches the existing two-card
  flow in a background thread (needs `FREEDA_CAREER_APPLY`). The modal's
  **Tailored** tab gives editable CV/cover, **Save & re-check** and **Apply**
  (enabled only when the check passed); the editors are built with `createElement`
  so the static Home stays free of a textarea.
- Flags: `FREEDA_CAREER` (default off); Apply also needs `FREEDA_CAREER_APPLY`.
- Verification (2026-12-09): `tests/test_career_tailor.py` +3,
  `tests/test_career_home.py` +4; full suite **1,441 passed, 5 failed** (the same
  5 pre-existing). `node --check` on the Home script OK; the Canonical detail
  carries both drafts.
- Rollback: `git revert 10b8c28`.
- References: decision 0182; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-09 — generate role insights on demand (CA8.2, 0181)

- Why: the About tab had no salary, day-in-the-role, gaps or learning advice;
  the owner wanted them only when asked, to save quota.
- What changed: `freeda_core/career/insights.py` makes one `utility`-tier call
  (CV as the only source of facts, the posting fenced) returning a validated
  salary range (basis `stated` only if the posting gives one, else `estimate`),
  a day in the role, gaps, learn/improve, pros and cons, cached in
  `applications/<id>/insights.json` (0600). The modal's Generate/Regenerate
  button runs it; the role detail carries any cache on open. The host replies
  with the refreshed detail and returns before the Home re-render, so the modal
  stays open.
- Flags: `FREEDA_CAREER` (default off); the click is the quota gate.
- Verification (2026-12-09): `tests/test_career_insights.py` **6 passed**,
  `tests/test_career_home.py` **18 passed**; full suite **1,434 passed, 5
  failed** (the same 5 pre-existing). Live model output not exercised (no live
  call); a fake client verifies the shape.
- Rollback: `git revert f1b92c8`.
- References: decision 0181; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-09 — the role modal was reloaded away by the Home re-render (0180)

- Why: the "+ About This Role" modal flashed open, the page refreshed and it
  vanished.
- What changed: the host re-renders the whole Home iframe (`home_html` →
  `frame.srcdoc`) after every recognised message. A read-only `detail` request
  fell through to that re-render, so the iframe reload destroyed the open modal.
  The `detail` branch now returns before the re-render; shortlist/dismiss/
  add_link still re-render.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-09): `tests/test_career_home.py` **14 passed** (asserts
  the early return precedes the re-render); full suite **1,424 passed, 5 failed**
  (the same 5 pre-existing).
- Rollback: `git revert 8b62b28`.
- References: decision 0180; `docs/IMPLEMENTATION_PLAN.md` CA8.

## 2026-12-09 — shortlisted-role cards moved into the briefing widget (0179)

- Why: 0177 put the per-role cards in a separate widget; the owner meant the
  **career briefing widget** itself.
- What changed: removed `#career-shortlisted-card`; the cards now render inside
  `#career-briefing-card` (`#careerShortlisted`) before its Review/View action
  row, so Home returns to its previous widget set. Card content and the About
  modal are unchanged. Also recorded for CA8.3: draft edits stay per-job (master
  CV untouched) and must pass the fact check before Apply.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-09): `tests/test_career_home.py` **14 passed**; full
  suite **1,424 passed, 5 failed** (the same 5 pre-existing). Live: the card
  block sits between the briefing and pipeline widgets.
- Rollback: `git revert cccbf12`.
- References: decisions 0177 (superseded), 0179; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-09 — a role modal with an About tab (CA8.1, 0178)

- Why: the inline "+ About This Role" expander had no room for tabs, editable
  drafts or an apply flow; the owner asked for a modal role workspace.
- What changed: `WorkspaceApi.career_role_detail(job_id)` returns deterministic
  detail (identity, score/state, source, posted, match reasons, draft check,
  tailored flag, file list) with no model call and no browser. "+ About This
  Role" is now a button opening a modal in `workspace_home.html`; the Home iframe
  asks the host for detail and the host posts the payload back. The About tab
  shows the role, match reasons, "gaps and cons" (to be generated), draft check
  and files; a disabled Generate-insights placeholder marks the next slice.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-09): `tests/test_career_home.py` **14 passed**; full
  suite **1,424 passed, 5 failed** (the same 5 pre-existing). `node --check` on
  the Home script OK.
- Rollback: `git revert 14d56a5`.
- References: decision 0178; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-09 — Home: a card per shortlisted role, with About This Role (0177)

- Why: the Home view showed one briefing card and a plain pipeline list; the
  owner wanted that briefing card reproduced for each shortlisted role, with a
  place to hold more about the role.
- What changed: `_career_html()` renders one briefing-style card (score ring,
  title, state) per `shortlisted`/`tailored`/`applied` job in a new **Shortlisted
  roles** widget; a role appears the moment it is shortlisted and keeps its card
  through tailored/applied. Each card ends with a collapsed **"+ About This
  Role"** `<details>` holding company, location, source, reasons and the posting
  link. Flag off shows the same muted empty state.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-09): `tests/test_career_home.py` **10 passed**; full
  suite **1,420 passed, 5 failed** (the same 5 pre-existing). Live fragment: 5
  cards, top = the Kopo Kopo 82-match role.
- Rollback: `git revert e1ef460`.
- References: decision 0177; `docs/CAREER_AGENT_PLAN.md` §10.

## 2026-12-08 — apply drafts the form's own answers; links match by kind (0176)

- Why: the application form's free-text questions were left blank, and a
  LinkedIn-only profile was pasted into both the GitHub and Website fields.
- What changed: `freeda_core/career/answers.py` drafts the form's still-blank
  plain-text questions from `cv.md` in one `main`-tier call (reorder/rephrase
  only, each answer through `tailor.check`; eligibility, salary, visa,
  demographic, legal and referral questions are never sent) and fills them;
  answers land in `answers.json` and on card #2, whose "Leave open for me" is
  the edit path. `_field_entry` reads the page's `<label for>` and marks custom
  comboboxes, so dropdowns are left to the owner and never guessed; GitHub /
  Website / LinkedIn links match by kind, so a LinkedIn-only profile leaves
  GitHub and Website blank instead of wrong.
- Flags: `FREEDA_CAREER_APPLY` (default off) gates the whole flow.
- Verification (2026-12-08): `tests/test_career_apply.py` **30 passed**; full
  suite **1,416 passed, 5 failed** (the same 5 pre-existing). Live pre-check
  (headless, read-only) against the Canonical posting: 6 fields fill (contact,
  résumé, LinkedIn), 5 free-text questions are drafted, 17 custom dropdowns are
  left for the owner.
- Rollback: `git revert 1984c9d bb300e4`.
- References: decision 0176; `docs/CAREER_AGENT_PLAN.md` §7.

## 2026-12-08 — tailoring reads the description; the fact check ignores generic words (0175)

- Why: the first live tailor run flagged a clean draft, and the draft was built
  from the role title only, not the posting text.
- What changed: `draft_documents` passes the stored description into the prompt;
  the CHECK no longer flags generic cover-letter words (`hiring`, `recruiter`,
  `manager`, …) or a possessive of an allowed/CV word (`Canonical's`, `Women's`).
  Test isolation pins `FREEDA_CAREER_EMAIL` off so the suite never reaches Gmail.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-08): `tests/test_career_tailor.py` (14) passed; full suite
  **1,405 passed, 5 failed** (the same 5 pre-existing). Live: the Canonical
  "Senior Web Engineer" draft now passes (0 flags) and the job is `tailored`.
- Rollback: `git revert 8fe03cb`.
- References: decision 0175; `docs/CAREER_AGENT_PLAN.md` CA4.

## 2026-12-07 — career descriptions persist; inbox in the daily run (0174)

- Why: scoring saw only title/company/location, and re-scoring would have needed a
  re-fetch; the inbox was a manual action only.
- What changed: a `description` column on the job store (migrated in place);
  `link` fetches the description with `exa_fetch` and persists it; `daily` scores
  from the stored text; `career_jobs rescore` re-scores stored postings with no
  fetch; `daily.run` pulls job-alert mail behind `FREEDA_CAREER_EMAIL` (default off).
- Flags: `FREEDA_CAREER` (career) + `FREEDA_CAREER_EMAIL` (inbox, default off).
- Verification (2026-12-07): link/inbox/store/daily tests (27) passed; full suite
  **1,401 passed, 5 failed** (the same 5 pre-existing). Live: the Canonical
  description (5,708 chars) persisted and re-scored to **63** (`briefed`) with no
  re-fetch.
- Rollback: `git revert d731e33`.
- References: decision 0174; `docs/CAREER_AGENT_PLAN.md`.

## 2026-12-07 — career job sources: paste a link and read the inbox (0173)

- Why: the owner wanted to add leads by pasting a link and to pull job alerts from
  email, not only from the Exa search.
- What changed: `career_jobs action=add_link(url)` fetches a posting (plain HTTP,
  `exa_fetch` fallback), extracts title/company/location (JSON-LD → `og:`/`<title>`),
  scores it with the fetched description and adds it to the pipeline; the Home
  career-pipeline widget gains a "paste a job link" field.
  `career_jobs action=from_email(n)` reads job-alert mail, keeps job-board/ATS
  links, takes the quoted role as the title, and stores the leads. New modules
  `freeda_core/career/link.py` and `inbox.py`. Behind `FREEDA_CAREER`.
- Flags: `FREEDA_CAREER` (default off).
- Verification (2026-12-07): `tests/test_career_link.py` (4) and
  `tests/test_career_inbox.py` (2) passed; full suite **1,398 passed, 5 failed**
  (the same 5 pre-existing). Live: the Canonical Greenhouse link scored **72**
  (`briefed`); the inbox scan found **19** leads.
- Rollback: `git revert 6ec0ed6`.
- References: decision 0173; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-07 — career UI (CA6): Home briefing + pipeline widgets (0172)

- Why: CA0–CA5 built the career engine, but its only surface was chat tools and
  the Home page's career card was static demo data.
- What changed: `workspace._career_html()` now fills the existing
  `career-briefing-card` (score gauge, match count, top role, reasons, status) and
  a new `career-pipeline-card` from the owner's job store and daily briefing.
  `WorkspaceApi.career_shortlist` / `career_dismiss` persist a job's state, reached
  through the existing Home iframe `postMessage` path
  (`workspace_improvements.html`). All behind `FREEDA_CAREER`.
- Flags: `FREEDA_CAREER` (default off); off renders an "off" state and touches no
  career file or database.
- Verification (2026-12-07): `tests/test_career_home.py` 6 passed; full suite
  **1,389 passed, 5 failed** (the same 5 pre-existing failures). No live desktop
  window was opened.
- Rollback: `git revert 0c912ff`.
- References: decision 0172; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-07 — repository cleanup: main current, branches pruned

- Why: the trunk had not moved since 2026-11-26 while 252 commits lived on feature branches;
  the owner asked to clean up.
- What changed: `main` fast-forwarded `1645d84` → `e6e1eaf`, absorbing seven offshoot branches
  (`system_diagnostics`, media radio (`FREEDA_RADIO`), the TV bridge-token/error fix, the
  voice-fingerprint plan, the project-atlas refresh, the "never work on main" rule, and the
  desktop/mobile turn-completion work); the absorbed TV record was renumbered `0067` → `0171`;
  local branches pruned 36 → 5; eleven clean worktrees removed; `.gitignore` now ignores two
  local scratch files. Remaining tasks are listed in `docs/REPO_CLEANUP_TODO.md`.
- Flags: none; existing feature flags and their defaults are unchanged.
- Verification (2026-12-07): `pytest tests/` 5 failed / 1349 passed → 5 failed / 1383 passed
  (the same five pre-existing failures); `eval_memory` 41/41; `eval_recall` 11/11. The bridge
  re-exec'd onto `main` at 13:56 (pid unchanged); the desktop workspace restart is the owner's.
- Rollback: every ref is in `freeda-pre-cleanup-2026-12-07.bundle` and the reflog; `main` can
  be reset to `1645d84`.
- References: `docs/REPO_CLEANUP_TODO.md`, `docs/REPOCLEANUP.md`; decisions 0166, 0170, 0171.

## 2026-12-07 — mobile restores completed replies after a socket close (0170)

- Why: a code turn can finish and save its reply after the phone's WebSocket
  closes. The phone then reports a connection error even though the bridge and
  desktop have the completed answer.
- What changed: mobile treats a socket-close error as uncertain delivery,
  reconnects without resending the prompt, and reconciles the matching durable
  turn snapshot. A completed snapshot clears the local error and restores the
  saved reply when history is missing it or contains only a transport error.
- Verification: baseline focused history/journal checks passed **49 tests**
  before the change. Post-change tests were not run; the mobile dependencies are
  not installed in this worktree. `git diff --check` passed.
- Rollback: `git revert 7e38204`.
- References: decision 0170.

## 2026-12-07 — career agent CA5: browser and apply (0169)

- Why: the owner needs to actually apply, in a visible browser, with the form
  filled from facts already approved and a human click on the final submit.
- What changed: `career_browser.py` — a narrow Playwright wrapper (`CareerBrowser`,
  no `evaluate`) with an ATS allowlist and LinkedIn/Indeed exclusion, and the
  `start`/`cancel`/`status` flow: card #1 opens the posting and fills it from
  `profile.json` contact fields, the tailored `cv.md`/`cover.md` and the owner's
  typed answers only, then a screenshot, then card #2 submits or leaves the tab
  open. Values with no approved source are left blank, never guessed. Also the
  `career_apply` tool (behind `FREEDA_CAREER_APPLY`), a `contact` object on the
  career profile, and `playwright`/`greenlet` pinned in `requirements.txt`
  (decision D8).
- Verification (2026-12-07): `tests/test_career_apply.py` **19 passed**; full
  suite **1,349 passed, 5 failed** (baseline 1,330/5); one headless live check
  against a local static form passed (real snapshot, fill, screenshot, submit).
- Rollback: `git revert fec2274`.
- References: decision 0169; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-07 — career agent CA4: tailoring and the fabrication guard (0168)

- Why: the owner needs a CV and cover letter tailored to one posting, with proof
  that nothing was invented and the posting treated as untrusted data.
- What changed: `freeda_core/career/tailor.py` (one JSON drafting call with
  `use_tools=False`, `ephemeral=True` on tier `main`; a deterministic fact check
  over the master CV; files under `applications/<job_id>/`) and the
  `career_tailor` tool (`draft`, `show`). The job is marked `tailored` only when
  the check passes; a flagged draft is written but never applied.
- Verification (2026-12-07): `tests/test_career_tailor.py` **10 passed**; full
  suite **1,330 passed, 5 failed** (baseline 1,270/5).
- Rollback: `git revert 0178ede`.
- References: decision 0168; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-07 — career agent CA3: daily run and briefing (0167)

- Why: the owner wants a short, honest briefing ready each morning, and the daily
  job must run unattended without ever asking for approval.
- What changed: `freeda_core/career/briefing.py` (markdown briefing plus a JSON
  sidecar and the headline), `freeda_core/career/daily.py` (idempotent per local
  day: search the preferences, upsert, gate scoring on `brains.health`, score on
  `utility`, write the briefing, announce it once), the `career_briefing` tool
  (`get`/`run_now`) and `mobile_bridge._career_loop` beside `reflection_task`.
  Also `167b5d5` on `feat/unified-ui-ux-improvements`: renumbered `9f1bd5b`'s
  decision record from 0162 to 0166 and added its index line (decision 0164).
- Verification (2026-12-07): `tests/test_career_daily.py` **8 passed**; full suite
  **1,320 passed, 5 failed** (baseline 1,270/5).
- Rollback: `git revert a2578cf`.
- References: decision 0167; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-06 — career agent CA2: search and scoring (0165)

- Why: the briefing needs postings; scoring them must not be able to call tools,
  write memory, or loop on a small model's bad JSON.
- What changed: `freeda_core/career/search.py` (queries from preferences; tolerant
  parser for Exa's text output; canonical-URL dedupe; untrusted fencing; taint on
  read), `freeda_core/career/score.py` (`use_tools=False`, `ephemeral=True`,
  `utility`; strict JSON contract scoring 0 on a bad reply without retrying;
  `brains.health` route gate) and the `career_jobs` tool (list/show/shortlist/
  dismiss/search_now). `local_qwen_client` gains `reset_turn_taint`, called at the
  start of `chat`/`achat`, so a tainted career read cannot stop the next turn's
  memory writes.
- Verification (2026-12-06): search 5, score 7, jobs 8 tests passed; full suite
  **1,312 passed, 5 failed** (baseline 1,270/5).
- Rollback: `git revert f46b50d`.
- References: decisions 0165, 0162; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-06 — career agent CA1: storage and profile (0163)

- Why: the career agent needs an owner-only home for the CV, preferences and the
  job store before search, scoring or briefing can be built.
- What changed: `freeda_core/career/{__init__,profile,store}.py` (0600/0700 tree
  under `principals/owner/career/`; merged preferences; SQLite job store with
  canonical-URL and company/title/location dedupe and a dismissed job that never
  comes back) and `career_tools.py` (`career_profile`: get/set_cv/set_prefs/
  import_cv/forget, one approval card per write, denied writes nothing).
  `CareerProfileTool` is registered only when `FREEDA_CAREER` is on (default off)
  and is classed as a side-effect tool.
- Verification (2026-12-06): `tests/test_career_store.py` **9 passed**,
  `tests/test_career_profile.py` **13 passed**; full suite **1,292 passed,
  5 failed** (baseline 1,270/5). The flag-off path registers nothing.
- Rollback: `git revert b855df1`.
- References: decision 0163; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-06 — career agent CA0: pre-checks and decisions (0162)

- Why: the career-agent plan requires its UNKNOWNs settled and the owner's
  decisions answered before any code, so later phases do not guess.
- What changed (docs only): decision 0162 records the §2 corrections and the
  answers — owner check, process-global taint, `ephemeral=True` skipping
  extraction, calling Exa without a model turn (text, not JSON), `brains.health`
  for route health, `recent_notices.emit`/`push_event` for notices and phones,
  and `ReadPdfTool`/`ReadDocxTool` for CV import. The five career tools are in
  `docs/TOOLS.md` as `planned`. Owner decisions D1–D10 answered (D5: fill →
  review → approval → submit; LinkedIn/Indeed Easy Apply and unsafe sites open
  for manual completion).
- Verification (2026-12-06): baseline pytest **1,270 passed, 5 failed**;
  `eval_memory` **41/41**; `eval_recall` **11/11**. No code and no restart.
- Rollback: `git revert f6ab79e`.
- References: decision 0162; `docs/CAREER_AGENT_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-06 — improved desktop reconciles turn completion from the bridge (0166)

- Why: a raw OpenCode idle event could close the chat fold before Freeda's outer
  turn finished; if the final text event was missed, the saved reply was not
  restored into the visible turn.
- What changed: `workspace-improved.py` treats idle as “Finishing…”, checks the
  session-scoped `live_turn_snapshot`, restores the journal's final reply (or
  final text block), and closes only after terminal status. The explicit `done`
  path also reconciles saved state. Prompt/time matching rejects stale snapshots.
- Verification (2026-12-06): focused completion checks **3 passed**. Full suite
  **1,263 passed, 14 failed**, the same 14 failures as the baseline
  (**1,261 passed, 14 failed**). The two added tests pass. A dummy test-only
  `FISH_AUDIO_TOKEN` was required for collection; no credential value was read
  or used.
- Rollback: `git revert 9f1bd5b`.
- References: incident 018; decision 0166.

## 2026-12-06 — blend the Home orb's glow into the card (0161 follow-up)

- Why: the Home card showed a hard border around the orb. Cause: the mini orb's
  halo fades at radius `2R` (`mini_orb.py:1530-1533`), which lands outside a
  card-sized canvas, so the glow was cut off at the frame.
- What changed: the `orbcard` role fades the canvas with a radial mask
  (`body.orb-card #c`), and the Home iframe carries the same soft mask plus
  `allowtransparency`; nothing else about the orb changed.
- Verification (2026-12-06): the orb tests are extended (the mask is pinned) and
  pass; full suite **1,270 passed, 5 failed**, the same 5 pre-existing failures.
- Rollback: `git revert b2dfee8`.
- References: decision 0161.

## 2026-12-06 — the Home card's orb is the mini orb (0161)

- Why: the Home view drew its own bespoke holographic orb, so the homepage and
  the mini orb never matched.
- What changed: `mini_orb.py` gains an `orbcard` role (`ORBCARD_PAGE`) that shows
  only the orb, centred and sized to the frame, with the launcher chrome hidden;
  `workspace_home.html` replaces `#freedaOrbCanvas` and its `drawOrbFrame` block
  with an iframe plus a base64 `data-` attribute the page's script decodes into
  `srcdoc` (the Home page stays display-only — no textarea); the wrapper's click
  is kept and the iframe ignores pointer events. `workspace.py` renders the page
  via `_home_orb_page()` into `<!--FREEDA_HOME_ORB-->`.
- Verification (2026-12-06): new tests in `tests/test_workspace_improved.py`
  (the page is byte-exact in the card and the old canvas/draw are gone; the
  `orbcard` role is orb-only and centred); full suite **1,270 passed, 5 failed**,
  the same 5 pre-existing failures as the baseline.
- Rollback: `git revert 383c1c9`.
- References: decision 0161; `docs/decisions/0160-review-2084f05.md` (same day).

## 2026-12-06 — synthesis never falls back to pre-report narration (0160)

- Why: decision 0160 item 2 — the resumed post-delegation attempt kept the
  earlier `answer_parts`, so a synthesis that produced no text could return the
  narration that preceded the delegated reports.
- What changed: `freeda_core/coding_agents/opencode.py` marks the block index
  where a synthesis attempt begins, clears `answer_parts`/`last_error` on entry,
  reads the final answer from the synthesis blocks alone, and raises
  `LocalBackendError("OpenCode resumed after delegated work but produced no
  synthesis")` when the synthesis yields nothing. New
  `tests/test_opencode_delegation_synthesis.py` drives the real adapter: the
  answer is the synthesis (narration absent), and an empty synthesis raises.
- Verification (2026-12-06): the empty-synthesis test fails against the pre-fix
  adapter and passes after (checked by temporarily reverting the adapter file);
  new file **2 passed**; full suite **1,268 passed, 5 failed**, the same 5
  pre-existing failures as the `a23e370` baseline.
- Rollback: `git revert 58623b1`.
- References: decision 0160 (item 2 now fixed); incident 017.

## 2026-12-06 — delegated-wait review fixes (0160)

- Why: the review of `2084f05` (decision 0160) left `test_thought_count_matches_
  the_mobile_journal_rule` red and shipped the delegation barrier with no tests.
- What changed: `workspace-improved.py` passes `p.event` again as the
  `activity_event` block name (the label still renders from the payload);
  `live_turn.phase_for("delegation_wait")` falls back to "Waiting for delegated
  reports" when the agent list is empty; new `tests/test_opencode_delegation_wait.py`
  drives the real `agent.stream_opencode` with a scripted `opencode` executable:
  root idle with a delegated `task` running (wait, then `turn_done` only after the
  report), a delegation that never reports (error, no `turn_done`), an ordinary
  turn (no new events), a non-delegation tool (no wait), and the phase label.
- Verification (2026-12-06): new file **5 passed**; full suite **1,266 passed,
  5 failed**, the same 5 pre-existing failures as the `a23e370` baseline
  (**1,261 passed, 5 failed**); the regression is fixed.
- Rollback: `git revert 737e82b`.
- References: decision 0160; incident 017.

## 2026-12-06 — OpenCode delegated work waits for reports (0159)

- Why: a root OpenCode turn could be marked done while a recognized delegated
  task/agent tool was still running, so the UI gave no wait signal and could
  surface pre-report narration as if it were final.
- What changed: `agent.py` now holds the final event while recognized delegated
  calls remain active, journals start/wait/report lifecycle events through the
  bridge, and fails instead of returning a narration-only result if the stream
  ends before a report. `freeda_core/coding_agents/opencode.py` resumes the same
  session after the reports arrive for synthesis. The improved desktop and
  mobile render the bridge lifecycle and waiting status.
- Verification: automated tests and live OpenCode/device verification not run
  in this pass. The exact event trace from the incident was unavailable.
- Rollback: revert this change set; it adds no database migration or config
  change. Native C6 `code_wait` remains planned.
- References: incident 017; decision 0159; `IMPLEMENTATION_PLAN.md` §22.39;
  `FREEDA_MASTER_DEVELOPMENT_PLAN.md` §W7.

## 2026-12-05 — calendar tool + Calendar & Meetings widget (0158)

- Why: the Home calendar card held three hard-coded demo meetings, and there was
  no way to read or edit an agenda that already includes reminders and task
  deadlines.
- What changed: `freeda_core/calendar.py` (owner-only event store; `agenda()`
  merges events + due reminders + open task deadlines at read time),
  `calendar_tools.py` (`name="calendar"`, actions add/edit/delete/today/
  upcoming/list), and the widget: `workspace.py` `_calendar_html()` +
  `WorkspaceApi.calendar_*`, `workspace_home.html` agenda markers and add-event
  form, `workspace_improvements.html` routing `freeda:'calendar'`. Registered in
  chat/plan (voice copies chat; work/terminal allow all) and classed as a
  side-effect tool. Reminders' mode placement was verified unchanged: it is in
  every writable mode and intentionally absent from read-only/tool-less/code
  modes, now pinned by a test.
- Verification (2026-12-05, `b95467a`): `tests/test_calendar.py` **14 passed**, including
  the mode table; the two calendar widget tests **2 passed**; full suite
  **1,261 passed, 5 failed**, the same 5 pre-existing failures as the baseline
  (**1,215 passed, 5 failed**). No live on-screen pass yet.
- Rollback: `git revert b95467a` (store, tool and widget are additive; the demo
  meeting rows and their Join/Confirm controls are the only removal).
- References: decision 0158; `docs/CALENDAR_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-05 — task planner tool + Home tasks widget (0157)

- Why: there was no way to keep goals and their deadlines/tasks; the Home
  "PLAN FOR TODAY" card was demo markup with hard-coded rows and counts.
- What changed: `freeda_core/tasks.py` (owner-only store: goals plus tasks with
  `once|daily|weekly|monthly` cadence, `me|freeda` assignee, due time and goal
  link; completing a recurring task rolls its due forward and keeps it open),
  the `task_planner` tool (`task_planner_tools.py`, actions
  add/edit/delete/done/undo/assign/list/add_goal/edit_goal/delete_goal/goals),
  and the Home widget: `workspace.py` `_tasks_html()` + `WorkspaceApi.tasks_*`,
  `workspace_home.html` markers and forms, `workspace_improvements.html` routing
  `freeda:'tasks'` postMessages to the bridge. Registered in chat/plan (voice
  copies chat; work/terminal allow all) and classed as a side-effect tool.
- Verification (2026-12-05, `91d5921`): `tests/test_tasks.py` **18 passed**;
  the two task tests in `tests/test_workspace_improved.py` **2 passed**; full
  suite **1,245 passed, 5 failed**, the same 5 pre-existing failures as the
  baseline (**1,215 passed, 5 failed**). No live on-screen pass yet.
- Rollback: `git revert 91d5921` (store, tool and widget are additive; the demo
  rows are the only removal).
- References: decision 0157; `docs/TASK_PLANNER_PLAN.md`; `docs/TOOLS.md`.

## 2026-12-05 — Hosted core H0 (`freeda_server.py`) (0156)

- Status: built behind `FREEDA_HOSTED_CORE` (default off); H1–H5 remain
  proposed. Nothing existing changes when the flag is off.
- Why: start the hosting track with the smallest safe slice — run the bridge's
  turn loop as a plain server with no Mac UI, caffeinate or background loops.
- What changed: new `freeda_server.py` reusing `mobile_bridge.run_turn` and
  `handle_client` unchanged. `start()` binds the WebSocket on a loopback host by
  default, sets `TOKEN`/`BRIDGE_LOOP`/`SERVER`, and fails closed without a
  bridge token. `main()` takes `--serve --host --port --config --allow-remote`;
  the JSON config accepts only `host`/`port`. It starts no pidfile, caffeinate,
  M-PESA API, Telegram bot, reflection or notice loop.
- Verification (2026-12-05): `tests/test_hosted_core.py` **10 passed**,
  including one real-socket turn with a scripted model, one tool event and one
  approval card denied `no-ui`. Full suite **1,225 passed, 5 failed**, the same
  5 pre-existing failures as the baseline (**1,215 passed, 5 failed**). Live
  startup on `127.0.0.1:18799` bound loopback only and was stopped; with the
  flag off `--serve` exits 2. No live model call.
- Rollback: `git revert cb2c71f` (no flag flip, no existing path edited).
- References: decision 0156; `docs/HOSTED_FREEDA_PLAN.md`; `IMPLEMENTATION_PLAN.md`.

## 2026-12-05 — TV state check (`tv_state`) (0155)

- Why: the owner asked whether the TV is powered on, awake and actively used.
  adb can answer it, but a media session that claims "playing" while its
  position is frozen would otherwise read as in use.
- What changed: `freeda-cli/freeda_cli_tv.py` gained `tv_state()`,
  `parse_state()` and `state_text()`; `freeda tv state [--json]` prints the
  verdict; the `media` tool gained the read-only `action="tv_state"`. The probe
  is one adb round trip, with a 2 s in-shell resample of `media_session` to tell
  real playback from a stuck player. Verdicts: `on_and_in_use`,
  `on_and_stalled`, `on_idle`, `on_screensaver`, `on_unknown_activity`,
  `asleep`, `off_or_unreachable`, `unknown`.
- Verification (2026-12-05): new `tests/test_tv_state.py` + the existing TV tool
  tests **30 passed**; full suite **1,215 passed, 5 failed**, the same 5
  pre-existing failures as the baseline (**1,194 passed, 5 failed**). Live probe
  on the set returned "on, but playback is stuck" (YouTube at 1:07, position
  static over 16 minutes and over the 2 s resample), in 2.7 s.
- Limit: adb reports the box, not the panel's backlight or selected HDMI input;
  "off" means no adb device answered.
- Rollback: `git revert f85dfa1`.
- References: decision 0155; `docs/TOOLS.md`.

## 2026-12-05 — TV orb responsiveness (0154)

- Why: the animated face/orbits were slow and remote navigation felt delayed on
  low-power Android TV hardware. The always-running canvas competed with native
  launcher input; prior TV notes record about 17 fps with all orb layers enabled.
- What changed: added a TV-only render profile to `orb_widget.py` and the orb
  page generator. It uses 0.8 DPR, 300 sphere particles, 96 network dots, fewer
  visible links and orbit segments, and caps redraws at 24 fps. Phone and desktop
  defaults are unchanged. Commit: `f2792df`.
- Verification (2026-12-05): TV/orb focused checks **15 passed**; full suite
  **1,188 passed, 11 failed**, the same 11 failures as the baseline (**1,187
  passed, 11 failed**); `freeda-tv` lint and TypeScript checks passed; memory and
  recall evals **41/41** and **11/11**. Physical-TV latency has not been measured.
- Rollback: `git revert f2792df`.
- References: decision 0154; `freeda-tv/LAUNCHER.md`.
- Follow-up (2026-12-05): the owner confirmed after `npm run build:orb`,
  `assembleRelease` and `freeda tv install` that the launcher, orb and remote
  input are noticeably faster on the physical TV. The delayed buttons were canvas
  contention, and the TV budget closed it.

## 2026-12-05 — reminders tool + Home widget (0153)

- Status: implemented in source; mobile bridge and desktop workspace restart
  needed to show it.
- Why: no way to set/complete reminders; the Home Reminders widget held demo rows.
- What changed: `freeda_core/reminders.py` (owner-only store: add/edit/delete/
  set_done/snooze/items/due/due_count) and the `reminders` tool
  (`reminders_tools.py`), registered and mode-gated like `notifications`, and
  classified as a side-effect tool. `workspace.home_html()` renders the store into
  the Home Reminders widget (`<!--FREEDA_REMINDERS-->` /
  `<!--FREEDA_REMINDERS_BADGE-->`); the widget's check-off/snooze/add post to the
  host, which calls `WorkspaceApi.reminders_*` and re-renders.
- Verification (2026-12-05, `2eca314` + `94cc149`): new tests pass; full suite
  **1,193 passed, 5 failed** on the same pre-existing cases.
- Open item: firing a Python event on a due reminder / new notification is a plan
  (`docs/REMINDER_EVENTS_PLAN.md`).
- References: decision 0153; `docs/TOOLS.md`.

## 2026-12-05 — notifications tool available in the acting modes (0152)

- Status: implemented in source; mobile bridge restart needed to show it.
- Why: the `notifications` tool was only in chat; the owner asked for it in all
  the modes they use.
- What changed: added to `plan` (`freeda_tools.json` + `context` defaults) and to
  the `chat` defaults; present in `work`/`terminal` (`*`) and `voice` (chat copy).
  Added `"notifications"` to `policy.SIDE_EFFECT_PATTERNS` so it is correctly a
  side-effect tool and never runs in the read-only `research`/`review` modes.
  Not added to `guest`/`ambient` (isolation/unattended) or `code` (by design).
- Verification (2026-12-05, `c58f06b`): `tests/test_new_modes.py` passes; full
  suite **1,185 passed, 5 failed** on the same pre-existing cases.
- References: decision 0152; `docs/TOOLS.md`.

## 2026-12-05 — Home notifications persist through the bridge (0151)

- Status: implemented in source; desktop workspace restart needed to show it.
- Why: the Home widget's dismiss / mark-all-read only changed the DOM (the Home
  page is a `srcdoc` iframe with no bridge).
- What changed: the widget posts `{freeda:'notifications', action, id}` to the
  host; the host calls owner-only `WorkspaceApi.notifications_delete` /
  `notifications_mark_read` / `notifications_mark_all_read` and re-renders the
  widget from `home_html`. Rows carry `data-notif-id`; `freeda_core.notifications`
  gains `mark_all_read`.
- Verification (2026-12-05, `c620499`): new tests pass; full suite **1,184
  passed, 5 failed** on the same pre-existing cases.
- References: decisions 0151, 0150; `docs/TOOLS.md`.

## 2026-12-05 — notifications tool + Home widget (0150)

- Status: implemented in source; mobile bridge and desktop workspace restart
  needed to show it.
- Why: there was no way to set/edit/delete the notifications the Home view shows;
  its widget held demo rows.
- What changed: `freeda_core/notifications.py` (owner-only JSON store:
  add/edit/delete/mark_read/clear/items/unread_count) and the `notifications` tool
  (`notifications_tools.py`), registered in `agent.py` and `freeda_tools.json`
  (chat; work/terminal via `*`). `workspace.home_html()` renders the store into
  the Home Notifications widget via `<!--FREEDA_NOTIFICATIONS-->` /
  `<!--FREEDA_NOTIF_BADGE-->`; the demo rows are removed from
  `workspace_home.html`.
- Verification (2026-12-05, `ebc9893`): new tests pass; full suite **1,182
  passed, 5 failed** on the same pre-existing cases.
- Open item: the widget's own dismiss / mark-all-read buttons stay client-side and
  do not persist to the store yet (deleting/marking read is via the tool).
- References: decision 0150; `docs/TOOLS.md`.

## 2026-12-05 — refresh requirements.txt from pip freeze

- Re-ran `pip freeze` on the project venv. Added the runtime deps missing from
  the pin: `beautifulsoup4==4.15.0` and `soupsieve==4.1.1` (required by the
  already-pinned `lyricsgenius==3.17.0`); normalised `pyasn1-modules` to
  `pyasn1_modules` (pip's own spelling).
- Deliberately excluded: `pytest`/`pluggy`/`iniconfig` (dev-only —
  `requirements-dev.txt` says not to add them to the pinned file). The
  `freeda_cli` editable pin stays at the pushed commit `890fb8e`.

## 2026-12-05 — the mobile launcher is the HTML design (0149)

- Status: ML1–ML3 implemented in the mobile app; ML4 (on-device alignment) open.
- Why: the owner's `freeda_ai_assistant_mobile_ui.html` should become the phone's
  default home, keeping the mobile orb face and the design's rings, with five
  apps.
- What changed: `LauncherHome.tsx` (status row + Chat/Radio/Video/Movie/Music
  tokens fanned around the centre) replaces `LaunchScreen`; the design's HUD
  rings are injected into `#stage` in the orb page (state-driven, hidden off the
  launcher); the tokens open the chat (`enterChat`) or the `MediaPanel` tabs.
- Verification (2026-12-05): `npx tsc --noEmit` clean; `npx expo lint` 1 error,
  the pre-existing `Date.now` at `index.tsx`. On-device alignment not yet done.
- References: decision 0149; `docs/MOBILE_LAUNCHER_PLAN.md`.
- Follow-up (`b4e5ce1`): the face/rings/orbits are centred on the launcher
  (the `'launch'` pose no longer lifts the stage), and a tap on the face fans the
  app tokens out radially; a background tap folds them back.

## 2026-12-05 — the desktop turn pill shows the bridge's status label (0148)

- Status: implemented in source; desktop workspace restart needed to show it.
- Why: the desktop header pill showed only Thinking…/Speaking…, while the phone
  shows the specific step in flight (Routing to X, Responding, Running a tool).
  Both surfaces already receive the same per-phase `status` events.
- What changed: `liveStatus` also writes the status label into `.turn-status`.
  The status row stays in the Thought fold, uncounted (`data-step="0"`).
- Verification (2026-12-05): new test passes; full suite **1,175 passed, 5
  failed** on the same pre-existing cases.
- References: decision 0148; `workspace-improved.py`.

## 2026-12-05 — the `media` tool can play on the Freeda TV (0147)

- Status: implemented in source; mobile bridge restart needed to show it.
- Why: the chat `media` tool could only play on the surface the user was talking
  from; TV playback existed only in the `freeda tv` CLI.
- What changed: a new optional `device` parameter (`here` default, `tv`) on the
  `media` tool. With `device=tv`, play/stop go to the Freeda TV through
  `freeda_cli_tv.play_target` / `play_radio` / `stop`, imported lazily. Read
  actions ignore `device`. No new flag; the default path is unchanged.
- Verification (2026-12-05): new tests pass (`tests/test_media_control_tv.py`);
  full suite **1,174 passed, 5 failed** on the same pre-existing cases.
- References: decision 0147; `media_control_tool.py`, `docs/TOOLS.md`.

## 2026-12-04 — one step count from the journal fold, answer included (0146)

- Status: implemented in source; mobile bridge and desktop workspace restart
  needed to show it.
- Why: after a restart the same finished turn showed 25 steps on the desktop
  and 27 on the phone, because the desktop renders the persisted conversation
  and the phone folds the live journal — different block sets.
- What changed: one canonical count, `live_turn.fold_step_count` (non-tool
  blocks; the final answer text counts; empty reasoning/text skipped). The
  snapshot carries it as `step_count`. The desktop reconciles the finished
  turn from `live_turn_snapshot` on finish (`liveIdle`, `done`) and on load; the
  phone renders `turn.step_count`.
- Verification (2026-12-04): new tests pass; full suite **1,165 passed, 5
  failed** on the same pre-existing cases; mobile `tsc --noEmit` clean.
- References: decision 0146 (re-establishes the reverted 0146), 0145;
  `live_turn.py`, `workspace-improved.py`, mobile `src/app/index.tsx`,
  `src/lib/gateway.ts`.

## 2026-12-04 — Thought-process step count follows the journal fold (0145)

- Status: implemented in source; workspace restart needed to show it.
- Why: the improved desktop and mobile showed different "Thought process · N
  steps" counts for the same turn.
- What changed: on the desktop a step is now a folded content block (reasoning,
  narration, route, brain_switch, model, notice, session), tools stay separate,
  and the UI-only rows (turn start/finish, status, mode, IDE, activity,
  compaction, approval, retry/reconnect) render but are not counted
  (`data-step="0"`). Reasoning splits at each non-reasoning block like the
  journal fold, instead of collapsing to one node.
- Verification (2026-12-04, `dc41f06` + this change): the new test passes; full
  suite **1,163 passed, 5 failed** on the same pre-existing cases.
- References: decision 0145; `workspace-improved.py`;
  `tests/test_workspace_improved.py`.

## 2026-12-04 — the improved workspace opens on the Home view (0144)

- Status: implemented in source; workspace restart needed to show it.
- Why: the owner wanted the Home view displayed by default on start.
- What changed: `bootHomeView()` shows the Home view once the bridge is ready
  (`pywebviewready`, with a `load` fallback and a short retry), so startup lands
  on Home with the chat one click away. A bridge-less render still shows the chat.
- Verification (2026-12-04): the Home test asserts the boot wiring; full suite
  **1,162 passed, 5 failed** on the same pre-existing cases.
- References: decision 0144, 0143; `workspace_improvements.html`.

## 2026-12-04 — Home is an in-workspace view over the centre column (0143)

- Status: implemented in source; workspace restart needed to show it.
- Why: the owner wanted Home to replace the centre column with the static
  homepage, as a new view inside the workspace (display only), not a separate
  window.
- What changed: a Home button above Chats/Projects in the improved sidebar
  (`workspace_improvements.html`). Clicking it loads `workspace_home.html` once
  through `WorkspaceApi.home_html()` into an iframe inside `<main>` and shows
  `#homeView`, an overlay covering the header/chat/composer. Chats/Projects/Files
  hide it again. Display-only: the page has no prompt box and no `js_api`.
- Verification (2026-12-04, `9f0246e` + this change): 2 new tests pass; full
  suite **1,162 passed, 5 failed** on the same pre-existing cases.
- References: decision 0143; `workspace_home.html`; `workspace.py`;
  `workspace_improvements.html`; `tests/test_workspace_improved.py`.

## 2026-12-03 — W5 task 1 first slice: unified sessions store behind a flag (0142)

- Status: implemented in source behind `FREEDA_SESSIONS_V2` (default off); no
  reader wired, so today's behaviour is unchanged.
- Why: W5 replaces the `sessions.json` / `code_sessions.json` indexes with one
  per-principal `sessions` table; this slice lays that table down safely.
- What changed: new `freeda_core/sessions_store.py` — a `sessions` table per
  principal at `principals/<pid>/sessions.db` with indexed columns plus the full
  record as JSON (Phase 3 fields + `state`/`last_turn`/`thread`/`entities`), and
  `put`/`put_many`/`get`/`all`/`count`/`delete`. `enabled()` reads
  `FREEDA_SESSIONS_V2`. Nothing imports it outside its test yet.
- Verification (2026-12-03, `9bc0e0f`): `tests/test_sessions_store.py` **8
  passed**; full suite **1,153 passed, 5 failed** on the same pre-existing cases.
- References: decisions 0142, 0141; master plan W5 task 1.

## 2026-12-02 — mobile orb visibility and recovery state persist (0140)

- Status: implemented in source; Android device verification pending.
- Why: Android could restore saved orb layer preferences that left all visible
  layers off. Separately, a late duplicate terminal journal record could replace
  the newer recovery status written by **Check Previous Work**.
- What changed: mobile now forces the same visible orb layers on every device,
  independent of saved desktop toggles. Journal folding gives the latest
  recovery status event precedence over duplicate finish records, and live
  refresh no longer downgrades a confirmed stop for the same failed turn.
- Verification (2026-12-03, `4b9e820`): focused recovery/orb tests **30 passed**;
  `npx tsc --noEmit` passed. Full suite **1,143 passed, 5 failed** — the five are
  pre-existing (Codex adapter result/usage, turn-recovery continuation wording,
  and three stale improved-workspace JS assertions), and this change also fixes
  `test_improved_chat_restores_failed_prompt_and_its_captured_details` (failed at
  `4b9e820`, passes here). Device rendering still needs an Android pass.
- References: incident 016; decision 0140; `orb_widget.py`;
  `assets/orb/orbPage.json`; `live_turn.py`; `mobile_bridge.py`.

## 2026-12-02 — Android mobile controls and recovery status stay consistent (0139)

- Status: implemented in source; Android device verification pending.
- Why: Android displayed the orb document's second composer, mode selector, and
  suggestion chips over native chat, and recovery options reverted after live
  refresh (incident 015).
- What changed: `OrbView` embeds its native-chrome suppression CSS in the HTML
  before WebView first paint. Bridge recovery refresh now evaluates the saved
  failed turn itself rather than treating any active session as that turn
  restarting; recovery actions keep their global active-work guard.
- Flags: none.
- Verification: targeted recovery suite **46 passed, 1 failed** on the existing
  continuation-copy assertion. `npx tsc --noEmit` passed. `npx expo lint` still
  reports the existing `Date.now()` render-purity issue at
  `src/app/index.tsx:1799`. Full suite: **1,135 passed, 11 failed**, the same
  known failures as the prior baseline. Android device rendering was not
  available. The bridge pidfile was present but its PID was not running, so the
  backend fix could not be activated or live-verified in this pass.
- References: incident 015; decision 0139; `OrbView.tsx`; `mobile_bridge.py`.

## 2026-12-02 — mobile recovery status survives refreshes (0138)

- Status: source fix committed; improved workspace restart signal sent; bridge
  restart pending because no bridge process was running.
- Why: the phone enabled Continue/Retry after Check Previous Work, then the next
  poll restored failure-time `cleanup=unknown` and disabled those options again
  (incident 014).
- What changed: successful status checks now append a per-turn
  `recovery_status` event to the session journal. Journal folding and legacy
  snapshots retain it, while live reads re-evaluate the current turn and active
  work before displaying recovery controls.
- Flags: no flag or default change; recovery remains governed by its existing
  enablement setting.
- Verification: targeted recovery/live-turn suite **9 passed**; focused
  recovery, mobile-live and turn-recovery suite **35 passed, 1 deselected**.
  Full suite after: **1,135 passed, 11 failed**, matching the existing baseline
  of **1,135 passed, 11 failed**. Bridge restart returned "No running bridge
  found (stale or missing pidfile)". The improved workspace received its
  in-place restart signal while idle; PID 73979 remained alive with its command
  line pointing to `workspace-improved.py`. A fresh startup log was unavailable,
  so full desktop restart verification is **UNKNOWN**.
- Code commit: `4967db3` (`fix(recovery): persist checked turn status across refreshes`).
- References: incident 014; decision 0138; `live_turn.py` recovery journal fold
  and persistence; `mobile_bridge.py` live refresh and status action.

## 2026-12-02 — mobile history recovery uses the saved turn identity (0137)

- Status: implemented and committed in source; bridge restart verification pending.
- Why: mobile's Check Previous Work sent a synthetic `history:<timestamp>` id,
  which the bridge correctly rejected because it did not match the saved turn.
  Even a successful check could leave the history card stale because it rendered
  from `messages[].turn`, not the separately updated live state.
- What changed: mobile history now carries the journal id, session, and recovery
  state. It exposes recovery actions only for the current saved turn, sends that
  turn's session, and merges the action response back into the rendered history
  row. The bridge backfills recovery guidance for eligible older error snapshots.
- Flags: recovery guidance remains opt-in; with recovery disabled, this change
  does not enable recovery actions. Durable history identity/session are retained.
- Verification: focused recovery/history tests **43 passed**. Full suite after
  change: **1,134 passed, 11 failed**, the same 11 failures as baseline (**1,132
  passed, 11 failed**). `npx tsc --noEmit` passed. `npx expo lint` reported one
  pre-existing `Date.now()` render impurity at `src/app/index.tsx:1799`; no new
  lint errors were reported. Restart command found no running bridge (missing or
  stale pidfile), so live bridge verification remains pending. No desktop source
  was changed.
- Code commit: `d68cfec` (`fix(mobile): use saved turn identity for recovery`).
- References: incident 013; decision 0137; `mobile_bridge.py:641-662`;
  `freeda-mobile/expo-freda-mobile/src/app/index.tsx:168-175, 1882-1898, 2227-2230`.

# Changelog

What landed in Freeda, newest first, in enough detail to review a change without
reading the diff. The four documents divide the work like this:

| Question | Document |
| --- | --- |
| What is ordered, in which phase? | `docs/IMPLEMENTATION_PLAN.md`, `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` |
| Why this way, and what was rejected? | `docs/decisions/` |
| What broke, with evidence and root cause? | `docs/INCIDENTS.md` |
| What shipped, where, and how was it verified? | this file |

An entry is written from the commit and its decision record, never from memory.
If a later commit changes an earlier entry's behaviour, mark that entry
`superseded` or `reverted` and link the new one; do not rewrite it.

**Status:** `shipped` · `behind flag` (name the flag and its default) ·
`reverted` · `superseded` (by the decision that replaced it).

**Verification:** the suite is `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
A count is only recorded when it was actually run. A live step is named as live,
with the pid or log line that proves it; anything not observed is **UNKNOWN**.

Never paste secrets, keys, tokens or account emails. Refer to a key by its
position (for example "key 7/8").

## Entry template

```markdown
## YYYY-MM-DD — <what changed> (<decision id>)

- Status: shipped | behind flag `FLAG` (default off) | reverted | superseded by NNNN
- Why: the report, incident or plan item that asked for it.
- What changed: behaviour first, then the files and symbols that carry it.
- Flags: the flag, its default, and what the flag-off path does.
- Verification: tests (count), the live check and its evidence, or UNKNOWN.
- References: decisions, incidents, plans, commits.
```

---

## 2026-12-02 — mobile keeps trailing narration on reply (0136)

- Status: mobile slice shipped in source; device rendering not verified.
- Why: `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md` §4 — the `reply` event
  must not drop the last narration block.
- What changed: the phone's `reply` handler removed the trailing `text` block
  unconditionally. It now drops it only when it equals `ev.text` (the answer), so
  trailing narration stays in the fold. Same rule as the bridge fix (0136).
- Flags: none.
- Verification: `tests/test_mobile_live_turn.py` +1 source-pin test. Full suite:
  **7 failed, 1132 passed** → **7 failed, 1133 passed** (the same 7 pre-existing
  failures). TypeScript/Expo checks and on-device rendering were not run (no
  `node_modules` in the isolated worktree).
- References: decision 0136; plan §4. Branch `feat/narration-retention`.

## 2026-12-02 — history keeps trailing narration (0136)

- Status: bridge slice shipped; mobile UI phase open.
- Why: `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md` §3 — history must not
  drop narration.
- What changed: `mobile_bridge._history_turn` and `_merge_journal_turn` deleted
  the last `text` block unconditionally as the answer. They now drop it only when
  its text equals the recorded answer (`row["content"]` / `snapshot["reply"]`);
  otherwise the trailing narration stays in the fold. The answer still appears
  once in the response area.
- Flags: none.
- Verification: `tests/test_final_answer.py` +4. Full suite: **7 failed, 1128
  passed** before → **7 failed, 1132 passed** after (the same 7 pre-existing
  failures). Mobile TS/Expo checks were not run (the isolated worktree has no
  `node_modules`).
- References: decision 0136; plan §3. Branch `feat/narration-retention`.

## 2026-12-02 — improved workspace keeps progress narration (0135)

- Status: desktop slice shipped; mobile/bridge phases open.
- Why: `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md` — every user-facing
  narration part should stay in Thought process, in order.
- What changed: `workspace-improved.py` no longer drops narration. `renderItems`
  keeps a non-final assistant text part as a Narration row instead of skipping
  it, and `paintSnapshotBlock` renders every non-final journal `text` block as
  Narration instead of only the last one. The final answer is unchanged (last
  text block / `reply`), so the response area still shows it once.
- Flags: none.
- Verification: `tests/test_workspace_improved.py` +2 source-pin tests. Full
  suite: **7 failed, 1126 passed** before → **7 failed, 1128 passed** after (the
  same 7 pre-existing failures). Mobile/device rendering and the mobile TS/Expo
  checks were not run.
- References: decision 0135; `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md`.
  Branch `feat/narration-retention` (isolated; not merged).

## 2026-12-02 — media player close buttons no longer hang the app (0134)

- Status: shipped.
- Why: clicking close (mini or large) on any media player froze it and needed a
  dock Force stop.
- What changed: the players destroyed their window inside the pywebview JS-API
  method. pywebview runs that on a non-daemon thread and then delivers the return
  value with `evaluate_js`; closing the run loop first left that thread stuck, so
  the process could not exit. Close now defers the destroy by ~0.2 s through
  `media_core.destroy_soon`, so the bridge returns first. Covers music, video,
  movie and radio, mini and large, and in-process desktop players.
- Flags: none.
- Verification: hidden-window reproduction (direct destroy hung; deferred exited
  0, only MainThread). `tests/test_media_close.py` (5). Full suite: **5 failed,
  1126 passed** before → **5 failed, 1131 passed** after (the same 5 pre-existing
  failures, +5 new tests).
- References: decision 0134; `media_core.py`, `media_player.py`,
  `radio_player.py`.

## 2026-12-02 — media players are normal windows, not always-on-top (0133)

- Status: shipped.
- Why: the owner asked that the player windows (radio, music, video, movie) stop
  forcing themselves above every other app, so they can be sent behind and
  brought forward like the terminal window.
- What changed: `radio_player.py` and `media_player.py` (the window shared by
  `music_player.py`, `video_player.py` and `video_player.py --movies`) now create
  their windows with `on_top=False`. The standalone shells already skip the
  mini_orb level juggling, so this makes them ordinary windows. The hub's small
  dock chip is unchanged (it is not a player).
- Flags: none; existing behaviour only.
- Verification: `tests/test_media_windows_not_on_top.py` (3 tests) drives the real
  `create_window` calls with a fake pywebview and asserts `on_top is False`. Full
  suite: **5 failed, 1123 passed** before this change → **5 failed, 1126 passed**
  after it (the same 5 pre-existing failures, +3 from the new tests).
- References: decision 0133; `radio_player.py`, `media_player.py`.

## 2026-12-02 — `system_diagnostics` reads the panel's collector (0132)

- Status: behind flag `FREEDA_SYSTEM_TOOL` (default off).
- Why: the owner asked for a tool to read the machine's vitals from the same
  collector the desktop System panel uses.
- What changed: the readers that lived privately in `freeda.py` were extracted
  into `freeda_core/sysinfo.py` (CPU, memory, disk, network, GPU, thermal,
  battery, fan, top processes; a one-shot `snapshot()` for callers that cannot
  wait for the 1 s poll loop). `freeda.py` now aliases those readers, so the panel
  and the model read one source of truth. A new read-only adapter
  (`system_tools.py`, `SystemDiagnosticsTool`) exposes it to the model; it is
  registered in `agent.py` only when the flag is on, and added to the `chat` and
  `plan` allowlists in `context.py` and `freeda_tools.json`.
- Flags: `FREEDA_SYSTEM_TOOL` (default off). Off ⇒ the tool is not registered, so
  no mode's toolset changes; the panel is unaffected either way.
- Verification: `tests/test_system_diagnostics.py` (16 tests) passes with a
  scripted host (no live shell). Full suite: baseline at HEAD `7 failed, 1118
  passed` → after `7 failed, 1134 passed`; the same 7 pre-existing failures
  (workspace/orb/mobile area) are unrelated to this change. Live check on this
  machine: with the flag on the tool returned real figures (Apple M3 Pro, CPU
  25.1%, memory 74.4%, pressure Normal); with the flag off it was absent.
- References: decision 0132; `docs/TOOLS.md` (2026-12-02 entry);
  `freeda_core/sysinfo.py`, `system_tools.py`. Branch `feat/system-diagnostics`
  (not merged; the running desktop/bridge still load `feat/unified-ui-ux-improvements`).

## 2026-12-01 — C5c planned and blocked on the W5 unified store (0131)

- Status: planned (docs only); nothing built.
- Why: the owner asked to look at C5c, the last open half of code mode C5.
- What changed: documentation only. Decision 0131 and `IMPLEMENTATION_PLAN.md`
  §22.37 record that C5c rebases code-session listing/adopt/resume onto the W5
  **unified sessions table**, which is not built — `FREEDA_SESSIONS_V2` has no
  code hits and there is no `freeda_core/sessions_store.py`. They name the
  current pre-W5 source (`code_backend.conversations_in` over
  `~/.freeda/code_sessions.json`, wrapped by `workspace.weave_code_conversations`)
  and the build order (W5 task 1 first; keep `code_sessions.json` as the
  logical→native id map; C5d shares the same table).
- Flags: none; no code path changes.
- Verification: read-only inspection with `file:line` evidence in 0131 and §22.37.
  No tests were run and no processes restarted, as this is a documentation change.
- References: decision 0131; `docs/IMPLEMENTATION_PLAN.md` §22.37;
  `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` W7 task 4 (`:603-605`) and W5 (`:278`).

## 2026-11-30 — improved workspace restores failed project-session history (0130)

- Status: implemented in source; desktop restart verification pending.
- Why: the desktop still omitted a failed code turn after restart while mobile
  restored the prompt and activity.
- What changed: opening a native OpenCode project session now adds a display-only
  prompt from the journal if a failed/stopped turn never reached the canonical
  log, then folds in its saved activity and error. It renders that canonical
  conversation and uses its `conv:` ID for older-message paging. The native
  page remains the fallback if the canonical log has no rows.
- Flags: none; existing project-session history now includes durable recovery.
- Verification: focused journal recovery suite **21 passed**. Full suite before
  this change: **1,107 passed, 11 failed**; after: **1,109 passed, 11 failed**
  (the same pre-existing failures). Desktop restart verification is pending.
- References: decision 0130; `workspace-improved.py::ImprovedApi.open_project_session`.

## 2026-11-30 — mobile history backfills full turn timelines (0129)

- Status: implemented in source; device rendering and live bridge restart pending.
- Why: the owner clarified that mobile history should mirror the improved
  workspace and backfill tool calls, events, narration, and thought processes.
- What changed: `live_turn.session_history()` reads every turn in one session
  without mutating the journal and correctly attaches delayed finishes by turn
  id. `mobile_bridge.chat_history()` pairs these snapshots with transcript
  prompts for code and regular chat modes, backfilling ordered text/reasoning
  blocks and all non-response events. Mobile `TurnProgress` renders those
  blocks in the same expandable timeline; completed final answers remain in
  the formatted response area, while earlier narration remains foldable.
- Flags: none; history rendering improves for all mobile modes.
- Verification: focused journal/history tests **26 passed**; full suite
  **1,101 passed, 11 failed**, the same 11 known baseline failures; mobile
  TypeScript, Expo lint, and `git diff --check` passed. On-device visual
  verification and live bridge restart are pending.
- References: decision 0129; `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` §14;
  `docs/IMPLEMENTATION_PLAN.md` §22.36.

## 2026-11-30 — mobile recovery and approval questions work across bridge versions (0128)

- Status: implemented in source; runtime and device rendering pending.
- Why: mobile code turns failed while saving prompt details, recovery status had
  no clear refresh result, and structured approval questions were not rendered
  or answerable on mobile.
- What changed: the OpenCode adapter no longer passes `prompt_details` to
  `append_turn`; it uses `set_prompt_details` when available, so an older
  backend signature cannot abort the turn. Recovery refresh queries a carried
  journal session when available, refreshes the matching local snapshot, and
  reports empty/error outcomes in the card. Mobile approval cards now render
  required text and choice fields, submit answers through the bridge and relay,
  and remain open with an inline error if submission fails. The mobile turn
  fold and user prompt use clearer blue glass surfaces consistent with the
  improved workspace.
- Flags: none; existing mobile flows are updated in place.
- Verification: baseline full suite **1098 passed, 11 failed** before these
  edits; the same pre-existing failures were present in that run. No post-edit
  test suite was run. Mobile TypeScript check, Expo lint, and `git diff --check`
  passed. Device rendering and bridge/workspace restart verification are
  **UNKNOWN**.
- References: decision 0128; `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` §13;
  `docs/IMPLEMENTATION_PLAN.md` §22.35.

## 2026-11-30 — mobile user prompts gain Copy and Edit actions (0127)

- Status: shipped in source; device rendering is pending.
- Why: the owner asked for the improved workspace's prompt actions in the
  mobile app.
- What changed: mobile user prompts now have Copy and Edit controls, including
  prompts restored from an active turn. Copy uses the shared clipboard module
  and confirms with a checkmark. Edit fills and focuses the composer without
  sending or modifying history. Attachments and assistant response actions are
  unchanged.
- Flags: none; all mobile modes show prompt actions.
- Verification: source-level prompt action tests **3 passed**; full suite
  baseline **1095 passed, 11 failed**, after change **1098 passed, 11 failed**
  with the same existing 11 failures. `npx tsc --noEmit` and `npx expo lint`
  passed. A live device preview was not opened.
- References: decision 0127; `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` §12.

## 2026-11-30 — mobile replies show provenance and response actions (0126)

- Status: shipped in source; mobile bridge and on-device rendering remain
  pending live verification.
- Why: the owner asked for Helpful/Not helpful/Copy/Share controls, model,
  tokens per second, and final-response time on mobile, with final answer content
  rendered directly on the page instead of inside assistant bubbles.
- What changed: assistant HTML and plain-text responses now render as
  page-style content; user prompts and error notices keep their distinct
  surfaces. Each completed response gets the four actions and model/time/rate
  metadata. Ratings use the shared content-free feedback store through new
  mobile bridge methods. History attaches measured rates by session and
  response timestamp, or an explicitly marked estimate when sufficient timing
  data exists. Local completion refreshes history to pick up stored metadata.
- Flags: none. Existing mobile response rendering changes for all modes; older
  history without timing/usage data omits the unavailable values.
- Verification: full suite baseline **1091 passed, 11 failed**; after change
  **1095 passed, 11 failed**, the same 11 pre-existing failures. Focused
  mobile/bridge tests: **11 passed**. `npx tsc --noEmit`, `npx expo lint`, and
  `git diff --check` passed. Device rendering and live bridge restart remain
  UNKNOWN. The bridge restart command found no running bridge. The workspace
  was not open, so its restart command opened a new workspace process (PID
  90729); no existing desktop window was restarted.
- References: decision 0126; `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` §11.

## 2026-11-30 — the improved workspace continues failed turns with a state-aware handover (0125)

- Status: shipped (improved workspace preview; still behind
  `FREEDA_TURN_RECOVERY_UI`, default off).
- Why: the owner asked to continue or resume turns after terminal errors, with
  special care for `APIError: request timed out after 600s`, and requested a
  recovery surface that fits the improved workspace.
- What changed: the improved workspace styles the existing validated recovery
  actions in its blue glass theme, restores the card when reopening a failed
  chat or project session, and labels Continue and Retry distinctly. Continue
  injects a handover containing the original request, visible partial response,
  and safe tool/event activity names. It asks Freeda to inspect current state
  before repeating uncertain side effects. A fresh-session continuation now
  starts this handover instead of opening an empty session.
- Flags: `FREEDA_TURN_RECOVERY_UI` (default off); disabling it removes the card
  and actions. Existing status and stopped-work checks remain required.
- Verification: tests were not run. Source syntax and `git diff --check` were
  reviewed; the improved window was not restarted, so live UI behavior remains
  UNKNOWN until opened.
- References: decision 0125; `docs/TURN_FAILURE_RECOVERY_PLAN.md`.

## 2026-11-29 — the improved preview gets real projects, sessions, modes and approvals (0124)

- Status: shipped (preview only; `workspace.py` unchanged, no flag moved).
- Why: the owner asked for the redesigned window to open a project's
  "Default Session", remember the mode each session was last used in, feed the
  Session Log from the real bridge, add a "+ New Project" button, and use the
  live workspace's mode gate and approval card before switching over.
- What changed: `workspace-improved.py` now
  - remembers a mode per session in `~/.freeda/workspace_session_modes.json`
    (keyed `chat:<transcript>` / `code:<conversation>` / `default`, newest 200
    kept) and restores it when a session opens or the window restarts
    (`ImprovedApi._mode_key`, `ask`, `set_mode`, `open_session`,
    `open_project_session`, `sync_state`);
  - lists a project's sessions on click and opens the row titled
    "Default Session" when there is one (`openProject`);
  - adds a full-width "+ New Project" button under the project cards
    (`newProjectButton`, `ImprovedApi.new_project` -> folder picker ->
    `set_code_folder` -> fresh session -> Code mode through the gate);
  - drives the Session Log fold from the real bridge log (`window.log` is
    `logLine`, 60 rows, timestamps; mock demo rows stripped at page build);
  - sends a mode change through `set_mode` before painting the selector, so a
    refused or unconfirmed switch never moves it (`requestMode`, `paintMode`);
  - renders approvals with the broker's full payload (code, meta, question,
    options, fields) and answers with option and answers
    (`approvalCard`, `resolveApprovalCard`).
- Flags: none added. `FREEDA_TURN_RECOVERY_UI` still gates the recovery card.
- Verification: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` →
  **1102 passed, 0 failed** (baseline 1083 + 19 new in
  `tests/test_workspace_improved.py`). `node --check` on the built bridge script
  passes; `build_page()` emits `id="sessionLogList"`, the new-project CSS and the
  new bridge entry points, with no mock log rows left. The preview window was
  **not** relaunched in this turn, so the rendered behaviour is UNKNOWN until it
  is opened once.
- References: decision 0124; decisions 0062 (session titles), 0122/0123.

---

## 2026-11-29 — a failed turn no longer reopens on its narration (0123)

- Status: shipped.
- Why: after a 600 s timeout/restart the last turn reopened showing the last
  streamed line ("The bridge needs its token...", "Now I'll edit...") as if it
  were the reply. The owner asked for this to be fixed once, not again.
- What changed: `live_turn.turn_answer` defines the one answer (recorded
  `reply`, or the last text block for a completed turn only).
  `_row_from_turn` drops narration from a failed/stopped row and shows the
  error/`Failed` event instead. A completed turn records its last text as
  `reply` when the caller passed none. `updateAdoptedLive` no longer draws
  `stream` for an `error`/`stopped` snapshot. The phone keeps a failure row
  that has a fold. A desktop restart waits on `_restart_busy()`, which includes
  `assistant.Z.b`, so an orb/in-process turn finishes first.
- Flags: none added. Recovery UI is still behind `FREEDA_TURN_RECOVERY_UI`
  (default off); with it off nothing in the recovery card changes.
- Verification: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` →
  **1083 passed, 0 failed**. New regressions:
  `test_a_failed_turn_shows_the_failure_not_its_last_narration`,
  `test_a_completed_turn_records_its_final_text_as_the_reply`,
  `test_a_stopped_turn_never_promotes_narration_to_the_answer`,
  `test_restart_wait_includes_an_in_process_assistant_turn`. Live restart
  verification is recorded in the task report.
- References: decision 0123; incident 005; decisions 0118, 0122.

---

## 2026-11-29 — desktop recovery can continue or retry a stopped failed turn (0122)

- Status: behind flag `FREEDA_TURN_RECOVERY_UI` (default off).
- Why: a timed-out turn could only be resumed by typing "Proceed"; the recovery
  card's only enabled action was Refresh status, which was a dead end.
- What changed: on a failed desktop turn the card now shows the failure
  category's planned actions with Continue and Retry greyed. **Refresh status**
  re-reads the canonical `live_turn` snapshot and, when the newest turn is not
  `active` and `WorkspaceApi._turn_running()` is false, re-renders the same
  block with `cleanup=confirmed_stopped` and the buttons enabled. **Continue**
  starts a normal turn in the failed turn's mode with
  `local_qwen_client.CODE_CONTINUE` (fixed fallback); **Retry** reuses the saved
  prompt; **Continue in a fresh session** starts a new session. Each starter
  re-validates the turn id, status, session and busy state and runs at most once
  per turn id. Refusals change nothing. Mobile stays status-only (0119).
- Root cause fixed here: `planned_actions()` emits only `id`/`label`, so every
  rendered button had `data-turn-id=""`, and the host click gate
  (`if (!action || !turnId) return`) silently dropped every click — Refresh
  status included. `render_extra_actions` now stamps each button with the
  block's turn id when the action has none.
- Also: `ideReload`/`load` honour `opts.panel='git'` so "Open in Git" lands on
  the Git panel on the first open as well as later ones.
- Flags: `FREEDA_TURN_RECOVERY_UI` still defaults off; with it off the page
  injection, the card and every action are absent and unchanged.
- Verification (continuation run, this turn): focused recovery tests **25
  passed**(`tests/test_turn_recovery.py tests/test_turn_recovery_component.py`);
  full suite **1080 passed**; memory eval **41/41**; recall eval **11/11**. An
  end-to-end probe with a real failed turn showed all buttons carrying the turn
  id, `check_status` returning `confirmed_stopped`, and `continue` starting one
  `code`-mode turn with the resume prompt. The improved preview builds with the
  recovery block injected and its 5 inline scripts pass `node --check`.
- Restarts: the mobile bridge restarted in place (`mobile_bridge.py --restart`,
  SIGHUP) and was verified through `bridge.info`: same PID 47055 as designed,
  `startedAt` reset, `uptime` 164 s, `restarting: false`, `busy: false`. The
  desktop workspace restart is **queued**: this turn runs inside it
  (`opencode run` child of PID 46283), so restarting now would cut the reply; it
  still runs the previous `workspace.py` until restarted.
- Desktop workspace restart — done and verified (2026-11-29 19:23:02, after
  `8fc0f3f`): the workspace log gained a new `Starting Freeda Workspace...` line
  with no traceback after it; PID 46283 is unchanged as an in-place restart
  requires; and the running process's environment carries
  `FREEDA_TURN_RECOVERY_UI=1`, which `.env` only holds because
  `workspace.load_env` ran before `_enable_turn_recovery_page(PAGE)` at module
  level, so the card is live in this window. The newest entry in
  `~/.freeda/live_turn.json` is still the failed `code` turn (`status: error`,
  driver 46283) — the turn the card should offer to continue.
- Commit: `8fc0f3f`.
- References: decision 0122, supersedes 0118, decisions 0116–0119,
  `tests/test_turn_recovery.py`, `tests/test_turn_recovery_component.py`.

## 2026-11-29 — the workspace reads `.env` itself at startup (0120)

- Status: behind flag `FREEDA_TURN_RECOVERY_UI` (default off).
- Why: the owner set the flag only in `.env` and asked that it stay there, but a
  restarted desktop workspace still showed recovery off.
- What changed: a standalone workspace window (`python workspace.py`, started by
  the CLI or by Freeda's app tool) now loads the project `.env` before it builds
  `PAGE` (`workspace.load_env`, guarded by `__name__ == "__main__"`), so
  `FREEDA_TURN_RECOVERY_UI` — and other config — take effect from the file alone.
  It mirrors `mobile_bridge.py` and uses `override=True`, so the file wins over a
  stale inherited value. `freeda.py`'s in-process import is unchanged.
- Flags: the flag still defaults off; with the value absent from `.env`, `PAGE`
  and the recovery card are unchanged. `.env.example` now documents the flag.
- Verification: `tests/test_turn_recovery.py`, `tests/test_turn_recovery_component.py`
  and `tests/test_live_turn_recovery.py` 28 passed. Full suite 21 failed /
  1048 passed, the 21 failures identical to the pre-change baseline (all
  fold-rendering tests, unrelated). Deterministic check: a fresh `import
  workspace` with no exported flag leaves `PAGE` recovery off, while loading
  `.env` first and then importing turns `FREEDA_TURN_RECOVERY_ENABLED` on. Live
  desktop: the workspace restart is **queued** — a restart now would cut the
  in-flight turn that leaves this record — so the recovery card is not yet
  observed on an error turn (UNKNOWN until then).
- Commit: `550bd26`.
- References: decision 0120, decisions 0116–0119.

## 2026-11-29 — skip brain candidates without a model (0121)

- Status: shipped.
- Why: incident 012 showed code turns building the invalid OpenCode model id
  `check/` from a provider-only candidate.
- What changed: `brains._expand` now drops candidates whose model remains empty
  after checking the chain entry, provider config and provider defaults. Later
  valid candidates remain available. The user's persisted chain is not rewritten.
  Also adjusted optional recovery handler placement so it does not become the
  desktop page's final inline script when the flag is enabled.
- Verification: routing tests 18 passed; recovery/fold tests 42 passed; full
  suite 1071 passed; memory 41/41; recall 11/11. No live model call was made.
- References: incident 012, decision 0121, `tests/test_model_tiers.py`.

## 2026-11-29 — connect status-only turn recovery in the desktop workspace (0118)

- Status: behind flag `FREEDA_TURN_RECOVERY_UI` (default off).
- Why: continue from the standalone Extra actions component with a safe live
  PyWebView flow before implementing automatic recovery actions.
- What changed: terminal error turns can carry a stable, sanitized category in
  the canonical live-turn snapshot. The desktop adds the component to failed
  turns and exposes **Refresh status** only. Retry and Continue remain absent
  because cleanup acknowledgement is not yet shared across every backend.
  Successful and stopped turns receive no recovery metadata.
- Flags: when off, page markup and live-turn snapshots keep their previous
  behavior; enabling the flag adds only the desktop status panel and metadata.
- Verification: targeted recovery and live-turn tests (26 passed); full suite
  1067 passed with one existing subprocess-cleanup warning; memory eval 41/41;
  recall eval 11/11. The first restricted full-suite run had six unrelated
  network/socket failures; the escalated run was green. No workspace or bridge
  process was running at the post-commit check, so neither was restarted. The
  bridge port was held by a non-bridge process, which was left untouched.
- Commit: `baee779`.
- References: decision 0118, decisions 0116–0117,
  `TURN_FAILURE_RECOVERY_PLAN.md`, incident 009.

## 2026-11-29 — show status-only turn recovery on mobile across modes (0119)

- Status: behind flag `FREEDA_TURN_RECOVERY_UI` (default off).
- Why: apply the planned Extra actions block to every chat mode and mobile UI,
  and make the cleanup acknowledgement precise enough to avoid unsafe retries.
- What changed: mobile now renders the sanitized recovery card from the shared
  live-turn snapshot for chat, plan, work, research, review, voice, guest and
  code. Failed local turns keep `error` status rather than being frozen as
  complete. Recovery metadata records that the local request handler exited;
  it still says full cleanup is unknown and offers only Refresh status.
- Flags: no behavior or card appears while the flag is off; no default changed.
- Verification: focused recovery tests 27 passed; full suite 1068 passed;
  mobile `npx expo lint` and `npx tsc --noEmit` passed; memory eval 41/41;
  recall eval 11/11. The first restricted full-suite run had six unrelated
  socket/network failures; the approved rerun passed. No live model call was
  made. The route check reported the code route as OpenCode active; its CLI also
  printed a pre-existing `code_backend.py` import warning.
- References: decision 0119, decisions 0116–0118,
  `TURN_FAILURE_RECOVERY_PLAN.md`, incident 009.

---

## 2026-11-29 — add standalone turn recovery actions component (0116)

- Status: shipped (standalone component; not wired to live turns).
- Why: the owner asked for a unified PyWebView **Extra actions** block and a
  preview before integrating turn recovery into desktop and mobile flows.
- What changed: added an importable, allowlisted HTML/CSS renderer with safe
  disabled states for unconfirmed cleanup and retry delays, a delegated browser
  event hook, a synthetic local preview, and tests for escaping, action gating,
  and event payloads. The component does not call Freeda APIs or start turns.
- Flags: none; this commit changes no runtime UI or turn behavior.
- Verification: `tests/test_turn_recovery_component.py` (5 passed) and
  `git diff --check`. No workspace or bridge restart; the component is not
  imported by either runtime.
- References: decision 0116, decision 0117, `TURN_FAILURE_RECOVERY_PLAN.md`,
  `TURN_RECOVERY_COMPONENT.md`.

---

## 2026-11-29 — expanded turn recovery scenario inventory (0117)

- Status: shipped (proposal update only; no runtime behavior changed).
- Why: the owner asked to include other turn-ending and interruption scenarios.
- What changed: added app/device disconnects, restart/crash, approvals, tool
  failures, model/runtime/config errors, token/output and budget limits,
  attachments, storage/history, duplicate sends, and speech/playback after
  model completion. Each is distinguished from a terminal model failure and
  paired with safe UI behavior.
- Flags: none.
- Verification: documentation cross-references and `git diff --check`.
- References: decision 0117, decision 0116, implementation plan §22.33, incident
  009.

---

## 2026-11-28 — drafted turn failure recovery design (0116)

- Status: shipped (proposal only; no runtime behavior changed).
- Why: the owner asked for helpful Retry/Continue choices and clearer guidance
  when timeouts, quota exhaustion, or other terminal errors end a turn.
- What changed: added a detailed desktop/mobile plan covering error categories,
  safe action rules, process cleanup, partial output, privacy, API shape,
  implementation phases, tests, acceptance criteria, and open questions.
- Flags: none.
- Verification: documentation cross-references and `git diff --check`.
- References: decision 0116, implementation plan §22.33, incident 009.

---

## 2026-11-28 — a bridge restart closes its own turn neutrally (0115)

- Status: shipped.
- Why: the owner's Desktop screenshots showed `Turn error: interrupted (the
  process running it exited)` in the "Default Session" fold after a restart
  ("I thought this was fixed?"). That is incident 005 symptom 2 in the bridge: a
  *phone* turn cut by a bridge in-place restart was reconciled as a failure.
- What changed: `_restart_soon` (`mobile_bridge.py`) now closes this process's own
  turns before the re-exec with
  `live_turn.finish_all_local("stopped", note="the bridge restarted")`, exactly as
  the desktop does in `WorkspaceApi.finish_live_turns_for_restart`
  (`workspace.py:7157`). A planned restart now renders `Turn ended · the bridge
  restarted` (`workspace.py:1827`) instead of `Turn error` (`:1825`).
  `finish_all_local` touches only turns begun in this process (`live_turn.py:792`),
  so a bridge restart never disturbs a desktop turn.
- Flags: none; the restart path is unconditional. A restart with no turn in flight
  is unchanged and still logs `Restart proceeding: no turn in flight`.
- Verification: `tests/test_bridge_restart.py` 5 -> 7 passed; full suite
  `1052 -> 1054 passed` on 2026-11-28 (baseline 1052 is this branch's base,
  `feat/recent-updates-r1`). The two new tests cover the normal path and the
  safety-cap path that `_abort_active_turns` exercises; both assert the snapshot is
  `stopped` with a note and no error. The bridge was restarted and verified live
  (see the task report). The separate `reasoning` block visible in the same
  screenshots is by design (`reasoning_store.py`, `workspace.py:1765`), not a
  defect.
- References: decision 0115; incident 005; commit `0c64638`.

---

## 2026-11-28 — Radio control in the media tool (0114)

- Status: behind flag `FREEDA_RADIO` (default off).
- Why: the owner asked to open and close the radio player, play a named station,
  and be told when a station is not saved.
- What changed: the `media` tool gained `open_radio` / `close_radio` and, on
  desktop, `action=play kind=radio query=<station>` opens or raises the Freeda
  Radio window and tunes it; an unsaved station is reported with the saved list
  instead of being played. `radio_player.py` now reads the `radio` command
  mailbox (`window.remoteControl('tune', key)` / destroy) once the page is ready,
  so an open player retunes instead of opening a second copy. Files:
  `media_control_tool.py` (new `RADIO`, `radio_enabled`, `_stations`,
  `_not_saved`, `_open_desktop_radio`; description/parameters became properties),
  `radio_player.py` (`_run_command`, `command_loop`, `RadioApi.ready`, the JS
  `tune` branch).
- Flags: `FREEDA_RADIO`, default off. Off: the radio actions are absent from the
  enum and description, the desktop "radio isn't available here" refusal is
  unchanged, and a phone call to an unsaved station still raises as before.
- Verification: `tests/test_media_radio.py` (16) alongside the full suite,
  **1052 → 1068 passed** on 2026-11-28. Both surfaces were restarted: the
  workspace re-execed in place at 22:26:08 (`~/.freeda/logs/workspace.log`,
  same pid 15015, fresh `media` tool load), and the bridge received the SIGHUP
  (`bridge.info` reported `restarting: true`, `busy: true`; it re-execs as this
  turn returns, same pid). Tuning a real window is unverified while the flag is
  off.
- References: decision 0114.

## 2026-11-28 — voice-fingerprint plan recorded (proposed, nothing shipped) (0113)

- Status: proposed plan only. `docs/VOICE_FINGERPRINT_PLAN.md` is a design record;
  no feature, flag, model, module or config exists yet.
- Why: the owner asked whether incoming audio could be voice-fingerprinted so
  Freeda can tell the owner's voice from background noise and other speakers.
- What changed: two new documents plus two table rows. The plan grounds the
  current state (Whisper with `vad_filter=True` at `transcribe_mobile.py:20`; the
  single audio funnel `transcribe_mobile_audio` at `mobile_bridge.py:1270`, run in
  the ASR worker interpreter via `_find_asr_python`, `mobile_bridge.py:1236`; the
  audio deps `torch`/`librosa`/`soundfile` already present; identity resolved from
  the transport at `freeda_core/access.py:316`), names the gaps (no speaker model,
  no enrolment, no gate), and lays out proposed phases VF0–VF4 behind
  `FREEDA_VOICE_FINGERPRINT` (default off). Decision `0113` records the mechanism
  choice: VAD for speech-vs-noise, a speaker embedding (SpeechBrain ECAPA-TDNN
  default) for whose-speech.
- Flags: none added. The plan proposes `FREEDA_VOICE_FINGERPRINT`, default off;
  `FREEDA_VOICE_INDEX` (`assistant.py:578`) is an unrelated TTS index.
- Verification: none needed for a document. Every claim was checked against the
  files named in it on 2026-11-28; line numbers drift and must be re-verified
  before use. No tests were run and no code changed this turn.

## 2026-11-28 — hosted Freeda plan recorded (proposed, nothing shipped)

- Status: proposed plan only. `docs/HOSTED_FREEDA_PLAN.md` is a design record;
  no feature, flag, module or config exists yet.
- Why: the owner asked to (1) run the bridge through a server so it is always on
  and reachable off-LAN, (2) run as much of Freeda as possible on a server so any
  OS can reach it, (3) add user login/authentication for different machines and
  people, and (4) explore a shared instance versus a separate instance per house.
- What changed: one new document. It grounds the current state (headless
  `mobile_bridge.run_turn`, per-principal roots in `freeda_core/paths.py:24` and
  `freeda_core/archive.py:112`, roles in `~/.freeda/config/access.toml`, token
  surfaces still collapsing to the owner at `freeda_core/access.py:337`), names
  the gaps (plain `ws://` on `0.0.0.0:18789`, no bridge launchd job, build-time
  phone URL), and lays out proposed phases H0–H5 with a `tenancy` switch.
- Flags: none. Every phase in the plan is proposed behind a default-off flag; no
  flag was added.
- Verification: none needed for a document. Every claim in the plan was checked
  against the files named in it on 2026-11-28; line numbers drift and must be
  re-verified before use. No tests were run and no code changed this turn.
- References: `docs/HOSTED_FREEDA_PLAN.md`; overlaps Spec phase 9 / W14.

## 2026-11-28 — the IDE's chat-panel pill reads "AI Chat" (1d5a5ac)

- Status: reverted (commit `c311862`). The label was a test; the owner asked for
  it back the same day. `ide.PAGE` reads **Freeda** again and the pinning test is
  gone. Entry kept for the record rather than rewritten.
- Why: the owner asked for the header pill on the IDE's top left. It read
  "Freeda", which reads as a name badge rather than what the pill does.
- What changed: `ide.PAGE`'s `#tf` header button now reads **AI Chat** and has a
  `title` naming the ⌘L shortcut. The click target, the `nofp`/`on` state and
  the saved `freeda` ui preference are unchanged.
- Flags: none.
- Verification: `tests/test_ide_layout.py::test_the_chat_panel_pill_is_labelled_ai_chat`
  (new); full suite 2026-11-28 **1052 → 1053 passed**. The workspace embeds
  `ide.PAGE` (`workspace.py:4400`), so its restart reloads the label with the
  embedded IDE; a standalone `python ide.py` window shows it on its next launch
  (it has no in-place restart).
- References: commit `1d5a5ac`.

## 2026-11-28 — a hydrated turn keeps its order and its reply last (0112)

- Status: shipped.
- Why: incident 011. After a restart the desktop ended a finished code turn on a
  narration line ("Code verified…") instead of its report; the phone was right.
- What changed: hydration now keeps the canonical log's block order and adds only
  the blocks it lacks, anchored after the native block they followed. A native
  *continuation* (a 600 s timeout plus auto-continue) can therefore no longer
  push the first half of the turn below the recorded reply, and the canonical
  turn's final text block is never moved. `_block_key` is a shared method;
  `WorkspaceApi._merge_native_blocks` carries the rule and
  `_hydrate_conversation_page` calls it.
- Flags: none.
- Verification: `tests/test_hydrate_native_blocks.py` (6) — continuation
  segment, order preservation, pre-anchor detail, trailing detail above the
  answer, idempotence, and the page invariant. Reproduced against the live log
  before and after: the C5b turn's page item now ends with the report. Full
  suite 2026-11-28 **1046 → 1052 passed**; evals memory **41/41**, recall
  **11/11**.
- References: decision 0112, incident 011,
  `workspace.WorkspaceApi._hydrate_conversation_page`,
  `workspace.WorkspaceApi._merge_native_blocks`,
  `_OpenCodeProjectService._woven_items`.

## 2026-11-28 — a code task's sub-agent steps nest under its card (0111)

- Status: behind flag `FREEDA_CODE_NATIVE` (default 0; native code mode is the
  only producer).
- Why: spec §22 C5 / master plan W7 task 1 (C5b). A native `code_task` streamed
  its sub-agent's steps as siblings of the parent card, so the turn read as many
  unrelated tools instead of one job with its own steps.
- What changed: provenance (`parent_call_id`, `agent`, `child_session`) is now
  carried to both surfaces, only when present. `mobile_bridge._wire_event` keeps
  the three keys on `tool_start`/`tool_end`; `workspace._on_client_event` keeps
  them on the frames it emits; `live_turn._apply_ops` keeps them on tool blocks
  so an adopted or reopened turn nests too. The desktop page holds
  `nestedHosts[parent_call_id]`: a `code_task:` card owns a `.substeps`
  container, and later tool events with the same call id append there. A nested
  step (`data-subtool`) does not drive the fold line, so the parent card stays
  the turn's step and the step count does not double.
- Flags: `FREEDA_CODE_NATIVE` (default 0). With it off no event carries the
  fields, so frames and blocks are byte-identical (regression tests).
- Verification: `tests/test_code_native_c5b.py` (12) — bridge frame, live-turn
  block, desktop dispatch, page structure, and end-to-end `code_task` →
  `_wire_event`. Full suite 2026-11-28 **1034 → 1046 passed**; evals memory
  **41/41**, recall **11/11**. Live Codex/Copilot mobile parity is **UNKNOWN**
  (flag off; Copilot account out of quota).
- References: decision 0111, `mobile_bridge._wire_event`,
  `workspace.WorkspaceApi._on_client_event`, `live_turn._apply_ops`,
  `workspace.PAGE` (`toolStart`, `toolEnd`, `historyTool`, `nestedHosts`).

## 2026-11-28 — Telegram shows the live turn phase, not just "typing" (0110)

- Status: shipped.
- Why: the owner asked, from the phone, to bring the mobile app's live turn
  status to Telegram, which only showed the "… typing" chat action.
- What changed: `telegram_bridge._run_turn` now passes `emit=status.emit` to
  `run_turn`. New `_StatusMessage` sends one silent bubble and edits it through
  the same `live_turn.phase_for` labels the phone uses (`Reading a file`,
  `Running a command`, `Reasoning`, `Responding`, …), then deletes it before the
  answer. The first send waits 0.7 s so a fast turn shows nothing, edits are
  throttled to 1.3 s, and terminal phases are ignored. `_keep_typing` still
  gives immediate feedback.
- Flags: none. Telegram only; a bridge restart is enough. No app change.
- Verification: `test_telegram_bridge.py` — status bubble names the step, is
  silent, is deleted, and a terminal phase shows none (`FAILURES: none`). Full
  suite 2026-11-28 **1034 passed** (baseline 1034); evals memory **41/41**,
  recall **11/11**. A live Telegram pass is **UNKNOWN** until the bridge reloads.
- References: decision 0110, `telegram_bridge.py` (`_StatusMessage`,
  `_run_turn`), `mobile_bridge.run_turn` (`status` frames),
  `live_turn.phase_for`.

## 2026-11-28 — the owner is called "sir" in every Telegram reply (0109)

- Status: shipped. Follows 0107, which added the instruction but the model
  reported it instead of following it.
- Why: an owner screenshot showed Freeda saying "I always address you as 'sir'"
  and then greeting him as "Fred".
- What changed: both owner strings in `freeda.prompts.json` are now imperative
  and give an example — *"I address him as 'sir' in every reply (for example,
  'Yes, sir.' or 'Right away, sir.'). When I greet him or speak to him I use
  'sir', not his name."* The who-am-I statement is kept, so identity answers
  still say he is Fred, the owner. Only the `owner` entries change.
- Flags: none. Telegram only.
- Verification: `tests/test_identity_prompt.py::test_owner_is_addressed_as_sir`
  asserts the imperative and "not his name" in both the block and the note. Full
  suite 2026-11-28 **1034 passed** (baseline 1034); evals memory **41/41**,
  recall **11/11**. A live Telegram pass is **UNKNOWN** until the bridge reloads.
- References: decisions 0107, 0109, `freeda.prompts.json`,
  `mobile_bridge._principal_note`, `local_qwen_client._identity_block`.

## 2026-11-28 — Telegram tables render as a header and bullets (0108)

- Status: shipped.
- Why: the owner, from the phone, saw replies arrive on Telegram as a raw wall
  of `|` pipes and backticks instead of formatted text.
- What changed: `telegram_bridge.to_html` no longer wraps a GFM table in a
  `<pre>` code block. `_split_row` parses a row and the table becomes a bold
  header line (`a · b · c`) plus one bullet per row (`• v1 — v2 — v3`), with
  each cell run through `_inline` so its code spans, bold and links render.
  Tables inside a ```` ``` ```` fence stay verbatim; the phone's
  `assistant._to_html` (real `<table>`) is unchanged.
- Flags: none. Telegram only; behaviour for every other surface is unchanged.
- Verification: `test_telegram_bridge.py` — the table check now expects the
  header/bullet output and a new check asserts a cell's inline code renders
  (`FAILURES: none`). Full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` — my run 2026-11-28
  **1034 passed** (baseline 1034). Evals: memory **41/41**, recall **11/11**.
  A live Telegram pass is **UNKNOWN** (not run); the bridge imports the module
  at start, so it needs a restart to take effect.
- References: decision 0108, `telegram_bridge.py` (`to_html`, `_split_row`,
  `_is_table_separator`), `test_telegram_bridge.py`.

## 2026-11-28 — the owner is addressed as "sir" on Telegram (0107)

- Status: shipped.
- Why: the owner asked, from the phone, that Freeda always address him as "sir"
  when he texts through Telegram.
- What changed: both owner-only prompt strings in `freeda.prompts.json` now
  carry `I always address {name} as "sir"` — the leading `identity.blocks.owner`
  block and the end-of-prompt `identity.notes.owner` note. Only the owner
  entries change; the `family`/`partner`/`other` entries are untouched. The
  deterministic "who am I" reply is unchanged (it states who the person is, not
  how they are addressed).
- Flags: none. The owner's other surfaces (phone, desktop) pass no principal, so
  their prompts are unchanged; Telegram is the only surface that renders the
  owner strings.
- Verification: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` — my run
  2026-11-28 **1034 passed** (baseline 1033, plus the new
  `tests/test_identity_prompt.py::test_owner_is_addressed_as_sir`). A live
  Telegram pass is **UNKNOWN** (not run); the strings are bound at import, so it
  needs the bridge to reload them (restart).
- References: decision 0107, `freeda.prompts.json`, `mobile_bridge.py`
  (`_principal_note`, `PRINCIPAL_NOTES`), `local_qwen_client.py`
  (`_identity_block`, `IDENTITY_BLOCKS`).

## 2026-11-28 — the phone's orb draws no controls and does not zoom (0106)

- Status: shipped.
- Why: the background orb still showed its desktop control bar (mode dots, layer
  toggles, close) on the phone, and a pinch or double-tap zoomed the page and
  could leave the face shifted or enlarged.
- What changed: `ORB_OVERRIDE_CSS` hides the orb page's `#top` bar and makes the
  page a non-gesture surface (`touch-action: none`, no selection/callout).
  `OrbView` pins the WebView viewport (`user-scalable=no`, `maximum-scale=1`,
  re-asserted in `onLoadEnd`), swallows `gesturestart`/`gesturechange`/
  `gestureend`, multi-touch `touchmove` and `dblclick`, and sets
  `scrollEnabled={false}`, `bounces={false}`, `scalesPageToFit={false}`,
  `setBuiltInZoomControls={false}`, `setDisplayZoomControls={false}`.
- Flags: none. Mobile only; the desktop orb keeps its controls.
- Verification: `npx tsc --noEmit` exit 0 and `npx expo lint` exit 0
  (2026-11-28). Live device pass: **UNKNOWN** (not run). The orb is a WebView, so
  it takes the change on the next app/WebView load.
- References: decision 0106, `expo-freda-mobile/src/components/OrbView.tsx`,
  `expo-freda-mobile/src/lib/orbCss.ts`.

## 2026-11-28 — one explicit turn status for every surface (0105)

- Status: shipped.
- Why: on mobile a running turn showed only a limited status; it did not name
  the step in flight (a tool call with its arguments, reasoning, responding, or a
  notice), and a watched turn could disagree with the phone's own turn.
- What changed: `live_turn.phase_for` derives one explicit
  `{phase, label, detail, tool}` per journal record and `_apply_ops` stores
  `phase`/`activity` on the snapshot; `finish` and the journal fold force the end
  phase after the progress records. The bridge emits a `status` frame once per
  phase change and forwards bounded tool args/results through `_wire_event`
  instead of stripping them. The phone reads `snapshot.activity` and handles
  `status`, rendering `label · detail` (for example "Running a command ·
  pytest -q"); it falls back to deriving the label for older turns.
- Update (same day, owner request): the status bar shows the **process label
  only**; args and results stay in the fold's tool rows, not the status line.
  Follow-up verification: focused bridge/live-turn/keep-awake **51 passed**;
  `tsc --noEmit` and `expo lint` exit 0; full suite **1033 passed** (my run
  `1033 passed in 42.93s`).
- Flags: none. The change is additive to the event contract; older clients
  ignore the new frame and fields.
- Verification: focused live-turn/bridge tests **92 passed**; app `npx tsc
  --noEmit` exit 0 and `npx expo lint` exit 0 (2026-11-28). Full suite is recorded
  with 0104 below, since both landed in the same run.
- References: decision 0105, `live_turn.phase_for`, `mobile_bridge._wire_event`,
  `index.tsx` `turnActivity`/`status` handler.

## 2026-11-28 — the Mac stays awake for the bridge and Metro (0104)

- Status: shipped.
- Why: the phone could not reach the bridge, and Metro could not be reached for a
  reconnect, once the Mac went to idle sleep.
- What changed: `freeda_core/keep_awake.py` holds `caffeinate -ims -w <pid>`
  (display allowed to sleep), reuses the watcher across the bridge's `os.execv`
  restart, and is a no-op off macOS or with `FREEDA_KEEP_AWAKE=0`. The bridge
  starts it after writing its pidfile; the Expo app's `start`/`android`/`ios`/
  `web` scripts run through `scripts/start-awake.js`, which adds `caffeinate
  -ims` on macOS only.
- Flags: `FREEDA_KEEP_AWAKE` (default on; `0` disables). Off macOS the script and
  helper are unchanged no-ops.
- Verification: `tests/test_keep_awake.py` **7 passed**; focused set **92
  passed**; app typecheck and lint exit 0; full suite **1018 -> 1033 passed**
  (2026-11-28, my final run `1033 passed in 50.86s`, HEAD `e6a09cd`). Live:
  `caffeinate -i -m -s -w 35214` is a child of the bridge and `pmset` shows it
  asserting `PreventUserIdleSystemSleep`/`PreventSystemSleep` (no display
  assertion). The bridge re-execs on turn return (`restarting: True`); the
  workspace was restarted in place (pid 89963, re-initialised 16:52:51).
  Post-restart `startedAt`: **UNKNOWN** from inside the triggering turn.
- References: decision 0104, `freeda_core/keep_awake.py`,
  `expo-freda-mobile/scripts/start-awake.js`.

## 2026-11-28 — a timed-out code turn keeps its block parts on the continuation (0103)

- Status: shipped.
- Why: incident 010 follow-up — after a desktop restart the completed turn showed
  a run-on narration paragraph instead of its final answer (`IMG_0959`); the phone
  showed the correct answer for the same turn (`IMG_0958`).
- What changed: a code turn's structured blocks are mirrored on the client and
  snapshotted into the timeout resume; the OpenCode adapter restores them in order
  (a `running` tool becomes `stopped`) and opens a new part for the continuation's
  first text, so the timed-out narration no longer collapses into one unseparated
  text block. Resume state without blocks still uses the legacy joined partial.
- Flags: none.
- Verification: `tests/test_coding_agents.py` **30 passed**; full suite **1015 ->
  1018 passed** (2026-11-28, my run `1018 passed in 52.97s`); evals **41/41** and
  **11/11**. The diagnosed canonical row (`ts 1795866586`) had a 1675-character
  run-on `blocks[0]`. Live desktop/phone pass: **UNKNOWN** (not run). Commit
  `d317517`.
- Deployed 2026-11-28: mobile bridge re-exec'd in place, pid `35214`; `bridge.info`
  `startedAt` advanced `1795870322` -> `1795871008` and `uptime` read 9.8 s after
  the restart. Desktop workspace re-exec'd in place at 15:59:25, same pid
  `89963` (`~/.freeda/logs/workspace.log`), after commit `d317517`. A live UI
  pass on a new timeout-resumed turn is still UNKNOWN.
- References: incident 010, decisions 0101, 0102, 0103.

## 2026-11-28 — a stale turn's end is journalled once, not on every read (0102)

- Status: shipped.
- Why: incident 010 follow-up — `_persist_finish` appended a stale turn's `finish`
  at the journal's tail, which `_split_turns` never attaches to that turn, so
  `recover_turns` re-persisted the same end on every history read (41 copies for
  each of six abandoned turns on 2026-11-28). Those were the foreign `finish`
  records that could end a running turn.
- What changed: `live_turn.recover_turns` collects the ids that already have a
  `finish` anywhere in the journal and only persists a stale turn whose id is not
  in it, so each end is recorded once. The 0101 per-turn fold filter remains the
  guard that keeps a foreign `finish` off a running turn.
- Flags: none.
- Verification: `tests/test_live_turn_recovery.py` **13 passed** (53 across the
  three live-turn test files); full suite
  **1015 passed** (2026-11-28, my run `1015 passed in 54.13s`); evals **41/41**
  and **11/11**. Three `recover_turns` reads left a journal copy's 388 `finish`
  records unchanged. Live desktop/phone pass: **UNKNOWN** (not run). Commit
  `3da3519`.
- References: incident 010, decisions 0101 and 0102.

## 2026-11-28 — a live turn folds only its own records, and a recovered reply pairs to its prompt (0101)

- Status: shipped.
- Why: incident 010 — the phone showed a running desktop code turn as complete,
  and after a restart a recovered final reply showed under the wrong (newest)
  prompt instead of at the end of its own completed turn.
- What changed: `live_turn._fold_journal` keeps the segment's turn id and skips
  records whose `turn` names another turn (legacy records without `turn` still
  apply), so a stale-turn `finish` no longer ends a running turn or hides its
  reply. `live_turn.recover_turns` pairs each folded turn with the next unclaimed
  user row whose text contains its prompt, skipping when none matches, instead of
  aligning both lists from the end.
- Flags: none.
- Verification: `tests/test_live_turn_recovery.py` **12 passed**; full suite
  **1011 -> 1014 passed** (2026-11-28, my run `1014 passed in 55.36s`). Live
  desktop/phone pass: **UNKNOWN** (not run). Commit `2e39117`.
- References: incident 010, decision 0101.

## 2026-11-28 — the launcher fan carries the IDE and GitHub, spread wider (0100)

- Status: shipped.
- Why: owner request — the IDE and GitHub apps had no marker in the mini
  launcher's app fan, and the fan read as crowded.
- What changed: the fan's `RADIAL_APPS` (`mini_orb.PAGE`) gains `ide` and
  `github` markers with their own hue, glow and glyph. `freeda.MINI_APP_SCRIPTS`
  and `apps.APPS` gain the same two apps, so a click opens `ide.py` or
  `github.py` (and the `app` tool can open them too). The arc is spread from
  `-170°…-78°` at `radius = orb * 1.40` to `-174°…-86°` (88° span) at
  `radius = orb * 2.05`, keeping a clear ~46 px neighbour gap across the whole
  set inside the 380 px fan window.
- Flags: none. The resting orb and the fan window size (`MINI_RADIAL_SIZE`) are
  unchanged.
- Verification: the full suite passed **1008 -> 1011**; memory eval **41/41** and
  recall eval **11/11**. New tests in `tests/test_mini_orb_fan.py` pin the two
  markers, that the live markers equal the shared apps plus Ask and the orb (no
  dead button), and that the arc and radius keep a clear neighbour gap. Live
  (2026-11-28): the launcher (`freeda.py --mini`) was closed and relaunched
  (`.venv/bin/freeda wake mini`); it re-adopted the `Freeda.app` bundle at pid
  `86642`, running the three-window launcher (`wake-20261128-144810.log`). The
  fan's drawn output was not captured; its markers are covered by the tests.
- References: decision 0100, implementation plan §22.20.

---

## 2026-11-28 — a code turn can no longer outlive its UI state (0099)

- Status: shipped.
- Why: incident 009 — a code turn's process tree was not stopped when the turn
  ended, and the restart paths re-exec'd without cancelling the active turn, so
  work (including orb/window movement) could continue after the UI said it was
  finished.
- What changed: `agent.stream_opencode` runs `opencode` in its own process group
  (`start_new_session=True`) and stops the whole group in its `finally`
  (`agent._stop_process_tree`: SIGTERM, a bounded grace, then SIGKILL) instead of
  killing only the CLI child. The OpenCode adapter uses `contextlib.aclosing` and
  the IDE closes its stream explicitly, so cleanup runs before `code_backend.hold`
  releases the folder lock. `WorkspaceApi.finish_live_turns_for_restart` and
  `mobile_bridge._restart_soon` now abort the active turn at their wait cap and
  wait a bounded cleanup interval before re-exec.
- Flags: none. New tunables (all with defaults): `FREEDA_OPENCODE_STOP_GRACE`
  (3 s), `FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT` (10 s),
  `FREEDA_BRIDGE_RESTART_CLEANUP_WAIT` (10 s).
- Verification: the full suite passed **1004 -> 1008**; memory eval **41/41** and
  recall eval **11/11**. The new tests use a scripted `opencode` that leaves a
  delayed child and assert it does not survive a normal end or a Stop. No live
  occurrence was reproduced; the reported orb/window movement remains UNKNOWN as
  to which process caused it.
- References: decision 0099, incident 009, implementation plan §22.19.

---

## 2026-11-28 — recovered code turns follow the current request (0098)

- Status: shipped.
- Why: in incident 008, oversized-session recovery replayed an earlier IDE task
  alongside the owner's newer continuity request, and Freeda resumed the old
  work.
- What changed: `OpenCodeAgent.run.build_prompt()` labels replayed hand-over,
  working notes, transcript and retrieval as historical background. The latest
  user request is placed in its own final section and takes priority over that
  history.
- Flags: none.
- Verification: the full suite passed **1003 -> 1004**; memory eval **41/41**
  and recall eval **11/11**. No live model-compliance test was run.
- References: decision 0098, incident 008, implementation plan §22.18, commit
  `87b09c8`.

---

## 2026-11-28 — the IDE's pills match the panels they control (0097)

- Status: shipped.
- Why: the owner reported the IDE's Freeda chat panel staying visible whatever
  the Freeda pill said, and an empty column appearing to the right of the chat
  panel once the git pill was off.
- What changed: the four IDE panels are pinned to their own grid tracks
  (`#side` 1, `#gp` 2, `#ed` 3, `#fp` 4). Closing the git panel sets `#gp` to
  `display:none`, which used to drop it from the grid so the editor auto-placed
  into the 0px git track and the Freeda panel into the wide `1fr` track, leaving
  the `--pw` track empty. Pinning stops the shift: the git pill now only
  collapses its own column, and the Freeda pill's `--pw:0px` hides the panel.
- Flags: none.
- Verification: suite **1000 -> 1003 passed** (2026-11-28). A hidden pywebview
  probe of the real page measured git-off → editor `w=852`, chat `w=310`; Freeda
  pill off → chat `w=0` (before the fix the editor was `w=0` and the chat stayed
  `w=852` with the pill off). `tests/test_ide_layout.py` (3 tests) guards the
  pins.
- References: decision 0097, decision 0096.

---

## 2026-11-28 — the IDE remembers that the Freeda panel is closed (0096)

- Status: shipped.
- Why: the owner closed the IDE's chat panel and found it open again on the
  next load.
- What changed: the panel state is persisted instead of only toggled. Added
  `ide.Api.ui_get`/`ui_set` writing `~/.freeda/ide_ui.json`, saved on toggle and
  applied at boot; allowlisted for the embedded page in
  `WorkspaceApi._IDE_METHODS`. Needed because pywebview's `html=` window has a
  null origin, so `localStorage` raises SecurityError and the old store never
  persisted.
- Flags: none.
- Verification: suite **996 -> 1000 passed** (2026-11-28). Live probe of the
  real page: a saved `freeda=0` restored the closed panel (`nop` set, toggle
  off); toggling open wrote `freeda=1`.
- References: decision 0096.

---

## 2026-11-28 — the IDE and GitHub close buttons stop hanging (0095)

- Status: shipped.
- Why: the owner reported the standalone IDE and GitHub windows hanging on ✕,
  like the large orb before it.
- What changed: `ide.Api.close` and `github.Api.close` now schedule the destroy
  on a short `threading.Timer` instead of destroying inside the `js_api` call,
  so the call can return before the run loop stops. The IDE's terminal/chat
  cleanup still runs, inside the scheduled teardown.
- Flags: none.
- Verification: suite **994 -> 996 passed** (2026-11-28). Live probe drove the
  real page's `window.pywebview.api.close()`: pre-fix the process stayed alive
  12 s after the window closed (watchdog exit 3), post-fix exit 0, for both
  apps. `tests/test_app_close.py` (2 tests) guards the ordering.
- References: decision 0095, decision 0089 (the orb's same bug).

---

## 2026-11-28 — the GitHub app parses `gh` output defensively (0094)

- Status: shipped.
- Why: the owner reported `github.py` failing with "gh returned something
  unreadable". The shared layer was healthy on this machine (gh 2.97.0, signed
  in; every read parsed), so the failure was not reproduced.
- What changed: `gitkit.GitHub._json` now strips a leading UTF-8 BOM and
  whitespace, reads blank output as empty, and reports the parser error plus the
  first 120 bytes when output is still not JSON. No signatures or return values
  change; the IDE and GitHub app share it.
- Flags: none; `FREEDA_APP_TOOL` still gates only the `app` tool.
- Verification: suite **994 passed** (2026-11-28). `tests/test_git_apps.py`
  7/7. Live: `python github.py` started and stayed up once, then closed; the
  reads (`repo`, `repos`, `prs`, `issues`, `runs`, `pr`, `issue`, `pr_diff`)
  parsed for `OmolloTheFredrick/freeda-ai-agent` and `cli/cli`.
- References: decision 0094.

---

## 2026-11-28 — One git surface behind the IDE and the GitHub app (0093)

- Status: shipped; the `app` tool stays behind `FREEDA_APP_TOOL` (default off).
- Why: the owner added a connected IDE git panel and a real GitHub app and asked
  for the workspace patch to be applied and both to work with Freeda's code. The
  IDE page runs in the workspace iframe and can only call names the workspace
  allowlists, so a missing name would be a dead button rather than an error.
- What changed: `gitkit.py` is the one git/GitHub layer, with
  `GitApiMixin` shared by `ide.Api` and `github.Api` (status, history, branches,
  worktrees, show, diff, stage, unstage, commit, switch, fetch, AI one-shots;
  no push, pull, reset, clean or rebase). `WorkspaceApi._IDE_METHODS` now names
  every `git_*` method plus `new_file` and `set_root`, so the embedded page's
  calls reach the IDE (`workspace.py`). `apps.APPS` gains `github`, so the `app`
  tool can open, focus, close and report the GitHub window like Jira.
- Flags: `FREEDA_APP_TOOL` still gates the tool; with it off the toolset and the
  registry-driven tool listing are unchanged. The GitHub window itself is
  standalone and needs no flag.
- Verification: suite **986 -> 994 passed**. `tests/test_git_apps.py` builds a
  temp repository and checks the workspace allowlist covers every mixin method,
  every `call('…')` in both pages resolves, both apps read the same branch/oid/
  history, and `ide_call` routes and rejects by name. `tests/test_app_tool.py`
  checks the `github` registry row and that its script exists. No live desktop
  window was opened for this change (the windows need a display); the pages were
  rendered to strings and their API names resolved against the classes.
- References: decision 0093, `docs/APP_CONTROL_PLAN.md`, `README.md`,
  `workspace_ide_methods.patch`.

- Status: shipped (defect fix, no flag).
- Why: a code turn wrote its user row up front but its assistant row only on
  success, so a stopped, errored or restart-cut turn left the prompt with nothing
  under it — its reply, thoughts, tool calls and events vanished from the fold
  after a restart (incident 005: "the last turns unto where I interrupted are not
  here after restart").
- What changed: `live_turn.recover_turns` refolds a *finished* journalled turn
  the conversation log missed onto the log on read — its blocks translated to the
  log's `type` shape, the reply as `content` (falling back to the last streamed
  text block on a stop), and a `Stopped`/`Failed` event row for a turn that did
  not complete. An orphan turn is reconciled to `stopped` and that end is
  persisted first, so every reader agrees. `WorkspaceApi._recover_lost_turn`
  routes the desktop's two history reads through it and `mobile_bridge.chat_history`
  does the same for the phone, so already-lost turns are backfilled on the next
  read and new turns are kept from now on.
- Flags: none. A read-side defect fix, like 22.14–22.16; recovery is a no-op
  wherever the journal is empty, so the legacy path is unchanged.
- Verification: `pytest tests/ -q` → **986 passed** (baseline 977 on 2026-11-28,
  before the edit); `tests/test_live_turn_recovery.py` adds 9 tests. Evals: memory
  41/41 and recall 11/11.
- Reference: decision 0092; incident 005.

---

## 2026-11-28 — The app tool is offered in chat and voice (0091)

- Status: behind flag `FREEDA_APP_TOOL` (default off; enabled in the owner's
  `.env`).
- Why: registering the tool was not enough. The per-mode allowlist is the real
  gate, so with the flag on, `app` reached only the `*` modes (`work`,
  `terminal`), not `chat` where the command runs.
- What changed: add `app` to `freeda_tools.json` `modes.chat` and to
  `DEFAULT_MODE_TOOL_NAMES["chat"]` (so `voice` inherits it). Inert when the flag
  is off — the tool is not registered, so the allowlist entry matches nothing.
- Verification: a fresh-process mode matrix with the flag on shows `app` in
  `chat`, `voice`, `work`, `terminal` and not in `plan`, `research`, `review`,
  `code`, `guest`, `ambient`; with the flag off it is absent everywhere. Suite
  977 passed (2026-11-28).
- Reference: decision 0091.

---

## 2026-11-28 — One app tool opens, focuses and closes the desktop apps (0090)

- Status: behind flag `FREEDA_APP_TOOL` (default off).
- Why: the owner asked to open their Jira and be shown the most important ticket
  with its latest comment, and to open/close/interact with the app precisely —
  as a principle for all apps, starting with Jira.
- What changed: new `apps.py` is the shared registry/controller (find an app by
  script on the process table, raise a running copy, start one only when there is
  none, close by `SIGTERM`; a surface with its own window registers a presenter).
  A small file mailbox in `~/.freeda` carries commands across processes; the Jira
  widget runs a `command_loop` that consumes `focus`/`refresh`/`close` and calls
  the page's new `focusIssue(key)`. New tool `app_tools.AppTool` (`name="app"`)
  offers `list`/`open`/`focus`/`close`/`status`/`show`; Jira's `show` opens the
  widget, focuses the most important open ticket and returns a summary with
  suggested next steps (`key` picks a specific ticket).
- Flags: `FREEDA_APP_TOOL` (default off). Off: the tool is not registered, so the
  toolset is unchanged; the widget's command loop is inert (nothing sends).
- Verification: live probe opened the widget, it logged its poll loop, consumed a
  `focus` command, stayed open, and exited via a `close` command — no leftovers.
  `node --check` on the widget page JS: OK. Suite 962 -> 977 (2026-11-28).
- Reference: decision 0090.

---

## 2026-11-27 — The large orb's close button closes it (0089)

- Status: shipped.
- Why: the owner reported the large orb's ✕ caused a hang or crash.
- What changed: `freeda._close_all_soon` schedules `_close_all` with a short
  timer so the pywebview `js_api` call returns (and its completion fires) before
  the window is destroyed. Every `js_api` close path — `BarApi`, `SysApi`,
  `JiraApi`, `NewsApi`, the orb/mini/dashboard callbacks and
  `recent_work.attach` — now routes through it. `_close_all` is unchanged.
- Flags: none.
- Verification: an off-screen pywebview probe showed destroy-before-return and an
  immediate worker thread both **hang**, while a short-timer teardown exits
  rc=0. End-to-end: the live large orb exited cleanly (rc=0) after a synthetic ✕
  click. Suite 955 passed (unchanged).
- Reference: decision 0089.

---

## 2026-11-27 — The large orb is bigger (0088)

- Status: shipped.
- Why: the owner asked to increase the orb's width and height.
- What changed: `freeda.ORB_WIDTH`/`ORB_HEIGHT` 440x700 -> 560x820.
  `compute_layout` still clamps the width to the available centre column and the
  height to the screen, so smaller displays shrink it. The wider window also lets
  the 0087 fan spread further (radius 194 -> 254, visible gap 25 -> 48px).
- Flags: none.
- Verification: Quartz read the live orb window at 560x820; the fan geometry was
  recomputed from the page's own formula. Suite 955 passed (unchanged).
- Reference: decision 0088.

---

## 2026-11-27 — The orb's mode fan spreads wider (0087)

- Status: shipped.
- Why: the owner asked for more spread on the mode icons; they were clustered.
- What changed: `orb_widget.renderModeOptions` drops the extra side padding to
  the icon half-width, raises the radius factor to `baseR * 2.4`, and makes the
  fan a circle (`spreadX` 1.12 → 1.0) so every neighbour gap is even. On the
  440-wide orb window the radius grows 168 → 194 and the visible gap between
  icons 17 → 25px. The window is the cap; a wider fan needs a wider `ORB_WIDTH`.
- Flags: none.
- Verification: 955 passed (unchanged); the ported page's JS passed
  `node --check`; geometry recomputed from the page's own formula. No live orb
  pass this turn.
- Flag-off behaviour: unchanged.
- Reference: decision 0087; follows 0086.

---

## 2026-11-27 — The orb's mode fan sets a single mode (0086)

- Status: shipped.
- Why: the owner asked to port the improved orb page (`orb_widget_gemini.py`) into
  the live `orb_widget.py` and wire its radial mode fan to the running UI.
- What changed: `orb_widget.ORB_PAGE` now carries the improved design (radial mode
  fan, compact prompt bar that expands to text or voice, collapsible hints),
  replacing the old Brain/Work/Code toggle buttons; the canvas rendering is
  unchanged. A tap calls `OrbApi.set_mode` → `assistant.B.ssm`, the single-mode
  writer: base modes map onto the (brain, work, code) toggles, and the P5 modes
  research / review / voice / guest ride in `s.m['mode']` with `_carried` folded
  back by `ask`; `B.gm` reports the active mode so the fan highlights it.
  `surface._write_desktop_mode` uses the same writer.
- Flags: none.
- Verification: 942 → 955 passed (`tests/test_orb_modes.py`, 13 tests); the offline
  evals `scripts/eval_memory.py` 41/41 and `scripts/eval_recall.py` 11/11. The
  ported page's inline JS passed `node --check`. Live: the big orb was launched
  once with the project venv and its log showed `[layout] orb only (freeda wake)`
  with no traceback (pid 45790); it was then stopped. Mobile bridge restarted in
  place and verified (`startedAt` changed, PID 35214 unchanged); the workspace was
  restarted in place (log line at 23:20:32). The `freeda` **pipx** launcher is a
  separate venv without the GUI deps, so `freeda wake` cannot open an orb — that
  gap is an environment issue, not this change; see the task report.
- Flag-off behaviour: unchanged for chat / plan / work / code (the carried name is
  already in the toggle set, so those turns run identically).
- Reference: decision 0086; commit `b107832`.

---

## 2026-11-27 — Banner bundles cover Mini, main and Terminal (0085)

- Status: behind flags `FREEDA_RECENT_UPDATES` + `FREEDA_MPESA_MESSAGES`.
- Why: the owner asked that notifications cover Freeda Mini and Freeda main as
  well as Freeda Terminal.
- What changed: `recent_notices._NOTIFIER_BUNDLES` adds `Freeda Mini.app`
  (`ai.freeda.mini`, portrait) after `Freeda.app` (main) and before the Terminal
  and Workspace bundles, so every Freeda surface delivers and the two portrait
  bundles win.
- Verification: 941 → 942 passed (one new test covers a Mini-only machine).
- Flag-off behaviour: unchanged — no notices, no banner.
- Reference: decision 0085.

---

## 2026-11-27 — Banners wear Freeda's portrait (0084)

- Status: behind flags `FREEDA_RECENT_UPDATES` + `FREEDA_MPESA_MESSAGES`.
- Why: 0083 moved banners off "Script Editor", but they landed on
  `Freeda Terminal.app` and showed a terminal glyph; the owner asked for
  Freeda's portrait.
- What changed: `recent_notices._NOTIFIER_BUNDLES` now tries `Freeda.app`
  (`ai.freeda.mini`, display name "Freeda", portrait icon) before the Terminal
  and Workspace bundles. No new identity or permission: `ai.freeda.mini` was
  already registered (`auth` 7).
- Verification: 940 → 941 passed (one test pins the bundle order). Live:
  `_post_freeda_banner` returned True through `Freeda.app`, and Notification
  Center recorded the banner under `ai.freeda.mini` with `presented = 1`
  (record 20743).
- Flag-off behaviour: unchanged — no notices, no banner.
- Reference: decision 0084.

---

## 2026-11-27 — Forwarded M-PESA SMS earn live notices (0081)

- Status: behind flags `FREEDA_RECENT_UPDATES` + `FREEDA_MPESA_MESSAGES`.
- Why: M-PESA reaches the Mac two ways; R2 only bannered the phone gateway, so
  SMS arriving through iPhone Text Message Forwarding were ingested silently.
- What changed: `mpesa_messages.sync()` now returns `new_references`;
  `recent_notices.transaction_notices()` shapes a deduped banner per reference.
  `_notices_loop` syncs the Messages reader (read-only, idempotent) before the
  mail/Jira poll. Rows older than `max(1 h, 4 × interval)` are remembered but
  not announced, so a backlog stays quiet.
- Verification: 931 → 934 passed. A manual sync of 14 transactions and 12
  balances stayed silent by design (the backlog path). A live banner from a new
  forwarded SMS is UNKNOWN until one arrives.
- Reference: decision 0081.

---

## 2026-11-27 — Banners wear Freeda's name and icon; chat can call the digest (0083)

- Flag: `FREEDA_RECENT_UPDATES` (unchanged, default off).
- Why: live banners arrived under "Script Editor" with a pencil icon; the owner
  asked for Freeda's icon, and for the digest tool in chat mode.
- What changed: `recent_notices.desktop_notify` posts through the new
  `notify_helper.py` run by a Freeda bundle's interpreter (PyObjC
  `NSUserNotification`), falling back to `osascript` when no bundle or no PyObjC
  is present. `context.DEFAULT_MODE_TOOL_NAMES["chat"]` now matches the shipped
  `freeda_tools.json`, which already listed `recent_updates`.
- Verification: 934 → 940 passed (5 banner-identity tests, 1 chat-default test).
  Live: `_post_freeda_banner` returned True through `Freeda Terminal.app`, and
  the system registered `ai.freeda.terminal` (the earlier `osascript` path had
  registered `com.apple.ScriptEditor2`).
- Flag-off behaviour: unchanged — no tool, no notices, no banner.
- Reference: decision 0083.

---

## 2026-11-27 — Documented: forwarded-SMS banners need Full Disk Access (0082)

- Why: the loop looked broken while the code was correct; the bridge could not
  open `~/Library/Messages/chat.db` because its host app lacked the grant.
- What changed: documentation only. Decision 0082 records the prerequisite —
  Full Disk Access for the app hosting the bridge, then relaunch that app, since
  a bridge-only restart (`os.execv`) keeps the old decision.
- Verification: in-bridge probe flipped from `OperationalError: unable to open
  database file` to `read=ok ok=True cursor=79` after the owner granted access,
  quit and relaunched the host, and restarted the bridge. Probe removed; 934
  passed; no code change.
- Reference: decision 0082.

---

## 2026-11-27 — Live notices for new mail, Jira and M-PESA (0080)

- Status: behind flag `FREEDA_RECENT_UPDATES` (default off).
- Why: R2 of the recent-updates track — the owner asked for "all notices", i.e.
  a banner when something new arrives, not only on demand.
- What changed: new `recent_notices.py` turns new digest items into short,
  deduped notices and delivers them through injected sinks. Banking is
  event-driven: `mpesa_gateway.create_app(token, on_ingest=...)` looks up the
  new row via `mpesa_store.notice_for_reference` and calls the hook. Mail and
  Jira are polled by a bridge background loop (`_notices_loop`) every 15 min by
  default. The desktop gets a macOS banner; the same notice is pushed to phones.
  The first poll seeds silently, so enabling the flag never replays the backlog.
  Notices carry derived fields only, never raw email/SMS/news bodies.
- Flags: `FREEDA_RECENT_UPDATES` (default off) gates everything; interval
  `FREEDA_RECENT_NOTICES_SECONDS` (900), sources
  `FREEDA_RECENT_NOTICES_SOURCES` (`email,jira`), desktop banner
  `FREEDA_NOTIFY_DESKTOP` (on when the parent flag is on).
- Verification: tests `919 → 931` passed (`pytest tests/ -q`), 12 new in
  `tests/test_recent_notices.py`, including an aiohttp end-to-end gateway test
  (new transaction notifies once; the duplicate does not). Flag-off path
  unchanged. Live banner: UNKNOWN (would need a real SMS or a live inbox).
- Known gap: the phone app still drops `notice` frames outside a turn; that is
  R2.1, not claimed here.
- References: decision 0080, `docs/RECENT_UPDATES_PLAN.md`.

---

## 2026-11-27 — Recent-updates base: one digest across five sources (0079)

- Status: behind flag `FREEDA_RECENT_UPDATES` (default off).
- Why: the owner asked for a "recent updates" base tool — latest news near them,
  their Jira tickets, unread mail that needs action, the files they worked on
  lately, and recent M-PESA banking activity — with room to add more sources.
- What changed: new `recent_updates.py` (a source registry, `digest()` that
  isolates a failing source, and `render()`), `recent_updates_tool.py`
  (`action=digest/source/sources`), and `preferences.py` over a git-ignored
  `freeda.preferences.json`. The sources reuse the existing client layers
  (`news_widget`, `jira_client`+`jira_widget`, `gmail_client`,
  `recent_work_widget`, `mpesa_store`/`mpesa_balances`), and never import
  `webview` at module scope. Registered in `agent.select_tools` and enrolled in
  `chat`/`plan` (`freeda_tools.json`).
- Flags: `FREEDA_RECENT_UPDATES` (default off). Off = the tool is never
  constructed, so no mode offers it and today's behaviour is unchanged.
- Verification: tests `890 → 919` passed (`pytest tests/ -q`), 29 new in
  `tests/test_recent_updates.py` and `tests/test_preferences.py`, all with
  scripted fakes (no live calls). Flag-off regression:
  `test_agent_hides_the_tool_when_the_flag_is_off`. No live UI step.
- References: decision 0079, `docs/RECENT_UPDATES_PLAN.md`.

---

## 2026-11-27 — Three-window launcher: the prompt box gets its own window (0078)

- Status: shipped. The multi-window launcher is the default; `FREEDA_MINI_SPLIT=0`
  (or `false`/`off`/`no`) falls back to the single window.
- Why: after the two-window split (0075) the orb sat in a fixed window, but the
  launcher still jerked, and the owner found that opening and closing the prompt
  box briefly restored smoothness. Opening the box resized the same "surface"
  window the app fan uses, and the fan's markers and the card overlap on screen
  (a webview does not pass clicks through transparent pixels), so the two cannot
  share a window.
- What changed:
  - The launcher runs as three windows, each anchored bottom-right and ordered in
    only while its layer is showing: the fixed 131 px orb window (0075), an
    app-fan window that paints only `#radial-track`/`#radial-apps`, and a
    prompt-box window that paints only `#panel` (the card and quick input).
  - `mini_orb.py`: `panelwin`/`attach_panel`, `_place_panel`/`on_panel_loaded`, a
    `panel` page role (`PANEL_PAGE`), a `panel-only` body class, and `_js_fan`
    for calls that belong to the fan window when split but to the one window
    otherwise. `_js_panel` now targets the box window; `_js_all` reaches all
    three.
  - `freeda.py`: `mini_panel_window`, `mini_panel_geometry()`, and wiring for the
    fan and box windows (`attach_surface`/`attach_panel`, `events.loaded`).
  - The fan and the box are mutually exclusive in the multi-window launcher
    (`refresh_panel` retracts the fan when the box opens; `set_radial` hides the
    box when the fan opens), so their windows never overlap. The single-window
    path keeps today's "both can be up" behaviour.
  - The card-to-orb link line is not drawn in the box window (no orb is in it);
    it stays in the single-window launcher.
  - The `panel-only` window needs no clear space for the orb, so its `#panel`
    margin is reset; `mini_panel_geometry()` reproduces the card's exact
    single-window screen position.
  - Review caught a flag-off regression: `set_radial` went through `_js_surface`
    (a no-op unless split), so `FREEDA_MINI_SPLIT=0` would never open or close
    the fan. Fixed in `d7bfed9` via `_js_fan`, with a regression test.
- Flags: `FREEDA_MINI_SPLIT` (now default on; `0`/`false`/`off`/`no` opts out).
  The flag is kept, so the single-window path is one env var away and stays
  exercised by `tests/test_mini_orb_split.py`.
- Verification: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` → **885
  passed** before, **890 passed** after (2026-11-27). Live: launcher restarted
  (`freeda exit`, then `.venv/bin/freeda wake mini`); `wake-20261127-163505.log`
  shows `[layout] three-window launcher (FREEDA_MINI_SPLIT)` (pid 22905), no
  traceback. The on-screen look is the owner's check.
- References: decision 0078; follows 0075 (two-window split) and 0076 (fan
  marker); `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` Phase 5 "smoother fan"; commits
  `9d0074e`, `33541d2`, `d7bfed9`.

---

## 2026-11-27 — TokenHarbor DeepSeek paid fallback, and redacted route errors (0071)

- Status: shipped (no flag; gated by secrets metadata, see below)
- Why: when every TokenHarbor key's shared free allowance reached its cap, the
  code brain had nowhere left to go. One key can call the paid
  `deepseek-v4.1-flash-1017` route, so Freeda can bridge on that route until a
  free key reopens. The same work stops provider error text from carrying
  credential fragments into logs, state and raised errors.
- What changed:
  - `brains.py`: the free/paid model names and the 99% switch point; the
    `deepseekPaidFallback` secrets marker; `_tokenharbor_deepseek_route_choice`
    picks the least-used free key below 99%, else the one marked paid key;
    unknown readings are probed first and are not treated as exhausted.
    `chain()` pins TokenHarbor candidates to that one route and hides the
    account label when the route is active. `tokenharbor_usage_candidates()`
    probes every key's shared allowance. Readings at or above 95% and failed
    readings refresh inside the normal cache window, so a key can re-open before
    the TTL. `_live_usage_blocked` and `_recorded_quota_blocked` stop the free
    allowance from blocking a paid model; `_usage_exhausted` takes a threshold;
    `report_failure` stores a generic message for the DeepSeek route.
  - `local_qwen_client.py`: re-resolve `chain()` after the usage probe so the
    same turn follows a threshold that was just crossed. An explicit
    free-allowance rejection is reported once and the paid candidate is retried
    in the same turn. DeepSeek route error text is redacted in log lines and in
    the raised `APIError`.
  - `freeda-cli/freeda_cli_brain.py`: `freeda brain` probes every TokenHarbor key,
    not only the selected one.
  - Tests: `tests/test_tokenharbor_deepseek_fallback.py` (10 tests, fake
    credentials, no network). Documentation: decision 0071, its index line, and
    the pointer in `docs/MODEL_ROUTING_PLAN.md`.
- Flags: none. Without the `deepseekPaidFallback` marker in local secrets
  metadata the route is not enabled, and `chain()` and candidate labels behave
  exactly as before. The fallback also needs a key that can actually call the
  paid model; authorization and balance are the provider's checks.
- Verification: `pytest tests/test_tokenharbor_deepseek_fallback.py` → 10 passed;
  `pytest tests/ -q` → **885 passed** (the file was already counted in that
  total). The live check recorded in decision 0071 is one minimal request to the
  paid route (HTTP 200, 8 prompt + 1 completion tokens).
- **UNKNOWN:** a full turn on the paid route, and its ongoing spend. Only the
  single minimal request was observed; no conversation ran end to end on it.
- References: decision 0071; `docs/MODEL_ROUTING_PLAN.md`.

## 2026-11-27 — Change log and the live-UI restart rule (0077)

- Status: shipped (documentation only)
- Why: two things from the owner. First, a request for a detailed change log
  that sits beside the plans, the bug reports and the decision records. Second,
  the diagnosis of incident 007: a code turn that had already reported a 600 s
  timeout was still running, and a "Proceed" continuation started a second turn
  on the same working tree while it was live. That turn also drove the owner's
  desktop — seven launcher kill/relaunch cycles and repeated synthetic clicks —
  which is what the owner saw as the orb "starting and restarting itself".
- What changed:
  - This file, `docs/CHANGELOG.md`, and its entry conventions.
  - `AGENTS.md` §2 gains two rules: a live UI step is announced, done once, and
    the started process is stopped; a timed-out turn may still be running, so a
    continuation checks for a live run of the same conversation first.
  - `AGENTS.md` §8 states that the live desktop is not a test fixture: one
    deliberate pass, no click or relaunch loop, nothing left running.
  - `AGENTS.md` §10 points at this file; §11 makes an entry part of done.
  - `docs/INCIDENTS.md` gains incident 007, with the session timestamps and the
    command evidence.
  - Decision record `0077-changelog-and-live-ui-restarts.md`.
- Flags: none. No runtime module changed.
- Verification: `pytest tests/ -q` → **885 passed** (baseline 885, before the
  edit). No tests were added because no behaviour changed. No bridge or
  workspace restart was performed: neither process loads documentation, and a
  workspace restart would have cut the streaming turn that wrote this.
- References: decision 0077, incident 007, sessions `ses_de5bf2…` (the turn that
  outlived its timeout) and `ses_de32299…` (the continuation).

## 2026-11-27 — Fan Freeda marker and one Dock identity (0076)

- Status: shipped (no flag)
- Why: the owner asked for the mini orb and the big orb to share one Dock icon,
  and for a fan marker that wears the same Freeda face: raise the big orb when
  it is up, start it when it is not, like every other marker.
- What changed:
  - The fan gains a `Freeda` marker (last in the arc). Its click follows the same
    route as every marker: `runApp` → `Api.run_app` → `open_mini_app`.
  - `freeda.py` gains `ORB_APP`/`_orb_pids()`: a big orb is any `freeda.py` that
    is not `--mini` and not this process. `open_mini_app("orb")` raises the
    dashboard orb, raises a standalone one, or starts `freeda.py`; a second click
    raises instead of opening a second copy. `mini_app_states()` publishes its
    `open`/`front` so the marker grows like the others.
  - `_launcher_face_uri()` reads the same icon file as the Dock identity, scales
    it once (Pillow, 128 px) and injects the data URI, so the marker cannot drift
    from the Dock tile. Without an icon the marker falls back to the drawn glyph.
  - `MINI_IDENTITY` becomes `FREEDA_IDENTITY`, adopted by both the `mini` and
    `orb` wake modes, so macOS groups both processes into one Dock tile.
  - Bug found while verifying: `__FREEDA_FACE__` is substituted everywhere in the
    page template, including the guard's own literal, so the guard compared the
    icon with itself and always chose the fallback. The guard now matches by
    shape (`/^data:image\//`), which the substitution cannot rewrite.
- Verification:
  - `pytest tests/ -q` → **884 → 885 passed**. New file
    `tests/test_mini_orb_face_app.py`, including a regression that fails on the
    pre-fix sentinel. The page tests prove the substitution rewrite and the shape
    guard; they cannot prove rendered pixels.
  - Live (2026-11-27, split launcher): the marker rendered a 30 px `<img>` from
    the 128 px icon with no `__FREEDA_FACE__` left in the document; a posted click
    started one orb (`[apps] opened orb (pid 13192)`), the next click raised it
    (`[apps] raising the big orb (pid 13192)`); both processes reported `Freeda` /
  `ai.freeda.mini` / `Freeda.app` through `NSRunningApplication`.
  - **UNKNOWN:** whether the Dock actually merged the tiles — it was auto-hidden;
    the shared identity was confirmed programmatically, not photographed.
  - Known behaviour: the first click in the non-key surface window is swallowed
    as window activation (usual macOS first-mouse), so the second click acts.
- References: decision 0076; commits `cdaa6df`, `d4b90f4`, `817e91f`, docs
  `1b98ecd`.

## 2026-11-27 — Two-window launcher behind `FREEDA_MINI_SPLIT` (0075)

- Status: behind flag `FREEDA_MINI_SPLIT` (default off)
- Why: on the single-window launcher the orb still slid to the top-left and
  jerked back on open, and slid off the bottom-right on close, after decisions
  0069, 0070, 0072 and 0074. The resize itself was the cause.
- What changed:
  - The launcher can run as two native windows. The orb window is a fixed 131 px
    box that never takes a frame change. A second "surface" window carries the
    fan and the prompt box, is transparent at rest, and is ordered out when
    neither is showing.
  - One page serves three roles (`single`, `orb`, `surface`), so the orb's canvas
    and animation are the same code in both layouts.
  - Flag off, the single-window path is byte-identical: `_place_single` is the
    old `_place` body, and the diff against the pre-change commit is empty for it.
- Flags: `FREEDA_MINI_SPLIT=1` opts in; unset or `0` keeps the single window.
- Verification: `pytest tests/ -q` → **866 passed** at the decision; new file
  `tests/test_mini_orb_split.py` covers placement, ordering, and the flag-off
  guarantee. Live: posted clicks opened the fan on the surface window while the
  orb stayed in its fixed box.
- References: decision 0075; commits `439cbe1`, docs `51afa1b`, `57b5ecf`.

## 2026-11-27 — Prompt-box blanking: shipped, hung, reverted (0072 → 0074)

- Status: reverted. 0072 and 0073 are superseded by 0074.
- Why: after 0070 the owner still saw "a band that appears and disappears across
  the middle" when the fan opened and closed. 0072 tried to hide it by blanking
  the prompt box around the native frame change.
- What changed and why it was undone:
  - `99ad083` blanked the box before the frame change and revealed it after
    (`mini_orb.py`, `tests/test_mini_orb_fan.py`).
  - The launcher then froze on the first orb click: the blanking called
    `evaluate_js` from inside `_place()`'s `work()`, which runs on the main
    thread via `_on_main`. `evaluate_js` queues onto that same queue and waits
    for its result, so it waited on itself. `6a563e0` moved the blanking to the
    caller's thread and the reveal after the frame change (859 → 860 passed).
  - The fix still added JavaScript round-trips immediately before and after the
    resize, which delayed WebKit's repaint of the new viewport. The window server
    kept the rescaled old surface visible for a frame, so the 0069 jump returned:
    the orb slid to the top-left and snapped back. `afacbdc` reverted both; both
    files were byte-identical to the 0070 state and the suite returned to 857.
  - The band's real cause was the resize itself, fixed in 0075 by giving the orb
    a window that never resizes.
- Verification: reverting commit `afacbdc`; `git diff 89d48db` empty for the two
  files; `pytest tests/ -q` → 857 passed after the revert.
- References: decisions 0072, 0073, 0074; commits `99ad083`, `6a563e0`,
  `afacbdc`; live symptom in incident 007's session.

## 2026-11-27 — Stop forcing the launcher frame change; hold the fan window (0068–0070)

- Status: shipped. 0069 is superseded by 0070.
- Why: the first fan pass (0065) smoothed the markers, but the fan still jolted
  on open and close, and the orb itself jumped.
- What changed:
  - `77119be` (0068) holds the window at fan size until the markers finish
    retracting: `RADIAL_CLOSE_SECONDS = 0.24`, matched to the page's
    `.fan-closing` 240 ms timer and the panel collapse. Without the hold the
    shrink clipped the markers mid-retract.
  - `7ba4304` (0069) animated the native resize so the orb would keep its
    bottom-right corner. It made things worse: content stays pinned to the
    window's top-left for the whole animation, so the orb slid to the top-left
    and snapped back. Superseded.
  - `89d48db` (0070) applies the frame change with `RESIZE_DISPLAYS = False` and
    `RESIZE_ANIMATES = False`. `display=True` forces a paint before WebKit has
    reflowed the new viewport (top-left orb for a frame); `animate=True` pins the
    content to the top-left for the animation.
- Verification: the reasoning is recorded in the `mini_orb.py` comment block that
  now guards those two constants, and in decision 0070. The suite is green
  (`tests/test_mini_orb_fan.py`); the decision does not record a count.
- References: decisions 0068, 0069, 0070; commits `77119be`, `7ba4304`,
  `89d48db`.

## 2026-11-26 — Smoother fan, first pass (0065)

- Status: shipped
- Why: Phase 5 "smoother fan" in `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`; the
  launcher's app fan visibly janked on open and close.
- What changed: `fd97a88` reuses the fan's marker elements instead of recreating
  them on every open (so they keep their images and classes), retracts them fast
  on close, and defers the window shrink until the retract is done. The new
  `tests/test_mini_orb_fan.py` covers the marker reuse and the close timing.
- Verification: the suite was green at the commit; the decision does not record a
  count. The orb's own jump remained, which 0068–0075 then chased.
- References: decision 0065; commit `fd97a88`.

---

## Not changed yet

The changelog records what landed; these are open findings with no code change,
kept here so the next entry can close them.

- **Incident 007 — a timed-out turn kept running and a second turn ran in
  parallel (2026-11-27).** No code fix yet. The rule is in `AGENTS.md` §2/§8,
  and the decision is 0077. Proposed, not implemented: before a continuation
  starts, the backend detects a live `opencode run` for the same conversation and
  refuses or queues it; and the terminal 600 s path stops the child process
  rather than leaving it running. **UNKNOWN:** why the UI's 600 s error did not
  terminate the run — the timestamps prove it kept executing, the mechanism is
  not logged.
