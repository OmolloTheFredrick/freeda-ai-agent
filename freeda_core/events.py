"""A tiny in-process event bus for the owner's own hooks.

Owner-authored Python can react to things Freeda does — a notification being
added now, a reminder coming due later — without a fixed feature for each. A
handler is a plain callable ``fn(kind, payload)`` subscribed to one kind, or to
``"*"`` to receive every kind. Handlers named in ``FREEDA_EVENT_HOOKS``
(``module:function[,module:function...]``) are imported and subscribed at process
start.

Off unless ``FREEDA_EVENTS`` is a true word, so a build with the flag off behaves
exactly as before: :func:`emit` is then a no-op. In-memory only; nothing on disk.
Standard library only.
"""
from __future__ import annotations

import importlib
import os
import sys
from typing import Any, Callable

#: A handler receives ``(kind, payload)``.
Handler = Callable[[str, dict], None]

ENV_FLAG = "FREEDA_EVENTS"
ENV_HOOKS = "FREEDA_EVENT_HOOKS"
_TRUE = {"1", "true", "yes", "on"}

#: The special kind that receives every event.
ALL = "*"

#: kind -> handlers; kept as module state on purpose (the bus is per-process).
_SUBSCRIBERS: dict[str, list[Handler]] = {}
#: Hook specs already loaded, so :func:`load_hooks` is idempotent.
_LOADED: set[str] = set()


def enabled() -> bool:
    """The bus is off unless ``FREEDA_EVENTS`` is a true word."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def subscribe(kind: str, fn: Handler) -> None:
    """Register ``fn`` for ``kind`` (or ``"*"`` for every kind). Idempotent."""
    key = str(kind or "").strip() or ALL
    handlers = _SUBSCRIBERS.setdefault(key, [])
    if fn not in handlers:
        handlers.append(fn)


def unsubscribe(kind: str, fn: Handler) -> None:
    """Remove ``fn`` from ``kind`` if it is there."""
    key = str(kind or "").strip() or ALL
    try:
        _SUBSCRIBERS.get(key, []).remove(fn)
    except ValueError:
        pass


def clear() -> None:
    """Drop every subscription and forget the loaded specs (used by tests)."""
    _SUBSCRIBERS.clear()
    _LOADED.clear()


def emit(kind: str, **payload: Any) -> int:
    """Deliver ``payload`` to every handler for ``kind`` and for ``"*"``.

    Returns how many handlers ran. A no-op returning 0 unless the bus is enabled.
    A handler that raises never stops the other handlers or the caller.
    """
    if not enabled():
        return 0
    key = str(kind or "").strip()
    if not key:
        return 0
    handlers = list(_SUBSCRIBERS.get(key, ())) + list(_SUBSCRIBERS.get(ALL, ()))
    ran = 0
    for fn in handlers:
        try:
            fn(key, dict(payload))
        except Exception as exc:  # noqa: BLE001 - one hook must not stop the rest
            print(f"[events] hook {getattr(fn, '__qualname__', fn)} failed on "
                  f"{key!r}: {type(exc).__name__}: {exc}", file=sys.stderr)
        ran += 1
    return ran


def _resolve(spec: str) -> Handler:
    """Turn ``module:function`` into the callable it names."""
    module_name, _, attr = str(spec or "").partition(":")
    module_name, attr = module_name.strip(), attr.strip()
    if not module_name or not attr:
        raise ValueError(f"hook {spec!r} is not 'module:function'")
    fn = getattr(importlib.import_module(module_name), attr, None)
    if not callable(fn):
        raise ValueError(f"hook {spec!r} does not name a callable")
    return fn


def load_hooks(spec: str | None = None) -> list[str]:
    """Subscribe the hooks named by ``spec`` (default ``FREEDA_EVENT_HOOKS``).

    Each entry is ``module:function``; the handler receives every kind. Empty
    (and [] returned) unless the bus is enabled. Safe to call more than once: a
    spec already loaded is skipped, and a bad spec is reported but never raises.
    Returns the specs loaded this call.
    """
    if not enabled():
        return []
    raw = spec if spec is not None else os.environ.get(ENV_HOOKS, "")
    loaded: list[str] = []
    for entry in str(raw or "").split(","):
        entry = entry.strip()
        if not entry or entry in _LOADED:
            continue
        try:
            subscribe(ALL, _resolve(entry))
        except Exception as exc:  # noqa: BLE001 - a bad hook must not stop startup
            print(f"[events] could not load hook {entry!r}: "
                  f"{type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        _LOADED.add(entry)
        loaded.append(entry)
    return loaded
