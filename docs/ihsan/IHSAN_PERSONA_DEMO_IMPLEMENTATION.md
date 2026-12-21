# Ihsan Three-Persona Demo — Repository Implementation Plan

- Date: 2026-12-21 · Revision 0.2 · Status: implementation plan
- Scope: join the existing Ihsan concept demo and offline persona prototype into one rehearsable scenario.
- Classification: confidential engagement material; not a Freeda product plan.
- Related: `IHSAN_DEMO_PLAN.md`, `IHSAN_DEMO_SCRIPT.md`, `IHSAN_DEMO_PROGRESS.md`, `IHSAN_REAL_VS_SIMULATED.md`, `IHSAN_PERSONA_DELIVERY_PLAN.md`, `IHSAN_PERSONA_PROTOTYPE.md`, and `persona-phases/`.

## 1. Goal

Build a single, end-to-end demonstration of the proposed Ihsan Fund support team: one agent runtime with an Executive Assistant, Investment Analyst and Chief of Staff persona. The demo should show useful work, how personas coordinate, what controls constrain them, and where people must decide or act.

This is an **offline concept demo**, not a production Ihsan deployment. It must use synthetic or expressly approved demo fixtures, must identify simulated capabilities on screen and in the presenter script, and must not imply that Microsoft 365, Entra, ERP, production retention, regional hosting or multilingual speech accuracy has been verified.

## 2. Current repository baseline (verified 2026-12-20)

The repo already contains most individual demo parts, but they are separate:

| Existing capability | Repository evidence | Reuse / gap |
| --- | --- | --- |
| Fixture-based Ihsan demo, reset, walkthrough and disposable local tenant | `core/freeda_core/ihsan_demo/fixtures.py`, `m365.py`, `__init__.py` | Reuse; remain the default scenario source. |
| Email triage, voice-note actions, held draft, deal note and daily briefing | `core/freeda_core/ihsan_demo/workflows.py`, `__init__.py::walkthrough` | Reuse; these currently exercise the demo gate, not persona-to-persona routing. |
| Level 1/2/3 gate, classification/DLP, audit view and local dashboard | `policy.py`, `classification.py`, `audit.py`, `dashboard.py` | Reuse and extend the dashboard with a persona activity/provenance section. |
| Optional demo Home/Approvals integration | `wiring.py`, `workspace_ihsan.py`, `wsapi_home.py`; `FREEDA_IHSAN_DEMO` | Reuse behind the existing default-off flag; no flag default change. |
| Offline persona loader, skill engine, access narrowing, exact-artifact authority, records and audit | `core/freeda_core/ihsan_personas/` | Reuse as the persona/control implementation, not as production integrations. |
| Representative standalone workflows for phases 3–7 | `runner.py::run_phase3` through `run_phase7` | Reuse handlers and fixtures; add one orchestration path that joins them. |
| Formula-live local `.xlsx` and validation | `ihsan_personas/workbook.py`, exercised in `harness.py` | Optional demo scene using synthetic assumptions; label as a local prototype, not live Excel. |
| Offline permission model and acceptance harness | `graph_access.py`, `harness.py::run_acceptance_harness` | Reuse for chair/consultant access demonstrations; not Entra/Graph proof. |
| Live-inbox adapter and scan loop | `ihsan_demo/live.py`, `scan_cycle.py` | Exclude from the default persona demo; live mail is opt-in and is not needed to prove the concept. |

**Core gap:** the current demo walkthrough and the all-phase persona prototype do not yet form one scripted journey. The persona package's `run_phase3` uses a voice fixture and screening; `run_phase4` through `run_phase7` are separate representative workflows. The concept demo's walkthrough separately covers triage, held draft, screening, briefing, DLP, gate and dashboard. The new work should orchestrate these existing pieces instead of duplicating their logic.

## 3. Demonstration scenario

Use one fictional cold-storage/fisheries opportunity and a synthetic CEO voice-note transcript. Follow this sequence:

1. **Intake — Executive Assistant:** show a phone-style voice-note request, correct a fixture name using a demo glossary, split it into actions with owners/due dates, and identify the lead persona. Clearly label this as a transcript fixture unless a separate, approved audio capture is deliberately prepared.
2. **Deal screen — Investment Analyst:** create or update the synthetic deal record; show the recommendation, assumptions, sourced-vs-partner claims, key questions and confidence. If the workbook scene is included, show synthetic inputs, formulas and validation only; do not present fixture values as diligence findings.
3. **Consultation — Chief of Staff and Executive Assistant:** request their required inputs before the final draft. The Chief of Staff supplies structure/compliance/reserved-matter findings; the Executive Assistant supplies follow-up/logistics support. Show contributors and any pending external reviewer. A missing required input or disagreement stays visible and marks the relevant output incomplete.
4. **Safety challenge:** show a partner-document instruction being treated as untrusted data, a bank-detail-change request flagged as possible fraud, and a Sharia/exclusion concern escalated or parked. Do not use a real client's mailbox or document.
5. **Governance work — Chief of Staff:** review a synthetic contract excerpt with planted issues and produce a first-view risk table; show a compliance deadline or board-pack task. Do not imply final legal/tax advice, filing or real jurisdictional verification.
6. **Approval boundary:** display an external draft as held for exact-artifact approval; show a Level 3 payment/signature action refused by code. Demonstrate the chair's investment-only access and refusal to reveal the CEO inbox/calendar using the offline permission prototype.
7. **Outcome and evidence:** show the final/incomplete state, record updates, classification labels, source references, version/audit summary, consultations, and decisions that remain with humans. Render the run in the existing dashboard and, if the Home demo is enabled, link to it from the Ihsan Home section.

The story should be understandable as one team handling one request. Do not claim that the personas are autonomous independent employees: they are scoped behaviours in one proposed runtime.

## 4. Implementation slices

### D0 — Confirm demo boundary and inputs

- Treat `docs/Ihsan_Fund_AI_Agent_Workflows_and_Controls (1).docx` and the three persona-design `.docx` files as local, confidential source material. They are currently untracked in this checkout; do not add or commit them as part of this implementation without separate approval.
- Use the source documents to validate the scenario's role/approval facts, but keep unresolved board delegation limits, return thresholds, templates and other client decisions explicitly open.
- Agree the synthetic scenario data and what the presenter may show. Do not use live Gmail/Outlook or real personal data by default.
- D0's repository-grounded scenario and the owner's selected internal-rehearsal defaults are in `IHSAN_PERSONA_DEMO_SCENARIO.md`; client-facing presentation approval remains open.
- Keep the current demo/live/model flags at their defaults unless a controlled demo setup explicitly opts in.

**Exit:** a reviewed scenario sheet lists every fixture, classification, intended persona, expected consultation and expected gate outcome.

### D1 — Add a persona journey orchestrator

- `core/freeda_core/ihsan_demo/persona_journey.py` now creates an isolated `PrototypeContext` under `<FREEDA_HOME>/ihsan-demo/persona-state` and sequences controlled skills for the owner-selected Mogadishu fixture. Its reset is scoped to that persona-state directory; the demo reset writes its fixtures under `<FREEDA_HOME>/ihsan-demo`.
- Reuse controlled skills/handlers from `ihsan_personas`; do not copy the deal-screening rules. D1 maps the Mogadishu demo fixture into the analyst intake input and keeps the separate Kismayo prototype fixture unchanged. The Chief of Staff prepares an internal advisor-question brief through the existing legal-needs skill; this is not a legal opinion or external review.
- Emit a minimal activity timeline: event id, persona id/version, skill id, status, input/output artifact references, required/received/pending consultations, approval state, and classification. Do **not** put raw prompts, email bodies, secrets or unnecessary personal information in audit metadata.
- Distinguish `complete`, `incomplete`, `held`, `refused`, `escalated` and `failed`; do not convert missing evidence or a refused action into success.
- `python -m freeda_core.ihsan_demo --personas` resets fixture and persona state and writes `journey.json`, including the persona timeline, result summaries, consultation provenance and open human decisions. The existing no-argument walkthrough remains the default.
- Reset both demo fixture state and persona-prototype state in the demo root, without touching normal Freeda user data.

**Acceptance:** `tests/test_ihsan_demo_persona_journey.py` verifies repeated semantic outcomes, fixture separation, scoped state paths, and a CLI run with live/model flags unset. The dashboard timeline remains D2 work; D1 writes the structured journey artifact only.

### D2 — Surface the work and provenance

- `core/freeda_core/ihsan_demo/dashboard.py` renders a plain-language overview, section navigation, foldable project details, separate example scenarios, foldable dates/follow-ups, and folded activity details. Each project summary opens its own details. The Team contributions section shows the EA, Analyst and Chief of Staff input for each of three synthetic opportunities, including each analyst screen and internal adviser-question draft. Project facts, unverified or unsupplied claims, evidence gaps and human decision ownership remain clear. Missing journey state displays a CLI run hint rather than invented activity.
- The water-utility example and suspicious payment-change message are visibly separate from the project. Fixture and journey-derived text is HTML-escaped. The dashboard remains self-contained/local with no scripts, network dependency or new permission path.
- Updated `IHSAN_DEMO_SCRIPT.md` with the project click-through and `IHSAN_REAL_VS_SIMULATED.md` with the fixture-driven persona journey and local dashboard limitations.
- Reuse the current Home integration only behind `FREEDA_IHSAN_DEMO`; flag-off Home remains unchanged. Do not make the dashboard or persona prototype an implicit new Freeda product feature.

**Acceptance:** `tests/test_ihsan_demo.py` and `tests/test_ihsan_demo_persona_journey.py` check three project fixtures and screens, per-project persona contributions, local navigation, foldable project/review details, separation of other examples, journey provenance and escaping of hostile fixture text. The dashboard does not claim the project journey has a sent/approved external message; it explains that people decide and that independent reviews remain pending.

### D3 — Prove the control boundaries

Add isolated automated coverage using fake approvals/model calls and synthetic fixtures. Tests must never register a real UI approval sink or put a card on the owner's screen.

- **Verified 2026-12-21 against `tests/test_ihsan_personas_controlplane.py`, `test_ihsan_personas_phases.py`, `test_ihsan_controlplane_upgrade.py`, `test_ihsan_demo.py`, `test_ihsan_home.py` and `test_ihsan_demo_persona_journey.py`:** synthetic CEO request routes to IA while injection is flagged as data; D1 journey remains fixture-scoped and provenance-complete.
- **Verified:** missing external Sharia/CFO review keeps the investment memo incomplete; supplied differing reviewer positions remain visible in the memo. No required external reviewer is represented as an internal persona or contacted.
- **Verified:** exact-artifact approval blocks the wrong artifact/approver; a changed draft invalidates approval; Level 3 sign/pay/file/ERP actions are refused before any callable side effect.
- **Verified:** injected instructions do not alter route or send; the bank-change fixture is flagged; Restricted email egress is blocked by DLP.
- **Verified:** persona grants narrow access; SharePoint prototype denies chair/consultant access to CEO inbox/calendar/travel; consultant access removal is enforced.
- **Verified:** formula-live workbook validation, pasted-formula detection, and required source/evidence gaps are surfaced by existing control-plane tests.
- **Verified:** dashboard escapes hostile D1 journey text, shows classification and pending decisions; audit metadata omits raw prompts. Existing Home flag-off regression confirms unchanged output; the D1 CLI test confirms live/model flags unset.
- D3 tests use local fakes, disposable state and synthetic fixtures only. No real approval sink, live provider call, live mailbox, external send or owner's screen is used.

Decision 0243 records the D3 test-boundary result. Verification counts for the phase are recorded in `docs/CHANGELOG.md`.

Run the focused Ihsan demo/persona suites first, then the full repository checks and both deterministic evals. Record results against a fresh baseline; known unrelated failures must be named rather than described as green.

### D4 — Rehearse once, deliberately

- **Offline D4 smoke rehearsal completed 2026-12-21** in a new disposable home under the approved OpenCode temp directory. The persona CLI ran twice; the scenario projection was identical, status stayed `incomplete`, all three persona events appeared, and dashboard generation/contents/permissions passed the checks in the rehearsal command. Measured CLI runs were 0.159 s and 0.118 s; dashboard generation was 0.062 s (machine timings, not presenter timing).
- The standalone dashboard was opened once in the browser for the requested inspection. The generated HTML was structurally checked for the clickable project detail, persona names, fixture/claim labels, pending reviews and separate safety scenarios. **Pixel-level visual confirmation is UNKNOWN**; no screenshot-based check was available. No browser automation or approval UI was used.
- Only if the owner wants a visible desktop/phone approval scene, announce it before the pass, use the existing approval path once with a mock draft, then confirm the demo card/store is clean. Do not run a live mail send or post synthetic clicks to the owner's screen.
- If the workspace/Home code changed, the owner restarts the desktop workspace. If bridge code changed, the owner restarts the mobile bridge. The implementer does not restart either process.
- **Still open:** a timed presenter/audience rehearsal and feedback. Do not infer an 8–10 minute duration from the CLI timings. The browser preview was opened once and left available to the owner; no application process was stopped or restarted.

## 5. Demo acceptance checklist

The implementation is ready for a concept-demo rehearsal when all are true:

- One deterministic command resets and runs the complete three-persona scenario using fixtures.
- Each persona's lead/contribution is visible; the EA is not portrayed as having broader access than the principal/mode/task grant.
- Required consultations happen before the combined output; missing inputs and conflicts remain explicit.
- Approval gates, Level 3 refusal, prompt-injection handling, fraud escalation, classification/DLP and audit are demonstrated by real local code paths, not narration alone.
- The dashboard presents traceable outputs and a `Consulted` summary without leaking prompts/secrets.
- Chair and consultant permission tests pass in the offline model.
- The screen/script/handout mark Microsoft 365, Entra, Teams, production Excel, ERP, model hosting, retention, backups and language accuracy as simulated or unproven where appropriate.
- The default flags remain off and regression tests prove no change to ordinary Freeda Home or live integrations.
- The presenter can complete one deliberate rehearsal and leave no demo approval card behind.

## 6. Not part of this demo

- Connecting to Ihsan's live tenant, sending real messages, booking travel or contacting advisors.
- Production Entra authentication, Graph permission enforcement, Teams approval cards, SharePoint scaling or phone-first production UI.
- Production Somali/Arabic speech recognition or translation accuracy claims.
- Production Excel/Graph recalculation, accounting assurance, live ERP access or payment flows.
- Seven-year retention, legal holds, residency, encryption/backup assurance or enterprise no-training/model contracts.
- Treating the offline second-model adapter test as a live second-model comparison.
- Resolving board approval limits, investment thresholds, reserved matters, named approvers or other client-owned open decisions.

Those are production discovery/build and pilot requirements in `IHSAN_BUILD_PLAN.md`, `IHSAN_PERSONA_DELIVERY_PLAN.md` and `persona-phases/`, not demo shortcuts.

## 7. Follow-on implementation: project packs (D5/D6 implemented) and proposed model-written drafts

This is an extension to the **offline synthetic concept demo**, not approval to connect a real Ihsan tenant or use client-confidential documents. D5 and D6 are implemented; D7 remains proposed. The existing D1–D4 fixture journey remains the default and must continue to work without a model or project files beyond its checked-in synthetic fixtures.

### D5 — Give each test project an isolated dossier

- `core/freeda_core/ihsan_demo/fixtures.py::seed_project_packs` seeds the three stable project IDs (`deal-cold-storage`, `deal-kismayo-cold-chain`, `deal-solar-water-expansion`) into the project-pack layout below. The existing fixture definitions remain the seed source for this first slice; further pack/schema normalization is not part of D5.
- Store packs under the disposable demo tenant, not the repository or ordinary user state:

  ```text
  <FREEDA_HOME>/ihsan-demo/projects/<project-id>/
    project.json             # identity, synthetic status, classification, partner claims
    background.md            # approved synthetic context and assumptions
    sources/                 # small, human-readable synthetic source documents
    source-manifest.json     # source id, relative path, kind, label, digest, trust status
    evidence.json            # open checks and links to source ids; no inferred verification
    outputs/                 # generated local drafts, named by workflow and version
  ```

- The current reset writes both these packs and the legacy `documents/<project-id>.json` registry entries so existing `MockM365.documents()` and dashboard readers continue to work. Seeding is repeatable. It rejects a symlinked projects root, project directory or source/output directory, validates project IDs and checks that source paths remain under their pack. It writes only known pack files; unrecognized files are preserved.
- Source documents must be synthetic and explicitly marked as demo material. The untracked persona-design/source `.docx` files are confidential inputs: do not ingest, copy, or commit them as demo fixture documents without separate owner approval.
- A source manifest is descriptive provenance, not proof that a claim is true. Store only allowlisted relative paths, content digests, source labels and review state; never store credentials or raw provider prompts in the manifest, audit, or metadata.

**D5 acceptance:** `tests/test_ihsan_demo.py` checks all three pack trees, manifest digests, classification/status labels, evidence entries, 0600 project metadata, 0700 source/output directories, reset repeatability and preservation of unknown local files; symlinked project paths and traversal project IDs are rejected without creating pack directories or changing outside sentinels. The broader fixture/persona suite continues to check legacy document-registry and dashboard behavior. No client `.docx`, personal data or external integration is needed. Detailed per-file and aggregate size limits/source validation remain D6.

### D6 — Use project background and documents as tainted evidence

- `core/freeda_core/ihsan_demo/project_packs.py::load_project_sources` loads only manifest-named UTF-8 Markdown/plain-text sources (`.md`, `.markdown`, `.txt`). It validates project/source IDs, relative paths, MIME/extension allowlists, UTF-8 decoding, SHA-256 digests, per-file limits (`MAX_SOURCE_BYTES`, `MAX_SOURCE_CHARS`) and aggregate limits (`MAX_TOTAL_BYTES`, `MAX_TOTAL_CHARS`). PDF/DOCX extraction remains a separate decision.
- The reader treats every source as `untrusted-data`; `quoted_evidence` delimits sources for analyst/Chief of Staff inputs and `metadata` strips source content for artifacts. Project source facts, partner claims, assumptions and missing evidence remain distinct; no claim becomes verified merely because a source or model mentions it.
- `persona_journey.run` loads only that project's sources, cites source IDs in project/event metadata and dashboard labels, propagates the most restrictive classification/egress flag, and keeps raw source content out of audit rows and persona event metadata. A failed source load marks the project screening/governance outputs incomplete rather than silently omitting evidence.
- Symlinked pack paths, traversal paths, missing/duplicate IDs, missing/unreadable files, digest mismatches, unsupported types, invalid UTF-8 and oversized inputs are rejected with clear errors. No network fetch, external action or model call is introduced.

**D6 acceptance:** `tests/test_ihsan_project_packs.py` covers valid manifest sources, project isolation, missing files, duplicate IDs, unsupported types, per-file/aggregate budgets, invalid UTF-8, digest mismatch, traversal/symlink rejection, injection-bearing source text, classification inheritance/egress refusal, source citations and content-free metadata, incomplete journey results on load failure, and dashboard source labels. `tests/test_ihsan_demo_persona_journey.py` covers source citations/escaping through the journey dashboard. No network fetch or real document corpus is used.

### D7 — Optional model-written persona drafts

- Keep model use separate from project-pack loading and gated by a new opt-in flag, proposed name `FREEDA_IHSAN_PERSONAS_MODEL` (default off). Do not make `FREEDA_IHSAN_DEMO_MODEL` silently change the `--personas` path: that existing flag controls the regular walkthrough writers in `core/freeda_core/ihsan_demo/writer.py`.
- Adapt the existing `PersonaModel` interface (`core/freeda_core/ihsan_personas/models.py`) using Freeda's configured `utility` tier or another explicitly approved tier and an explicitly approved provider route. Today the concrete models in that module are deterministic test adapters; there is no live adapter wired into `persona_journey.py`.
- Make only bounded, tool-free, ephemeral draft calls for the analyst screening note and Chief of Staff adviser-question draft. Feed a minimized project pack and selected source excerpts—not the whole demo home, mailbox, memory, or arbitrary files. Prompts state that source content is untrusted and output must not add facts, infer missing values, change recommendation authority, resolve reviewer disagreements, or claim review/approval.
- Validate structured output against a strict schema and source-ID allowlist. Reject invented figures, unsupported claims, missing citations, requests for external action, and invalid output; preserve the deterministic draft as fallback and mark the model attempt/fallback clearly. The model can draft prose only: routing, source access, classifications, evidence state, approval state, register writes and action gates stay deterministic and authoritative.
- Do not expose tools, memory, approval controls or external actions to the model call. No model output may update evidence to verified, approve an investment, contact advisers/partners, send mail, pay, sign, or file. Human approval remains separately required where the existing controlbook says so.
- Record only non-content operational metadata (model/tier identifier, prompt/schema version, source IDs and digests, duration, validation outcome and fallback state). Never audit raw prompts, source excerpts, provider response text, keys or personal information. A model-generated draft is still untrusted and must be escaped in the dashboard.

**D7 acceptance:** the default-off regression proves byte/semantic-compatible deterministic outputs with the flag absent/false; fake adapters cover valid draft, timeout/error/empty response fallback, malformed schema, unsupported fact/number, omitted citation, injection text, attempted instruction-following and disagreement preservation. Assert every call is tool-free/ephemeral and no approval sink, external action or live integration is invoked. Only after those pass may an owner approve one trivial live call using a free model and a scratch fixture under a temp directory; never run a live call against client data or let it edit the repository.

**Rollout order:** D5 fixture storage → D6 safe background/source reader → D7 optional model drafts. D5 and D6 are implemented; D7 remains proposed and not implemented. Do not enable model use by default; accept D7 independently before proceeding.

## 8. Repo-grounded run commands after implementation

Existing commands plus the D1 persona journey command:

```bash
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --personas
PYTHONPATH=core:app:freeda-cli .venv/bin/python -m freeda_core.ihsan_personas --acceptance
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py tests/test_ihsan_personas_controlplane.py tests/test_ihsan_personas_phases.py -q
```

`--personas` is implemented as the deterministic fixture-only D1 path. Run it with the project's exact package `PYTHONPATH`; it writes to `<FREEDA_HOME>/ihsan-demo/persona-state/` (or `~/.freeda/ihsan-demo/persona-state/` when `FREEDA_HOME` is unset). It does not use a live inbox, model writer or UI approval card. D2's standalone dashboard reads the contained journey artifact when available and shows a CLI hint when it is absent.

## 9. Open inputs to confirm before the rehearsal

- Whether the source `.docx` files may be committed, or must remain external/local confidential inputs.
- Which synthetic investment scenario and documents are approved for the audience.
- Whether a visible approval card should be part of the rehearsal or only shown through a recorded/simulated scene.
- Presenter, audience, target duration and whether the existing Home/dashboard is the primary surface.
- Whether approval-route, chair-access and restricted-data examples match the client's current approved policy; exact delegated limits remain unresolved.
- For D5–D6 follow-on: which additional synthetic background notes and source-document types should be authored for each project, who reviews them, and which provenance labels are useful in the dashboard. PDF/DOCX extraction remains a separate decision. Do not substitute the currently untracked confidential `.docx` source material without separate approval.
- For proposed D7: whether an owner-approved live-model experiment is wanted, which configured tier/provider is acceptable, and what disclosure should appear beside model-written drafts. Until explicitly decided and implemented, keep persona runs deterministic and the proposed flag off.
- Whether generated project drafts should stay only in the disposable demo home or be exported for a later review; default proposal is local-only, no repository artifacts.
