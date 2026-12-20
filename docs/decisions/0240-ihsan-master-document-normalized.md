# 0240 — The missing Ihsan master document was supplied and normalized into controlbook rev 0.3

- Question: can the supplied "Ihsan Fund AI Agent: Workflows, Controls and Operating
  Parameters" document be incorporated into the persona controlbook, and how?
- Date: 2026-12-20
- Phase/track: Ihsan engagement controlbook (rev 0.2 → 0.3)
- Status: confirmed

## Finding

The document the controlbook rev 0.2 flagged as its first open control input ("the
missing Workflows, Controls and Operating Parameters document") was supplied on
2026-12-20. Nothing in it contradicts the rev 0.2 normalization — the authority levels,
escalation triggers, classification tiers and taint rules match — which confirms the
earlier normalization was faithful. It resolves or narrows several open inputs and adds
material the controlbook did not have:

1. **Resolved:** briefing time (9:00 a.m., CEO's current time zone); the users-and-access
   table; approval routes; operating schedules; the interim bank-signing arrangement
   (CEO plus a board member, the Adeso CFO explicitly not a signatory).
2. **New controlled configuration:** the CEO-set parameter table (its section 17 requires
   settings-level changes without code changes) is now `controlbook/parameters.json`;
   the investment-lifecycle (10 stages) and company-establishment (14 stages) stage gates
   with per-stage entry criteria are now `controlbook/lifecycles.json`, both schema-validated
   and cross-checked in the loader (`Controlbook.schema_errors`/`reference_errors`).
3. **New rules:** level 2-to-1 movement after one month of reliable use (level 3 immovable);
   quality standards (assumptions sheets, confidence levels, arithmetic self-check,
   document naming); testing/trial definitions and the 30/60/90-day success measures.
4. **Still open:** exact board-delegated backup approval actions/limits, board investment
   and return thresholds, ERP selection, templates, travel preferences.

Verification: acceptance harness **17 passed / 0 failed** (was 15; new checks
`parameters_valid` and `lifecycle_definitions_valid`); targeted ihsan tests **150 passed**;
`ruff` clean on touched files; `scripts/check_file_length.py` clean. The loader treats a
missing parameters/lifecycles artifact or a non-sequential stage numbering as a control-plane
error, so the inventory cannot silently drift.

## Consequence for the plan

- `IHSAN_CONTROLBOOK.md` is now revision 0.3; its §11 open-inputs list is pruned to what
  genuinely remains. The delivery plan, prototype document and phase-00 file carry dated
  annotations pointing here rather than rewrites.
- The personas' privacy rule was kept: the sharia lead is recorded by role only, although
  the source document names the person.
- Parameters marked `editable_by: board` are outside the CEO settings authority; the agent
  itself can never edit any of this configuration (no self-escalation).
