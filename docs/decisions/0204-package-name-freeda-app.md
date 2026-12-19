# 0204 — The installable package is `freeda_app`, not `freeda`

- **Date:** 2026-12-19
- **Track:** repo robustness (PYTHON_ROBUSTNESS_PLAN R4)
- **Status:** confirmed

## Question

The robustness plan's target tree names the new installable package `freeda/`.
Can it share the repository root with the `freeda.py` desktop launcher?

## Finding

No. A regular package directory shadows a same-named module in the same
directory: once `freeda/__init__.py` exists, `import freeda` resolves to the
package, and every consumer of the launcher module breaks at collection time.
Observed directly: `tests/test_orb_close.py` failed with
`AttributeError: module 'freeda' has no attribute 'BarApi'` because
`import freeda` returned the two-file migration package instead of the 2,970-line
launcher. The launcher cannot be renamed — the owner's commands
(`python freeda.py`) and `freeda-cli`'s wake commands invoke it by path, and the
root-AGENTS rule is that owner-facing entry points keep working.

## Consequence

The package is `freeda_app/` (migrated families live under
`freeda_app/integrations/`). The plan's target tree is annotated. An end-state
alternative — moving the launcher's contents into `freeda_app/desktop/` and
making root `freeda.py` a thin launcher — stays open for R4 slice work; either
way the package name does not change.

## Evidence

- pytest collection error quoted above, run on 2026-12-19 with the project venv.
- Import shadowing is standard CPython behaviour: regular packages win over
  same-named modules in the same path entry.
