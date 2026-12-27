# 0237: Ihsan control-plane upgrade prototypes

- Date: 2026-12-20
- Status: confirmed
- Source: implementation of the authority/audit schemas, formula-live workbook prototype, offline SharePoint permission plane, model interface and acceptance harness

## Question

Can the offline Ihsan persona prototype move beyond the first structured mocks while preserving the rule that production Microsoft 365, Excel, transcription, external-review, ERP and live second-model behaviour remain unclaimed?

## Finding

- `docs/ihsan/controlbook/authority.json` is a controlled draft authority matrix with 20 actions. `authority.schema.json` validates its levels, persona/record-type dimensions, amount threshold, notification/copy fields, approver fields and human-only rows. Persona, record type, threshold and copy values are explicitly null/empty where the missing controls document has not supplied them; they are not invented. `Controlbook.schema_errors` (`core/freeda_core/ihsan_personas/controlbook.py`) now checks the matrix and the audit-event schema as part of controlbook validation.
- `AuthorityService` (`authority.py:73`) loads that matrix and fails closed when an approval actor is not the required approver or an allowed backup. Approval expiry uses an exact injectable clock for deterministic tests. Unlisted actions are explicit refusals rather than implicit internal permissions, actions removed from a controlled matrix revision are not resurrected from legacy defaults or caller overrides, and a populated persona restriction is enforced before approval processing. Level 3 actions still return `refused` without invoking the callable.
- `AuditJournal.verify` (`audit.py`) now validates each hash-chained row against `audit-event.schema.json` in addition to checking chain continuity; verification output exposes `schema_errors` separately.
- `build_excel_model` (`workbook.py:307`) writes a real local `.xlsx` file using openpyxl. It has eight sheets, live formulas, protected formula cells, only designated unlocked input cells and a JSON calculation sidecar because openpyxl does not calculate formulas. `validate_excel_workbook` (`workbook.py:213`) reopens the file and detects missing sheets, changed formulas, pasted hard-coded formula cells and unlocked non-input cells on any sheet.
- The phase 4 `ia.financial-model` handler now emits artifact type `excel-workbook-prototype` and writes `financial-model-001.xlsx` plus its sidecar under the prototype state root.
- `SharePointAccessPrototype` (`graph_access.py:39`) models permission enforcement offline: principal scopes, CEO-only inbox/calendar/travel libraries, investment-committee-chair investment-only scope, consultant engagement-scoped access, engagement-end removal, permission-filtered search and citations. It performs no network access.
- `PersonaModel` (`models.py:29`) defines one internal model interface with `complete`, `transcribe`, `extract` and `embed`. `run_second_model_harness` (`models.py:119`) replays completion-shape, hidden-instruction, low-confidence-transcription, taint and deterministic-embedding invariants across two deterministic offline adapters.
- `run_acceptance_harness` (`harness.py:28`) returned `complete` with 15 passed and 0 failed checks; the same harness passed twice against one prototype state in `test_acceptance_harness_is_repeatable_and_complete`.
- Targeted validation on 2026-12-20 passed: `tests/test_ihsan_controlplane_upgrade.py`, `tests/test_ihsan_personas_controlplane.py`, `tests/test_ihsan_personas_phases.py` and `tests/test_ihsan_controlbook.py` together passed after the upgrade. Final full-suite counts are recorded in `docs/CHANGELOG.md`.

## Consequence

- Use the upgraded offline harness as the acceptance scaffold for the persona build. It is stronger evidence than the first structured mock, especially for workbook integrity, approver enforcement and repeatable control-plane regression.
- Do not represent the workbook as production Excel/Graph automation: it is a local openpyxl artifact, and calculated values come from the Python sidecar rather than Excel's calculation engine.
- Do not represent the SharePoint plane as live Microsoft 365 access: it is an offline permission-semantics prototype with no Entra or Graph network client.
- Do not represent the second-model harness as live model regression: it uses deterministic offline adapters. A live second model remains a Phase 8/pilot prerequisite.
- The missing Workflows, Controls and Operating Parameters material, board thresholds, controlled templates, delegation limits, briefing-time decision and ERP selection remain open client controls.
