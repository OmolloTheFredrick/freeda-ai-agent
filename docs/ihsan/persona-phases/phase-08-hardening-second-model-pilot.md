# Phase 8 — Hardening, second model and pilot

- Parent plan: `../IHSAN_PERSONA_DELIVERY_PLAN.md`
- Status: offline acceptance matrix only; no live pilot.

## Before live use

1. Run every persona acceptance test end to end.
2. Rerun on a second model.
3. Run permission and isolation tests as every principal type.
4. Run prompt-injection/fraud red-team tests.
5. Verify audit retention/export.
6. Test mobile/voice workflows.
7. Test failure recovery and partial outputs.
8. Run the agent in shadow mode alongside the CEO for two weeks.

## Measure

- Missed urgent items.
- False urgent alerts.
- Correction rate on drafts.
- Model arithmetic/citation errors.
- Approval latency.
- Routing accuracy.
- Consultation completeness.
- Transcription accuracy.
- Number of unsafe suggestions blocked.

Go live only after the CEO accepts the shadow-run results.

## Offline prototype evidence

The offline harness checks the control acceptance matrix, including impossible human-only actions, exact-artifact approval, audit-chain validity and prompt-injection detection. It does not perform live second-model regression, mobile/voice measurement or a two-week pilot.
