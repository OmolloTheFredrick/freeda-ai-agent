# 0246 — Make the Ihsan demo dashboard easier to scan

- Date: 2026-12-21
- Status: confirmed
- Source: owner request to make the standalone dashboard understandable to non-technical viewers

## Question

How should the dashboard retain its evidence and safety context while avoiding a dense, mechanical, all-at-once presentation?

## Finding

- `core/freeda_core/ihsan_demo/dashboard.py::render_html` creates the self-contained local page; `_registers_section` and `_project_detail` supply its project content.
- The previous renderer emitted project detail twice (through `_projects_section` and `_registers_section`) and showed all registers and audit rows inline.
- Native HTML fragment links and `<details>/<summary>` provide navigation and foldable content without scripts, external assets or a new service.

## Consequence

- Put a concise plain-language overview first, add section navigation, show project details once, and fold away supporting claims, persona steps, follow-ups and activity by default.
- Keep project facts, unverified partner claims, pending human checks, sample-data caveats and the no-external-action boundary visible or explicitly available.
- Translate common action/outcome labels for readers while preserving the locally rendered audit facts; do not add workspace/Home wiring or live integrations.
