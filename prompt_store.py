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
