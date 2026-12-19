"""User preferences Freeda keeps in the project folder.

A small, typed accessor over ``freeda.preferences.json`` beside this module
(override the location with ``FREEDA_PREFERENCES``). The values are seeded from
the desktop constants in ``freeda.py`` so first-run behaviour matches today's
hardcoded location exactly; the recent-updates digest reads them to make "news
where I am" and "my topics" real.

The file is personal, so it is git-ignored. Only this accessor is versioned.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

#: Beside this module (the repo folder), so the file travels with the checkout.
from freeda_app.paths import repo_root as _repo_root
DEFAULT_PATH = _repo_root() / "freeda.preferences.json"

#: Seeded from ``freeda.py`` (LOCATION_NAME / LATITUDE / LONGITUDE) plus the
#: topics the owner asked to see first. Keep in step with the desktop constants.
DEFAULTS: dict[str, Any] = {
    "location": {"name": "Nairobi", "lat": -1.2921, "lon": 36.8219},
    "news_topics": ["technology", "business"],
    "priority_projects": [],
    "quiet_hours": [22, 7],
}


def path() -> Path:
    """The preferences file: ``FREEDA_PREFERENCES`` if set, else the repo file."""
    override = os.environ.get("FREEDA_PREFERENCES")
    return Path(override).expanduser() if override else DEFAULT_PATH


def _merge(base: dict[str, Any], stored: dict[str, Any]) -> None:
    """Overlay ``stored`` onto ``base`` in place, one level deep per key."""
    for key, value in stored.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key].update(value)
        else:
            base[key] = value


def load() -> dict[str, Any]:
    """The preferences with defaults filled in. Never raises on a bad file."""
    data = copy.deepcopy(DEFAULTS)
    p = path()
    if not p.is_file():
        return data
    try:
        stored = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if isinstance(stored, dict):
        _merge(data, stored)
    return data


def get(key: str, default: Any = None) -> Any:
    return load().get(key, default)


def save(prefs: dict[str, Any]) -> None:
    """Write the whole preferences mapping, creating the file if needed."""
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prefs, indent=2) + "\n", encoding="utf-8")


def update(**changes: Any) -> dict[str, Any]:
    """Merge ``changes`` into the stored preferences and return the result."""
    data = load()
    _merge(data, changes)
    save(data)
    return data


def location() -> dict[str, Any]:
    """The place the user is in, as ``{"name", "lat", "lon"}``."""
    value = load().get("location")
    return value if isinstance(value, dict) else {}


def news_topics() -> list[str]:
    """The topics the digest should surface first."""
    value = load().get("news_topics")
    return [str(t) for t in value] if isinstance(value, list) else []


def reset() -> dict[str, Any]:
    """Restore the defaults on disk and return them."""
    data = copy.deepcopy(DEFAULTS)
    save(data)
    return data
