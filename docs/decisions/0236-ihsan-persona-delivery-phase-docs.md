# 0236: Ihsan persona delivery phase documentation

- Date: 2026-12-20
- Status: confirmed
- Source: owner-provided three-persona build plan and request to publish the phases as docs

## Question

Where should the consolidated three-persona architecture and detailed phase 0-9 delivery contract live, and how should it relate to the existing Ihsan build plan and offline prototype evidence?

## Finding

- The owner-provided plan defines one runtime with three personas, separates modes/tiers/personas/skills/sub-agents, and decomposes production delivery into phases 0-9.
- `docs/ihsan/IHSAN_BUILD_PLAN.md` already owns a higher-level repo/backlog view with its own Phase 0-4 grouping, so copying that structure into the persona phase plan would make the numbering ambiguous.
- `docs/ihsan/IHSAN_PERSONA_DELIVERY_PLAN.md` now owns the persona delivery architecture and points to `docs/ihsan/persona-phases/` for the ten detailed phase contracts.
- `docs/ihsan/persona-phases/README.md` explicitly marks the production status of each phase. The offline prototype evidence is representative only; it does not prove live Microsoft 365, production Excel, real transcription quality, external reviewer contact, a second model or a real ERP connector.
- The first three immediate tasks in the plan are already represented by the draft controlbook artifacts and decisions 0232/0233. The offline prototype implementation and its limits are recorded in decision 0234 and `IHSAN_PERSONA_PROTOTYPE.md`.

## Consequence

- Use `IHSAN_PERSONA_DELIVERY_PLAN.md` plus `persona-phases/` as the implementation contract for the three-persona production build.
- Keep production status in `docs/IMPLEMENTATION_PLAN.md` when implementation phases start; do not cite the delivery plan as evidence that production capabilities exist.
- Keep the higher-level `IHSAN_BUILD_PLAN.md` phase grouping intact. Do not renumber either document retrospectively; cross-link them instead.
