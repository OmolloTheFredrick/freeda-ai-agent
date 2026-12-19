"""Captured system and injected prompt details, anchored to transcript turns."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

STORE_DIR = Path(os.environ.get("FREEDA_PROMPT_DIR") or Path.home() / ".freeda" / "prompts")
_lock = threading.Lock()


def _file(session_key: str) -> Path:
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in str(session_key))
    return STORE_DIR / f"{safe}.jsonl"


def append(session_key: str, anchor: str, detail: dict[str, Any]) -> None:
    if not session_key or not anchor or not isinstance(detail, dict):
        return
    row = {"anchor": anchor, "detail": {
        "system_prompt": str(detail.get("system_prompt") or ""),
        "system_label": str(detail.get("system_label") or "Effective system prompt"),
        "system_note": str(detail.get("system_note") or ""),
        "injected_prompt": str(detail.get("injected_prompt") or ""),
        "injected_note": str(detail.get("injected_note") or ""),
    }}
    with _lock:
        try:
            STORE_DIR.mkdir(parents=True, exist_ok=True)
            with _file(session_key).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[prompts] could not save prompt details: {type(exc).__name__}", flush=True)


def load(session_key: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    try:
        lines = _file(session_key).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
            anchor, detail = row.get("anchor"), row.get("detail")
            if anchor and isinstance(detail, dict):
                out[str(anchor)] = {str(k): str(v or "") for k, v in detail.items()}
        except (ValueError, AttributeError):
            continue
    return out


def backfill_legacy(session_key: str, anchor: str, raw_prompt: str) -> dict[str, str]:
    """Recover only injection text present in a saved prompt; label gaps honestly.

    Older transcript rows usually contain the authored request but not the
    effective system prompt. A visible Freeda injection marker is sufficient
    to recover that exact injected text, while its absence is not evidence that
    no injection happened.
    """
    existing = load(session_key).get(str(anchor or "")) if anchor else None
    if existing:
        return existing
    text = str(raw_prompt or "")
    injected = ""
    try:
        from freeda_app.runtime import attachments
        from freeda_core import inject

        visible, _files = attachments.split(text)
        authored = inject.request(visible)
        at = visible.find(authored) if authored else -1
        if at >= 0:
            injected = (visible[:at] + visible[at + len(authored):]).strip()
    except Exception:
        pass
    detail = {
        "system_prompt": "",
        "system_label": "System prompt",
        "system_note": "The effective system prompt was not saved for this earlier turn.",
        "injected_prompt": injected,
        "injected_note": ("Recovered from the saved turn prompt." if injected else
                          "No injection record was saved for this earlier turn."),
    }
    if session_key and anchor:
        append(session_key, anchor, detail)
    return detail
