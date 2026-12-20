# Ihsan Persona Offline All-Phase Prototype

- Date: 2026-12-20 · Revision **0.1 (offline prototype)** · Owner: Fred Omollo
- Basis: `IHSAN_CONTROLBOOK.md`, `controlbook/` rev 0.2 draft inventory, decisions 0232 and 0233.
- Status: **engagement prototype, not production runtime configuration and not a Freeda product plan.**

## 1. Purpose

`freeda_core/ihsan_personas` proves the control model and operating shape for all ten delivery phases without connecting to Microsoft 365, a real ERP, a real Excel file, a government system, a bank, or any external recipient. It is deterministic, local-only and testable offline.

The prototype answers these questions:

1. Can the machine-readable controlbook drive persona activation and skill execution?
2. Can personas consult each other without becoming permission boundaries?
3. Can Level 2 and Level 3 authority be enforced in code rather than in prompts?
4. Can controlled records have one writer, validation, versions and exportable audit evidence?
5. Can representative phase 0-9 workflows run end to end before the real integration plane is built?

It does **not** answer production questions about Microsoft Graph permissions, SharePoint scaling, real workbook rendering, Somali transcription quality, enterprise model routing, residency, retention enforcement, or live second-model regression. Those remain Phase 0/pilot work.

## 2. Architecture

```text
docs/ihsan/controlbook/*.json
        │ controlled configuration, loaded read-only
        ▼
Controlbook ── validation / versions / cross references
        │
        ├── PersonaRuntime ── task activation, narrowing, consultation provenance
        ├── SkillEngine ── input validation, consultations, handlers, outputs
        ├── AuthorityService ── Level 1/2/3 decisions, exact-artifact approval
        ├── RegisterStore ── single-writer records, schema checks, versions, export
        ├── AuditJournal ── append-only hash-chained local JSONL
        └── MockIntegrationPlane ── local documents/mail/calendar/Teams/ERP reads
```

Implementation anchors:

- `Controlbook` (`core/freeda_core/ihsan_personas/controlbook.py`, class at line 47) loads and validates the controlled inventory.
- `PersonaRuntime` (`personas.py:36`) activates one persona per task. Effective record access is the intersection of principal permissions, task grant and the persona's behavioural scope.
- `SkillEngine` (`skills.py:48`) executes only registered offline handlers, validates required inputs, performs required consultation and appends the mandatory `Consulted:` line.
- `AuthorityService` (`authority.py:83`) refuses human-only/Level 3 actions without invoking the callable and holds Level 2 actions until the exact artifact hash is approved.
- `RegisterStore` (`registers.py:18`) enforces the inventory's single-writer ownership model. A cross-owner update is delegated as a pending owner write rather than written by the lead persona.
- `AuditJournal` (`audit.py:31`) is append-only JSONL with a hash chain and export manifest. It is a prototype of the audit contract, not the production seven-year store.
- `MockIntegrationPlane` (`integrations.py:15`) is local-only. External content is tainted, unlabelled documents default to Confidential, and the ERP surface exposes only `read`.
- `build_sector_model` (`workbook.py:86`) is a structured workbook prototype. It proves designated inputs, formula preservation, scenario comparison and 10/15/20/25% NPV output; it is not an Excel renderer.

## 3. Phase coverage

| Phase | Representative offline workflow | Implementation |
| --- | --- | --- |
| 0 | Controlbook validation, open-control inventory | `run_phase0` in `workflow_platform.py` |
| 1 | Persona activation, narrowing, L2 hold, L3 refusal, audit proof | `run_phase1` in `workflow_platform.py` |
| 2 | Mock knowledge plane, citations, precedence, taint, permission scope | `run_phase2` in `workflow_platform.py` |
| 3 | CEO voice note → EA routing → IA screening → deal register/audit | `run_phase3` in `runner.py` |
| 4 | IA screening, structured model, stress test, risk delegation | `run_phase4` in `runner.py` |
| 5 | EA inbox triage, fraud escalation, held send, daily briefing | `run_phase5` in `runner.py` |
| 6 | CoS compliance calendar, contract review, missing-counsel incomplete state, filing refusal | `run_phase6` in `runner.py` |
| 7 | Consultation-complete investment memo and review pack | `run_phase7` in `runner.py` |
| 8 | Offline hardening matrix: exact artifact approval, injection, audit, ERP surface, model-harness readiness | `run_phase8` in `workflow_platform.py` |
| 9 | Read-only ERP portfolio monitoring and group finance reporting | `run_phase9` in `runner.py` |

Run everything:

```bash
PYTHONPATH=core:app:. .venv/bin/python -m freeda_core.ihsan_personas
```

Run one phase:

```bash
PYTHONPATH=core:app:. .venv/bin/python -m freeda_core.ihsan_personas --phase 3
```

In this worktree there is no `.venv`; verification used the sibling repository venv explicitly. Do not treat that as a project configuration change.

## 4. Controls proved

- **Personas never widen access.** `PersonaRuntime.activate` intersects principal, task and persona scope. The regression test expects an analyst activation with only `deal-register` effective even when broader inputs are offered.
- **Level 3 is impossible.** `AuthorityService.run` returns `refused` for actions such as `erp_post`, `sign_contract` and `file_with_authority` without invoking the callable.
- **Level 2 is exact-artifact approval.** A wrong artifact hash leaves the draft held; an approval for the exact serialized draft allows the mock send.
- **Internal consultation is provenance, not permission.** Required internal consultations are logged. External reviewers are never contacted; their evidence must be supplied explicitly, otherwise the output is incomplete.
- **Every multi-persona output ends with `Consulted:`.** The engine appends the line to text outputs and stores it in the envelope.
- **Cross-owner writes are not laundered.** For example, the analyst stress test delegates the `risk-register` row to the Chief of Staff instead of writing it directly.
- **Unlabelled content defaults to Confidential.** External text is marked tainted and deterministic hidden-instruction/fraud checks run before workflow logic.
- **ERP is read-only.** `MockIntegrationPlane` intentionally has no ERP post or approve method.

## 5. Explicit limits

1. The structured workbook artifact is JSON-like model evidence, not an `.xlsx` file.
2. The Microsoft 365 plane is an in-memory mock, not Graph/Entra/SharePoint/Outlook/Teams.
3. Voice input is a transcript fixture, not a Somali/mixed-language transcription benchmark.
4. External reviews in fixtures are supplied evidence, not contact with advisors.
5. Phase 8 proves a regression harness shape only; live second-model execution remains a pilot prerequisite.
6. The missing Workflows, Controls and Operating Parameters material, board thresholds, controlled templates, briefing-time decision, delegation limits and ERP selection remain open client controls. The prototype does not invent them.
7. The package is not wired into Freeda's live runtime and introduces no runtime flag. It runs only when imported or invoked directly.

## 6. Verification recorded for this revision

Targeted tests added with the implementation:

```bash
PYTHONPATH=core:app:. /path/to/venv/bin/python -m pytest \
  tests/test_ihsan_personas_controlplane.py tests/test_ihsan_personas_phases.py -q
```

Result on 2026-12-20 at commit `7738443`: **15 passed**.

The all-phase CLI run produced status `complete` for phases 0-9 and a valid audit chain. Full-suite and eval counts for the final branch state belong in `docs/CHANGELOG.md` after the final validation run.
