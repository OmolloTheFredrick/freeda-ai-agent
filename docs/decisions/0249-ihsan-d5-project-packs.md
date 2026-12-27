# 0249 — D5: seed isolated Ihsan project dossier packs

- Date: 2026-12-21
- Status: confirmed
- Source: D5 implementation of the plan recorded in decision 0248

## Question

How should the offline three-project demo seed project-specific folders without breaking existing dashboard/document readers or touching unrelated local files?

## Finding

- `core/freeda_core/ihsan_demo/fixtures.py::reset` previously wrote only the flat `documents/<project-id>.json` registry.
- `MockM365.documents()` and the dashboard read that legacy registry; changing it without a compatibility path would break existing readers.
- `freeda_core/paths.py::write_private` and `ensure_private_dir` provide atomic 0600 files and 0700 directories under the demo tenant.

## Consequence

- Add `fixtures.seed_project_packs(root, deals)` and call it from `reset()`. It seeds `projects/<project-id>/` with `project.json`, `background.md`, a synthetic opportunity brief, `source-manifest.json` (SHA-256 and unverified/trust labels), `evidence.json` (explicit supplied-unverified baseline plus not-supplied gaps), and `outputs/`.
- Keep seeding the legacy `documents/<project-id>.json` entries for compatibility. Preserve unrecognized files inside project packs on reset.
- Validate simple lowercase project IDs and reject symlinked projects roots, project directories, or source/output directories; verify source paths remain inside their project pack.
- D5 is storage/provenance only. It does not add a document reader (D6) or model calls (D7), and it does not ingest the untracked confidential `.docx` source files.
- Verification on 2026-12-21: focused Ihsan tests **62 passed**; full suite **1,856 passed / 1 known unrelated time-sensitive workspace calendar failure**; evals **41/41** and **11/11**; Ruff, file-length check (**565 files**) and `git diff --check` passed.
