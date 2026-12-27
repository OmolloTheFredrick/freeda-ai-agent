# 0233: Ihsan controlbook schema completeness follow-up

- Date: 2026-12-20
- Status: confirmed
- Source: recheck of the Ihsan persona-controlbook implementation task against the original plan

## Question

Did the first controlbook schemas fully represent the plan's requirement for versioned persona/skill definitions, core instructions and output templates, without inventing missing client templates?

## Finding

- The first inventory validated structurally, but the recheck found three representation gaps against the plan: skill and register rows had `schema_version` but no controlled-configuration `version`; persona rows had behavioural components but not the source-draft core instruction annex as an explicit controlled field; and outputs had types/classifications but no explicit template provenance.
- The persona schema now requires `core_instructions` and `output_templates` (`docs/ihsan/schemas/persona.schema.json` lines 15, 32, 327 and 351). The persona rows carry the annex text as `source-draft`, not as ratified CEO-approved instructions.
- The skill and register schemas now require controlled-configuration `version` fields (`docs/ihsan/schemas/skill.schema.json` lines 12 and 478; `docs/ihsan/schemas/register.schema.json` lines 10 and 190). All draft rows are version `0.2.0`.
- Every skill output now carries explicit template provenance. Outputs whose structure is described in the source are `source-described`; outputs needing unavailable controlled files are `missing-client-input`; record/event/action outputs are `not-applicable`. No template reference is invented.
- Regression coverage is in `test_persona_core_instructions_and_output_templates_are_controlled` and `test_definitions_are_versioned_and_output_templates_are_explicit` (`tests/test_ihsan_controlbook.py` lines 150 and 167).

## Consequence

- The schemas now represent the plan's versioning, core-instruction and output-template requirements explicitly while preserving the difference between source-described output structure and missing controlled template files.
- The core instruction annexes remain `source-draft`; they must be refined and ratified by the CEO before production use.
- This supplements 0232 rather than altering it.
