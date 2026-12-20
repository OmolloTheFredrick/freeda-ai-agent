"""Model alias resolution and _bf().chain expansion for the brain registry.

Extracted from ``brains`` — local base-URL detection, model aliases and
turning a brain's config entries into ordered Candidates."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional


def _bf():
    """The brains facade, lazily — constants, _bf().Candidate and sibling-leaf names
    resolve through it."""
    import sys
    return sys.modules.get("freeda_app.runtime.brains") or __import__("freeda_app.runtime.brains", fromlist=["x"])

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
    cfg = _bf()._read_json(_bf()._repo_config())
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
            providers: dict[str, Any]) -> list[_bf().Candidate]:
    provider = str(entry.get("provider") or "").strip()
    if not provider:
        return []
    pcfg = providers.get(provider)
    pcfg = pcfg if isinstance(pcfg, dict) else {}

    base_url = str(
        entry.get("baseUrl")
        or os.environ.get(_bf()._provider_key_env(provider).replace("_API_KEY", "_BASE_URL"))
        or pcfg.get("baseUrl")
        or ""
    ).rstrip("/")
    model = str(entry.get("model") or pcfg.get("model") or _bf().DEFAULT_MODELS.get(provider) or "")
    # A provider-only entry with no configured/default model is malformed.
    # Keeping it in the _bf().chain lets code mode turn it into ``provider/`` and
    # send that invalid reference to OpenCode (for example, ``check/``).
    if not model.strip():
        return []

    if entry.get("apiKey"):
        keys = [str(entry["apiKey"])]
    elif entry.get("keyIndex") is not None:
        pool = _bf()._provider_keys(provider, pcfg)
        idx = int(entry["keyIndex"])
        keys = [pool[idx] if 0 <= idx < len(pool) else pool[0]]
    else:
        keys = _bf()._provider_keys(provider, pcfg)

    total = len(keys)
    meta = _bf()._keysgeneral_meta(provider)
    out: list[_bf().Candidate] = []
    for i, key in enumerate(keys):
        account = ("" if entry.get("_redactAccount") else
                   str((meta.get(key) or {}).get("email") or "").strip())
        out.append(_bf().Candidate(brain=brain, provider=provider, model=model,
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
    keys = _bf()._provider_keys("tokenharbor", provider_config)
    metadata = _keysgeneral_meta_for(provider_config)
    marked = [index for index, key in enumerate(keys)
              if metadata.get(key, {}).get(_bf().TOKENHARBOR_DEEPSEEK_FALLBACK_MARKER)
              is True]
    return marked[0] if len(marked) == 1 else None


def _tokenharbor_deepseek_route_choice(
        provider_config: dict[str, Any]) -> Optional[tuple[int, str]]:
    """Select one usable free key, or the marked paid key if all are ≥99%."""
    keys = _bf()._provider_keys("tokenharbor", provider_config)
    paid_index = _tokenharbor_deepseek_fallback_index(provider_config)
    if paid_index is None or not keys:
        return None
    available: list[tuple[float, int]] = []
    unknown: list[int] = []
    for index, key in enumerate(keys):
        reading = _bf()._usage_reading("tokenharbor", key, allow_reset=True)
        used = _bf()._usage_used_pct(reading) if reading is not None else None
        if used is None:
            probe_cand = _bf().Candidate(
                brain="think", provider="tokenharbor",
                model=_bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                base_url=str(provider_config.get("baseUrl") or "").rstrip("/"),
                api_key=key, key_index=index, key_count=len(keys))
            if _bf()._recorded_quota_blocked(probe_cand):
                continue
            # Unknown is not exhausted. Probe first, then let the free request
            # be the fallback if the reading remains unavailable.
            unknown.append(index)
        elif not _bf()._usage_exhausted(reading, threshold=_bf().TOKENHARBOR_FREE_SWITCH_PCT):
            available.append((used, index))
    if available:
        _used, index = min(available)
        return index, _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL
    if unknown:
        return unknown[0], _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL
    return paid_index, _bf().TOKENHARBOR_DEEPSEEK_PAID_MODEL


def _is_deepseek_free_entry(entry: dict[str, Any],
                            providers: dict[str, Any]) -> bool:
    provider = str(entry.get("provider") or "").strip()
    pcfg = providers.get(provider)
    pcfg = pcfg if isinstance(pcfg, dict) else {}
    model = str(entry.get("model") or pcfg.get("model")
                or _bf().DEFAULT_MODELS.get(provider) or "")
    return provider == "tokenharbor" and model == _bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL


def chain(brain: str) -> list[_bf().Candidate]:
    """The ordered, de-duplicated candidates for ``brain``."""
    block = _bf().load_brains()
    entry = block.get(brain)
    if not isinstance(entry, dict) and brain in _bf()._INHERITS:
        entry = block.get(_bf()._INHERITS[brain])
    if not isinstance(entry, dict):
        return []
    raw = entry.get("chain")
    if not isinstance(raw, list):
        return []
    providers = _bf()._providers()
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
    out: list[_bf().Candidate] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        selected_item = item
        if (route_enabled and route_choice is not None and
                str(item.get("provider") or "").strip() == "tokenharbor"):
            # All TokenHarbor free-model candidates in this _bf().chain share one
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


def all_brains() -> dict[str, list[_bf().Candidate]]:
    return {brain: _bf().chain(brain) for brain in _bf().BRAIN_NAMES}


def tokenharbor_usage_candidates() -> list[_bf().Candidate]:
    """Probe every key's shared free allowance when the DeepSeek route is on."""
    providers = _bf()._providers()
    pcfg = providers.get("tokenharbor")
    if not isinstance(pcfg, dict):
        return []
    if _tokenharbor_deepseek_fallback_index(pcfg) is None:
        return []
    block = _bf().load_brains()
    if not any(
            isinstance(entry, dict) and isinstance(entry.get("chain"), list) and
            any(isinstance(item, dict) and _is_deepseek_free_entry(item, providers)
                and not item.get("apiKey") and item.get("keyIndex") is None
                for item in entry["chain"])
            for entry in block.values()):
        return []
    keys = _bf()._provider_keys("tokenharbor", pcfg)
    base_url = str(pcfg.get("baseUrl") or "").rstrip("/")
    return [_bf().Candidate(brain="think", provider="tokenharbor",
                      model=_bf().TOKENHARBOR_DEEPSEEK_FREE_MODEL,
                      base_url=base_url, api_key=key, key_index=index,
                      key_count=len(keys))
            for index, key in enumerate(keys) if key]


def inherited_from(brain: str) -> Optional[str]:
    """The brain ``brain`` inherits from when it has no block of its own.

    ``None`` when the brain has its own _bf().chain (or never inherits). The CLI uses
    this to show a tier as "inherits think" rather than echo the parent _bf().chain.
    """
    parent = _bf()._INHERITS.get(brain)
    if parent is None:
        return None
    entry = _bf().load_brains().get(brain)
    if isinstance(entry, dict):
        return None
    return parent



