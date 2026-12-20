# 0234: Ihsan offline all-phase persona prototype

- Date: 2026-12-20
- Status: confirmed
- Source: implementation of the persona runtime, skill engine and representative phase 0-9 workflows after the repo-structure merge

## Question

Can the rev 0.2 draft Ihsan controlbook drive an offline all-phase prototype while preserving the control rules: personas never widen access, Level 3 actions are impossible, external actions need exact-artifact approval, controlled records keep one writer, and production gaps remain explicit?

## Finding

- `Controlbook` loads and validates the machine-readable inventory (`core/freeda_core/ihsan_personas/controlbook.py`, class at line 47). The validation report was valid with 3 personas, 53 skills and 23 controlled records.
- `PersonaRuntime` (`personas.py:36`) activates versioned personas per task and intersects principal permissions, task grant and persona scope. The regression test `test_persona_activation_narrows_but_never_widens_access` expects only the intersected record to remain effective.
- `SkillEngine` (`skills.py:48`) executes registered offline handlers, validates required inputs, performs required consultations, marks missing external reviewers as incomplete and appends the `Consulted:` line to text outputs.
- `AuthorityService` (`authority.py:83`) refuses Level 3/human-only actions without invoking the callable and permits a Level 2 external send only for the exact artifact hash. This is covered by `test_level_3_is_impossible_and_level_2_requires_the_exact_artifact`.
- `RegisterStore` (`registers.py:18`) enforces ownership, required fields and row versions. Cross-owner writes are delegated as pending owner writes rather than written by the lead persona; the phase 4 stress-test risk row and phase 7 decision-log row demonstrate this.
- `MockIntegrationPlane` (`integrations.py:15`) is local-only. Unlabelled external content defaults to Confidential, hidden-instruction and fraud patterns are deterministic flags, and the ERP surface exposes only `read`.
- `build_sector_model` (`workbook.py:86`) produces a structured workbook prototype with designated inputs, controlled formulas, partner/independent scenarios and NPV at 10%, 15%, 20% and 25%. It is not an Excel renderer.
- `run_phase`/`run_all` (`runner.py:238` and `runner.py:249`) cover phases 0-9. The CLI run on 2026-12-20 returned status `complete` for all ten phases and a valid audit chain.
- The targeted tests passed on 2026-12-20 at commit `7738443`: **15 passed** across `tests/test_ihsan_personas_controlplane.py` and `tests/test_ihsan_personas_phases.py`.

## Consequence

- Use `freeda_core/ihsan_personas` as the offline acceptance harness for the controlbook before building production Microsoft Graph, SharePoint, Excel, workflow scheduling and ERP connectors.
- Do not represent the prototype as production: it is not wired into Freeda's live runtime, uses local mocks, does not render `.xlsx`, does not benchmark transcription, does not contact external reviewers and does not run live second-model regression.
- The missing Workflows, Controls and Operating Parameters material, board thresholds, controlled templates, briefing-time decision, delegation limits and ERP selection remain open controls and must not be inferred from prototype fixtures.
