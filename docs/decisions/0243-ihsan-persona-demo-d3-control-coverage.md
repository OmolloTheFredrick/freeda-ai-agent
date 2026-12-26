# 0243 — D3 control coverage stays offline and side-effect isolated

- Date: 2026-12-21
- Status: confirmed
- Source: D3 implementation and regression-test review for `IHSAN_PERSONA_DEMO_IMPLEMENTATION.md`

## Question

Can D3 prove the combined Ihsan persona demo's review, approval, refusal, access, DLP and presentation boundaries without using live services or putting approval UI on the owner's screen?

## Finding

- Existing tests use local `PrototypeContext`, `MockM365`, fake approvals, temp `FREEDA_HOME`, and the offline `SharePointAccessPrototype`; the new D3 tests use the same patterns.
- `AuthorityService.run` executes its callable only for allowed decisions; Level 3 returns refused, and Level 2 requires a matching artifact plus authorized approver (`core/freeda_core/ihsan_personas/authority.py`).
- `tests/test_ihsan_personas_controlplane.py` now verifies Level 3 sign/pay/file/ERP callables remain uncalled, changed artifacts do not inherit approvals, external reviewer gaps remain incomplete, disagreement is preserved, injection does not change routing, and CEO-only libraries deny non-CEO principals.
- `tests/test_ihsan_demo.py`, `tests/test_ihsan_home.py`, `tests/test_ihsan_demo_persona_journey.py`, `tests/test_ihsan_personas_phases.py` and `tests/test_ihsan_controlplane_upgrade.py` cover Restricted egress, fraud escalation, Home flag-off, dashboard escaping, fixture journey provenance, workbook validation and engagement-scoped access.

## Consequence

- Keep D3 entirely offline: synthetic fixtures, fake approvals, disposable state and deterministic adapters. Do not register a real approval sink, contact a mailbox/model/advisor, send externally or use the owner's screen.
- Preserve honest incomplete/pending outcomes for missing external review and human decisions. No new runtime flag or Home wiring is needed for these tests.
