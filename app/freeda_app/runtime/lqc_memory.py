"""Post-turn memory extraction and turn-block application.
Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import re
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _remember_context(self, session_id: str, context: dict[str, Any]) -> None:
    """Persist the last turn's context usage for a stored session."""
    if not session_id or not context:
        return
    try:
        from freeda_app.runtime import freeda_sessions

        freeda_sessions.set_context(session_id, context)
    except Exception as exc:  # noqa: BLE001 - never break a turn over this
        print(f"[freeda] could not record context usage: "
              f"{type(exc).__name__}: {exc}", flush=True)
    # Phase 5: flag the session compact-due once usage crosses the threshold,
    # so the next turn boundary can rotate the segment (never inline here).
    try:
        from freeda_core import compaction

        compaction.note_context(session_id, context)
    except Exception:  # noqa: BLE001 - the flag is best effort
        pass


def _extract_after_turn(self, session) -> None:
    """M4: run the rule-based extractor on the owner's turn (best effort).

    Reads only the owner's own words (kept before the working/memory blocks
    were appended), never the assistant's answer, so text a model merely
    repeats cannot become memory. A tainted turn may propose but never
    commits. Any failure is logged and ignored: extraction must not affect
    the reply.
    """
    raw = getattr(self, "_turn_user_text", "") or ""
    if not raw.strip():
        return
    try:
        from freeda_core import extract, retrieve

        principal = getattr(self._turn_principal, "id", None) or "owner"
        session_id = str(getattr(session, "session_id", "") or "")
        tainted = False
        try:
            from freeda_app.tools import memory_file_tools

            tainted = bool(memory_file_tools._tainted())
        except Exception:  # noqa: BLE001 - no flag module means not tainted
            tainted = False
        recalled = retrieve.last_shown(principal, session_id)
        try:
            transcript = self.active_session_path()
        except Exception:  # noqa: BLE001 - no transcript means a note only
            transcript = ""
        result = extract.from_live_turn(
            principal, user_text=raw, session=session_id,
            transcript_path=transcript, tainted=tainted, recalled=recalled)
        count = (len(result["active"]) + len(result["proposed"])
                 + len(result["working"]))
        if count:
            self._log(f"[freeda] extracted {count} memory candidate(s): "
                      f"{len(result['active'])} active, "
                      f"{len(result['proposed'])} proposed, "
                      f"{len(result['working'])} working")
    except Exception as exc:  # noqa: BLE001 - never break a turn over this
        print(f"[freeda] candidate extraction skipped: "
              f"{type(exc).__name__}: {exc}", flush=True)


def _apply_turn_blocks(self, messages: list[dict[str, Any]],
                       plan: Any) -> None:
    """Turn boundary: compact when due and inject the working + hand-over blocks.

    Only for a persistent, non-code turn. Both blocks are data, never the
    system prompt: the hand-over is a prefix (the conversation continues
    across a segment), the working block is appended (it changes as the task
    does). The PyClaw session is reset by the compaction path so the model
    starts the new segment with a bounded context.
    """
    # Keep the owner's own words for the M4 extractor: the blocks below are
    # appended to this same message, and they are not the owner speaking.
    try:
        self._turn_user_text = self._last_user(messages)
    except Exception:  # noqa: BLE001
        self._turn_user_text = ""
    if getattr(plan, "name", "") == "code" and not _facade()._code_native():
        return
    # Guest and ambient turns carry no memory: no hand-over, no notebook.
    try:
        from freeda_app.runtime import context as _ctx
        if not _ctx.memory_allowed(set(getattr(self, "_active_modes", ()) or {"chat"})):
            return
    except Exception:  # noqa: BLE001 - a guard never blocks a turn
        pass
    try:
        from freeda_core import compaction, working
    except Exception:  # noqa: BLE001
        return
    prov_name = prov_model = ""
    try:
        provider = self._active_provider()
        prov_name, prov_model = provider.name, provider.model
    except Exception:  # noqa: BLE001
        pass
    handover = compaction.compact_chat_if_due(self, provider=prov_name,
                                              model=prov_model)
    principal = getattr(self._turn_principal, "id", None) or "owner"
    working_block = ""
    try:
        from freeda_app.runtime import freeda_sessions

        raw = self.active_session_path()
        if raw:
            info = freeda_sessions.describe(raw)
            session = str(info.get("id") or "")
            if session:
                record = freeda_sessions.record(session) or {}
                segment = str(record.get("active_segment") or raw)
                working_block = working.turn_block(principal, session,
                                                   segment=segment)
    except Exception:  # noqa: BLE001 - the working block is best effort
        working_block = ""
    if not handover and not working_block:
        return
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            content = str(message.get("content") or "")
            parts = [handover, content, working_block]
            message["content"] = "\n\n".join(p for p in parts if p)
            break

