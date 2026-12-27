"""Rate-limit and shared-turn-lock helpers for the local-qwen client.
Extracted from ``local_qwen_client``; facade-routed."""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _release_shared_turn_lock(fh: Any) -> None:
    if fh is None:
        return
    import fcntl
    try:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()
    except OSError:
        pass


def _lock_owner(backend: str) -> str:
    """Name the device + backend that holds a folder lock."""
    try:
        from freeda_app.shared import surface

        return surface.turn_owner(backend)
    except Exception:  # noqa: BLE001 - a label must never break a turn
        return backend


def _waiting_notice(emit: Callable[..., None]) -> Callable[[str], None]:
    """Tell the UI a code turn is queued behind another agent's folder lock."""
    def tell(other: str) -> None:
        emit("notice", tone="info", icon="lock", label=f"Waiting for {other}",
             detail="Another agent is editing this project folder; this turn starts when it finishes.")
    return tell


def _emitter(on_event: Optional[Callable[[str, dict], None]]) -> Callable[..., None]:
    def emit(kind: str, **payload: Any) -> None:
        if on_event is not None:
            try:
                on_event(kind, payload)
            except Exception:
                pass
    return emit


def _rate_limit_headers(exc: Exception) -> dict[str, str]:
    """A case-insensitive header map off an SDK or urllib exception, if any.

    The OpenAI SDK keeps headers on ``exc.response.headers``; ``urllib`` keeps
    them on ``exc.headers`` (an ``email.message.Message``). Anything else (a bare
    text error, an OpenCode stderr line) yields ``{}``.
    """
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers is None:
        headers = getattr(exc, "headers", None)
    if headers is None:
        return {}
    try:
        return {str(k).lower(): str(v) for k, v in headers.items()}
    except Exception:  # noqa: BLE001 - a header sniff must never break a call
        try:
            return {str(k).lower(): str(v) for k, v in dict(headers).items()}
        except Exception:  # noqa: BLE001
            return {}


def _reset_epoch(value: Any) -> Optional[float]:
    """A Unix epoch from a header value, accepting seconds or milliseconds."""
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    # A millisecond epoch is ~1e12; a second epoch ~1e9.
    return num / 1000.0 if num > 1e11 else num


def _retry_after_seconds(exc: Exception) -> str:
    """Best-effort retry delay: ``Retry-After``, else ``X-RateLimit-Reset``.

    OpenRouter answers a 429 with no ``Retry-After`` but an ``X-RateLimit-Reset``
    epoch. Reading it here turns the old ``"unknown"`` — which made ``brains``
    fall back to a blind exponential backoff — into the provider's real reset.
    """
    headers = _facade()._rate_limit_headers(exc)
    value = headers.get("retry-after")
    if value:
        return str(value).strip()
    epoch = _facade()._reset_epoch(headers.get("x-ratelimit-reset"))
    if epoch is not None:
        return str(max(0, int(round(epoch - time.time()))))
    return "unknown"


def _rate_limit_reset_hint(exc: Exception) -> str:
    """``" x-ratelimit-reset=<epoch>"`` when a header names a future reset.

    ``brains.reset_at_from_error`` matches this token, so the candidate's
    cooldown ends exactly when the provider says instead of after a blind
    backoff. Empty when no usable header is present.
    """
    epoch = _facade()._reset_epoch(_facade()._rate_limit_headers(exc).get("x-ratelimit-reset"))
    if epoch is not None and epoch > time.time():
        return f" x-ratelimit-reset={int(epoch)}"
    return ""


def _rate_limit_error(provider: str, model: str, exc: Exception,
                      *, prefix: str = "") -> _facade().RateLimitAPIError:
    """One ``RateLimitAPIError`` carrying the provider's own reset when given."""
    retry_after = _facade()._retry_after_seconds(exc)
    lead = prefix or f"Rate limited by {provider} ({model})."
    message = f"{lead} Retry after {retry_after}s.{_facade()._rate_limit_reset_hint(exc)}"
    return _facade().RateLimitAPIError(message, provider=provider, model=model,
                             retry_after=retry_after)


def _is_rate_limit_error(exc: Exception) -> bool:
    """Recognize common SDK, urllib, and textual HTTP 429 errors."""
    if isinstance(exc, _facade().RateLimitError):
        return True
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return True
    if (getattr(exc, "status_code", None) or getattr(exc, "code", None)) == 429:
        return True
    text = str(exc).lower()
    # OpenCode reports its own throttles by name (``AI.Error.RateLimit``), which
    # carries no space, so match the joined form too.
    return ("429" in text or "rate limit" in text or "rate-limit" in text
            or "ratelimit" in text or "too many requests" in text)


def _handle_rate_limit(exc: Exception, provider: str, model: str,
                       emit: Optional[Callable[..., None]] = None) -> bool:
    """Report a throttle without allowing logging/UI failures to mask it."""
    try:
        if not _facade()._is_rate_limit_error(exc):
            return False
        retry_after = _facade()._retry_after_seconds(exc)
        _facade().logger.warning("Rate limit hit! Provider: %s | Model: %s | Retry after: %ss",
                       provider, model, retry_after)
        message = f"Rate limited by {provider}. Retry after {retry_after}s."
        try:
            print(f"\n[Freeda] ⚠️ {message}\n", flush=True)
        except Exception:
            pass
        if emit is not None:
            try:
                emit("error", error=message)
            except Exception:
                pass
        return True
    except Exception:  # noqa: BLE001 - reporting must never break a call
        return False


def reset_turn_taint() -> None:
    """Clear the process-global taint flag at the start of a turn.

    A tool that read outside content (for example a career search) marks the
    process tainted so the memory extractor only proposes. That flag must not
    survive into the next turn, or ordinary memory writes would silently stop
    (decision 0162).
    """
    try:
        from freeda_app.tools import memory_file_tools

        memory_file_tools.set_tainted(False)
    except Exception:  # noqa: BLE001 - taint is best effort
        pass

