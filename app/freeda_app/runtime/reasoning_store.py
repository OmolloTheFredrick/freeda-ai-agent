"""Reasoning blocks that PyClaw transcripts do not keep.

PyClaw's session files hold messages and tool calls but not the model's
reasoning, so the workspace could stream it live and then lose it. Each turn's
reasoning is saved beside the transcript, anchored to the id of the user
message that started the turn, and merged back in when a past session opens.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

STORE_DIR = Path(os.environ.get("FREEDA_REASONING_DIR") or Path.home() / ".freeda" / "reasoning")
_lock = threading.Lock()


def _file(session_key: str) -> Path:
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in str(session_key))
    return STORE_DIR / f"{safe}.jsonl"


def append(session_key: str, anchor: str, segments: list[dict[str, Any]]) -> None:
    """Save one turn's reasoning. Each segment is ``{"text", "tools_before"}``."""
    segments = [s for s in segments if str(s.get("text") or "").strip()]
    if not session_key or not anchor or not segments:
        return
    row = {"anchor": anchor, "segments": segments}
    with _lock:
        try:
            STORE_DIR.mkdir(parents=True, exist_ok=True)
            with _file(session_key).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[reasoning] could not save: {exc}", flush=True)


def load(session_key: str) -> dict[str, list[dict[str, Any]]]:
    """``{anchor: segments}`` for a session; empty when none were saved."""
    out: dict[str, list[dict[str, Any]]] = {}
    try:
        text = _file(session_key).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("anchor") and isinstance(row.get("segments"), list):
            out[str(row["anchor"])] = row["segments"]
    return out
