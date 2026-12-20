# docs/ihsan/ — Ihsan Fund engagement (conceptual)

Our response to the Ihsan Fund AI-agent documents. **Confidential · engagement material · not a Freeda product plan.**

- `IHSAN_FUND_PROPOSAL.md` — client-facing proposal and architecture (rev 0.1, conceptual): the agent team, the enforced three-level authority model, classification, workflows, delivery phases, decisions needed.
- `IHSAN_BUILD_PLAN.md` — internal build plan and backlog mapped to real files in this repo: reuse vs. build, a Phase 0–4 backlog with files and tests, and the **model & hosting recommendation** (Claude).
- `IHSAN_DEMO_PLAN.md` — quick demo/MVP: what to build (and fake) to prove the concept and the three-level controls in about a week.
- `IHSAN_DEMO_SCRIPT.md` — the 8–10 minute presenter script (scene by scene, with contingencies).
- `IHSAN_REAL_VS_SIMULATED.md` — the one-page handout stating what is real in the demo vs simulated.
- `IHSAN_DEMO_PROGRESS.md` — build progress: gate + mock tenant + workflows + the Level 2 approval card + classification/DLP + audit view (Days 1–4), the model writer, the dashboard, the Day-5 run-through and the workspace wiring, tests, and what is next.
- `IHSAN_SCAN_CYCLE_PLAN.md` — **plan, not built**: a timed bridge loop that reads the live Gmail + Outlook inbox, scans and records new mail, and surfaces it on Home with the existing pills; the fix for "send a test email and have it scanned and evaluated".
- `IHSAN_CONTROLBOOK.md` — normalized three-persona controlbook (rev 0.2, draft): modes/tiers/personas/skills/sub-agents, authority levels, consultation, record ownership, deterministic escalations and open control inputs.
- `controlbook/` — machine-readable draft inventory: `personas.json` (3 personas), `skills.json` (53 skills) and `registers.json` (23 controlled records).
- `schemas/` — JSON Schemas for persona, skill and controlled-record definitions.

Source material (not committed here): the client-provided concept/discovery documents plus the three complete persona-design `.docx` files reviewed locally on 2026-12-20. The controlbook narrative is a normalized derivative; the machine-readable persona rows carry the source-draft core-instruction annexes because those annexes are explicit implementation inputs.

Status: **conceptual/draft**. The controlbook artifacts are normalized implementation inputs, not approved operating policy or production runtime configuration. Phase 0 and the open decisions in §14 of the proposal gate all later phases.
