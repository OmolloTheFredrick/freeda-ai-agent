"""Durable, content-free feedback for Freeda responses."""
from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable

FEEDBACK_PATH = Path(os.environ.get("FREEDA_RESPONSE_FEEDBACK")
                     or Path.home() / ".freeda" / "response_feedback.jsonl").expanduser()
_LOCK = threading.RLock()


def _clean_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def save(feedback_id: str, rating: str, *, session: str = "", mode: str = "",
         model: str = "") -> dict[str, Any]:
    """Append one rating; no prompt, response text, or attachment is stored."""
    feedback_id = _clean_text(feedback_id, 768)
    rating = str(rating or "").strip().lower()
    if not feedback_id:
        raise ValueError("A response identifier is required.")
    if rating not in {"up", "down"}:
        raise ValueError("Rating must be 'up' or 'down'.")
    row = {
        "feedback_id": feedback_id,
        "rating": rating,
        "session": _clean_text(session, 512),
        "mode": _clean_text(mode, 24),
        "model": _clean_text(model, 240),
        "at": round(time.time(), 3),
    }
    with _LOCK:
        FEEDBACK_PATH.parent.mkdir(parents=True, exist_ok=True)
        lock_path = FEEDBACK_PATH.with_suffix(FEEDBACK_PATH.suffix + ".lock")
        with lock_path.open("a", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            with FEEDBACK_PATH.open("a", encoding="utf-8") as output:
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
                output.flush()
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    return {"feedback_id": feedback_id, "rating": rating, "at": row["at"]}


def get_many(feedback_ids: Iterable[str]) -> dict[str, str]:
    """Return the latest rating for the requested response identifiers."""
    wanted = {_clean_text(item, 768) for item in feedback_ids if item}
    if not wanted or not FEEDBACK_PATH.is_file():
        return {}
    latest: dict[str, tuple[float, str]] = {}
    with _LOCK:
        try:
            with FEEDBACK_PATH.open(encoding="utf-8") as source:
                for line in source:
                    try:
                        row = json.loads(line)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if not isinstance(row, dict):
                        continue
                    key = str(row.get("feedback_id") or "")
                    if key not in wanted:
                        continue
                    stamp = float(row.get("at") or 0.0)
                    rating = str(row.get("rating") or "")
                    if rating in {"up", "down"} and stamp >= latest.get(key, (0.0, ""))[0]:
                        latest[key] = (stamp, rating)
        except OSError:
            return {}
    return {key: value[1] for key, value in latest.items()}
