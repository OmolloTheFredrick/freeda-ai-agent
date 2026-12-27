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

## 2026-12-27 status note (branch feat/ihsan-master-plan)

Control-plane increments landed beyond the offline prototype baseline:

- authority.json rev 0.3.0 reconciled to the client pack (decision 0253): 32 actions,
  12 approval routes, signatories, approval-UX rules; schema extended.
- `users.json` visibility matrix (12 roles) + schema; loader reads it; regression tests
  pin the spec rules.
- `approval_routes.py`: the 12 routes as enforced state machines (ordered steps, agent vs
  human steps, exact-artifact binding, CEO self-approval ban, conditional-skip reasons).
- `escalation.py`: the 2+2+2 working-day chase rule, late-item urgency escalation,
  only-the-CEO-demotes-critical, the Workflows §8 trigger table.
- `route_binding.py` + skill-engine wiring: routed artifacts cannot escape on a single
  approval — end-to-end tested through the engine.

Verification: 169/169 ihsan-family tests pass (2026-12-27, run with `PYTHONPATH=core:.`
because the available venv editable-installs the *personas worktree* copy of freeda_core —
without it, tests exercise the wrong tree). Still prototype-grade: no live M365, no model,
no production UI. Phase-1 exit tests are now mostly covered offline except the live
second-model harness.
