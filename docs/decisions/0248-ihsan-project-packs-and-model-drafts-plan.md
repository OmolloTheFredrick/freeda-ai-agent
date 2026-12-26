# 0248 — Plan project packs and optional model-written persona drafts

- Date: 2026-12-21
- Status: confirmed
- Source: owner request to plan project folders, background/source documents, and investigate live-model persona drafts

## Question

How should the three-project offline Ihsan demo gain realistic project context and optional model-written drafts without weakening its offline, evidence, privacy or human-authority boundaries?

## Finding

- `core/freeda_core/ihsan_demo/fixtures.py::DEALS` holds three synthetic projects; `MockM365.documents()` reads the local demo document registry.
- `core/freeda_core/ihsan_demo/persona_journey.py::run` uses deterministic handlers and inline synthetic opportunity descriptions; its root output explicitly says “offline synthetic fixture; no live model or external actions”.
- `core/freeda_core/ihsan_personas/models.py::PersonaModel` defines `complete`, `transcribe`, `extract` and `embed`; `DeterministicPersonaModel` is the available adapter and `run_second_model_harness` tests deterministic adapters. No live adapter is wired into the persona journey.
- `core/freeda_core/ihsan_demo/writer.py::model_enabled` checks `FREEDA_IHSAN_DEMO_MODEL`; `writer.draft` uses a tool-free, ephemeral `utility`-tier call for the existing walkthrough writers, not the persona journey.
- Repo baseline observed 2026-12-21 at `c455e53`: full suite **1,853 passed / 1 known unrelated workspace calendar failure**; `eval_memory` **41/41** and `eval_recall` **11/11**.

## Consequence

- Extend the existing persona demo implementation plan with D5 project-pack storage, D6 bounded/tainted document loading and provenance, and D7 separately gated model-written drafts. The plan is proposals only; no runtime behavior or flag changes in this documentation change.
- Keep synthetic project data in a disposable per-project directory under the demo tenant. Do not ingest the untracked confidential persona-design `.docx` files without separate approval.
- Preserve deterministic behavior by default. Model output may draft text only, must be validated and cite allowed source IDs, falls back safely, and cannot verify evidence or initiate external actions.
