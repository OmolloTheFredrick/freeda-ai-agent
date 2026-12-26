# 0247 — Extend the offline Ihsan demo to three projects

- Date: 2026-12-21
- Status: confirmed
- Source: owner request to add two test projects and show broader persona contributions

## Question

How should the offline Ihsan persona demo expand beyond its original Mogadishu cold-storage project while keeping the walkthrough useful and honest?

## Finding

- `core/freeda_core/ihsan_demo/fixtures.py::DEAL` held the only project dossier; `MockM365.documents()` already reads every JSON document under the demo tenant's `documents/` folder.
- `core/freeda_core/ihsan_demo/persona_journey.py::run` executed one analyst screen and one Chief of Staff review; the dashboard reads the journey artifact through `dashboard._persona_journey`.
- `tests/test_ihsan_demo_persona_journey.py` previously asserted one project and three total persona events.
- Repo baseline on 2026-12-21 at `39e53d5`: full suite **1,853 passed / 1 unrelated time-sensitive workspace calendar failure**; `eval_memory` **41/41**, `eval_recall` **11/11**.

## Consequence

- Keep Mogadishu as the original project and add synthetic Kismayo cold-chain and Baidoa solar-water opportunities. Do not invent economics for the two new opportunities; represent missing claims as not supplied.
- Run an Analyst screen and Chief of Staff governance/adviser-question review separately for all three, with Executive Assistant routing and internal follow-ups. Keep approvals unrequested, external contacts absent and human decision ownership explicit.
- Render all three projects and per-project contributions in the local dashboard; retain a primary `project` field in the journey artifact for existing Mogadishu readers while adding a `projects` list.
- No live integrations, external actions, workspace wiring or flag defaults change.
- Verification on 2026-12-21: focused Ihsan tests **59 passed**; full suite **1,853 passed / same 1 unrelated workspace calendar failure**; evals **41/41** and **11/11**; Ruff, file-length check and `git diff --check` passed. Generated standalone HTML was regenerated and opened; renderer has no script or network dependency.
