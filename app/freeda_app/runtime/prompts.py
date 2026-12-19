"""Freeda's system prompts, loaded from ``freeda_app/data/freeda.prompts.json``.

The JSON at the repo root is the single place every prompt Freeda sends to a
model is defined and edited (see ``docs/decisions/0060``). Modules read it
through :func:`get` / :func:`values` / :func:`render` instead of hard-coding
the text, so a prompt can be reviewed and changed in one file.

The file is re-read whenever it changes on disk, but callers that bind a module
constant (``S = prompts.get(...)``) capture the value at import, so a surface
restart is what makes an edit apply. The path can be overridden with
``FREEDA_PROMPTS_FILE``.

A missing or malformed file (or a missing key) raises :class:`PromptsError`
naming the file and key, rather than silently sending an empty system prompt.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parent.parent / "data"
_DEFAULT_PATH = _REPO / "freeda.prompts.json"


class PromptsError(RuntimeError):
    """The prompts file or a requested key is missing or malformed."""


_lock = threading.Lock()
_cache: Optional[dict[str, Any]] = None
_cache_sig: tuple = ()
_cache_path: Optional[Path] = None


def path() -> Path:
    """The prompts file in use (``FREEDA_PROMPTS_FILE`` wins)."""
    override = os.environ.get("FREEDA_PROMPTS_FILE")
    return Path(override).expanduser() if override else _DEFAULT_PATH


def _load() -> dict[str, Any]:
    global _cache, _cache_sig, _cache_path
    src = path()
    try:
        stat = src.stat()
        sig = (str(src), stat.st_mtime_ns, stat.st_size)
    except OSError as exc:
        raise PromptsError(f"prompts file not found: {src}") from exc
    with _lock:
        if _cache is not None and _cache_sig == sig and _cache_path == src:
            return _cache
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PromptsError(f"cannot read prompts file {src}: {exc}") from exc
    prompts = data.get("prompts")
    if not isinstance(prompts, dict):
        raise PromptsError(f"{src} has no 'prompts' object")
    with _lock:
        _cache = prompts
        _cache_sig = sig
        _cache_path = src
    return prompts


def reload() -> None:
    """Drop the cache so the next read re-loads the file (used by tests)."""
    global _cache
    with _lock:
        _cache = None


def _entry(key: str) -> dict[str, Any]:
    entry = _load().get(key)
    if not isinstance(entry, dict):
        raise PromptsError(f"prompt {key!r} is not in {path()}")
    return entry


def keys() -> list[str]:
    """Every prompt key in the file, sorted."""
    return sorted(_load())


def get(key: str) -> str:
    """The prompt text for ``key`` (a template if it has placeholders)."""
    text = _entry(key).get("text")
    if not isinstance(text, str) or not text:
        raise PromptsError(f"prompt {key!r} has no text")
    return text


def values(key: str) -> dict[str, str]:
    """The ``values`` mapping for a dict prompt such as ``mode.notes``."""
    vals = _entry(key).get("values")
    if not isinstance(vals, dict):
        raise PromptsError(f"prompt {key!r} has no values")
    return {str(k): str(v) for k, v in vals.items()}


class _Fields(dict):
    def __missing__(self, name: str) -> str:
        raise PromptsError(f"prompt placeholder {{{name}}} has no value")


def render(key: str, /, **fields: Any) -> str:
    """``get(key)`` with ``{placeholders}`` filled from ``fields``.

    ``format_map`` never re-scans braces inside the substituted values, so a
    name or path containing ``{`` or ``}`` is safe.
    """
    return get(key).format_map(_Fields(fields))
