"""Small JSON cache stored in ~/Library/Caches/TechCrunchQwenWidget."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

CACHE_DIR = Path.home() / "Library" / "Caches" / "TechCrunchQwenWidget"
CACHE_FILE = CACHE_DIR / "summaries.json"


def load() -> dict[str, str]:
    try:
        value = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save(values: dict[str, str]) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=CACHE_DIR, delete=False
        ) as handle:
            json.dump(values, handle, indent=2, ensure_ascii=False)
            temp_name = handle.name
        os.replace(temp_name, CACHE_FILE)
    except OSError as exc:
        print(f"[cache] Could not save cache: {exc}")
