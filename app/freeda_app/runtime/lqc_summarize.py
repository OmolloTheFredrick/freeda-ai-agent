"""Title and segment summarising. Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def summarize_title(self, prompt: str, max_tokens: int = 40) -> str:
    """Return a short session title for a first prompt.

    Uses the direct streaming path, so nothing is written to any PyClaw
    session.  Raises if the provider is unreachable; callers fall back to
    :func:`freeda_sessions.heuristic_title`.
    """
    prov = self._active_provider()
    if not prov.base_url or self._is_opencode(prov):
        return ""
    messages = [
        {"role": "system", "content": _facade().TITLE_SYSTEM},
        {"role": "user",
         "content": f"Opening messages:\n\n{str(prompt)[:600]}\n\nTitle:"},
    ]
    answer, _ = self._stream_completion(messages, max_tokens,
                                        lambda *a, **k: None, prov)
    return answer.strip()


def summarize_segment(self, transcript: str, *, model: str = "",
                      max_tokens: int = 700) -> str:
    """Compress a transcript into the structured hand-over block (Phase 5).

    Runs through the direct streaming path, so nothing is written to a
    PyClaw session, and returns the model's headed text. Raises if the
    provider is unreachable; :mod:`freeda_core.compaction` catches that and
    keeps its deterministic digest. ``model`` is honoured only when it names
    the active provider's model; the spec's ``FREEDA_COMPACT_MODEL`` routes
    here through the active chat provider.
    """
    prov = self._active_provider()
    if not prov.base_url or self._is_opencode(prov):
        raise _facade().APIError("no chat provider available for compaction")
    messages = [
        {"role": "system", "content": _facade().COMPACT_SYSTEM},
        {"role": "user",
         "content": f"Transcript:\n\n{str(transcript)[:24000]}\n\nHand-over:"},
    ]
    answer, _ = self._stream_completion(messages, max_tokens,
                                        lambda *a, **k: None, prov)
    return answer.strip()


def _maybe_title(self, session: Any) -> None:
    """Name the transcript from its first prompt (once, in the background)."""
    raw = getattr(session, "path", None)
    if raw is None:
        return
    path = _facade().Path(raw)
    if str(path) == "/dev/null" or not path.is_file():
        return

    def work() -> None:
        try:
            from freeda_app.runtime import freeda_sessions

            freeda_sessions.ensure_title(path, client=self)
        except Exception as exc:
            print(f"[freeda] session title failed: {type(exc).__name__}: {exc}",
                  flush=True)

    threading.Thread(target=work, name="freeda-session-title", daemon=True).start()


def _message_content(message: dict[str, Any]) -> str:
    content = message.get("content", "")
    return content.strip() if isinstance(content, str) else str(content).strip()


def summarize(self, title: str, excerpt: str) -> str:
    messages = [
        {"role": "system", "content": _facade().NEWS_SUMMARY_SYSTEM},
        {"role": "user", "content": (
            f"Article title: {title}\n\nArticle excerpt: {excerpt[:3500]}"
        )},
    ]
    result = self.chat(messages, use_tools=False, ephemeral=True)
    return self._message_content(result["choices"][0]["message"])

