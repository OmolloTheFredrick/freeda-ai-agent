"""Three brains — base, think, code — and their provider candidate chains.

A *brain* is the model + provider that serves a class of work:

    base    chat mode, the lean/direct path, widget summaries, session titles
    think   plan + work modes (the tool loop)
    code    code mode: the model OpenCode runs

Each brain owns an ordered *chain* of candidates. The first is the active
one. On a token-limit / auth / server failure the router is meant to cool
that candidate and promote the next (the fallback engine lands in a later
phase; ``current()`` returns the chain head and the health hooks are here so
the schema does not have to change again).

Config lives in ``~/.freeda/config.json`` (per-machine, not committed),
falling back to the repo's ``freeda.config.json``::

    {
      "brains": {
        "base": {"chain": [{"provider": "mlx", "model": "qwen/qwen3.5-9b"}]},
        "think": {"chain": [{"provider": "tokenharbor",
                             "model": "deepseek-v4.1-flash:free"}]},
        "code": {"chain": [{"provider": "tokenharbor",
                             "model": "deepseek-v4.1-flash:free"}]}
      }
    }

Provider defaults (``baseUrl``, ``apiKey``, the ``apiKeys`` pool) come from
``~/.pyclaw/pyclaw.json`` under ``models.providers``. A provider may hold a
pool so one brain can fall through several keys of the same provider::

    "tokenharbor": {"baseUrl": "...", "apiKey": "k1",
                    "apiKeys": ["k1", "k2", "k3"]}

Env overrides (highest precedence):

    FREEDA_BRAINS              JSON replacing the whole ``brains`` block
    FREEDA_<BRAIN>_PROVIDER   chain-head provider
    FREEDA_<BRAIN>_MODEL      chain-head model
    FREEDA_<BRAIN>_API_KEY    chain-head key

Nothing here imports pyclaw or agent.py at module load, so the CLI's own
Python (which has neither) can read and write the config.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

BRAIN_NAMES = ("base", "think", "code")

# Legacy brain names folded into their current spelling on read, so an
# existing config keeps working after a rename.
_LEGACY_BRAINS = {"work": "think"}

# Model to assume when a chain entry omits one and pyclaw.json is silent.
# Mirrors the defaults in ~/.pyclaw/pyclaw-use.py.
DEFAULT_MODELS = {
    "mlx": "qwen/qwen3.5-9b",
    "lmstudio": "qwen/qwen3.5-9b",
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "openrouter/free",
    "opencode": "opencode/deepseek-v4.1-flash-free",
}

# Which env var carries a provider's key, so a chain entry can inherit it.
_PROVIDER_KEY_ENV = {
    "tokenharbor": "TOKENHARBOR_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


@dataclass(frozen=True)
class Candidate:
    """One provider + model + key slot in a brain's chain."""

    brain: str
    provider: str
    model: str
    base_url: str
    api_key: str
    key_index: int = 0

    @property
    def label(self) -> str:
        """``provider/model`` plus a key marker when part of a pool."""
        base = f"{self.provider}/{self.model}"
        if self.key_index:
            return f"{base} (key {self.key_index + 1})"
        return base


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def _repo_config() -> Path:
    return Path(__file__).resolve().with_name("freeda.config.json")


def _user_config() -> Path:
    return Path.home() / ".freeda" / "config.json"


def _pyclaw_path() -> Path:
    return Path.home() / ".pyclaw" / "pyclaw.json"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def _provider_key_env(provider: str) -> str:
    name = provider.upper().replace("-", "_")
    return _PROVIDER_KEY_ENV.get(provider, f"{name}_API_KEY")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def load_brains() -> dict[str, Any]:
    """The effective ``brains`` block (files, then env overrides)."""
    brains = _file_brains()

    raw = os.environ.get("FREEDA_BRAINS")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                brains = _migrate_brains(parsed)
        except json.JSONDecodeError:
            pass

    # Per-brain chain-head overrides.
    for brain in BRAIN_NAMES:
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
    for old, new in _LEGACY_BRAINS.items():
        if old not in block:
            continue
        if new not in block:
            block[new] = block.pop(old)
        else:
            del block[old]
    return block


def _pyclaw_providers() -> dict[str, Any]:
    providers = _read_json(_pyclaw_path()).get("models", {}).get("providers", {})
    return providers if isinstance(providers, dict) else {}


def _resolve_candidate(brain: str, entry: dict[str, Any],
                       providers: dict[str, Any]) -> Optional[Candidate]:
    provider = str(entry.get("provider") or "").strip()
    if not provider:
        return None
    pcfg = providers.get(provider) if isinstance(providers.get(provider), dict) else {}

    base_url = (
        entry.get("baseUrl")
        or os.environ.get(_provider_key_env(provider).replace("_API_KEY", "_BASE_URL"))
        or pcfg.get("baseUrl")
        or ""
    )
    model = str(entry.get("model") or pcfg.get("model") or DEFAULT_MODELS.get(provider) or "")
    api_key = (
        entry.get("apiKey")
        or os.environ.get(_provider_key_env(provider))
        or pcfg.get("apiKey")
        or (pcfg.get("apiKeys") or [""])[0]
    )
    return Candidate(brain=brain, provider=provider, model=model,
                     base_url=str(base_url).rstrip("/"), api_key=str(api_key))


def chain(brain: str) -> list[Candidate]:
    """The ordered candidates for ``brain`` (empty when unconfigured)."""
    entry = load_brains().get(brain)
    if not isinstance(entry, dict):
        return []
    raw = entry.get("chain")
    if not isinstance(raw, list):
        return []
    providers = _pyclaw_providers()
    out: list[Candidate] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        cand = _resolve_candidate(brain, item, providers)
        if cand is not None:
            out.append(cand)
    return out


def current(brain: str) -> Optional[Candidate]:
    """The active candidate for ``brain`` (chain head), or None."""
    candidates = chain(brain)
    return candidates[0] if candidates else None


def all_brains() -> dict[str, list[Candidate]]:
    return {brain: chain(brain) for brain in BRAIN_NAMES}


def provider_keys(provider: str) -> list[str]:
    """The key pool recorded for a provider in pyclaw.json."""
    pcfg = _pyclaw_providers().get(provider)
    if not isinstance(pcfg, dict):
        return []
    keys = pcfg.get("apiKeys")
    pool = [str(k) for k in keys if str(k).strip()] if isinstance(keys, list) else []
    primary = str(pcfg.get("apiKey") or "").strip()
    if primary and primary not in pool:
        pool.insert(0, primary)
    return pool


# ---------------------------------------------------------------------------
# Writing (used by `freeda brain`)
# ---------------------------------------------------------------------------
def save_chain(brain: str, entries: list[dict[str, Any]]) -> Path:
    """Replace ``brain``'s chain in ``~/.freeda/config.json``.

    The other brains are materialised from the effective file block first, so
    setting one brain never shadows a chain that only the repo file defines.
    """
    if brain not in BRAIN_NAMES:
        raise ValueError(f"unknown brain {brain!r}; choose from {BRAIN_NAMES}")
    cfg = _read_json(_user_config())
    brains = _file_brains()
    entry = dict(brains.get(brain) or {})
    entry["chain"] = entries
    brains[brain] = entry
    cfg["brains"] = brains
    _write_json(_user_config(), cfg)
    return _user_config()


def set_head(brain: str, provider: str, model: Optional[str] = None,
             api_key: Optional[str] = None, base_url: Optional[str] = None) -> Path:
    """Set (or replace) a brain's primary candidate, keeping the rest."""
    head: dict[str, Any] = {"provider": provider}
    if model:
        head["model"] = model
    if api_key:
        head["apiKey"] = api_key
    if base_url:
        head["baseUrl"] = base_url
    existing = [c for c in _file_brains().get(brain, {}).get("chain", [])
                if isinstance(c, dict)]
    rest = [c for c in existing if str(c.get("provider")) != provider]
    return save_chain(brain, [head, *rest])


def set_provider_keys(provider: str, keys: list[str]) -> Path:
    """Write a provider's key pool into ``~/.pyclaw/pyclaw.json``."""
    keys = [k.strip() for k in keys if k and k.strip()]
    if not provider:
        raise ValueError("a provider name is required")
    if not keys:
        raise ValueError("at least one key is required")
    cfg = _read_json(_pyclaw_path())
    providers = cfg.setdefault("models", {}).setdefault("providers", {})
    entry = providers.setdefault(provider, {})
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    entry["apiKeys"] = keys
    entry["apiKey"] = keys[0]
    _write_json(_pyclaw_path(), cfg)
    return _pyclaw_path()
