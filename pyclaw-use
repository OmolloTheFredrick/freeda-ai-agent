#!/usr/bin/env python3
"""Pick PyClaw's default provider and manage OpenRouter extras."""
import json
import sys
from pathlib import Path

CFG = Path.home() / ".pyclaw" / "pyclaw.json"

MODELS = {
    "lmstudio": "qwen/qwen3.5-9b",
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "openrouter/free",
    "opencode": "opencode/deepseek-v4.1-flash-free",
}

ALIASES = {
    "lmstudio": "lmstudio", "lm": "lmstudio", "local": "lmstudio",
    "tokenharbor": "tokenharbor", "th": "tokenharbor", "harbour": "tokenharbor", "harbor": "tokenharbor",
    "openrouter": "openrouter", "or": "openrouter", "router": "openrouter",
    "open-router": "openrouter", "open_router": "openrouter",
    "opencode": "opencode", "oc": "opencode",
    "mlx": "mlx",
}


def running_mlx_model() -> str | None:
    """Model the local MLX backend is serving, from the CLI run-state."""
    path = Path.home() / ".freeda" / "run.json"
    try:
        state = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if state.get("backend") == "mlx" and state.get("model"):
        return str(state["model"])
    return None

OPENROUTER_EXTRA = {
    "extra_body": {
        "provider": {"order": ["DeepInfra", "Cloudflare"]},
        "reasoning": {"enabled": True},
    }
}


def main() -> None:
    cfg = json.loads(CFG.read_text())
    providers = cfg["models"]["providers"]
    defaults = cfg.setdefault("agents", {}).setdefault("defaults", {})

    if len(sys.argv) < 2:
        print(f"current:   {defaults.get('provider')} / {defaults.get('model')}")
        print(f"available: {', '.join(providers)}")
        print(f"aliases:   {', '.join(sorted(ALIASES))}")
        return

    name = ALIASES.get(sys.argv[1].lower(), sys.argv[1].lower())
    if name not in providers:
        sys.exit(f"unknown provider {sys.argv[1]!r}; choose from: {', '.join(providers)}")

    if len(sys.argv) > 2:
        model = sys.argv[2]
    else:
        model = MODELS.get(name) or (running_mlx_model() if name == "mlx" else None) \
            or defaults.get("model")

    defaults["provider"], defaults["model"] = name, model
    CFG.write_text(json.dumps(cfg, indent=2) + "\n")

    if name == "openrouter":
        print(f'export FREEDA_MODEL_EXTRA={json.dumps(json.dumps(OPENROUTER_EXTRA))}')
    else:
        print('unset FREEDA_MODEL_EXTRA')

    print(f"PyClaw default -> {name} / {model}")


if __name__ == "__main__":
    main()
