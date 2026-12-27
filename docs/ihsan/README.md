# docs/ihsan/ — Ihsan Fund engagement (conceptual)

Our response to the Ihsan Fund AI-agent documents. **Confidential · engagement material · not a Freeda product plan.**

- `IHSAN_FUND_PROPOSAL.md` — client-facing proposal and architecture (rev 0.1, conceptual): the agent team, the enforced three-level authority model, classification, workflows, delivery phases, decisions needed.
- `IHSAN_BUILD_PLAN.md` — internal build plan and backlog mapped to real files in this repo: reuse vs. build, a Phase 0–4 backlog with files and tests, and the **model & hosting recommendation** (Claude).
- `IHSAN_DEMO_PLAN.md` — quick demo/MVP: what to build (and fake) to prove the concept and the three-level controls in about a week.
- `IHSAN_PERSONA_DEMO_IMPLEMENTATION.md` — repo-grounded plan to combine the existing concept demo and offline persona prototype into one fixture-driven, three-persona journey, with scope boundaries, implementation slices and acceptance checks; D5 project-pack storage and D6 bounded source-document loading are implemented, while D7 separately gated model-written drafts remain proposed.
- `IHSAN_PERSONA_DEMO_SCENARIO.md` — D0 scenario sheet: owner-selected Mogadishu synthetic dossier and offline internal-rehearsal defaults; client-facing approval and policy inputs remain open.
- `IHSAN_DEMO_SCRIPT.md` — the 8–10 minute presenter script (scene by scene, with contingencies).
- `IHSAN_REAL_VS_SIMULATED.md` — the one-page handout stating what is real in the demo vs simulated.
- `IHSAN_DEMO_PROGRESS.md` — build progress: gate + mock tenant + workflows + the Level 2 approval card + classification/DLP + audit view (Days 1–4), the model writer, the dashboard, the Day-5 run-through and the workspace wiring, tests, and what is next.
- `IHSAN_SCAN_CYCLE_PLAN.md` — timed live-inbox scan-cycle plan and status: slices A-C plus the optional reminder shipped behind their flags; the remaining verification/pilot work is tracked there and in `IHSAN_DEMO_PROGRESS.md`.
- `IHSAN_CONTROLBOOK.md` — normalized three-persona controlbook (rev 0.2, draft): modes/tiers/personas/skills/sub-agents, authority levels, consultation, record ownership, deterministic escalations and open control inputs.
- `controlbook/` — machine-readable draft inventory: `personas.json` (3 personas), `skills.json` (53 skills), `registers.json` (23 controlled records) and `authority.json` (draft authority matrix).
- `schemas/` — JSON Schemas for persona, skill, controlled-record, authority-matrix and audit-event definitions.
- `IHSAN_PERSONA_PROTOTYPE.md` — offline all-phase prototype architecture and phase coverage for `freeda_core/ihsan_personas`: persona runtime, skill engine, authority/audit/register controls, offline SharePoint permission semantics, formula-live `.xlsx` prototype, model-interface harness and explicit production limits.
- `IHSAN_PERSONA_DELIVERY_PLAN.md` — consolidated three-persona production delivery architecture: one runtime, controlled persona configuration, shared control/data planes, first-release order and critical risks.
- `IHSAN_MASTER_WORKING_PLAN.md` — **the granular working plan**: full extraction of the client pack (15 workstreams, ~90 checkable tasks, each citing its spec section), the design-system contract, delivery sequencing against the 30/60/90-day success measures, coverage map against our existing docs, the open-decisions register and the UNKNOWN list.
- `client-pack/` — the five client Word documents converted to Markdown, plus `SKILL_REGISTER.md` (all 67 persona skills indexed) and `designs/` (OCR of the 12 image-only design PDFs, 129 pages) (`developer-build-list.md` is the specification of record; where older docs disagree, it wins). The 12 design PDFs in `product/` are image-only and must be read visually per surface.
- `persona-phases/` — detailed phase 0-9 implementation contracts, with production status kept distinct from offline prototype evidence.

Source material: the full client pack now lives in `client-pack/` (converted from the `.docx` files in `product/` on 2026-12-27); the 12 design PDFs remain in `product/` as image-only exports. The controlbook narrative is a normalized derivative; the machine-readable persona rows carry the source-draft core-instruction annexes because those annexes are explicit implementation inputs. The Scope of Work is referenced by the pack but missing from it — see the UNKNOWN list in `IHSAN_MASTER_WORKING_PLAN.md` §8.

Status: **conceptual/draft plus an offline prototype**. The controlbook artifacts are normalized implementation inputs, not approved operating policy or production runtime configuration. `freeda_core/ihsan_personas` is a local deterministic prototype only; Phase 0 and the open decisions in §14 of the proposal still gate production phases.
