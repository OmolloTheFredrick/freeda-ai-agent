# 0242 — Canonical synthetic fixture for the Ihsan persona demo

- Date: 2026-12-21
- Status: confirmed
- Source: D0 repository review for `IHSAN_PERSONA_DEMO_IMPLEMENTATION.md`

## Question

Which existing cold-storage scenario should anchor the combined Ihsan demo, given that the concept demo and offline persona prototype contain different locations, partners and investment amounts?

## Finding

- `core/freeda_core/ihsan_demo/fixtures.py::DEAL` defines the Mogadishu cold-storage facility and a USD 1.2 million proposed investment; `INBOX` mail-2 provides the partner-claim economics and diligence gaps.
- `core/freeda_core/ihsan_personas/fixtures.py::VOICE_NOTE` and `DEAL_TEXT` instead describe a Kismayo pilot for USD 250,000. `workflow_investment._deal_facts` currently recognizes Kismayo and Blue Indian Ocean Fisheries.
- The fixtures are synthetic and the two datasets must not be merged as if they describe one opportunity.

## Consequence

- Use the richer existing Ihsan demo's Mogadishu fixture as the recommended canonical dossier for D1, and keep the Kismayo fixture as separate prototype/test data unless the owner chooses otherwise.
- Label every figure as a fixture, partner claim or assumption; no missing evidence, board threshold, legal conclusion or human decision is invented.
- The owner subsequently directed D1 to proceed with the recommended Mogadishu/offline internal-rehearsal defaults. This does not authorize client-facing presentation or resolve client-owned policy and approval inputs; see `docs/ihsan/IHSAN_PERSONA_DEMO_SCENARIO.md`.
