# requirements/ — pip-compatible dependency layers

`pyproject.toml` (the uv workspace) is the single source of truth for
dependencies. These files are generated artifacts for tools that cannot read
a uv workspace: pip, pipx, pip-tools, the Linux CI job. Regenerate them after
any dependency change, do not edit by hand:

```
uv pip compile core/pyproject.toml -o requirements/core.txt
uv pip compile app/pyproject.toml --extra mlx \
    --override requirements/mlx-overrides.txt -o requirements/app.txt
# then fix the workspace-member line to `-e ./core` (uv writes an absolute path)
```

## Layers

| File | Contents | Who uses it |
| --- | --- | --- |
| `core.txt` | freeda-core kernel deps (pure Python, platform-independent) | Linux CI test job; minimal installs |
| `app.txt` | the full macOS application including the mlx layer, with `-e ./core` for the workspace member | the owner's machine, with pip |
| `mlx-overrides.txt` | resolver overrides, not installable by itself | input to the compile command above |

## Installing with pip instead of uv

```
python3.12 -m venv .venv
.venv/bin/pip install -r requirements/core.txt -e ./core          # minimal
.venv/bin/pip install -r requirements/app.txt -e ./app -e ./freeda-cli  # full
```

With uv (the normal flow) none of this is needed: `uv sync --all-packages
--all-extras` resolves the workspace directly.

## Legacy files

`legacy-freeze-requirements.txt`, `legacy-freeze-constraints.txt` and
`legacy-requirements-dev.txt` are the historical root-level pin files, moved
here and superseded on 2026-12-20. They are kept for reference only — the
freeze is internally inconsistent and its pyclaw pin never matched reality
(decisions 0205/0206). Do not install from them.

## Why mlx-overrides.txt exists

`mlx-openai-server` 1.8.1 requires `mlx-lm<0.32` (via `mflux`) while
`mlx-audio` requires `mlx>=0.32.4`: the two upstream requirements cannot be
satisfied as written. The override tells the resolver to use the mlx>=0.32
line, which is the combination the owner already runs. The compat risk is
recorded in `docs/decisions/`.
