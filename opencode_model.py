"""Helpers for setting the model that OpenCode will use.

OpenCode resolves its default model from two places:

1. Its own config file ``~/.config/opencode/opencode.json`` (or the dir pointed
   at by ``OPENCODE_CONFIG_DIR``), via the top-level ``"model"`` key, written as
   ``provider_id/model_id`` (e.g. ``"anthropic/claude-sonnet-4-5"``).

2. The ``--model`` flag passed on the command line, which overrides (1).

Freeda's code mode drives OpenCode through ``agent.stream_opencode()``, which
always passes ``--model <model.model_id>``. The value it passes comes from the
``FREEDA_OPENCODE_MODEL`` environment variable (default ``"opencode/beam-free"``)
via ``local_qwen_client._opencode_provider()``.

``set_opencode_model()`` keeps all three in sync: it writes (1) so a bare
``opencode`` invocation uses the new model, updates (2)'s source of truth by
setting the env var for the current process, and optionally rewrites the
pyclaw config when OpenCode is the active provider so Freeda's code mode picks
it up on the next turn.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional


DEFAULT_OPENCODE_MODEL = "opencode/beam-free"


def opencode_config_dir() -> Path:
    """Resolve OpenCode's config directory (honours OPENCODE_CONFIG_DIR)."""
    override = os.environ.get("OPENCODE_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    # XDG default used by OpenCode on all platforms.
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "opencode"


def opencode_config_path() -> Path:
    return opencode_config_dir() / "opencode.json"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not parse {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve a trailing newline like the rest of the codebase's JSON files.
    path.write_text(json.dumps(data, indent=2) + "\n")


def get_opencode_model() -> Optional[str]:
    """Return the model OpenCode is currently configured to use.

    Prefers the env var (Freeda's runtime source of truth), then falls back to
    the ``model`` key in ``opencode.json``.
    """
    env = os.environ.get("FREEDA_OPENCODE_MODEL", "").strip()
    if env:
        return env
    try:
        cfg = _read_json(opencode_config_path())
    except (OSError, ValueError):
        return None
    model = cfg.get("model")
    return str(model).strip() if model else None


def set_opencode_model(
    model_id: str,
    *,
    update_env: bool = True,
    update_pyclaw: bool = False,
    opencode_path: Optional[Path] = None,
    pyclaw_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Set the model that OpenCode (and Freeda's code mode) will use.

    Parameters
    ----------
    model_id:
        Model identifier in OpenCode's ``provider_id/model_id`` form, e.g.
        ``"anthropic/claude-sonnet-4-5"`` or ``"opencode/beam-free"``.
    update_env:
        When True (default) set ``FREEDA_OPENCODE_MODEL`` for the current
        process so Freeda's code mode picks it up immediately.
    update_pyclaw:
        When True, also rewrite ``~/.pyclaw/pyclaw.json`` so that, if the
        active provider is ``opencode``, its ``agents.defaults.model`` matches.
        Off by default to avoid clobbering an unrelated active provider.
    opencode_path:
        Override the opencode.json location (useful for tests).
    pyclaw_path:
        Override the pyclaw.json location (useful for tests).

    Returns
    -------
    dict with keys ``ok``, ``model``, ``opencode_config``, ``env``,
    ``pyclaw_config`` describing what was touched.
    """
    model_id = (model_id or "").strip()
    if not model_id:
        raise ValueError("model_id must be a non-empty string")
    if "/" not in model_id:
        # OpenCode's model IDs are provider/model; warn but don't hard-fail so
        # callers can still pass bare IDs that OpenCode may accept.
        import warnings

        warnings.warn(
            f"model_id {model_id!r} has no '/' separator; OpenCode expects "
            "'provider_id/model_id'. The value is still written verbatim.",
            stacklevel=2,
        )

    result: dict[str, Any] = {
        "ok": True,
        "model": model_id,
        "opencode_config": None,
        "env": None,
        "pyclaw_config": None,
    }

    # 1. OpenCode's own config (default model for bare `opencode` invocations).
    cfg_path = Path(opencode_path) if opencode_path is not None else opencode_config_path()
    cfg = _read_json(cfg_path)
    cfg["model"] = model_id
    _write_json(cfg_path, cfg)
    result["opencode_config"] = str(cfg_path)

    # 2. Freeda's runtime source of truth (drives `opencode run --model`).
    if update_env:
        os.environ["FREEDA_OPENCODE_MODEL"] = model_id
        result["env"] = "FREEDA_OPENCODE_MODEL"

    # 3. Optional: keep pyclaw.json in sync when opencode is the active provider.
    if update_pyclaw:
        pc_path = (
            Path(pyclaw_path).expanduser()
            if pyclaw_path is not None
            else (Path.home() / ".pyclaw" / "pyclaw.json")
        )
        if pc_path.is_file():
            try:
                pc = json.loads(pc_path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"Could not parse {pc_path}: {exc}") from exc
            defaults = pc.setdefault("agents", {}).setdefault("defaults", {})
            if defaults.get("provider") == "opencode":
                defaults["model"] = model_id
                pc_path.write_text(json.dumps(pc, indent=2) + "\n")
                result["pyclaw_config"] = str(pc_path)
            else:
                result["pyclaw_config"] = (
                    f"skipped: active provider is {defaults.get('provider')!r}, not 'opencode'"
                )
        else:
            result["pyclaw_config"] = f"skipped: {pc_path} does not exist"

    return result


def set_opencode_key(
    provider: str,
    key: str,
    *,
    opencode_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Set the active API key OpenCode uses for ``provider``.

    OpenCode needs exactly one active key per provider. Freeda keeps the rest
    of the pool (base/think rotation) in ``~/.pyclaw/pyclaw.json``, so this only
    touches the single ``options.apiKey`` OpenCode reads.
    """
    provider = (provider or "").strip()
    key = (key or "").strip()
    if not provider:
        raise ValueError("provider must be a non-empty string")
    if not key:
        raise ValueError("key must be a non-empty string")

    cfg_path = Path(opencode_path) if opencode_path is not None else opencode_config_path()
    cfg = _read_json(cfg_path)
    providers = cfg.setdefault("provider", {})
    entry = providers.get(provider)
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    options = entry.setdefault("options", {})
    if not isinstance(options, dict):
        options = {}
        entry["options"] = options
    options["apiKey"] = key
    _write_json(cfg_path, cfg)
    return {"ok": True, "provider": provider, "opencode_config": str(cfg_path)}


def clear_api_keys(*, opencode_path: Optional[Path] = None) -> dict[str, Any]:
    """Strip every provider's ``ApiKeys`` pool from opencode.json.

    Leaves one active ``apiKey`` in place, so OpenCode still works while the
    pool lives in pyclaw.json (see ``brains.import_opencode``).
    """
    cfg_path = Path(opencode_path) if opencode_path is not None else opencode_config_path()
    cfg = _read_json(cfg_path)
    stripped: list[str] = []
    providers = cfg.get("provider", {})
    if isinstance(providers, dict):
        for name, entry in providers.items():
            options = entry.get("options") if isinstance(entry, dict) else None
            if isinstance(options, dict) and "ApiKeys" in options:
                options.pop("ApiKeys", None)
                stripped.append(str(name))
        if stripped:
            _write_json(cfg_path, cfg)
    return {"ok": True, "stripped": stripped, "opencode_config": str(cfg_path)}


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Set the model OpenCode will use.")
    parser.add_argument("model", help="Model id, e.g. anthropic/claude-sonnet-4-5")
    parser.add_argument("--update-pyclaw", action="store_true",
                        help="Also update ~/.pyclaw/pyclaw.json when opencode is active.")
    args = parser.parse_args()
    try:
        out = set_opencode_model(args.model, update_pyclaw=args.update_pyclaw)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(out, indent=2))