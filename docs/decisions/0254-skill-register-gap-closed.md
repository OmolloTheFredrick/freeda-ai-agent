# 0254 — The controlbook skill inventory grows from 53 to the full 67

- Date: 2026-12-27
- Phase/track: Ihsan engagement, controlbook reconciliation
- Status: confirmed

## Question

`docs/ihsan/controlbook/skills.json` listed 53 skills while the persona design
documents define 67 (20 IA + 19 EA + 28 CoS). Which is authoritative, and what
does reconciliation require?

## Finding

The client pack is authoritative. The 53-entry inventory simply stopped early:
exactly the tail of each persona's skill list was missing (IA-18/19/20,
EA-15–19, CoS-23–28). The 14 missing skills were extracted from the persona
design documents in `docs/ihsan/client-pack/` into the schema-v1 structure with
their full step lists, triggers, outputs, approvals, consultations and
escalations.

Reconciliation surfaced four things worth recording:

1. **Naming drift in the old inventory**: the pre-existing entries EA-11/EA-12
   were named "Travel and logistics" / "Board and meeting logistics" where the
   persona document says "Travel and expenses" / "Board and committee meeting
   arrangements". Corrected to the source; noted in each entry's source_notes.
2. **Systems of record are not yet controlled for wave-2/4 surfaces.** The new
   entries reference only existing controlled registers where the spec supports
   the mapping (vetting lives in `partner-coinvestor-register` per Workflows §7:
   "partners, co-investors, suppliers, with history, vetting and checks"). The
   genuinely new surfaces (board packs, capital raising, impact, payments,
   payroll, people, procurement, declarations of interest, sharia reviews) have
   no controlled register ids yet; each affected entry carries an open question
   instead of an invented id. Adding those registers to `registers.json` is
   design work still to be done, not a mechanical extraction.
3. **Build waves for the 14 are inferred, not explicit** (`build_wave_basis:
   "inferred-from-source"`): the persona docs give phase labels only to the
   IA phase-3 skills. The wave counts are pinned in
   `tests/test_ihsan_controlbook.py::test_launch_and_wave_counts_are_stable`
   precisely so the inference is visible and frozen until the client confirms.
4. **Version semantics**: skills and personas moved to 0.3.0 (their content
   changed); registers stayed 0.2.0. The versioned-definitions test was updated
   to match, with the reason recorded in place.

## Consequence

- `skills.json` is now the complete 67-skill controlled inventory; the
  regression test `tests/test_ihsan_skill_register.py` pins the count, the
  per-persona numbering and the trigger/steps/outputs/approval minimum shape.
- Verification 2026-12-27: 238/238 ihsan tests pass; all 67 entries validate
  against `schemas/skill.schema.json` with zero errors.
- Open follow-up: design the wave-2/4 registers and add them to
  `registers.json`; confirm the inferred build waves with the client.
