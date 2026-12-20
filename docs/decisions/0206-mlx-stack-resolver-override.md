# 0206 — The mlx layer needs a resolver override; upstream metadata conflicts

- **Date:** 2026-12-20
- **Track:** repo robustness (PYTHON_ROBUSTNESS_PLAN R1, uv workspace)
- **Status:** confirmed

## Question

Can `mlx-openai-server` and `mlx-audio` be resolved together from their
published dependency metadata?

## Finding

No. `mlx-openai-server` 1.8.1 depends on `mflux>=0.17.4,<0.18`, which requires
`mlx>=0.27.0,<0.32.0`, and on `mlx-lm<0.32`. `mlx-audio` 0.6.x requires
`mlx>=0.32.4`, and current `mlx-lm` (0.32.x) requires `mlx>=0.32.2`. The two
sides of the mlx stack cannot be satisfied as written; the owner's frozen
environment only ever existed because the pins were force-installed past the
resolver. Evidence: `uv pip compile` failure output and
`https://pypi.org/pypi/mlx-lm/json` (`mlx>=0.32.2` on 0.32.2).

The combination the owner actually runs is the new line: `mlx` 0.32.4+ with
`mlx-lm` 0.32.x. Resolution with `override-dependencies` forcing
`mlx>=0.32.4` and `mlx-lm>=0.32` converges cleanly (mlx 0.33.0, mlx-lm
0.32.2, mlx-audio 0.6.12 at compile time).

## Consequence

- The mlx stack lives in the `mlx` extra of `freeda-app`, with
  `override-dependencies` in the workspace root `pyproject.toml` and the
  pip-compile equivalent in `requirements/mlx-overrides.txt` (documented in
  `requirements/README.md`).
- UNKNOWN: runtime compatibility of `mlx-openai-server`/`mflux` with mlx
  >= 0.32 — the resolver constraint is overridden, not satisfied. The owner's
  previous environment ran exactly this combination, so the risk is accepted
  as pre-existing rather than introduced; any breakage would have existed
  before the workspace conversion as well.
