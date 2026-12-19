"""Three brains — base, think, code — and their provider candidate chains.

A *brain* is the model + provider that serves a class of work:

    base    chat mode, the lean/direct path, widget summaries, session titles
    think   plan + work modes (the tool loop)
    code    code mode: the model OpenCode runs

Each brain owns an ordered *chain* of candidates — provider + model + key.
The first candidate that is not cooling down is active. When a request fails
with a token-limit / auth / server error, the runtime cools that candidate,
promotes the next, and writes the winner back into the git-ignored secrets
file (base and think) or ``opencode.json`` (code), so the switch sticks.

Config lives in ``~/.freeda/config.json`` (per-machine, not committed),
falling back to the repo's ``freeda.config.json``::

    {
      "brains": {
        "base":  {"chain": [{"provider": "mlx", "model": "qwen/qwen3.5-9b"}]},
        "think": {"chain": [{"provider": "tokenharbor",
                             "model": "deepseek-v4.1-flash:free"}]},
        "code":  {"chain": [{"provider": "openrouter",
                             "model": "google/gemma-4-31b-it:free"}]}
      }
    }

Provider defaults (``baseUrl``, ``apiKey``, the ``apiKeys`` pool) are merged
from, in order of precedence: the git-ignored ``freeda.secrets.json`` in the
repo, ``~/.pyclaw/pyclaw.json``, then ``~/.config/opencode/opencode.json``.
The secrets file is the canonical key store, so ``opencode.json`` can stay
key-free apart from the single active key code rotation writes. A provider
entry may hold a pool; every key becomes a candidate, so one brain falls
through several keys of one provider::

    "tokenharbor": {"baseUrl": "...", "apiKey": "k1",
                    "apiKeys": ["k1", "k2", "k3"]}

Cooldowns and failures persist in ``~/.freeda/brain_state.json``.

A local ``baseUrl`` makes Freeda map the candidate's model through
``freeda.config.json`` (its ``id`` or ``extras[key].model``) to the path the
local server actually serves; see ``resolve_candidate_model``.

Env overrides (highest precedence):

    FREEDA_SECRETS            path to the secrets file (defaults to the repo)
    FREEDA_WORKSPACE          the freeda-ai checkout, for locating the file
    FREEDA_BRAINS             JSON replacing the whole ``brains`` block
    FREEDA_<BRAIN>_PROVIDER   chain-head provider
    FREEDA_<BRAIN>_MODEL      chain-head model
    FREEDA_<BRAIN>_API_KEY    chain-head key

Nothing here imports pyclaw or agent.py at module load, so the CLI's own
Python (which has neither) can read and write the config.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

# Core brains own a chain written by ``freeda brain <brain> ...``. Tiers are
# policy slots a mode can name (see ``context.MODE_TIERS``); a tier with no
# block of its own reads its parent's chain at read time, so it tracks later
# changes to that parent until you split it off. Defaults keep the historical
# behaviour: nothing selects a tier until a mode's config names one.
CORE_BRAINS = ("base", "think", "terminal", "code")
TIER_NAMES = ("main", "deep", "fast", "utility", "vision")
BRAIN_NAMES = CORE_BRAINS + TIER_NAMES

# A brain whose block is absent inherits the parent named here. Keeping the
# fallback at read time means a later change to the parent also moves this one.
_INHERITS = {
    "terminal": "think",
    "main": "think",
    "deep": "think",
    "fast": "base",
    "utility": "base",
    "vision": "base",
}

# Legacy brain names folded into their current spelling on read, so an
# existing config keeps working after a rename.
_LEGACY_BRAINS = {"work": "think"}

# Model to assume when a chain entry omits one and the provider config is
# silent. Mirrors the defaults in ~/.pyclaw/pyclaw-use.py.
DEFAULT_MODELS = {
    "mlx": "qwen/qwen3.5-9b",
    "lmstudio": "qwen/qwen3.5-9b",
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "openrouter/free",
    "opencode": "opencode/deepseek-v4.1-flash-free",
}

# The configured TokenHarbor free DeepSeek route can use a single designated
# account and switch to its paid route before the shared free allowance runs
# out. The key itself is marked in freeda.secrets.json metadata; never embed it
# in code or expose it in a candidate label.
TOKENHARBOR_DEEPSEEK_FREE_MODEL = "deepseek-v4.1-flash:free"
TOKENHARBOR_DEEPSEEK_PAID_MODEL = "deepseek-v4.1-flash-1017"
TOKENHARBOR_DEEPSEEK_FALLBACK_MARKER = "deepseekPaidFallback"
TOKENHARBOR_FREE_SWITCH_PCT = 99.0

# Which env var carries a provider's key, so a chain entry can inherit it.
_PROVIDER_KEY_ENV = {
    "tokenharbor": "TOKENHARBOR_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}

# How long a failed candidate stays out of rotation, by error category.
_COOLDOWN_S = {
    "rate_limit": 300.0,
    "auth_error": 900.0,
    "auth_permanent": 30 * 24 * 3600.0,
    "server_error": 120.0,
    "timeout": 120.0,
    "unknown": 120.0,
}
_MAX_COOLDOWN_S = 6 * 3600.0


@dataclass(frozen=True)
class Candidate:
    """One provider + model + key slot in a brain's chain."""

    brain: str
    provider: str
    model: str
    base_url: str
    api_key: str
    key_index: int = 0
    key_count: int = 1
    account: str = ""

    @property
    def id(self) -> str:
        """Stable identity for health tracking (distinct per key)."""
        digest = hashlib.sha1(self.api_key.encode("utf-8")).hexdigest()[:10]
        return f"{self.provider}:{self.model}:{digest}"

    @property
    def label(self) -> str:
        """``provider/model`` plus the key slot and account when known.

        The key marker appears only for a pool (more than one key); the account
        (e.g. the key's email address from ``keysgeneral``) is shown whenever the
        secrets file records one, so ``freeda brain`` names the account and not
        just the key number.
        """
        base = f"{self.provider}/{self.model}"
        bits: list[str] = []
        if self.key_count > 1:
            bits.append(f"key {self.key_index + 1}/{self.key_count}")
        if self.account:
            bits.append(self.account)
        return f"{base} ({' · '.join(bits)})" if bits else base

    @property
    def endpoint(self) -> str:
        """``base_url`` as the UI shows it: host, tagged when machine-local."""
        raw = str(self.base_url or "")
        try:
            host = urllib.parse.urlsplit(raw).netloc or raw
        except ValueError:
            host = raw
        return ("local · " if is_local_base_url(raw) else "") + host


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
    return _PROVIDER_KEY_ENV.get(provider, f"{name}_API_KEY")


# ---------------------------------------------------------------------------
# Reading the brains block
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
    providers = _read_json(secrets_path()).get("providers", {})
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


# ---------------------------------------------------------------------------
# Local model aliases
# ---------------------------------------------------------------------------
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "0.0.0.0", "::1", "host.docker.internal"}


def is_local_base_url(base_url: str) -> bool:
    """True when ``base_url`` points at a machine-local server."""
    try:
        host = (urllib.parse.urlparse(str(base_url or "")).hostname or "").lower()
    except ValueError:
        return False
    return host in _LOCAL_HOSTS


def resolve_model_alias(model: str) -> str:
    """Map a friendly model id to the id the local server actually serves.

    ``freeda.config.json`` records the running local server's id and an
    ``extras`` map, e.g. ``qwen/qwen3.5-9b`` ->
    ``/Users/.../lmstudio-community/Qwen3.5-9B-MLX-4bit``. A local server
    (LM Studio / mlx) rejects the friendly name, so resolve it before asking.
    """
    model = str(model or "").strip()
    if not model:
        return model
    cfg = _read_json(_repo_config())
    extras = cfg.get("extras") if isinstance(cfg, dict) else None
    if isinstance(extras, dict):
        entry = extras.get(model)
        if isinstance(entry, dict):
            mapped = str(entry.get("model") or "").strip()
            if mapped:
                return mapped
    if model == str(cfg.get("id") or "").strip():
        mapped = str(cfg.get("model") or "").strip()
        if mapped:
            return mapped
    return model


def resolve_candidate_model(model: str, base_url: str) -> str:
    """Resolve ``model`` to its served id when ``base_url`` is a local server."""
    return resolve_model_alias(model) if is_local_base_url(base_url) else model


# ---------------------------------------------------------------------------
# Chains
# ---------------------------------------------------------------------------
def _expand(brain: str, entry: dict[str, Any],
            providers: dict[str, Any]) -> list[Candidate]:
    provider = str(entry.get("provider") or "").strip()
    if not provider:
        return []
    pcfg = providers.get(provider)
    pcfg = pcfg if isinstance(pcfg, dict) else {}

    base_url = str(
        entry.get("baseUrl")
        or os.environ.get(_provider_key_env(provider).replace("_API_KEY", "_BASE_URL"))
        or pcfg.get("baseUrl")
        or ""
    ).rstrip("/")
    model = str(entry.get("model") or pcfg.get("model") or DEFAULT_MODELS.get(provider) or "")
    # A provider-only entry with no configured/default model is malformed.
    # Keeping it in the chain lets code mode turn it into ``provider/`` and
    # send that invalid reference to OpenCode (for example, ``check/``).
    if not model.strip():
        return []

    if entry.get("apiKey"):
        keys = [str(entry["apiKey"])]
    elif entry.get("keyIndex") is not None:
        pool = _provider_keys(provider, pcfg)
        idx = int(entry["keyIndex"])
        keys = [pool[idx] if 0 <= idx < len(pool) else pool[0]]
    else:
        keys = _provider_keys(provider, pcfg)

    total = len(keys)
    meta = _keysgeneral_meta(provider)
    out: list[Candidate] = []
    for i, key in enumerate(keys):
        account = ("" if entry.get("_redactAccount") else
                   str((meta.get(key) or {}).get("email") or "").strip())
        out.append(Candidate(brain=brain, provider=provider, model=model,
                             base_url=base_url, api_key=key, key_index=i,
                             key_count=total, account=account))
    return out


def _keysgeneral_meta_for(pcfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map provider ``keysgeneral`` records by key without exposing values."""
    raw = pcfg.get("keysgeneral")
    if not isinstance(raw, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = str(item.get("apiKey") or item.get("key") or "").strip()
        if key:
            out[key] = item
    return out


def _tokenharbor_deepseek_fallback_index(
        provider_config: dict[str, Any]) -> Optional[int]:
    """Index of the one key explicitly marked for DeepSeek's paid fallback."""
    keys = _provider_keys("tokenharbor", provider_config)
    metadata = _keysgeneral_meta_for(provider_config)
    marked = [index for index, key in enumerate(keys)
              if metadata.get(key, {}).get(TOKENHARBOR_DEEPSEEK_FALLBACK_MARKER)
              is True]
    return marked[0] if len(marked) == 1 else None


def _tokenharbor_deepseek_route_choice(
        provider_config: dict[str, Any]) -> Optional[tuple[int, str]]:
    """Select one usable free key, or the marked paid key if all are ≥99%."""
    keys = _provider_keys("tokenharbor", provider_config)
    paid_index = _tokenharbor_deepseek_fallback_index(provider_config)
    if paid_index is None or not keys:
        return None
    available: list[tuple[float, int]] = []
    unknown: list[int] = []
    for index, key in enumerate(keys):
        reading = _usage_reading("tokenharbor", key, allow_reset=True)
        used = _usage_used_pct(reading) if reading is not None else None
        if used is None:
            probe_cand = Candidate(
                brain="think", provider="tokenharbor",
                model=TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                base_url=str(provider_config.get("baseUrl") or "").rstrip("/"),
                api_key=key, key_index=index, key_count=len(keys))
            if _recorded_quota_blocked(probe_cand):
                continue
            # Unknown is not exhausted. Probe first, then let the free request
            # be the fallback if the reading remains unavailable.
            unknown.append(index)
        elif not _usage_exhausted(reading, threshold=TOKENHARBOR_FREE_SWITCH_PCT):
            available.append((used, index))
    if available:
        _used, index = min(available)
        return index, TOKENHARBOR_DEEPSEEK_FREE_MODEL
    if unknown:
        return unknown[0], TOKENHARBOR_DEEPSEEK_FREE_MODEL
    return paid_index, TOKENHARBOR_DEEPSEEK_PAID_MODEL


def _is_deepseek_free_entry(entry: dict[str, Any],
                            providers: dict[str, Any]) -> bool:
    provider = str(entry.get("provider") or "").strip()
    pcfg = providers.get(provider)
    pcfg = pcfg if isinstance(pcfg, dict) else {}
    model = str(entry.get("model") or pcfg.get("model")
                or DEFAULT_MODELS.get(provider) or "")
    return provider == "tokenharbor" and model == TOKENHARBOR_DEEPSEEK_FREE_MODEL


def chain(brain: str) -> list[Candidate]:
    """The ordered, de-duplicated candidates for ``brain``."""
    block = load_brains()
    entry = block.get(brain)
    if not isinstance(entry, dict) and brain in _INHERITS:
        entry = block.get(_INHERITS[brain])
    if not isinstance(entry, dict):
        return []
    raw = entry.get("chain")
    if not isinstance(raw, list):
        return []
    providers = _providers()
    tokenharbor = providers.get("tokenharbor")
    tokenharbor = tokenharbor if isinstance(tokenharbor, dict) else {}
    paid_th_index = _tokenharbor_deepseek_fallback_index(tokenharbor)
    route_enabled = (paid_th_index is not None and
                     any(isinstance(item, dict) and
                         _is_deepseek_free_entry(item, providers) and
                         not item.get("apiKey") and item.get("keyIndex") is None
                         for item in raw))
    route_choice = (_tokenharbor_deepseek_route_choice(tokenharbor)
                    if route_enabled else None)
    out: list[Candidate] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        selected_item = item
        if (route_enabled and route_choice is not None and
                str(item.get("provider") or "").strip() == "tokenharbor"):
            # All TokenHarbor free-model candidates in this chain share one
            # allowance. Keep them on the marked account instead of cycling
            # through the full key pool.
            selected_index, selected_model = route_choice
            selected_item = {**item, "keyIndex": selected_index,
                             "_redactAccount": True}
            if _is_deepseek_free_entry(item, providers):
                selected_item["model"] = selected_model
        for cand in _expand(brain, selected_item, providers):
            if cand.id not in seen:
                seen.add(cand.id)
                out.append(cand)
    return out


def all_brains() -> dict[str, list[Candidate]]:
    return {brain: chain(brain) for brain in BRAIN_NAMES}


def tokenharbor_usage_candidates() -> list[Candidate]:
    """Probe every key's shared free allowance when the DeepSeek route is on."""
    providers = _providers()
    pcfg = providers.get("tokenharbor")
    if not isinstance(pcfg, dict):
        return []
    if _tokenharbor_deepseek_fallback_index(pcfg) is None:
        return []
    block = load_brains()
    if not any(
            isinstance(entry, dict) and isinstance(entry.get("chain"), list) and
            any(isinstance(item, dict) and _is_deepseek_free_entry(item, providers)
                and not item.get("apiKey") and item.get("keyIndex") is None
                for item in entry["chain"])
            for entry in block.values()):
        return []
    keys = _provider_keys("tokenharbor", pcfg)
    base_url = str(pcfg.get("baseUrl") or "").rstrip("/")
    return [Candidate(brain="think", provider="tokenharbor",
                      model=TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                      base_url=base_url, api_key=key, key_index=index,
                      key_count=len(keys))
            for index, key in enumerate(keys) if key]


def inherited_from(brain: str) -> Optional[str]:
    """The brain ``brain`` inherits from when it has no block of its own.

    ``None`` when the brain has its own chain (or never inherits). The CLI uses
    this to show a tier as "inherits think" rather than echo the parent chain.
    """
    parent = _INHERITS.get(brain)
    if parent is None:
        return None
    entry = load_brains().get(brain)
    if isinstance(entry, dict):
        return None
    return parent


# ---------------------------------------------------------------------------
# Health / rotation
# ---------------------------------------------------------------------------
def classify_error(error: Any) -> str:
    """Bucket an error for a rotation decision (mirrors pyclaw's classifier)."""
    if getattr(error, "provider_retryable", None) is False:
        return "local_backend"
    text = str(error or "").lower()

    def has(*words: str) -> bool:
        return any(w in text for w in words)

    if has("revoked", "expired", "disabled", "permanent") and has(
            "401", "403", "key", "account", "unauthorized"):
        return "auth_permanent"
    if has("401", "403", "unauthorized", "invalid api key", "authentication",
           "forbidden", "api key"):
        return "auth_error"
    if has("rate_limit", "rate limit", "too many requests", "429", "quota",
           "throttl", "cooling down", "model_cooldown", "insufficient",
           "credit", "balance", "token limit", "limit reached", "402",
           "exceeded"):
        return "rate_limit"
    # Local runner failures. These arrive without a provider status, so before
    # this check they fell through to "unknown" and ``should_rotate`` promoted
    # the next key — burning the whole pool on a broken stream or a non-zero
    # ``opencode`` exit. Checked after auth/rate limit so a real 401/429 inside
    # the runner's stderr still wins.
    if has("separator is not found", "chunk exceed the limit",
           "chunk is longer than limit", "limitovertunerror",
           "opencode failed", "opencode exited with code",
           "'opencode' cli not found"):
        return "local_backend"
    if has("context_length", "context length", "maximum context", "too long"):
        return "context_overflow"
    if has("500", "502", "503", "504", "server error", "internal error",
           "overloaded", "unavailable"):
        return "server_error"
    if has("timed out", "timeout"):
        return "timeout"
    return "unknown"


#: Text that names an *account-level* free-tier cap rather than a per-key 429.
#: Rotating to another key cannot help: the whole account shares the allowance.
_ACCOUNT_CAP_MARKERS = (
    "free-models-per-day",
    "free models per day",
    "free_daily_limit",
    "free-daily-limit",
    "daily free usage limit",
    "free tier daily limit",
    "add 10 credits to unlock",
    "add credits to unlock",
)


def account_cap_reached(error: Any) -> bool:
    """Whether an error names an account-level free-tier cap.

    A per-key 429 is worth rotating past; an account cap is not, because every
    key on that account is dry at the same moment. OpenRouter's free daily
    counter is the case this exists for: it answers ``free-models-per-day`` plus
    a link to add credits, and walking the key pool just burns one timeout per
    key for a limit no key can lift.
    """
    text = str(error or "").lower()
    return any(marker in text for marker in _ACCOUNT_CAP_MARKERS)


def tokenharbor_deepseek_free_quota_error(cand: Candidate, error: Any) -> bool:
    """Recognize a free-allowance rejection for the designated DeepSeek route."""
    if (cand.provider != "tokenharbor" or
            cand.model != TOKENHARBOR_DEEPSEEK_FREE_MODEL):
        return False
    text = str(error or "").lower()
    if account_cap_reached(text):
        return True
    free_markers = ("free allowance", "free quota", "free model", "quota",
                    "free-model", "free tier", "x-th-free-used-pct")
    exhausted_markers = ("exhaust", "used up", "limit", "100%", "quota")
    return (any(marker in text for marker in free_markers) and
            any(marker in text for marker in exhausted_markers))


_MAX_RESET_WAIT_S = 8 * 24 * 3600.0


def reset_at_from_error(error: Any, now: Optional[float] = None) -> Optional[float]:
    """When a rate-limited key comes back, read from the provider's error text.

    Knows TokenHarbor's "comes back on 16 Nov 2026 at 00:00 UTC", OpenRouter's
    ``X-RateLimit-Reset`` (epoch ms or s, echoed in the error body), and
    generic "try again in 30s / 5 minutes" hints. None when absent or stale.
    """
    text = str(error or "")
    now = time.time() if now is None else now
    found: Optional[float] = None
    when = re.search(r"comes back on (\d{1,2} \w{3} \d{4}) at (\d{1,2}:\d{2}) UTC", text)
    if when:
        try:
            found = datetime.strptime(" ".join(when.groups()), "%d %b %Y %H:%M") \
                .replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            found = None
    if found is None:
        stamp = re.search(r"x-ratelimit-reset['\"]?\s*[:=]\s*['\"]?(\d{10,13})", text, re.I)
        if stamp:
            value = float(stamp.group(1))
            found = value / 1000.0 if value > 1e11 else value
    if found is None:
        wait = re.search(r"(?:try again|retry)\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*"
                         r"(s|sec|second|m|min|minute|h|hour)s?\b", text, re.I)
        if wait:
            unit = wait.group(2).lower()[0]
            found = now + float(wait.group(1)) * {"s": 1, "m": 60, "h": 3600}[unit]
    if found is None or found <= now:
        return None
    return min(found, now + _MAX_RESET_WAIT_S)


def should_rotate(category: str) -> bool:
    """Whether this category warrants trying the next candidate."""
    return category not in {"context_overflow", "local_backend"}


def _load_state() -> dict[str, Any]:
    brains = _read_json(_state_path()).get("brains", {})
    return brains if isinstance(brains, dict) else {}


def _save_state(brains: dict[str, Any]) -> None:
    cfg = _read_json(_state_path())
    cfg["brains"] = brains
    _write_json(_state_path(), cfg)


def _is_enabled(brain_state: dict[str, Any], cand_id: str, now: float) -> bool:
    health = brain_state.get(cand_id)
    if not isinstance(health, dict):
        return True
    return float(health.get("until", 0) or 0) <= now


def _quota_ok(cand: Candidate) -> bool:
    """Whether the candidate's key has quota left (metadata never blocks)."""
    try:
        return not quota_blocked(cand)
    except Exception:  # noqa: BLE001 - metadata never blocks a turn
        return True


def current(brain: str) -> Optional[Candidate]:
    """The active candidate: the first one neither cooling down nor dry.

    A key whose recorded quota window is still open is skipped so the model
    reported here is the one a turn should actually use. Falls open to the
    first enabled candidate when every key is dry, and to the chain head when
    all are cooling, so a turn still runs (and reports) instead of blocking.
    """
    candidates = chain(brain)
    if not candidates:
        return None
    brain_state = _load_state().get(brain, {})
    now = time.time()
    for cand in candidates:
        if _is_enabled(brain_state, cand.id, now) and _quota_ok(cand):
            return cand
    for cand in candidates:
        if _is_enabled(brain_state, cand.id, now):
            return cand
    return candidates[0]


def next_available(brain: str, exclude: Iterable[str] = ()) -> Optional[Candidate]:
    """The first enabled candidate not in ``exclude`` with quota left.

    Quota-blocked keys are skipped so a rotation never writes an exhausted key
    back as active. Returns None when every remaining key is dry; the caller
    keeps walking its own order and lets the provider decide.
    """
    skip = set(exclude)
    brain_state = _load_state().get(brain, {})
    now = time.time()
    for cand in chain(brain):
        if cand.id in skip:
            continue
        if _is_enabled(brain_state, cand.id, now) and _quota_ok(cand):
            return cand
    return None


def next_recovery(brain: str) -> tuple[str, float]:
    """The blocked candidate that recovers soonest: ``(label, epoch)``.

    Considers both the recorded quota window and a cooldown, so a turn that
    finds every key dry can name when it will have one again instead of
    guessing. ``("", 0.0)`` when nothing points at a future recovery.
    """
    soonest: tuple[str, float] = ("", 0.0)
    now = time.time()
    state = _load_state().get(brain, {})
    for cand in chain(brain):
        when = 0.0
        try:
            reading = _usage_reading(cand.provider, cand.api_key, allow_reset=True)
            if reading is not None and _usage_exhausted(reading, now):
                when = _usage_reset_at(reading, now)
        except Exception:  # noqa: BLE001 - a recovery hint never breaks a turn
            when = 0.0
        entry = state.get(cand.id) if isinstance(state, dict) else None
        if isinstance(entry, dict):
            when = max(when, float(entry.get("until", 0) or 0))
        if when > now and (not soonest[1] or when < soonest[1]):
            soonest = (cand.label, when)
    return soonest


def exhausted_message(brain: str) -> str:
    """A turn-blocking message naming when the pool recovers, if it will."""
    label, when = next_recovery(brain)
    if label and when > time.time():
        return (f"Every {brain} key is out of quota or cooling down; {label} "
                f"is ready again "
                f"{time.strftime('%a %d %b %H:%M', time.localtime(when))}")
    return f"Every {brain} key is out of quota or cooling down"


def _rank_blocks(cands: list[Candidate]) -> list[Candidate]:
    """Keep the chain's provider/model order; healthiest key first in each block.

    ``order`` prefers a low-usage key over an unknown one, but only *within* a
    chain entry. A later entry is a fallback and must not jump ahead of an
    earlier one that still has a healthy key. Without this, adding a second
    provider (e.g. TokenHarbor behind OpenRouter) let its lower-usage keys
    preempt the primary, because the two providers' usage figures are not
    comparable: an OpenRouter ``free_used/50`` and a TokenHarbor 7-day plan
    percentage are different scales.
    """
    blocks: dict[tuple[str, str], list[Candidate]] = {}
    seq: list[tuple[str, str]] = []
    for cand in cands:
        key = (cand.provider, cand.model)
        if key not in blocks:
            blocks[key] = []
            seq.append(key)
        blocks[key].append(cand)
    out: list[Candidate] = []
    for key in seq:
        out.extend(sorted(blocks[key], key=_usage_rank))
    return out


def order(brain: str,
          candidates: Optional[Iterable[Candidate]] = None) -> list[Candidate]:
    """The chain in the order the next turn will try it.

    Cooling candidates are dropped, soonest to recover first when every one of
    them is cooling, then keys whose recorded quota window is still open are
    skipped. The surviving keys keep the chain's provider/model order, with the
    healthiest key first inside each entry (see :func:`_rank_blocks`). Falls open
    to the full chain rather than returning nothing, so a turn always has
    somewhere to go. ``local_qwen_client`` walks this same order, so the model
    reported as "next" is the one that actually runs.

    Pass ``candidates`` when the caller already has the chain, to skip a second
    read of the brain config.
    """
    chain_now = list(candidates) if candidates is not None else chain(brain)
    if not chain_now:
        return []
    try:
        snap = health(brain)
    except Exception:  # noqa: BLE001 - health metadata never blocks a turn
        snap = {}
    ordered = [c for c in chain_now
               if (snap.get(c.id) or {}).get("available", True)]
    if not ordered:
        ordered = sorted(
            chain_now,
            key=lambda c: (snap.get(c.id) or {}).get("cooldown_s", 0.0))
    live = [cand for cand in ordered if _quota_ok(cand)]
    if live:
        return _rank_blocks(live)
    return ordered


def upcoming(brain: str) -> Optional[Candidate]:
    """The candidate the next turn will try first, or None with no chain."""
    ordered = order(brain)
    return ordered[0] if ordered else None


def report_success(brain: str, cand: Candidate) -> None:
    """Clear a candidate's failure record after a good call."""
    brains = _load_state()
    brain_state = brains.get(brain)
    if isinstance(brain_state, dict) and cand.id in brain_state:
        brain_state.pop(cand.id, None)
        _save_state(brains)


def report_failure(brain: str, cand: Candidate, category: str,
                   error: str = "") -> None:
    """Cool (or permanently disable) a candidate after a failed call."""
    brains = _load_state()
    brain_state = brains.setdefault(brain, {})
    health = brain_state.get(cand.id)
    health = dict(health) if isinstance(health, dict) else {}
    failures = int(health.get("failures", 0)) + 1
    base = _COOLDOWN_S.get(category, _COOLDOWN_S["unknown"])
    cooldown = min(base * (2 ** (failures - 1)), _MAX_COOLDOWN_S)
    if category == "auth_permanent":
        cooldown = _COOLDOWN_S["auth_permanent"]
    now = time.time()
    free_quota = (category == "rate_limit" and
                  tokenharbor_deepseek_free_quota_error(cand, error))
    safe_error = ("TokenHarbor DeepSeek free allowance exhausted"
                  if free_quota else
                  (f"TokenHarbor DeepSeek route failed ({category})"
                   if cand.provider == "tokenharbor" and cand.model in
                   (TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                    TOKENHARBOR_DEEPSEEK_PAID_MODEL)
                   else str(error)[:200]))
    record: dict[str, Any] = {
        "until": now + cooldown,
        "failures": failures,
        "category": category,
        "error": safe_error,
    }
    # A quota hit names its reset: sit the key out until then rather than
    # retrying it on a blind backoff (the same way Codex accounts cool down).
    resets = reset_at_from_error(error, now) if category == "rate_limit" else None
    if resets is not None:
        record["until"] = resets
        record["resets"] = resets
        # Also teach the usage pool, so the next rotation skips this key without
        # spending a request to rediscover what the 429 already told us.
        try:
            _record_usage_reset(cand, resets)
        except Exception:  # noqa: BLE001 - metadata never breaks a turn
            pass
    elif free_quota:
        # Some quota responses omit the reset timestamp. Persist the dry
        # reading briefly; refresh_usage will re-probe it after its normal TTL.
        try:
            _record_usage_reset(cand, 0.0)
        except Exception:  # noqa: BLE001 - metadata never breaks a turn
            pass
    brain_state[cand.id] = record
    _save_state(brains)


def reset_cooldowns(brain: Optional[str] = None) -> Path:
    """Clear cooldowns for one brain (or all) and return the state path."""
    if brain is None:
        _write_json(_state_path(), {})
        return _state_path()
    brains = _load_state()
    brains.pop(brain, None)
    _save_state(brains)
    return _state_path()


def prune_state(brain: Optional[str] = None) -> dict[str, list[str]]:
    """Drop failure state for candidates that are no longer in a chain.

    A stale entry (a leftover test, or a key removed from the pool) can never
    match a real candidate again. Pruning is deliberately conservative: a brain
    is only touched when its chain is *resolved* — non-empty with a key on every
    candidate. A brain whose chain is empty or missing keys (a transient secrets
    read, a keyless local server) is left untouched, so pruning can never wipe
    live cooldowns by mistake.

    Returns ``{brain: [removed candidate ids]}`` for what was dropped.
    """
    brains = _load_state()
    targets = [brain] if brain is not None else list(brains)
    removed: dict[str, list[str]] = {}
    changed = False
    for name in targets:
        block = brains.get(name)
        if not isinstance(block, dict):
            if name in brains:
                del brains[name]
                removed[name] = []
                changed = True
            continue
        if name not in BRAIN_NAMES:
            removed[name] = sorted(block)
            del brains[name]
            changed = True
            continue
        candidates = chain(name)
        if not candidates or not all(c.api_key for c in candidates):
            continue
        live = {c.id for c in candidates}
        stale = [cid for cid in block if cid not in live]
        if not stale:
            continue
        for cid in stale:
            block.pop(cid, None)
        removed[name] = stale
        changed = True
        if not block:
            del brains[name]
    if changed:
        _save_state(brains)
    return removed


def health(brain: str) -> dict[str, Any]:
    """A candidate-by-candidate health snapshot for display.

    Orphaned state (a candidate no longer in the chain) is pruned first, so a
    leftover entry can never linger forever.
    """
    try:
        prune_state(brain)
    except Exception:  # noqa: BLE001 - a snapshot must never fail
        pass
    brain_state = _load_state().get(brain, {})
    now = time.time()
    snap: dict[str, Any] = {}
    for cand in chain(brain):
        h = brain_state.get(cand.id)
        if isinstance(h, dict):
            until = float(h.get("until", 0) or 0)
            snap[cand.id] = {
                "label": cand.label,
                "available": until <= now,
                "cooldown_s": max(0.0, round(until - now)),
                "failures": int(h.get("failures", 0) or 0),
                "category": h.get("category", ""),
            }
        else:
            snap[cand.id] = {"label": cand.label, "available": True,
                             "cooldown_s": 0.0, "failures": 0, "category": ""}
    return snap


# ---------------------------------------------------------------------------
# Usage / token-limit detection
# ---------------------------------------------------------------------------
def daily_budget(provider: str) -> int:
    pcfg = _providers().get(provider)
    if not isinstance(pcfg, dict):
        return 0
    raw = pcfg.get("dailyTokenBudget") or pcfg.get("daily_token_budget")
    try:
        return int(raw) if raw else 0
    except (TypeError, ValueError):
        return 0


def _today_tokens(provider: str, model: str) -> int:
    """Today's recorded tokens for a provider/model, from usage.jsonl."""
    path = _usage_path()
    if not path.is_file():
        return 0
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    total = 0
    probe = f"/{provider}/"
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return 0
    for line in lines[-2000:]:
        try:
            rec = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        if float(rec.get("timestamp", 0) or 0) < midnight:
            continue
        rec_prov = str(rec.get("provider") or "").lower()
        rec_model = str(rec.get("model") or "").lower()
        if provider.lower() in rec_prov or model.lower() in rec_model or probe in rec_model:
            total += int(rec.get("total_tokens", 0) or 0)
    return total


def limit_reached(cand: Candidate) -> bool:
    """Whether a candidate's provider has used its configured daily budget."""
    budget = daily_budget(cand.provider)
    if budget <= 0:
        return False
    return _today_tokens(cand.provider, cand.model) >= budget


# ---------------------------------------------------------------------------
# Persisting the active candidate ("update the json config values")
# ---------------------------------------------------------------------------
def _merge_secrets(provider: str, keys: list[str], *, primary: str = "",
                   base_url: str = "", extra: Optional[dict[str, Any]] = None) -> Path:
    """Upsert a provider's key pool into the git-ignored secrets file.

    The preferred key (``primary``) leads; existing keys are preserved so
    rotation never drops one. Other fields are only filled when missing.
    """
    path = secrets_path()
    cfg = _read_json(path)
    providers = cfg.setdefault("providers", {})
    entry = providers.get(provider)
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    pool = [str(k) for k in (entry.get("apiKeys") or []) if k]
    lead = str(primary or (keys[0] if keys else "")).strip()
    ordered: list[str] = []
    for k in ([lead] if lead else []) + [str(x) for x in keys] + pool:
        k = str(k).strip()
        if k and k not in ordered:
            ordered.append(k)
    if ordered:
        entry["apiKeys"] = ordered
        entry["apiKey"] = ordered[0]
    if base_url:
        entry.setdefault("baseUrl", base_url)
    for k, v in (extra or {}).items():
        if k not in ("apiKey", "apiKeys", "baseUrl"):
            entry.setdefault(k, v)
    _write_json(path, cfg, private=True)
    return path


def _write_opencode(cand: Candidate) -> tuple[Path, str, bool]:
    """Point ``opencode.json`` at ``cand``'s key and model; skip a no-op write.

    Returns the path, the ``provider/model`` id, and whether the file changed.
    """
    path = _opencode_path()
    cfg = _read_json(path)
    provs = cfg.setdefault("provider", {})
    entry = provs.setdefault(cand.provider, {})
    if not isinstance(entry, dict):
        entry = {}
        provs[cand.provider] = entry
    opts = entry.setdefault("options", {})
    if not isinstance(opts, dict):
        opts = {}
        entry["options"] = opts
    model = cand.model if cand.model.startswith(f"{cand.provider}/") \
        else f"{cand.provider}/{cand.model}"
    stale = (bool(cand.api_key) and opts.get("apiKey") != cand.api_key) \
        or cfg.get("model") != model
    if stale:
        if cand.api_key:
            opts["apiKey"] = cand.api_key
        cfg["model"] = model
        _write_json(path, cfg)
    return path, model, stale


def sync_opencode(cand: Candidate) -> bool:
    """Make ``opencode.json`` run ``cand`` before a code-brain attempt.

    ``opencode run`` takes the model from ``--model`` but the key from
    ``opencode.json``, so the key must be written before each attempt for the
    label Freeda shows to match the key OpenCode uses. Unlike
    :func:`persist_active` it leaves ``FREEDA_OPENCODE_MODEL`` alone, so the
    chain (not a pinned env var) keeps deciding the next model.
    """
    return _write_opencode(cand)[2]


def persist_active(brain: str, cand: Candidate) -> dict[str, Any]:
    """Write the newly-active candidate back to the secrets / opencode config.

    base and think read their keys from ``freeda.secrets.json``, so the winner
    (and its key order) is recorded there. The code brain runs through OpenCode,
    so its active provider key and model go into ``opencode.json`` instead.
    """
    changed: dict[str, Any] = {}
    if brain == "code" or cand.provider == "opencode":
        path, model, _ = _write_opencode(cand)
        os.environ["FREEDA_OPENCODE_MODEL"] = model
        changed = {"opencode": str(path), "model": model}
    else:
        path = _merge_secrets(cand.provider, [cand.api_key],
                              primary=cand.api_key, base_url=cand.base_url)
        changed = {"secrets": str(path), "apiKey": cand.api_key[:12] + "..."}
    return changed


# ---------------------------------------------------------------------------
# Importing OpenCode's key pools ("free opencode.json")
# ---------------------------------------------------------------------------
def import_opencode() -> dict[str, Any]:
    """Move OpenCode's ``ApiKeys`` pools into pyclaw.json and strip them.

    OpenCode only needs one active key per provider; Freeda owns the pool.
    """
    path = _opencode_path()
    cfg = _read_json(path)
    provs = cfg.get("provider", {})
    imported: dict[str, list[str]] = {}
    stripped = False
    if isinstance(provs, dict):
        for name, entry in provs.items():
            opts = entry.get("options") if isinstance(entry, dict) else None
            if not isinstance(opts, dict):
                continue
            pool = _opencode_key_pool(opts.get("ApiKeys"))
            if not pool:
                continue
            imported[name] = pool
            opts.pop("ApiKeys", None)
            opts["apiKey"] = pool[0]
            stripped = True

    if imported:
        for name, keys in imported.items():
            _merge_secrets(name, keys, primary=keys[0])

    if stripped:
        _write_json(path, cfg)

    return {
        "opencode": str(path),
        "secrets": str(secrets_path()),
        "imported": {name: len(keys) for name, keys in imported.items()},
    }


def import_pyclaw() -> dict[str, Any]:
    """Copy pyclaw.json's provider keys into the git-ignored secrets file."""
    imported: dict[str, int] = {}
    for name, pcfg in _pyclaw_providers().items():
        if not isinstance(pcfg, dict):
            continue
        primary = str(pcfg.get("apiKey") or "").strip()
        keys: list[str] = []
        for k in [primary, *(pcfg.get("apiKeys") or [])]:
            k = str(k).strip()
            if k and k not in keys:
                keys.append(k)
        if not keys:
            continue
        extra = {k: v for k, v in pcfg.items()
                 if k in ("dailyTokenBudget", "daily_token_budget", "model")}
        _merge_secrets(name, keys, primary=primary,
                       base_url=str(pcfg.get("baseUrl") or ""), extra=extra)
        imported[name] = len(keys)
    return {"secrets": str(secrets_path()), "imported": imported}


def provider_keys(provider: str) -> list[str]:
    """The key pool Freeda knows for a provider (secrets + pyclaw + opencode + env)."""
    pcfg = _providers().get(provider)
    return _provider_keys(provider, pcfg if isinstance(pcfg, dict) else {})


def _keysgeneral_meta(provider: str) -> dict[str, dict[str, Any]]:
    """Map each key in a provider's ``keysgeneral`` note to its metadata."""
    pcfg = _providers().get(provider)
    if not isinstance(pcfg, dict):
        return {}
    meta = pcfg.get("keysgeneral")
    if not isinstance(meta, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in meta:
        if not isinstance(item, dict):
            continue
        key = str(item.get("apiKey") or item.get("key") or "").strip()
        if key:
            out[key] = item
    return out


def quota_blocked(cand: Candidate) -> bool:
    """Whether a candidate's key is recorded as quota-exhausted and not reset.

    A 429 is not proof a key is still dead — a free allowance returns on its
    own — so block only while the recorded window is genuinely in the future.
    The provider's own ``quotaUntil`` is trusted first. Failing that, use
    ``refresh`` but only while ``lastChecked`` is recent, so stale metadata
    never wedges a recovered key out of rotation.

    A ``keysgeneral`` verdict is only as good as the probe behind it, and
    TokenHarbor's cheap ``GET /models`` probe succeeds at 100% used, so its
    keys are recorded ``active`` while dry. Consult the live usage reading as
    well; see :func:`_live_usage_blocked`.
    """
    return _recorded_quota_blocked(cand) or _live_usage_blocked(cand)


def _recorded_quota_blocked(cand: Candidate) -> bool:
    """Whether ``keysgeneral`` records the key dry inside an open window."""
    meta = _keysgeneral_meta(cand.provider).get(cand.api_key)
    if not meta or str(meta.get("status") or "") != "quota_exhausted":
        return False
    if (cand.provider == "tokenharbor" and not cand.model.endswith(":free") and
            str(meta.get("gate") or "") == "free_daily"):
        # The recorded status describes the shared free-model allowance. It is
        # not evidence that this account cannot call its paid model.
        return False
    now = datetime.now(timezone.utc)
    until = _parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until > now
    refresh = _parse_dt(meta.get("refresh"))
    if refresh is None:
        return False
    checked = _parse_dt(meta.get("lastChecked"))
    if checked is None or (now - checked).total_seconds() > _QUOTA_STALE_S:
        return False
    return refresh > now


def _usage_ident(provider: str, key: str) -> str:
    """``provider:keyhash`` — the id ``freeda brain`` usage readings use."""
    return f"{provider}:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"


def _usage_used_pct(reading: dict[str, Any]) -> Optional[float]:
    """How much of a key's allowance a reading shows used, across shapes.

    TokenHarbor stores ``used_pct`` directly. OpenRouter stores its free daily
    counter as ``free_used`` / ``free_limit`` and a credit budget as
    ``usd_used`` / ``usd_limit``; both become a percentage here so one rotation
    filter understands every provider ``freeda brain`` reads. None when the
    reading carries no usable allowance.
    """
    try:
        return float(reading.get("used_pct"))
    except (TypeError, ValueError):
        pass
    for used_key, limit_key in (("free_used", "free_limit"),
                                ("usd_used", "usd_limit")):
        try:
            limit = float(reading.get(limit_key) or 0)
            if limit > 0:
                return 100.0 * float(reading.get(used_key) or 0) / limit
        except (TypeError, ValueError):
            continue
    return None


def _usage_reset_at(reading: dict[str, Any],
                    now: Optional[float] = None) -> float:
    """Epoch a reading's allowance returns, or 0.0 when it names none.

    Uses an explicit ``resets`` when present. OpenRouter's free-model counter
    resets at 00:00 UTC daily and the reading only carries the time it was
    taken (``at``), so the next UTC midnight after that is the reset. A reset
    in the past means the window rolled over and the key is usable again.
    """
    try:
        resets = float(reading.get("resets") or 0)
    except (TypeError, ValueError):
        resets = 0.0
    if resets > 0:
        return resets
    if not reading.get("free_limit"):
        return 0.0
    try:
        at = float(reading.get("at") or 0)
    except (TypeError, ValueError):
        return 0.0
    if at <= 0:
        return 0.0
    moment = datetime.fromtimestamp(at, timezone.utc)
    midnight = moment.replace(hour=0, minute=0, second=0,
                              microsecond=0) + timedelta(days=1)
    return midnight.timestamp()


def _usage_reading(provider: str, key: str,
                   *, allow_reset: bool = False) -> Optional[dict[str, Any]]:
    """The cached live usage reading for a key, or None.

    ``freeda brain`` usage readings spend one real request per key and cache
    the verdict in ``~/.freeda/brain-usage-cache.json``: TokenHarbor's
    ``x-th-free-used-pct`` / ``x-th-free-resets``, OpenRouter's ``GET /key``
    free-model counter. A TokenHarbor key's quota is only ever learned this way:
    :func:`check_keys` validates a key with ``GET /models``, which answers 200
    even at 100% used, so this reading (not that probe) tells a dry key from a
    live one.

    Only fresh readings are returned by default, so a recovered key is never
    wedged out. With ``allow_reset`` a stale reading is still returned while the
    reset it names is in the future: a dry key must stay out of rotation for its
    whole reset window (TokenHarbor's is days), not just ``_QUOTA_STALE_S``.
    """
    reading = _read_json(_usage_cache_path()).get(_usage_ident(provider, key))
    if not isinstance(reading, dict):
        return None
    try:
        at = float(reading.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    if at and time.time() - at <= _QUOTA_STALE_S:
        return reading
    if not allow_reset:
        return None
    return reading if _usage_reset_at(reading) > time.time() else None


def _usage_exhausted(reading: dict[str, Any],
                     now: Optional[float] = None,
                     threshold: float = 100.0) -> bool:
    """Whether a usage reading says the key's allowance is spent.

    Understands every shape ``freeda brain`` writes: TokenHarbor's ``used_pct``,
    OpenRouter's free daily counter (``free_used`` / ``free_limit``) and credit
    budget (``usd_used`` / ``usd_limit``). A named reset is authoritative;
    without one the reading itself is all we have, so trust it (it is re-read on
    the next usage run).
    """
    now = time.time() if now is None else now
    used_pct = _usage_used_pct(reading)
    if used_pct is None or used_pct < threshold:
        return False
    resets = _usage_reset_at(reading, now)
    return resets > now if resets else True


def _live_usage_blocked(cand: Candidate) -> bool:
    """Whether the cached live usage reading says this key is dry.

    A reading whose named reset is still ahead keeps blocking past the freshness
    window, so rotation does not retry a key it already knows is dry.
    """
    if cand.provider == "tokenharbor" and not cand.model.endswith(":free"):
        # TokenHarbor's free allowance does not gate a paid model. A paid-route
        # balance/budget gate is handled by recorded provider metadata/errors.
        return False
    reading = _usage_reading(cand.provider, cand.api_key, allow_reset=True)
    threshold = (TOKENHARBOR_FREE_SWITCH_PCT
                 if cand.provider == "tokenharbor" else 100.0)
    return reading is not None and _usage_exhausted(reading, threshold=threshold)


def _usage_rank(cand: Candidate) -> tuple[int, float]:
    """Sort key for a candidate with quota left: known-lowest first, unknown last.

    A recorded percentage orders keys by how much headroom they have, so the
    first attempt is the key most likely to answer. Readings that carry no
    percentage (an unlimited key) sort after every known one and keep their
    chain order (``sorted`` is stable).
    """
    reading = _usage_reading(cand.provider, cand.api_key)
    if reading is None:
        return (1, 0.0)
    used_pct = _usage_used_pct(reading)
    return (1, 0.0) if used_pct is None else (0, used_pct)


def _record_usage_reset(cand: Candidate, resets: float) -> None:
    """Remember a live quota block so the next rotation skips the key unprobed.

    A 429 that names its reset is the same fact ``freeda brain`` learns from a
    usage reading. Recording it means the pool teaches itself from a real
    failure, so a fresh ``freeda brain`` run is not needed before rotation skips
    a key it already knows is dry.
    """
    path = _usage_cache_path()
    cache = _read_json(path)
    ident = _usage_ident(cand.provider, cand.api_key)
    previous = cache.get(ident)
    reading = dict(previous) if isinstance(previous, dict) else {}
    reading.update({"used_pct": 100.0, "resets": float(resets), "at": time.time()})
    cache[ident] = reading
    try:
        _write_json(path, cache)
    except OSError:
        pass


#: Turn-time usage refresh: re-probe a key only when its reading is older than
#: this many seconds, so a burst of turns pays for one refresh, not one each.
_USAGE_REFRESH_S = 300.0
_TOKENHARBOR_NEAR_SWITCH_REFRESH_PCT = 95.0


def _usage_refresh_enabled() -> bool:
    """Whether a turn may refresh the usage cache (``FREEDA_USAGE_REFRESH=0`` off)."""
    value = str(os.environ.get("FREEDA_USAGE_REFRESH", "1")).strip().lower()
    return value not in {"0", "false", "no", "off"}


def _usage_probe_module() -> Any:
    """The CLI's usage reader (``freeda-cli/freeda_cli_usage.py``), or None.

    Loaded lazily and additively: a turn has the workspace root on ``sys.path``
    but not ``freeda-cli`` beside it, so that directory is added here rather
    than making ``brains`` depend on the CLI at import time.
    """
    import importlib
    import sys
    try:
        return importlib.import_module("freeda_cli_usage")
    except Exception:  # noqa: BLE001 - fall back to the sibling directory
        pass
    cli = Path(__file__).resolve().parent / "freeda-cli"
    if (cli / "freeda_cli_usage.py").is_file() and str(cli) not in sys.path:
        sys.path.insert(0, str(cli))
    try:
        return importlib.import_module("freeda_cli_usage")
    except Exception:  # noqa: BLE001 - a missing reader is not an error
        return None


def refresh_usage(cands: Iterable[Candidate],
                  *, max_age: float = _USAGE_REFRESH_S) -> int:
    """Re-probe stale usage readings so a turn starts from live figures.

    ``freeda brain`` is otherwise the only thing that writes the usage cache, so
    a turn can begin with a snapshot hours old. This spends the same cheap
    probes the CLI does -- one ``GET /key`` per OpenRouter key, one 1-token
    ``:free`` call per TokenHarbor key -- but only for keys whose reading is
    older than ``max_age``, and at most once per key, so consecutive turns reuse
    a single refresh.

    Best-effort by design: returns how many keys looked stale, and 0 when
    nothing needed refreshing or the reader is unavailable. A stale figure is
    better than a failed turn, so it never raises.
    """
    if not _usage_refresh_enabled():
        return 0
    now = time.time()
    cache = _read_json(_usage_cache_path())

    pool = list(cands)
    if any(c.provider == "tokenharbor" and c.model in
           (TOKENHARBOR_DEEPSEEK_FREE_MODEL,
            TOKENHARBOR_DEEPSEEK_PAID_MODEL) for c in pool):
        pool.extend(tokenharbor_usage_candidates())
    unique: dict[str, Candidate] = {}
    for cand in pool:
        ident = _usage_ident(cand.provider, cand.api_key)
        if ident not in unique or cand.model == TOKENHARBOR_DEEPSEEK_FREE_MODEL:
            unique[ident] = cand
    pool = list(unique.values())
    force: list[Candidate] = []
    stale: list[Candidate] = []
    for cand in pool:
        reading = cache.get(_usage_ident(cand.provider, cand.api_key))
        if (cand.provider == "tokenharbor" and
                cand.model == TOKENHARBOR_DEEPSEEK_FREE_MODEL and
                isinstance(reading, dict) and
                (reading.get("error") or
                 (_usage_used_pct(reading) or 0.0) >=
                 _TOKENHARBOR_NEAR_SWITCH_REFRESH_PCT)):
            # Retry failed readings and re-read near the switch point even
            # inside the normal cache window, so a key can re-open promptly.
            force.append(cand)
            continue
        try:
            age = (now - float(reading.get("at") or 0)
                   if isinstance(reading, dict) else float("inf"))
        except (TypeError, ValueError):
            age = float("inf")
        if age > max_age:
            stale.append(cand)
    if not stale and not force:
        return 0
    reader = _usage_probe_module()
    if reader is None:
        return 0
    try:
        if force:
            reader.fetch_all(force, refresh=True)
        if stale:
            reader.fetch_all(stale, refresh=False)
    except Exception:  # noqa: BLE001 - a refresh never breaks a turn
        return 0
    return len(stale) + len(force)


def _iso_from_epoch(epoch: Any) -> str:
    """An epoch second as aware ISO-8601, or "" when unusable."""
    try:
        value = float(epoch or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")


def _usage_verdict(reading: dict[str, Any],
                   seen: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Turn a live usage reading into a ``keysgeneral`` verdict.

    Mirrors what :func:`_probe_chat` reports for the same key, so recording it
    keeps ``freeda check`` as honest as the usage command, without spending a
    second request to learn what the reading already says.
    """
    result = dict(seen or {})
    result["checkedVia"] = "usage"
    result["lastChecked"] = _now_iso()
    if result.get("httpStatus") is None:
        result["httpStatus"] = 200
    if _usage_exhausted(reading):
        result["status"] = "quota_exhausted"
        result["gate"] = "free_daily"
        result["error"] = "free allowance used up (live usage reading)"
        until = _iso_from_epoch(reading.get("resets"))
        if until:
            result["quotaUntil"] = until
    else:
        result["status"] = "active"
        result.pop("quotaUntil", None)
        result.pop("gate", None)
    return result


# ---------------------------------------------------------------------------
# Live key checking (expiry / quota), recorded in the keysgeneral metadata
# ---------------------------------------------------------------------------
#: Model used to probe a provider's keys for real chat availability.
_CHECK_MODEL = {
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "openrouter/free",
}
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3,
             "fri": 4, "sat": 5, "sun": 6}
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}

#: How long recorded quota metadata stays trusted without a fresh check.
_QUOTA_STALE_S = 24 * 3600.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _parse_dt(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 or ``13 Nov 2026 at 09:55 UTC`` time to aware UTC.

    Returns ``None`` for anything unrecognised. Naive ISO values are read as
    UTC; provider reset strings without an explicit zone are also UTC.
    """
    text = str(value or "").strip()
    if not text:
        return None
    iso = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        dt = None
    if dt is not None:
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    m = re.match(
        r"^(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})"
        r"(?:\s+at\s+|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([A-Za-z]{2,5})?$",
        text)
    if not m:
        return None
    month = _MONTHS.get(m.group(2).lower())
    if month is None:
        return None
    try:
        return datetime(int(m.group(3)), month, int(m.group(1)),
                        int(m.group(4)), int(m.group(5)),
                        int(m.group(6) or 0), tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_refresh(value: Any, tz_hours: int = 3) -> Optional[str]:
    """Normalise a refresh time to the ISO-8601 next occurrence.

    Accepts the ``fri-1208`` shorthand (next Friday 12:08 in ``tz_hours``) and
    an existing ISO-8601 value, rolling the latter forward a week at a time
    until it is in the future so a recurring refresh never goes stale.
    """
    text = str(value or "").strip()
    if not text:
        return None

    m = re.match(r"^([a-z]{3})-(\d{2})(\d{2})$", text.lower())
    if m:
        weekday = _WEEKDAYS.get(m.group(1))
        hour, minute = int(m.group(2)), int(m.group(3))
        if weekday is None or not (0 <= hour < 24 and 0 <= minute < 60):
            return None
        tz = timezone(timedelta(hours=tz_hours))
        now = datetime.now(tz)
        days = (weekday - now.weekday()) % 7
        target = (now + timedelta(days=days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=7)
        return target.isoformat(timespec="seconds")

    # An ISO-8601 time: keep its wall clock, roll forward by whole weeks.
    if re.match(r"^\d{4}-\d{2}-\d{2}T", text):
        parsed = _parse_dt(text)
        if parsed is None:
            return None
        tz = timezone(timedelta(hours=tz_hours))
        now = datetime.now(tz)
        target = parsed.astimezone(tz)
        while target <= now:
            target += timedelta(days=7)
        return target.isoformat(timespec="seconds")
    return None


def _next_reset(interval: Any, now: Optional[datetime] = None) -> Optional[str]:
    """ISO-8601 UTC instant of the next ``daily``/``weekly``/``monthly`` reset."""
    now = now or datetime.now(timezone.utc)
    name = str(interval or "").strip().lower()
    if name == "daily":
        target = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
    elif name == "weekly":
        days = (7 - now.weekday()) % 7 or 7  # next Monday
        target = (now + timedelta(days=days)).replace(
            hour=0, minute=0, second=0, microsecond=0)
    elif name == "monthly":
        if now.month == 12:
            target = now.replace(year=now.year + 1, month=1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
        else:
            target = now.replace(month=now.month + 1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
    else:
        return None
    return target.astimezone(timezone.utc).isoformat(timespec="seconds")


def _probe_openrouter(pcfg: dict[str, Any], key: str,
                      timeout: float = 30.0) -> dict[str, Any]:
    """Classify an OpenRouter key from ``GET /api/v1/key``.

    Unlike a chat 429, this endpoint reports the exact gate: the free-model
    daily counter (resets at midnight UTC) and any per-key credit budget
    (with ``resets_at``). Using it lets rotation skip a key until its true
    reset instead of guessing from a hand-written refresh.
    """
    base = str(pcfg.get("baseUrl") or "https://openrouter.ai/api/v1").rstrip("/")
    request = urllib.request.Request(
        f"{base}/key", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(65536).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        status = "expired" if exc.code in (401, 403) else "error"
        return {"status": status, "httpStatus": exc.code, "error": text[:240]}
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {"status": "error", "httpStatus": 200,
                "error": "unexpected /key response"}

    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {"status": "active", "httpStatus": 200}

    # A budget that blocks first (per-key cap, workspace budget, etc.).
    budget = data.get("effective_budget")
    if isinstance(budget, dict):
        remaining = budget.get("remaining_usd")
        try:
            blocked = remaining is not None and float(remaining) <= 0
        except (TypeError, ValueError):
            blocked = False
        if blocked:
            until = _parse_dt(budget.get("resets_at")) or _parse_dt(
                _next_reset(budget.get("reset_interval"), now))
            result.update({"status": "quota_exhausted", "gate": "budget"})
            if until is not None:
                result["quotaUntil"] = until.astimezone().isoformat(
                    timespec="seconds")
            return result

    # Free-model daily counter: resets at 00:00 UTC.
    free = data.get("free_model_daily_requests")
    if isinstance(free, dict):
        try:
            remaining = int(free.get("remaining"))
            limit = int(free.get("limit") or 0)
            used = int(free.get("used") or 0)
        except (TypeError, ValueError):
            remaining = limit = used = -1
        if limit > 0:
            result["freeRemaining"] = remaining
            result["freeLimit"] = limit
            result["freeUsed"] = used
        if limit > 0 and remaining <= 0:
            result.update({"status": "quota_exhausted", "gate": "free_daily",
                           "quotaUntil": _next_reset("daily", now)})
            return result
    return result


def _probe_models(pcfg: dict[str, Any], key: str,
                  timeout: float = 30.0) -> dict[str, Any]:
    """Validate a key with ``GET {base}/models`` (no chat request spent).

    A 200 proves the key exists and authenticates; 401/403 means it is really
    rejected. This does **not** reveal quota — callers only fall back to a
    chat probe when they need the quota verdict.
    """
    base = str(pcfg.get("baseUrl") or "").rstrip("/")
    if not base:
        return {"status": "unknown", "httpStatus": None,
                "error": "no baseUrl"}
    request = urllib.request.Request(
        f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(64)
            return {"status": "active", "httpStatus": response.status}
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        status = "expired" if exc.code in (401, 403) else "error"
        return {"status": status, "httpStatus": exc.code, "error": text[:240]}
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}


def _quota_probe_needed(meta: Optional[dict[str, Any]],
                        quota_known: bool = True) -> bool:
    """Whether a key needs a (paid) chat probe to learn its quota verdict.

    Skip it only when the recorded verdict is fresh and still actionable: a
    recently-checked ``active`` key, or a ``quota_exhausted`` key whose reset
    is still in the future. Unknown or stale keys get a real chat probe, as
    does an exhausted key whose window has passed (it may have recovered).

    ``quota_known`` says whether some probe has actually established this
    key's allowance. ``GET /models`` cannot — it answers 200 at 100% used — so
    a fresh ``active`` from it is not evidence of quota and must not skip the
    probe; pass False unless a live usage reading already covers the key.
    """
    if not isinstance(meta, dict):
        return True
    status = str(meta.get("status") or "")
    if status not in ("active", "quota_exhausted"):
        return True
    checked = _parse_dt(meta.get("lastChecked"))
    if checked is None:
        return True
    now = datetime.now(timezone.utc)
    if (now - checked).total_seconds() > _QUOTA_STALE_S:
        return True
    if status == "active":
        return not quota_known
    until = _parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until <= now
    refresh = _parse_dt(meta.get("refresh"))
    if refresh is not None:
        return refresh <= now
    return True


def _probe_key(provider: str, pcfg: dict[str, Any], key: str, model: str,
               meta: Optional[dict[str, Any]] = None,
               force_chat: bool = False) -> dict[str, Any]:
    """Classify a key with the cheapest provider-appropriate probe.

    OpenRouter reports everything from ``GET /key``. For other providers the
    key is first validated with ``GET /models``; a chat request (the only way
    to learn quota) is spent only when the recorded verdict is unknown, stale,
    or due to be re-checked — or when ``force_chat`` is set. A recorded live
    usage reading (its named reset trusted past the freshness window) answers
    the quota question for free, so it is preferred over spending a chat
    request.
    """
    if provider == "openrouter":
        result = _probe_openrouter(pcfg, key)
        result["checkedVia"] = "key"
        return result

    seen = _probe_models(pcfg, key)
    seen["checkedVia"] = "models"
    if seen["status"] != "active":
        return seen
    # ``GET /models`` just proved the key authenticates, but it cannot report
    # allowance. Prefer the recorded usage verdict — trusting a named reset past
    # its freshness window — so a dry key is not re-probed and ``check`` agrees
    # with rotation on the key's state.
    live = _usage_reading(provider, key, allow_reset=True)
    if live is not None:
        return _usage_verdict(live, seen)
    if force_chat or _quota_probe_needed(meta, quota_known=False):
        chat = _probe_chat(provider, pcfg, key, model)
        chat["checkedVia"] = "chat"
        return chat

    # The key authenticates and the recorded quota verdict is still fresh.
    # Reuse it rather than spending a chat request.
    seen["chatSkipped"] = True
    seen["status"] = str(meta.get("status") or "active")
    seen["httpStatus"] = 200
    for field in ("quotaUntil", "gate"):
        if meta.get(field):
            seen[field] = meta[field]
    return seen


def check_keys(provider: Optional[str] = None,
               model: Optional[str] = None,
               force_chat: bool = False) -> dict[str, Any]:
    """Probe a provider's keys and refresh its ``keysgeneral`` metadata.

    Each key is classified ``active`` / ``quota_exhausted`` / ``expired``.
    Entries gain ``lastChecked``, ``status``, ``httpStatus`` and (when known)
    ``quotaUntil``; ``expired`` becomes true only for a genuinely rejected
    key. ``refresh`` is stored as an ISO-8601 next occurrence (a ``fri-1208``
    shorthand or an already-ISO value is rolled forward), and the obsolete
    ``refreshRaw`` copy is removed. OpenRouter keys are checked via
    ``GET /api/v1/key`` so ``quotaUntil`` is the real reset (next UTC midnight
    for the free daily counter, or the budget's ``resets_at``).

    Other providers are validated with ``GET /models``; a chat probe (which is
    the only way to learn quota) is spent only for keys whose recorded verdict
    is unknown, stale, or due for re-checking, or when ``force_chat`` is set.
    ``GET /models`` cannot report allowance, so a fresh live usage reading is
    preferred over spending that chat request, and a fresh ``active`` on its
    own no longer counts as a quota verdict.
    """
    providers = _providers()
    if provider:
        names = [provider]
    else:
        names = [n for n in providers
                 if isinstance(providers.get(n), dict)
                 and providers[n].get("keysgeneral")]
    report: dict[str, Any] = {}
    for name in names:
        pcfg = providers.get(name)
        if not isinstance(pcfg, dict):
            report[name] = {"error": "unknown provider"}
            continue
        probe_model = model or pcfg.get("model") or _CHECK_MODEL.get(name, "")
        if not probe_model and name != "openrouter":
            report[name] = {"error": "no probe model; pass --model"}
            continue
        now = _now_iso()

        cfg = _read_json(secrets_path())
        entry = cfg.get("providers", {}).get(name)
        meta = entry.get("keysgeneral") if isinstance(entry, dict) else None
        meta = meta if isinstance(meta, list) else []
        for item in meta:
            if not isinstance(item, dict):
                continue
            raw = item.get("refresh")
            item.pop("refreshRaw", None)
            iso = _normalize_refresh(raw)
            if iso:
                item["refresh"] = iso
        by_key = {str(item.get("apiKey") or item.get("key") or ""): item
                  for item in meta if isinstance(item, dict)}

        results: list[tuple[str, dict[str, Any]]] = []
        for key in _provider_keys(name, pcfg):
            res = _probe_key(name, pcfg, key, probe_model,
                             meta=by_key.get(key), force_chat=force_chat)
            res["lastSeen"] = now
            if res.get("checkedVia") in ("chat", "key"):
                res["lastChecked"] = now
            res["keyEnd"] = key[-6:]
            results.append((key, res))

        if isinstance(entry, dict):
            if isinstance(meta, list):
                for key, res in results:
                    item = by_key.get(key)
                    if item is None:
                        continue
                    item["lastSeen"] = res["lastSeen"]
                    if res.get("chatSkipped"):
                        # /models validated existence; the quota verdict is a
                        # fresh cached value, so leave lastChecked/status as-is.
                        continue
                    if res["status"] in ("unknown", "error") and str(
                            item.get("status") or "") in (
                                "active", "quota_exhausted", "expired"):
                        # An inconclusive probe (a network blip) must not erase a
                        # definitive verdict recorded earlier.
                        continue
                    if res.get("lastChecked"):
                        item["lastChecked"] = res["lastChecked"]
                    item["status"] = res["status"]
                    if res.get("httpStatus") is not None:
                        item["httpStatus"] = res["httpStatus"]
                    item["expired"] = res["status"] == "expired"
                    if res.get("quotaUntil"):
                        item["quotaUntil"] = res["quotaUntil"]
                    else:
                        item.pop("quotaUntil", None)
                    if res.get("gate"):
                        item["gate"] = res["gate"]
                    else:
                        item.pop("gate", None)
                    for field in ("freeRemaining", "freeLimit", "freeUsed"):
                        if res.get(field) is not None:
                            item[field] = res[field]
                        else:
                            item.pop(field, None)
                _write_json(secrets_path(), cfg, private=True)
        report[name] = {"model": probe_model, "lastChecked": now,
                        "keys": results}
    return report


def _probe_chat(provider: str, pcfg: dict[str, Any], key: str, model: str,
                timeout: float = 45.0) -> dict[str, Any]:
    """One minimal chat call to classify a key.

    ``active`` (200), ``quota_exhausted`` (402/429 — valid key, no free
    allowance) or ``expired`` (401/403 — key rejected).
    """
    base = str(pcfg.get("baseUrl") or "").rstrip("/")
    if not base or not model:
        return {"status": "unknown", "httpStatus": None,
                "error": "no baseUrl or probe model"}
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
    }).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions", data=payload, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(64)
            return {"status": "active", "httpStatus": response.status}
    except urllib.error.HTTPError as exc:
        text = exc.read(600).decode("utf-8", "replace")
        if exc.code in (401, 403):
            status = "expired"
        elif exc.code in (402, 429):
            status = "quota_exhausted"
        else:
            status = "error"
        result: dict[str, Any] = {"status": status, "httpStatus": exc.code,
                                  "error": text[:240]}
        reset = re.search(r"comes back on ([^.]+)\.", text)
        if reset:
            until = _parse_dt(reset.group(1))
            if until is not None:
                result["quotaUntil"] = until.astimezone().isoformat(
                    timespec="seconds")
        return result
    except Exception as exc:  # noqa: BLE001 - a probe never raises
        return {"status": "error", "httpStatus": None,
                "error": f"{type(exc).__name__}: {exc}"[:240]}


# ---------------------------------------------------------------------------
# Manual rotation
# ---------------------------------------------------------------------------
def _key_is_currently_blocked(meta: Optional[dict[str, Any]]) -> bool:
    """Whether cached metadata says a key is still inside a quota window."""
    if not isinstance(meta, dict):
        return False
    if str(meta.get("status") or "") != "quota_exhausted":
        return False
    now = datetime.now(timezone.utc)
    until = _parse_dt(meta.get("quotaUntil"))
    if until is not None:
        return until > now
    refresh = _parse_dt(meta.get("refresh"))
    checked = _parse_dt(meta.get("lastChecked"))
    if refresh is None or checked is None:
        return False
    if (now - checked).total_seconds() > _QUOTA_STALE_S:
        return False
    return refresh > now


def rotate_keys(provider: str, *, brain: Optional[str] = None,
                key: Optional[str] = None, advance: bool = False,
                probe: bool = True, dry_run: bool = False,
                model: Optional[str] = None) -> dict[str, Any]:
    """Manually rotate a provider's key pool and persist the new lead.

    By default the pool is walked in order and the first currently-usable key
    is promoted. Cached quota metadata is reused, so a fresh ``active`` key or
    an exhausted key still inside its window costs no chat request; only an
    unknown/stale key is probed. ``advance`` promotes the key after the current
    lead, and ``key`` pins an exact key (full value, last six characters, or
    the ``keysgeneral`` email). The promoted key becomes ``apiKey`` /
    ``apiKeys[0]`` and any cooldowns for it are cleared.
    """
    providers = _providers()
    pcfg = providers.get(provider)
    if not isinstance(pcfg, dict):
        raise ValueError(f"unknown provider {provider!r}")
    pool = _provider_keys(provider, pcfg)
    if not pool:
        raise ValueError(f"no keys known for provider {provider!r}")
    meta = _keysgeneral_meta(provider)

    def resolve(selector: str) -> str:
        sel = str(selector).strip()
        matches = [k for k in pool if k == sel or k.endswith(sel)]
        if not matches:
            needle = sel.lower()
            matches = [k for k, m in meta.items()
                       if str((m or {}).get("email") or "").lower() == needle
                       and k in pool]
        if len(matches) != 1:
            raise ValueError(
                f"key {selector!r} matched {len(matches)} keys in {provider}")
        return matches[0]

    probe_model = model or pcfg.get("model") or _CHECK_MODEL.get(provider, "")
    checks: list[tuple[str, dict[str, Any]]] = []
    chosen: Optional[str] = None

    if key:
        chosen = resolve(key)
        reordered = [chosen] + [k for k in pool if k != chosen]
    elif advance:
        reordered = pool[1:] + pool[:1]
        chosen = reordered[0]
    else:
        usable = False
        for candidate in pool:
            if not probe:
                if _key_is_currently_blocked(meta.get(candidate)):
                    checks.append((candidate, {"status": "quota_exhausted",
                                               "cached": True}))
                    continue
                chosen = candidate
                usable = True
                checks.append((candidate, {"status": "cached",
                                           "cached": True}))
                break
            if not probe_model:
                raise ValueError(
                    f"no probe model for {provider}; pass --model or --no-probe")
            res = _probe_key(provider, pcfg, candidate, probe_model,
                             meta=meta.get(candidate))
            checks.append((candidate, res))
            if res.get("status") == "active":
                chosen = candidate
                usable = True
                break
        if chosen is None:
            chosen = pool[0]
            checks.append((pool[0], {"status": "none-usable",
                                     "error": "no key probed active; "
                                              "keeping current lead"}))
        if usable:
            reordered = [chosen] + [k for k in pool if k != chosen]
        else:
            reordered = pool

    changed: dict[str, Any] = {}
    affected: list[str] = []
    if not dry_run:
        if provider == "opencode":
            cand = next((c for c in chain("code")
                         if c.provider == provider and c.api_key == chosen), None)
            if cand is not None:
                changed = persist_active("code", cand)
        else:
            changed = {"secrets": str(_merge_secrets(
                provider, reordered, primary=chosen,
                base_url=str(pcfg.get("baseUrl") or "")))}
        targets = [brain] if brain else list(BRAIN_NAMES)
        for name in targets:
            try:
                candidates = chain(name)
            except Exception:  # noqa: BLE001
                continue
            hit = False
            for cand in candidates:
                if cand.provider == provider and cand.api_key == chosen:
                    report_success(name, cand)
                    hit = True
            if hit:
                affected.append(name)

    return {
        "provider": provider,
        "chosen": chosen,
        "chosenEnd": chosen[-6:],
        "order": reordered,
        "orderEnds": [k[-6:] for k in reordered],
        "checks": checks,
        "brains": affected,
        "changed": changed,
        "dryRun": dry_run,
    }


# ---------------------------------------------------------------------------
# Writing config (used by `freeda brain`)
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


def remove_provider(brain: str, provider: str) -> Path:
    """Drop a provider from a brain's chain."""
    existing = [c for c in _file_brains().get(brain, {}).get("chain", [])
                if isinstance(c, dict) and str(c.get("provider")) != provider]
    return save_chain(brain, existing)


def set_provider_keys(provider: str, keys: list[str]) -> Path:
    """Write a provider's key pool into the git-ignored secrets file."""
    keys = [k.strip() for k in keys if k and k.strip()]
    if not provider:
        raise ValueError("a provider name is required")
    if not keys:
        raise ValueError("at least one key is required")
    path = secrets_path()
    cfg = _read_json(path)
    providers = cfg.setdefault("providers", {})
    entry = providers.get(provider)
    if not isinstance(entry, dict):
        entry = {}
        providers[provider] = entry
    entry["apiKeys"] = keys
    entry["apiKey"] = keys[0]
    _write_json(path, cfg, private=True)
    return path
