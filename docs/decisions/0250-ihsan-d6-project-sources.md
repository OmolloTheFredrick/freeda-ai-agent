# 0250 — D6: load project sources as bounded, tainted evidence

- Date: 2026-12-21
- Status: confirmed
- Source: D6 implementation of the plan recorded in decision 0248

## Question

How should the offline persona journey use project background and source files without allowing path escapes, oversized or malformed files, embedded instructions or unverified claims to influence workflow authority?

## Finding

- D5 seeds `projects/<project-id>/source-manifest.json` with relative paths, SHA-256 digests, classifications and `untrusted-data` trust labels; the manifest currently names synthetic Markdown background and opportunity brief files.
- `core/freeda_core/ihsan_demo/persona_journey.py` previously passed only deal fields and synthetic email bodies into the analyst/Chief of Staff handlers.
- Existing deterministic handlers do not execute external actions; source content must remain data and must not enter audit rows or persona event metadata.

## Consequence

- Add `project_packs.load_project_sources` and `metadata`/`quoted_evidence`. The loader accepts only manifest-named UTF-8 Markdown/plain-text files under the resolved project pack, verifies project/source IDs, relative containment, symlink absence, extension/MIME allowlists, SHA-256 digests, per-file byte/character budgets and aggregate budgets, and fails closed with clear errors.
- Integrate the loader per project in `persona_journey.run`. Quote sources as untrusted evidence in analyst and Chief of Staff inputs, cite source IDs in project/event metadata, inherit the most restrictive classification/egress flag, and mark screening/governance incomplete when source loading fails. Source content stays out of audit rows, timeline metadata and `outputs.project_sources`; dashboard labels show source citations and load status.
- D6 is local-only and deterministic: no model calls, PDF/DOCX extraction, network access or external actions. D7 remains proposed.
- Verification on 2026-12-21: focused Ihsan tests **69 passed**; full suite **1,863 passed / 1 known unrelated time-sensitive workspace calendar failure**; evals **41/41** and **11/11**; Ruff, file-length check (**567 files**) and `git diff --check` passed.
