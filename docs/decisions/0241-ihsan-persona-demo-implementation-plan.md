# 0241 — Ground the three-persona Ihsan demo in existing repo work

- Date: 2026-12-20
- Status: accepted
- Source: owner request to write the demo plan as an implementation document

## Question

Should the three-persona Ihsan demo be implemented as a new stack, or assembled from the existing Ihsan concept demo and offline persona prototype?

## Finding

- `core/freeda_core/ihsan_demo/` already provides fixture reset/walkthrough, triage, voice actions, deal screening, briefing, Level 1/2/3 gate, classification/DLP, audit, dashboard, optional workspace wiring, and opt-in live inbox/scan paths.
- `core/freeda_core/ihsan_personas/` already provides controlled persona/skill loading, offline representative workflows, narrowed access, exact-artifact approval, single-writer records, audit, workbook validation, offline SharePoint permission semantics and an acceptance harness.
- The packages are separate: the concept demo's `walkthrough()` and persona `runner.run_phase3`–`run_phase7` do not currently provide one coordinated, presenter-facing three-persona journey.
- The production Microsoft 365/Entra/ERP/model-hosting/retention/language requirements are not established by these local prototypes.

## Consequence

- Add a small fixture-only orchestrator that reuses existing persona handlers and demo controls rather than duplicating business rules.
- Preserve default-off runtime flags; default rehearsal uses synthetic local fixtures, not live mail or real client data.
- Make consultations, incomplete outputs, approvals, refusals and human-only decisions visible in the run evidence.
- Keep production integrations and unresolved client/board decisions explicitly out of scope for the demo.
