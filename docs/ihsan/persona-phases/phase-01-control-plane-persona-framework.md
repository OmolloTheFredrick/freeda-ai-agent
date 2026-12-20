# Phase 1 — Control plane and persona framework

- Parent plan: `../IHSAN_PERSONA_DELIVERY_PLAN.md`
- Status: offline prototype only; production control plane not wired into live Freeda.

## Build

1. Persona registry.
2. Versioned skill registry.
3. Task-scoped persona activation.
4. Internal consultation/sub-agent mechanism.
5. Approval/authority enforcement.
6. Audit journal.
7. Access/confidentiality enforcement.
8. Taint/injection controls.
9. Escalation service.
10. Model abstraction layer.

## Exit tests

- Persona cannot exceed mode or principal permissions.
- Level 3 action is impossible.
- External action requires approval.
- Hidden instruction is ignored and reported.
- Every action is audited.
- Consultant cannot access unrelated folders.
- A second model can run the same test harness.

## Offline prototype evidence

The deterministic prototype exercises persona narrowing, exact-artifact approval, impossible human-only actions, audit-chain verification, register ownership, taint flags and consultation provenance. The live second-model harness remains open.
