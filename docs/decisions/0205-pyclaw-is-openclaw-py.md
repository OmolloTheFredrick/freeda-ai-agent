# 0205 — The `pyclaw` import package is the `openclaw-py` distribution

- **Date:** 2026-12-20
- **Track:** repo robustness (PYTHON_ROBUSTNESS_PLAN R1, uv workspace)
- **Status:** confirmed

## Question

`agent.py` and the tool layer import `pyclaw.agents.runner`,
`pyclaw.agents.session`, `pyclaw.agents.tools.file_tools` and
`pyclaw.agents.types`, but the frozen `requirements.txt` pins
`-e git+https://github.com/9v2/pyclaw.git@9e7198b3`. Does that repository
provide the `pyclaw.agents` API?

## Finding

No. `9v2/pyclaw` at the pinned commit (the head of its main branch) contains
only a singular `pyclaw/agent/` package with different modules — no `runner`,
no `types`, no `tools/file_tools`. The same holds for its only pull request
and for `jiauzhang/pyclaw` (the PyPI `pyclaw` 0.0.5 distribution), whose
history once had a minimal `agents/` package but never the modules Freeda
imports. Evidence: clones of both repositories, `git ls-tree` /
`git log --full-history` over each.

The working dependency was recovered from the owner's pip HTTP cache
(`~/Library/Caches/pip/http-v2`): a cached wheel of **`openclaw-py` 0.3.0**
(by chensaics, on PyPI) whose import package is literally named `pyclaw` and
which contains the full `pyclaw/agents/` tree including `runner.run_agent`,
`session.SessionManager`, `tools.file_tools.BaseTool` and `types.ModelConfig`
— verified against the exact symbols Freeda imports. Installing it in place
of the git pin made `from freeda_app.cli import agent` import cleanly again.

The `-e git+.../9v2/pyclaw` line in the frozen requirements.txt was therefore
a stale leftover that did not reflect what the environment actually ran; the
editable install it describes would have been broken. (Docs already hinted at
this: the master plan calls the vendored `pyclaw/` checkout "broken/unused",
and that checkout is gitignored and absent from the working tree.)

## Consequence

- `core/pyproject.toml` depends on `openclaw-py>=0.3.0`; the `[tool.uv.sources]`
  git pin for `pyclaw` is removed from the workspace root.
- `requirements/core.txt` and `requirements/app.txt` carry the resolved pin.
- UNKNOWN: whether anything in Freeda ever used the *other* pyclaw (9v2)
  API — no import of its modules was found in the repo (`grep` for
  `pyclaw.agent` singular finds nothing outside docs), so none is assumed.
