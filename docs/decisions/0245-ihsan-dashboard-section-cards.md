# 0245 — Group standalone Ihsan dashboard sections into cards

- Date: 2026-12-21
- Status: confirmed
- Source: owner request to reduce the D2 dashboard's visual density

## Question

How should the standalone Ihsan dashboard reduce the feeling that its content is too full while preserving its current local, offline presentation?

## Finding

- `core/freeda_core/ihsan_demo/dashboard.py::render_html` composes approvals, registers and audit in one page; the registers renderer previously combined projects, project detail, scenarios, deadlines and commitments in one section.
- The owner requested that the dashboard's sections be placed into their own cards.

## Consequence

- Render approvals subsections and each project/register/scenario/audit group in distinct card containers, retaining the existing content and local fragment links.
- Do not add network calls, workspace Home wiring, live UI or approval behavior as part of this visual change.
