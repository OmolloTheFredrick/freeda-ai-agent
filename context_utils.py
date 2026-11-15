"""Context window sizes for every model Freeda can talk to.

A chat completion never tells us the context *limit* -- only how many tokens
were used. This module maps ``(provider, model)`` to that limit so the
workspace gauge can show an honest percentage instead of guessing.

Design rules:

  * Known models are hardcoded. A live API lookup is unreliable for Token
    Harbor (no ``/models`` endpoint) and unnecessary for OpenRouter (the
    models we use rarely change).
  * Unknown models fall back to a **conservative** default so Freeda never
    silently oversells the remaining room.
  * The local MLX default is 32,768, not the model's theoretical 262,144:
    the server fits the KV cache on this Mac, so the lower number is the
    honest one.

Everything the rest of Freeda needs lives here: the window lookup, the
percentage/format helpers, and :func:`context_info`, the single dict the UI
and the bridge both consume.
"""

from __future__ import annotations

import threading
from typing import Optional

# ---------------------------------------------------------------------------
# Conservative fallback
# ---------------------------------------------------------------------------
DEFAULT_CONTEXT = 8_192
"""Used when no specific mapping exists. Deliberately small: an early warning
beats a silent overflow."""


# ---------------------------------------------------------------------------
# Per-provider model -> context window (in tokens)
# ---------------------------------------------------------------------------
CONTEXT_WINDOWS: dict[str, dict[str, int]] = {
    # GitHub Copilot (code-mode backend). copilot_agent adds every model's
    # real window from list_models() at runtime; these are only fallbacks.
    "copilot": {
        "auto": 128_000,
    },
    # OpenAI Codex (code-mode backend); the real window arrives with each turn.
    "codex": {
        "default": 258_400,
    },
    # Local MLX (Qwen3.5-9B-MLX-4bit). The model supports far more, but the
    # MLX server fits the KV cache on an 18GB Mac, so 32,768 is the safe cap.
    "mlx": {
        "qwen/qwen3.5-9b": 32_768,
        "qwen3.5-9b-mlx-4bit": 32_768,
        "lmstudio-community/qwen3.5-9b-mlx-4bit": 32_768,
    },
    # The LM Studio server (non-MLX path).
    "lmstudio": {
        "qwen/qwen3.5-9b": 32_768,
    },
    # Token Harbor (free tier).
    "tokenharbor": {
        "deepseek-v4.1-flash:free": 1_048_576,
        "deepseek-v4-flash:free": 1_000_000,
    },
    # OpenRouter (free tier).
    "openrouter": {
        "nvidia/nemotron-3.5-super-vl:free": 1_048_576,
        "nvidia/nemotron-3.5-super-vl-120b-a12b:free": 1_048_576,
    },
    # Native OpenCode (code-mode telemetry).
    "opencode": {
        "beam-free": 128_000,
        "deepseek-v4.1-flash-free": 128_000,
    },
}

#: Common spellings of the provider names above.
PROVIDER_ALIASES = {
    "local": "mlx",
    "mlx-openai-server": "mlx",
    "lm-studio": "lmstudio",
    "th": "tokenharbor",
    "token-harbor": "tokenharbor",
    "or": "openrouter",
}

#: A representative model per provider, used when only the provider is known
#: (for example sizing a historic session whose transcript names no model).
PROVIDER_DEFAULT_MODEL = {
    "mlx": "qwen3.5-9b-mlx-4bit",
    "lmstudio": "qwen/qwen3.5-9b",
    "tokenharbor": "deepseek-v4.1-flash:free",
    "openrouter": "nvidia/nemotron-3.5-super-vl-120b-a12b:free",
    "opencode": "beam-free",
    "copilot": "auto",
    "codex": "default",
}


# ---------------------------------------------------------------------------
# Lookup
# ---------------------------------------------------------------------------
def _norm_provider(provider: str) -> str:
    name = (provider or "").strip().lower()
    return PROVIDER_ALIASES.get(name, name)


def _lookup(provider: str, model_id: str) -> Optional[int]:
    """Return a specific window, or ``None`` when the pair is unknown."""
    model = (model_id or "").strip()
    if not model:
        return None
    found = _lookup_in(CONTEXT_WINDOWS.get(_norm_provider(provider), {}), model)
    if found is not None:
        return found
    # The provider label is often a transport ("openai", a custom OpenCode
    # provider) rather than one of ours; a model we know elsewhere still has
    # the same window.
    for table in CONTEXT_WINDOWS.values():
        found = _lookup_in(table, model, fuzzy=False)
        if found is None:
            found = _tail_match(table, model)
        if found is not None:
            return found
    return None


def _tail_match(table: dict[str, int], model: str) -> Optional[int]:
    """Exact match on the last path segment (``org/Model`` or a local path)."""
    tail = model.lower().rsplit("/", 1)[-1]
    for key, value in table.items():
        if key.lower().rsplit("/", 1)[-1] == tail:
            return value
    return None


def _lookup_in(table: dict[str, int], model: str, fuzzy: bool = True) -> Optional[int]:
    if not table:
        return None

    if model in table:  # exact
        return table[model]

    lower = model.lower()
    for key, value in table.items():  # case-insensitive exact
        if key.lower() == lower:
            return value

    if not fuzzy:
        return None
    # Suffix match: an MLX model can appear as a full filesystem path, e.g.
    # "/Users/.../Qwen3.5-9B-MLX-4bit" should match "qwen3.5-9b-mlx-4bit".
    tail = lower.rsplit("/", 1)[-1]
    for key, value in table.items():
        key_tail = key.lower().rsplit("/", 1)[-1]
        if tail == key_tail or tail.startswith(key_tail) or key_tail.startswith(tail):
            return value
    return None


def get_context_window(provider: str, model_id: str) -> int:
    """Return the context window (tokens) for a provider/model pair.

    Falls back to :data:`DEFAULT_CONTEXT` for unknown models; use
    :func:`is_known_model` to tell a real mapping from the fallback.
    """
    return _lookup(provider, model_id) or DEFAULT_CONTEXT


def is_known_model(provider: str, model_id: str) -> bool:
    """True when we have a real mapping for this provider/model pair."""
    return _lookup(provider, model_id) is not None


def provider_window(provider: str) -> int:
    """Best-effort window for a provider when the model is not known."""
    return _lookup(provider, PROVIDER_DEFAULT_MODEL.get(_norm_provider(provider), "")) or DEFAULT_CONTEXT


# ---------------------------------------------------------------------------
# Derived values
# ---------------------------------------------------------------------------
def context_percent(provider: str, model_id: str, used_tokens: int) -> float:
    """Percentage of the context window used, clamped to ``[0, 100]``."""
    limit = get_context_window(provider, model_id)
    if limit <= 0:
        return 0.0
    return max(0.0, min(100.0, (int(used_tokens or 0) / limit) * 100.0))


def context_remaining(provider: str, model_id: str, used_tokens: int) -> int:
    """Tokens left before the limit (never negative)."""
    return max(0, get_context_window(provider, model_id) - int(used_tokens or 0))


def _fmt(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".rstrip("0").rstrip(".")
    if n >= 1_000:
        return f"{n / 1_000:.1f}k".rstrip("0").rstrip(".")
    return str(n)


def format_usage(provider: str, model_id: str, used_tokens: int) -> str:
    """Human-readable usage, e.g. ``'8.4k / 32k (26.3%)'``."""
    limit = get_context_window(provider, model_id)
    pct = context_percent(provider, model_id, used_tokens)
    return f"{_fmt(int(used_tokens or 0))} / {_fmt(limit)} ({pct:.1f}%)"


def tokens_per_second(tokens: int, elapsed_seconds: float) -> float:
    """Tokens per second, rounded to one decimal. Safe for tiny/zero inputs."""
    if elapsed_seconds is None or elapsed_seconds <= 0.001 or tokens <= 0:
        return 0.0
    return round(int(tokens) / float(elapsed_seconds), 1)


def format_tps(tps: float) -> str:
    """Human-readable throughput, e.g. ``'42.3 tok/s'``; ``'--'`` when unknown."""
    if not tps or tps <= 0:
        return "--"
    return f"{float(tps):.1f} tok/s"


def context_info(provider: str, model_id: str, used_tokens: int, *,
                 tps: Optional[float] = None,
                 elapsed: Optional[float] = None) -> dict:
    """The one dict every caller shares: the gauge, the bridge and the log.

    Keys: ``used``, ``limit``, ``percent``, ``remaining``, ``display``,
    ``tps``, ``tps_display``, ``provider``, ``model`` and ``known_model``
    (False means the limit above is the conservative fallback, not a real
    measurement). ``elapsed`` is included only when the caller measured it.

    When the model is unknown but the *provider* is one we know, the
    provider's representative window is used instead of the tiny generic
    fallback -- a session loaded from its filename alone still gets an
    honest bar.
    """
    used = max(0, int(used_tokens or 0))
    model = str(model_id or "")
    known = is_known_model(provider, model)
    if not known and not model:
        representative = PROVIDER_DEFAULT_MODEL.get(_norm_provider(provider), "")
        if representative and is_known_model(provider, representative):
            model = representative
            known = True
    limit = get_context_window(provider, model)
    rate = max(0.0, float(tps or 0.0))
    info = {
        "used": used,
        "limit": limit,
        "percent": round(context_percent(provider, model, used), 1),
        "remaining": max(0, limit - used),
        "display": format_usage(provider, model, used),
        "tps": round(rate, 1),
        "tps_display": format_tps(rate),
        "provider": _norm_provider(provider),
        "model": model,
        "known_model": known,
    }
    if elapsed is not None:
        info["elapsed"] = round(float(elapsed), 2)
    return info


# ---------------------------------------------------------------------------
# Token estimation (fallback when the provider reports no usage)
# ---------------------------------------------------------------------------
_encoder = None
_encoder_lock = threading.Lock()
_encoder_failed = False


def estimate_tokens(text: str, model: str = "cl100k_base") -> int:
    """Estimate tokens in ``text`` with tiktoken, falling back to a ratio.

    Used for code mode (OpenCode reports no usage) and as a last resort when
    a provider omits the usage block. The encoder is cached; if tiktoken is
    unavailable the classic ~3.5 chars/token heuristic is used instead.
    """
    global _encoder, _encoder_failed
    if not text:
        return 0
    if not _encoder_failed:
        with _encoder_lock:
            if _encoder is None and not _encoder_failed:
                try:
                    import tiktoken

                    _encoder = tiktoken.get_encoding(model)
                except Exception:  # noqa: BLE001 - offline or missing package
                    _encoder_failed = True
    if _encoder is not None:
        try:
            return len(_encoder.encode(text))
        except Exception:  # noqa: BLE001 - fall through to the ratio
            pass
    return max(1, int(len(str(text)) / 3.5))
