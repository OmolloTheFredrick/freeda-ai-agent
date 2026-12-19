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
        return ("local · " if _facade().is_local_base_url(raw) else "") + host



# Re-exported lazily (PEP 562): the leaves reference each other through this
# facade, so top-level imports here would circularly break a direct leaf import.
_LEAF_NAMES = {'_LOCAL_HOSTS': 'freeda_app.runtime.brains_chains', '_expand': 'freeda_app.runtime.brains_chains', '_is_deepseek_free_entry': 'freeda_app.runtime.brains_chains', '_keysgeneral_meta_for': 'freeda_app.runtime.brains_chains', '_tokenharbor_deepseek_fallback_index': 'freeda_app.runtime.brains_chains', '_tokenharbor_deepseek_route_choice': 'freeda_app.runtime.brains_chains', 'all_brains': 'freeda_app.runtime.brains_chains', 'chain': 'freeda_app.runtime.brains_chains', 'inherited_from': 'freeda_app.runtime.brains_chains', 'is_local_base_url': 'freeda_app.runtime.brains_chains', 'resolve_candidate_model': 'freeda_app.runtime.brains_chains', 'resolve_model_alias': 'freeda_app.runtime.brains_chains', 'tokenharbor_usage_candidates': 'freeda_app.runtime.brains_chains', '_ACCOUNT_CAP_MARKERS': 'freeda_app.runtime.brains_health', '_MAX_RESET_WAIT_S': 'freeda_app.runtime.brains_health', '_is_enabled': 'freeda_app.runtime.brains_health', '_load_state': 'freeda_app.runtime.brains_health', '_quota_ok': 'freeda_app.runtime.brains_health', '_rank_blocks': 'freeda_app.runtime.brains_health', '_save_state': 'freeda_app.runtime.brains_health', 'account_cap_reached': 'freeda_app.runtime.brains_health', 'classify_error': 'freeda_app.runtime.brains_health', 'current': 'freeda_app.runtime.brains_health', 'exhausted_message': 'freeda_app.runtime.brains_health', 'health': 'freeda_app.runtime.brains_health', 'next_available': 'freeda_app.runtime.brains_health', 'next_recovery': 'freeda_app.runtime.brains_health', 'order': 'freeda_app.runtime.brains_health', 'prune_state': 'freeda_app.runtime.brains_health', 'report_failure': 'freeda_app.runtime.brains_health', 'report_success': 'freeda_app.runtime.brains_health', 'reset_at_from_error': 'freeda_app.runtime.brains_health', 'reset_cooldowns': 'freeda_app.runtime.brains_health', 'should_rotate': 'freeda_app.runtime.brains_health', 'tokenharbor_deepseek_free_quota_error': 'freeda_app.runtime.brains_health', 'upcoming': 'freeda_app.runtime.brains_health', '_TOKENHARBOR_NEAR_SWITCH_REFRESH_PCT': 'freeda_app.runtime.brains_usage', '_USAGE_REFRESH_S': 'freeda_app.runtime.brains_usage', '_iso_from_epoch': 'freeda_app.runtime.brains_usage', '_keysgeneral_meta': 'freeda_app.runtime.brains_usage', '_live_usage_blocked': 'freeda_app.runtime.brains_usage', '_merge_secrets': 'freeda_app.runtime.brains_usage', '_record_usage_reset': 'freeda_app.runtime.brains_usage', '_recorded_quota_blocked': 'freeda_app.runtime.brains_usage', '_today_tokens': 'freeda_app.runtime.brains_usage', '_usage_exhausted': 'freeda_app.runtime.brains_usage', '_usage_ident': 'freeda_app.runtime.brains_usage', '_usage_probe_module': 'freeda_app.runtime.brains_usage', '_usage_rank': 'freeda_app.runtime.brains_usage', '_usage_reading': 'freeda_app.runtime.brains_usage', '_usage_refresh_enabled': 'freeda_app.runtime.brains_usage', '_usage_reset_at': 'freeda_app.runtime.brains_usage', '_usage_used_pct': 'freeda_app.runtime.brains_usage', '_usage_verdict': 'freeda_app.runtime.brains_usage', '_write_opencode': 'freeda_app.runtime.brains_usage', 'daily_budget': 'freeda_app.runtime.brains_usage', 'import_opencode': 'freeda_app.runtime.brains_usage', 'import_pyclaw': 'freeda_app.runtime.brains_usage', 'limit_reached': 'freeda_app.runtime.brains_usage', 'persist_active': 'freeda_app.runtime.brains_usage', 'provider_keys': 'freeda_app.runtime.brains_usage', 'quota_blocked': 'freeda_app.runtime.brains_usage', 'refresh_usage': 'freeda_app.runtime.brains_usage', 'sync_opencode': 'freeda_app.runtime.brains_usage', '_CHECK_MODEL': 'freeda_app.runtime.brains_probe', '_MONTHS': 'freeda_app.runtime.brains_probe', '_QUOTA_STALE_S': 'freeda_app.runtime.brains_probe', '_WEEKDAYS': 'freeda_app.runtime.brains_probe', '_key_is_currently_blocked': 'freeda_app.runtime.brains_probe', '_next_reset': 'freeda_app.runtime.brains_probe', '_normalize_refresh': 'freeda_app.runtime.brains_probe', '_now_iso': 'freeda_app.runtime.brains_probe', '_parse_dt': 'freeda_app.runtime.brains_probe', '_probe_chat': 'freeda_app.runtime.brains_probe', '_probe_key': 'freeda_app.runtime.brains_probe', '_probe_models': 'freeda_app.runtime.brains_probe', '_probe_openrouter': 'freeda_app.runtime.brains_probe', '_quota_probe_needed': 'freeda_app.runtime.brains_probe', 'check_keys': 'freeda_app.runtime.brains_probe', 'remove_provider': 'freeda_app.runtime.brains_probe', 'rotate_keys': 'freeda_app.runtime.brains_probe', 'save_chain': 'freeda_app.runtime.brains_probe', 'set_head': 'freeda_app.runtime.brains_probe', 'set_provider_keys': 'freeda_app.runtime.brains_probe', '_file_brains': 'freeda_app.runtime.brains_config', '_keysgeneral_keys': 'freeda_app.runtime.brains_config', '_migrate_brains': 'freeda_app.runtime.brains_config', '_opencode_key_pool': 'freeda_app.runtime.brains_config', '_opencode_path': 'freeda_app.runtime.brains_config', '_opencode_providers': 'freeda_app.runtime.brains_config', '_provider_key_env': 'freeda_app.runtime.brains_config', '_provider_keys': 'freeda_app.runtime.brains_config', '_providers': 'freeda_app.runtime.brains_config', '_pyclaw_path': 'freeda_app.runtime.brains_config', '_pyclaw_providers': 'freeda_app.runtime.brains_config', '_read_json': 'freeda_app.runtime.brains_config', '_repo_config': 'freeda_app.runtime.brains_config', '_repo_dir': 'freeda_app.runtime.brains_config', '_secrets_providers': 'freeda_app.runtime.brains_config', '_state_path': 'freeda_app.runtime.brains_config', '_usage_cache_path': 'freeda_app.runtime.brains_config', '_usage_path': 'freeda_app.runtime.brains_config', '_user_config': 'freeda_app.runtime.brains_config', '_write_json': 'freeda_app.runtime.brains_config', 'load_brains': 'freeda_app.runtime.brains_config', 'secrets_path': 'freeda_app.runtime.brains_config'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    return sys.modules[__name__]
