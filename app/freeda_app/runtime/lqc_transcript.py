"""Transcript processing for the local-qwen client: trimming, vision prompts and
fake-tool-call cleanup. Extracted from ``local_qwen_client``; facade-routed."""
from __future__ import annotations

import json
from contextlib import contextmanager
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _trim_transcript(session: Any, budget: int) -> int:
    """Drop the oldest messages until the in-memory window fits ``budget``.

    Only the live context is trimmed: the JSONL transcript keeps every message,
    so reopening the session later still shows (and can re-load) all of it.
    Returns the number of messages dropped.
    """
    if budget <= 0 or not getattr(session, "messages", None):
        return 0
    # Avoid asking the provider tokenizer to count the entire transcript on
    # every reopen. That can turn a local session switch into a full model-side
    # tokenization pass. The reverse scan below uses the same conservative
    # serialized-size estimate to retain the newest context within budget.
    kept: list[Any] = []
    used = 0
    for message in reversed(session.messages):
        try:
            cost = max(1, len(json.dumps(message.to_dict(), ensure_ascii=False)) // 4)
        except Exception:
            cost = 200
        if kept and used + cost > budget:
            break
        kept.append(message)
        used += cost
    kept.reverse()
    dropped = len(session.messages) - len(kept)
    if dropped <= 0:
        return 0
    session.messages = kept
    return dropped


def _vision_prompt(prompt: Any) -> Any:
    """``prompt`` with its attached images as image parts, for vision models."""
    if not isinstance(prompt, str) or "<attachments>" not in prompt:
        return prompt
    try:
        from freeda_app.runtime import attachments

        parts = attachments.image_parts(attachments.split(prompt)[1])
    except Exception as exc:  # noqa: BLE001 - images are a bonus, never a failure
        print(f"[freeda] could not attach images: {exc}", flush=True)
        return prompt
    return [{"type": "text", "text": prompt}, *parts] if parts else prompt


@contextmanager
def _text_only_transcript(session: Any, text: str):
    """Store ``text`` for this turn's user message instead of its image parts.

    The model still gets the images for every call in the turn; the transcript
    keeps the attachment block (with paths), not megabytes of base64.
    """
    original = session.append_message

    def append(message: Any) -> None:
        if getattr(message, "role", "") == "user" and isinstance(getattr(message, "content", None), list):
            message.content = text
        original(message)

    session.append_message = append
    try:
        yield
    finally:
        try:
            del session.append_message
        except AttributeError:
            pass


def _transcript_mark(session: Any) -> tuple[int, int, Any]:
    """Where a transcript ends now, so a failed attempt can be undone."""
    path = Path(str(getattr(session, "path", "") or "/dev/null"))
    try:
        size = path.stat().st_size if str(path) != "/dev/null" else -1
    except FileNotFoundError:
        size = 0  # a new transcript: the attempt creates the file
    except OSError:
        size = -1
    return (len(getattr(session, "messages", []) or []), size,
            getattr(session, "_leaf_id", None))


def _transcript_rewind(session: Any, mark: tuple[int, int, Any]) -> None:
    """Drop what a failed attempt appended (memory and file) back to ``mark``."""
    count, size, leaf = mark
    try:
        del session.messages[count:]
        session._leaf_id = leaf
        path = Path(str(session.path))
        if size >= 0 and path.exists() and path.stat().st_size > size:
            with open(path, "r+b") as handle:
                handle.truncate(size)
    except Exception:  # noqa: BLE001 - a rewind never breaks the failover
        pass


def _drop_stale_no_tool_claims(session: Any) -> int:
    """Remove assistant messages claiming no tools from a live session window."""
    msgs = getattr(session, "messages", None)
    if not msgs:
        return 0

    def _claims_no_tools(msg: Any) -> bool:
        if getattr(msg, "role", "") != "assistant":
            return False
        content = getattr(msg, "content", "")
        text = content if isinstance(content, str) else str(content)
        low = text.lower()
        return any(marker in low for marker in _facade()._STALE_NO_TOOL_MARKERS)

    keep = [m for m in msgs if not _claims_no_tools(m)]
    dropped = len(msgs) - len(keep)
    if dropped:
        del msgs[:]
        msgs.extend(keep)
        print(f"[freeda] dropped {dropped} stale 'no tools' assistant "
              "turn(s) from history", flush=True)
    return dropped


def _strip_fake_tool_calls(text: str) -> str:
    if not text:
        return text
    cleaned = _facade()._FAKE_TOOL_CALL_RE.sub("", text).strip()
    return cleaned or text


def _final_answer(blocks: list[dict[str, Any]], parts: list[str]) -> str:
    """The reply text only: the last text block, not the whole narration.

    OpenCode streams narration text between tool calls ("Let me check...",
    "Now I'll edit..."), and every text block lands in ``answer_parts``. The
    user-facing answer is the text that follows the last tool, so take the
    newest text block. Consecutive text is already merged into one block
    upstream, and ``blocks`` keeps the narration for the fold. Fall back to
    every text part when the stream produced no text block at all.
    """
    texts = [str(b.get("text") or "") for b in (blocks or [])
             if b.get("type") == "text"]
    tail = texts[-1].strip() if texts else ""
    return tail or "".join(parts).strip()


def _mentions_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in _facade()._FAILURE_WORDS)


def _tool_failure_notice(tool_errors) -> str:
    """A one-line, deterministic report that a tool call failed.

    Returns "" when there is nothing to report. The notice is appended to the
    reply (and streamed) only if the model didn't mention the failure itself.
    """
    names = list(dict.fromkeys(str(n) for n, _ in tool_errors or [] if n))
    if not names:
        return ""
    if len(names) == 1:
        return f"\n\n\u26a0 `{names[0]}` failed \u2014 that step did not complete."
    listed = ", ".join(f"`{n}`" for n in names)
    return f"\n\n\u26a0 {listed} failed \u2014 those steps did not complete."

