# 0039: Track S design doc is cited; the self-development W-phases are sourced

- Date: 2026-11-25
- Status: accepted
- Source: master plan §0.1, §0.2, §3.1 and open decision 13; commit `139887f`

## Question

The master plan draft was written before a self-development design document
existed. It recorded `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` as absent, treated
every `SD §n` citation as unbacked, and made "write one before W8+" an open
decision (#13). A design doc has now landed (commit `139887f`). Is it the
authority the W8–W13 phases were waiting for, and how do its phases relate?

## Finding

- `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` exists (`139887f`, 702 lines) and
  defines Track S, phases **S0–S8**, with per-phase acceptance (SD §17) and a
  VERIFY probe (SD §22).
- Its phases map onto the self-development W-phases: **W4↔S0, W5↔S1, W8↔S2,
  W9↔S3, W10↔S4, W11↔S5, W12↔S6, W13↔S7, W15↔S8**. W6 (agent 8b) and W7 (code
  mode C5b–C6) are not in Track S; S0/S1 assume them as prerequisites.
- The doc opens with "Builds on: Spec v2". That is the same mislabel the
  authority note records: **Spec v3** is authority (v3's own H1 also reads v2).
- The doc landed after the plan's grounding commit (`284dc4b`) as a docs-only
  change, so the recorded baselines (692 tests, `eval_memory` 41/41,
  `eval_recall` 11/11) are unaffected.

## Consequence

- The master plan now cites Track S: header, §0.1, §0.2 (new row), the §3.1
  mapping table, the W8–W13 intros, and §6. Open decision 13 is resolved.
- W8–W13 are no longer "unbacked". Before a phase starts, run its SD VERIFY
  probe and record it in `docs/decisions/`; SD §17 acceptance applies on top of
  the plan's §0.4 definition of done.