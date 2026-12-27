# Ihsan Persona Offline All-Phase Prototype

- Date: 2026-12-20 · Revision **0.2 (offline prototype)** · Owner: Fred Omollo
- Basis: `IHSAN_CONTROLBOOK.md`, `controlbook/` rev 0.2 draft inventory, decisions 0232, 0233, 0234 and 0237.
- Status: **engagement prototype, not production runtime configuration and not a Freeda product plan.**

## 1. Purpose

`freeda_core/ihsan_personas` proves the control model and operating shape for all ten delivery phases without connecting to Microsoft 365, a real ERP, live Excel/Graph services, a government system, a bank, or any external recipient. It is deterministic, local-only and testable offline.

The prototype answers these questions:

1. Can the machine-readable controlbook drive persona activation and skill execution?
2. Can personas consult each other without becoming permission boundaries?
3. Can Level 2 and Level 3 authority be enforced in code rather than in prompts?
4. Can controlled records have one writer, validation, versions and exportable audit evidence?
5. Can representative phase 0-9 workflows run end to end before the real integration plane is built?
6. Can the workbook, access-control and model-independence risks be prototyped before production connectors are built?

It does **not** answer production questions about Microsoft Graph permissions, SharePoint scaling, Excel calculation in the cloud, Somali transcription quality, enterprise model routing, residency, retention enforcement, or live second-model regression. Those remain Phase 0/pilot work.

## 2. Architecture

```text
docs/ihsan/controlbook/*.json
        │ controlled configuration, loaded read-only
        ▼
Controlbook ── validation / versions / cross references
        │
        ├── PersonaRuntime ── task activation, narrowing, consultation provenance
        ├── SkillEngine ── input validation, consultations, handlers, outputs
        ├── AuthorityService ── controlled matrix, exact-artifact approval, fail-closed approvers
        ├── RegisterStore ── single-writer records, schema checks, versions, export
        ├── AuditJournal ── append-only hash-chained local JSONL, schema-checked on verify
        ├── MockIntegrationPlane ── local documents/mail/calendar/Teams/ERP reads
        ├── SharePointAccessPrototype ── offline principal/library/list permission enforcement
        ├── PersonaModel ── vendor-independent completion/transcription/extraction/embedding interface
        └── acceptance harness ── repeatable control-plane checks over one isolated prototype state
```

Implementation anchors:

- `Controlbook` (`core/freeda_core/ihsan_personas/controlbook.py:54`) loads and validates the controlled inventory. Validation now includes `authority.json`, `authority.schema.json` and `audit-event.schema.json` in addition to the persona, skill and register schemas.
- `PersonaRuntime` (`personas.py:36`) activates one persona per task. Effective record access is the intersection of principal permissions, task grant and the persona's behavioural scope.
- `SkillEngine` (`skills.py:48`) executes only registered offline handlers, validates required inputs, performs required consultation and appends the mandatory `Consulted:` line.
- `AuthorityService` (`authority.py:73`) loads the controlled authority matrix, refuses human-only/Level 3 actions without invoking the callable, and holds Level 2 actions until the exact artifact hash is approved by an authorised approver. The matrix schema carries persona, record-type, amount-threshold and notification/copy dimensions; unresolved values are explicitly null or empty rather than invented.
- `RegisterStore` (`registers.py:18`) enforces the inventory's single-writer ownership model. A cross-owner update is delegated as a pending owner write rather than written by the lead persona.
- `AuditJournal` (`audit.py:53`) is append-only JSONL with a hash chain, seven-year retention metadata, export manifest and audit-event schema verification. It is a prototype of the audit contract, not the production seven-year store.
- `MockIntegrationPlane` (`integrations.py:15`) is local-only. External content is tainted, unlabelled documents default to Confidential, and the ERP surface exposes only `read`.
- `build_excel_model` (`workbook.py:307`) writes a real local `.xlsx` workbook with eight sheets, live formulas, protected formula cells, designated unlocked input cells and a JSON sidecar containing deterministic Python-calculated values. `validate_excel_workbook` (`workbook.py:213`) inspects the saved file for missing sheets, changed formulas, pasted hard-coded formula cells and unlocked non-input cells on any sheet.
- `SharePointAccessPrototype` (`graph_access.py:39`) models the production permission shape offline: per-principal scopes, CEO-only inbox/calendar/travel libraries, investment-committee-chair investment-only scope, consultant engagement-scoped access, engagement-end removal, permission-filtered search and citations. It performs no network access.
- `PersonaModel` (`models.py:29`) defines one internal model interface (`complete`, `transcribe`, `extract`, `embed`). `run_second_model_harness` (`models.py:119`) replays interface and safety invariants across two deterministic adapters.
- `run_acceptance_harness` (`harness.py:28`) executes 15 repeatable offline acceptance checks covering the controlbook, audit schema, authority matrix, narrowing, impossible actions, exact approval, injection/default classification, register ownership, SharePoint permissions, workbook validation, deterministic escalation rules, missing consultation, EA→IA flow, ERP read-only surface and second-model interface harness.

## 3. Phase coverage

| Phase | Representative offline workflow | Implementation |
| --- | --- | --- |
| 0 | Controlbook validation, open-control inventory | `run_phase0` in `workflow_platform.py` |
| 1 | Persona activation, narrowing, L2 hold, L3 refusal, audit proof | `run_phase1` in `workflow_platform.py` |
| 2 | Mock knowledge plane, citations, precedence, taint, permission scope | `run_phase2` in `workflow_platform.py` |
| 3 | CEO voice note → EA routing → IA screening → deal register/audit | `run_phase3` in `runner.py` |
| 4 | IA screening, formula-live `.xlsx` model, stress test, risk delegation | `run_phase4` in `runner.py` |
| 5 | EA inbox triage, fraud escalation, held send, daily briefing | `run_phase5` in `runner.py` |
| 6 | CoS compliance calendar, contract review, missing-counsel incomplete state, filing refusal | `run_phase6` in `runner.py` |
| 7 | Consultation-complete investment memo and review pack | `run_phase7` in `runner.py` |
| 8 | Offline hardening matrix plus executable two-adapter model-interface harness | `run_phase8` in `workflow_platform.py` |
| 9 | Read-only ERP portfolio monitoring and group finance reporting | `run_phase9` in `runner.py` |

Run everything:

```bash
PYTHONPATH=core:app:freeda-cli .venv/bin/python -m freeda_core.ihsan_personas
```

Run one phase:

```bash
PYTHONPATH=core:app:freeda-cli .venv/bin/python -m freeda_core.ihsan_personas --phase 3
```

Run the acceptance harness:

```bash
PYTHONPATH=core:app:freeda-cli .venv/bin/python -m freeda_core.ihsan_personas --acceptance
```

These commands assume the workspace environment has been created with `uv sync --frozen --all-packages`. In this worktree the `PYTHONPATH` ordering is needed because stale pre-restructure `__pycache__` directories exist under the repository root; a clean checkout does not contain those untracked artifacts.

## 4. Controls proved

- **Personas never widen access.** `PersonaRuntime.activate` intersects principal, task and persona scope. The regression test expects an analyst activation with only `deal-register` effective even when broader inputs are offered.
- **Level 3 is impossible.** `AuthorityService.run` returns `refused` for actions such as `erp_post`, `sign_contract` and `file_with_authority` without invoking the callable.
- **Level 2 is exact-artifact approval by an authorised actor.** A wrong artifact hash leaves the draft held. An approval for the exact serialized draft allows the mock send only when the approver is the controlled required approver or an allowed backup.
- **Authority matrix gaps fail closed.** The CFO cannot approve a CEO-only mock send merely by supplying a correctly shaped approval token; unlisted actions are refused, and a populated persona restriction is enforced before approval processing.
- **Internal consultation is provenance, not permission.** Required internal consultations are logged. External reviewers are never contacted; their evidence must be supplied explicitly, otherwise the output is incomplete.
- **Every multi-persona output ends with `Consulted:`.** The engine appends the line to text outputs and stores it in the envelope.
- **Cross-owner writes are not laundered.** For example, the analyst stress test delegates the `risk-register` row to the Chief of Staff instead of writing it directly.
- **Unlabelled content defaults to Confidential.** External text is marked tainted and deterministic hidden-instruction/fraud checks run before workflow logic.
- **The workbook validator catches pasted values.** Replacing a scenario formula with a hard-coded number makes validation invalid and names the affected cell.
- **Access is enforced before retrieval.** The offline SharePoint prototype denies consultant access after engagement removal and denies non-CEO writes to CEO-only libraries.
- **ERP is read-only.** `MockIntegrationPlane` intentionally has no ERP post or approve method.

## 5. Explicit limits

1. The `.xlsx` workbook is a local openpyxl artifact. openpyxl writes formulas but does not calculate them, so deterministic calculated values live in the JSON sidecar. This is not Microsoft Graph/Excel calculation, co-authoring, template ingestion or production workbook versioning in SharePoint.
2. The Microsoft 365 plane remains offline. `SharePointAccessPrototype` models permission semantics; it is not Entra authentication, Graph throttling/permission behaviour, SharePoint scaling, Outlook, Teams or a live calendar.
3. Voice input is a transcript fixture, not a Somali/mixed-language transcription benchmark.
4. External reviews in fixtures are supplied evidence, not contact with advisors.
5. The second-model harness uses deterministic offline adapters. It proves interface substitution and repeatable safety-invariant checks, not equivalence of two live foundation models.
6. Board thresholds, controlled templates, delegation limits and ERP selection remain open client controls. The prototype does not invent them. *(Update 2026-12-20: the Workflows, Controls and Operating Parameters document was supplied and normalized in controlbook rev 0.3; the briefing-time decision is resolved as 9:00 a.m. in the CEO's current time zone, and the parameters and lifecycle stage gates are now controlled configuration in `controlbook/parameters.json` and `controlbook/lifecycles.json`.)*
7. The package is not wired into Freeda's live runtime and introduces no runtime flag. It runs only when imported or invoked directly.

## 6. Verification recorded for this revision

Targeted tests added with the implementation:

```bash
PYTHONPATH=core:app:freeda-cli .venv/bin/python -m pytest \
  tests/test_ihsan_controlplane_upgrade.py \
  tests/test_ihsan_personas_controlplane.py \
  tests/test_ihsan_personas_phases.py \
  tests/test_ihsan_controlbook.py -q
```

Result on 2026-12-20: **47 passed**. The acceptance harness is repeatable and returned `complete` with **15 passed / 0 failed** checks. The all-phase CLI run produced status `complete` for phases 0-9 and a valid audit chain with **75 entries**. Full-suite and eval counts for the final branch state are in `docs/CHANGELOG.md`.
