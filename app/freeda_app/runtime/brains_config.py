"""Config foundations for the brain registry.

Extracted from ``brains`` — the config paths, JSON reading/writing, the brains
block loader and the provider tables (secrets + pyclaw + opencode merge).
This leaf is the bottom of the brain dependency stack: it imports nothing back.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


def _bf():
    """The brains facade, lazily — the constants live there."""
    import sys
    return sys.modules.get("freeda_app.runtime.brains") or __import__("freeda_app.runtime.brains", fromlist=["x"])

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def _repo_dir() -> Path:
    """Locate the freeda-ai workspace (where ``agent.py`` and configs live).

    The module file itself is the workspace when running from a checkout, but
    an installed copy (pipx) lives in site-packages, so fall back to the same
    roots ``freeda brain`` searches and to a walk up from the current dir.
    """
    env = os.environ.get("FREEDA_WORKSPACE")
    if env:
        p = Path(env).expanduser()
        if p.is_dir():
            return p
    agent = os.environ.get("FREEDA_AGENT_PATH")
    if agent:
        p = Path(agent).expanduser()
        return p if p.is_dir() else p.parent
    here = Path(__file__).resolve()
    # The package layout: freeda_app/runtime/brains.py -> the checkout root is
    # two parents up and holds freeda_app/ plus the config files.
    candidate = here.parents[3]
    if (candidate / "app" / "freeda_app").is_dir():
        return candidate
    start = Path.cwd().resolve()
    for base in (start, *start.parents):
        if (base / "app" / "freeda_app").is_dir() and (base / "pyproject.toml").is_file():
            return base
    fallback = Path.home() / "Documents" / "Agentic Work" / "freeda-ai"
    return fallback if fallback.is_dir() else here


def _repo_config() -> Path:
    return _repo_dir() / "freeda.config.json"


def secrets_path() -> Path:
    """The per-machine provider-key store (git-ignored, inside the repo).

    Holds ``{"providers": {name: {baseUrl, apiKey, apiKeys, ...}}}``; it is the
    canonical key pool, so ``opencode.json`` can stay key-free apart from the
    single active key rotation writes.
    """
    override = os.environ.get("FREEDA_SECRETS")
    if override:
        return Path(override).expanduser()
    return _repo_dir() / "freeda.secrets.json"


def _user_config() -> Path:
    return Path.home() / ".freeda" / "config.json"


def _pyclaw_path() -> Path:
    return Path.home() / ".pyclaw" / "pyclaw.json"


def _opencode_path() -> Path:
    override = os.environ.get("OPENCODE_CONFIG_DIR")
    if override:
        return Path(override).expanduser() / "opencode.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "opencode" / "opencode.json"


def _state_path() -> Path:
    return Path.home() / ".freeda" / "brain_state.json"


def _usage_path() -> Path:
    return Path.home() / ".pyclaw" / "usage" / "usage.jsonl"


def _usage_cache_path() -> Path:
    # Written by ``freeda brain`` usage readings (freeda-cli/freeda_cli_usage).
    return Path.home() / ".freeda" / "brain-usage-cache.json"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any], *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _provider_key_env(provider: str) -> str:
    name = provider.upper().replace("-", "_")
    return _bf()._PROVIDER_KEY_ENV.get(provider, f"{name}_API_KEY")


# ---------------------------------------------------------------------------
# Reading the brains block
# ---------------------------------------------------------------------------
def load_brains() -> dict[str, Any]:
    """The effective ``brains`` block (files, then env overrides)."""
    brains = _bf()._file_brains()

    raw = os.environ.get("FREEDA_BRAINS")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                brains = _migrate_brains(parsed)
        except json.JSONDecodeError:
            pass

    for brain in _bf().BRAIN_NAMES:
        prefix = f"FREEDA_{brain.upper()}_"
        provider = os.environ.get(prefix + "PROVIDER")
        model = os.environ.get(prefix + "MODEL")
        api_key = os.environ.get(prefix + "API_KEY")
        if not any((provider, model, api_key)):
            continue
        entry = dict(brains.get(brain) or {})
        chain = list(entry.get("chain") or [])
        head = dict(chain[0]) if chain else {}
        if provider:
            head["provider"] = provider
        if model:
            head["model"] = model
        if api_key:
            head["apiKey"] = api_key
        if head:
            chain = [head, *chain[1:]]
            entry["chain"] = chain
            brains[brain] = entry
    return brains


def _file_brains() -> dict[str, Any]:
    """The ``brains`` block as written on disk (user file, then repo)."""
    for path in (_user_config(), _repo_config()):
        block = _read_json(path).get("brains")
        if isinstance(block, dict) and block:
            block = json.loads(json.dumps(block))  # deep copy
            return _migrate_brains(block)
    return {}


def _migrate_brains(block: dict[str, Any]) -> dict[str, Any]:
    """Fold legacy brain names (e.g. ``work`` -> ``think``) into current ones."""
    for old, new in _bf()._LEGACY_BRAINS.items():
        if old not in block:
            continue
        if new not in block:
            block[new] = block.pop(old)
        else:
            del block[old]
    return block


# ---------------------------------------------------------------------------
# Provider tables (pyclaw.json + opencode.json)
# ---------------------------------------------------------------------------
def _opencode_key_pool(raw: Any) -> list[str]:
    """Non-expired keys from an OpenCode ``ApiKeys`` block, current first."""
    if isinstance(raw, dict):
        items = list(raw.values())
    elif isinstance(raw, list):
        items = raw
    else:
        return []
    current: list[str] = []
    rest: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        if not key or str(item.get("expired", "")).lower() == "true":
            continue
        (current if str(item.get("current", "")).lower() == "true" else rest).append(key)
    return current + rest


def _opencode_providers() -> dict[str, Any]:
    cfg = _read_json(_opencode_path())
    provs = cfg.get("provider", {})
    out: dict[str, Any] = {}
    if not isinstance(provs, dict):
        return out
    for name, entry in provs.items():
        opts = entry.get("options") if isinstance(entry, dict) else None
        opts = opts if isinstance(opts, dict) else {}
        pool = _opencode_key_pool(opts.get("ApiKeys"))
        primary = str(opts.get("apiKey") or "").strip()
        if primary and primary not in pool:
            pool.insert(0, primary)
        entry_out = {k: v for k, v in opts.items()
                     if k not in ("apiKey", "ApiKeys", "baseURL", "baseUrl")}
        entry_out["baseUrl"] = str(opts.get("baseURL") or opts.get("baseUrl") or "")
        entry_out["apiKey"] = primary or (pool[0] if pool else "")
        entry_out["apiKeys"] = pool
        out[str(name)] = entry_out
    return out


def _pyclaw_providers() -> dict[str, Any]:
    providers = _read_json(_pyclaw_path()).get("models", {}).get("providers", {})
    return providers if isinstance(providers, dict) else {}


def _secrets_providers() -> dict[str, Any]:
    """Provider entries from the git-ignored secrets file, if present."""
    providers = _read_json(_bf().secrets_path()).get("providers", {})
    return providers if isinstance(providers, dict) else {}


def _providers() -> dict[str, Any]:
    """Merge the secrets file, pyclaw, and OpenCode provider tables.

    The secrets file (``freeda.secrets.json``) wins, then pyclaw.json, then
    opencode.json. Merging means the OpenRouter key in opencode.json is usable
    by every brain too, and that a provider's whole key pool is visible from
    one place. Unknown keys (e.g. ``dailyTokenBudget``) are carried through.
    """
    merged: dict[str, Any] = {}
    order = (_secrets_providers(), _pyclaw_providers(), _opencode_providers())
    for src in order:
        for name, pcfg in src.items():
            if not isinstance(pcfg, dict):
                continue
            cur = merged.get(name)
            is_first = not isinstance(cur, dict)
            cur = dict(cur) if isinstance(cur, dict) else {}
            keys = [k for k in (cur.get("apiKeys") or []) if k]
            primary = str(pcfg.get("apiKey") or "").strip()
            for k in [primary, *(pcfg.get("apiKeys") or [])]:
                k = str(k).strip()
                if k and k not in keys:
                    keys.append(k)
            out = dict(cur)
            for extra_key, extra_val in pcfg.items():
                if extra_key in ("apiKey", "apiKeys", "baseUrl"):
                    continue
                if is_first or extra_key not in out:
                    out[extra_key] = extra_val
            out["baseUrl"] = (pcfg.get("baseUrl") if is_first else
                              cur.get("baseUrl") or pcfg.get("baseUrl") or "")
            out["apiKey"] = (primary if is_first else
                             cur.get("apiKey") or primary or (keys[0] if keys else ""))
            out["apiKeys"] = keys
            merged[name] = out
    return merged


#: Key-shaped tokens in a free-form ``keysgeneral`` note (emails, dates and
#: other prose are ignored).
_KEYSGENERAL_KEY_RE = re.compile(
    r"(?:sk-or-v1-[0-9a-fA-F]{16,}|thk_live_[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{20,})")


def _keysgeneral_keys(value: Any) -> list[str]:
    """API keys from a provider's ``keysgeneral`` note.

    Accepts the structured form (a list of ``{email, apiKey, created}`` dicts)
    or the pasted ``email: key date`` text blob, so a key pool can be kept in
    one human-friendly block and still reach rotation.
    """
    out: list[str] = []

    def add(k: Any) -> None:
        k = str(k or "").strip()
        if k and k not in out:
            out.append(k)

    items = value if isinstance(value, list) else [value]
    for item in items:
        if isinstance(item, dict):
            picked = False
            for field in ("apiKey", "api_key", "key", "token"):
                if item.get(field):
                    add(item[field])
                    picked = True
                    break
            if not picked:
                for v in item.values():
                    if isinstance(v, str):
                        for m in _KEYSGENERAL_KEY_RE.findall(v):
                            add(m)
        elif isinstance(item, str):
            for m in _KEYSGENERAL_KEY_RE.findall(item):
                add(m)
    return out


def _provider_keys(provider: str, pcfg: dict[str, Any]) -> list[str]:
    """Ordered keys for a provider: env, then apiKey, then the pool/notes."""
    keys: list[str] = []
    env = os.environ.get(_provider_key_env(provider))
    if env:
        keys.append(env)
    primary = str(pcfg.get("apiKey") or "").strip()
    if primary and primary not in keys:
        keys.append(primary)
    for k in (pcfg.get("apiKeys") or []):
        k = str(k).strip()
        if k and k not in keys:
            keys.append(k)
    for k in _keysgeneral_keys(pcfg.get("keysgeneral")):
        if k not in keys:
            keys.append(k)
    return keys or [""]



