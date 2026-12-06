"""The owner's CV and job-search preferences.

Two files under ``career/`` (both 0600):

- ``cv.md`` — the master CV. It is the **source of truth for facts**; anything
  the tailoring phase writes must be traceable to text that appears here.
- ``profile.json`` — preferences (titles, locations, remote, salary floor, must
  and never keywords, companies to skip, sites, daily cap).

The CV is the owner's own document, so it is stored verbatim (capped) rather
than redacted: redaction would mangle the very contact details the apply phase
must fill in. It is never mirrored into owner memory (owner decision D2).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from .. import paths
from . import ensure_root, forget as _forget_tree, root

MAX_CV_CHARS = 200_000
MAX_TEXT_FIELD = 200

#: Preference keys and their defaults. ``update_prefs`` merges partial updates
#: into these, so a caller never has to send the whole object.
DEFAULT_PREFS: dict[str, Any] = {
    "titles": [],            # job titles to search for
    "seniority": "",         # e.g. senior, lead, staff
    "locations": [],         # cities/regions to search
    "remote": None,          # True/False/None (no preference)
    "salary_floor": None,    # integer, local currency
    "must": [],              # keywords a posting must mention
    "never": [],             # keywords that disqualify a posting
    "skip_companies": [],    # never brief these
    "sites": [],             # domains to restrict search to
    "daily_cap": 40,         # postings scored per day (FREEDA_CAREER_DAILY_CAP)
    "threshold": 60,         # minimum score to appear in the briefing
    "tone": "professional",  # cover-letter voice
    # Contact details the apply step may type into a form (CA5). These are the
    # owner's own facts, typed in by the owner; they are never guessed. Any
    # eligibility/salary/visa/demographic/legal answer is *not* here and is left
    # blank for the owner to fill.
    "contact": {"name": "", "email": "", "phone": "", "location": "", "links": []},
}

_LIST_KEYS = ("titles", "locations", "must", "never", "skip_companies", "sites")
_CONTACT_KEYS = ("name", "email", "phone", "location", "links")


def cv_path() -> Path:
    return root() / "cv.md"


def prefs_path() -> Path:
    return root() / "profile.json"


def _clean_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [part for part in value.split(",")]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = " ".join(str(item or "").split())[:MAX_TEXT_FIELD].strip()
        if text and text not in out:
            out.append(text)
    return out


def _clean_scalar(key: str, value: Any, default: Any) -> Any:
    if key in _LIST_KEYS:
        return _clean_list(value)
    if key == "contact":
        return _clean_contact(value, default)
    if key == "daily_cap":
        try:
            return max(1, min(500, int(value)))
        except (TypeError, ValueError):
            return default
    if key == "threshold":
        try:
            return max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return default
    if key == "remote":
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on", "remote")
    if key == "salary_floor":
        if value in (None, ""):
            return None
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default
    if isinstance(value, (dict, list)):
        return default
    return " ".join(str(value or "").split())[:MAX_TEXT_FIELD]


def _clean_contact(value: Any, default: Any) -> dict[str, Any]:
    """Merge a partial contact object over the defaults, field by field."""
    base = dict(default) if isinstance(default, dict) else {}
    if not isinstance(value, dict):
        return base
    out = {key: base.get(key, "") for key in _CONTACT_KEYS}
    out["links"] = _clean_list(base.get("links"))
    for key in _CONTACT_KEYS:
        if key not in value:
            continue
        if key == "links":
            out["links"] = _clean_list(value[key])
        else:
            out[key] = " ".join(str(value[key] or "").split())[:MAX_TEXT_FIELD]
    return out


# --------------------------------------------------------------------------- CV
def read_cv() -> str:
    try:
        return cv_path().read_text(encoding="utf-8")
    except OSError:
        return ""


def write_cv(text: str) -> dict[str, Any]:
    """Store the CV verbatim (capped). Returns its length and a short hash."""
    body = str(text or "").strip()
    if not body:
        raise ValueError("the CV cannot be empty")
    if len(body) > MAX_CV_CHARS:
        body = body[:MAX_CV_CHARS]
    ensure_root()
    paths.write_private(cv_path(), body + "\n")
    return {"chars": len(body), "sha": hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]}


def cv_summary() -> dict[str, Any]:
    """What the approval card shows: size and hash, never the text itself."""
    body = read_cv()
    return {
        "present": bool(body),
        "chars": len(body),
        "sha": hashlib.sha256(body.encode("utf-8")).hexdigest()[:12] if body else "",
        "lines": body.count("\n") + 1 if body else 0,
    }


def fact_text() -> str:
    """The CV normalised for the tailoring fact check (CA4): lowercased, spaced."""
    return " ".join(read_cv().lower().split())


# ------------------------------------------------------------------- preferences
def read_prefs() -> dict[str, Any]:
    """The stored preferences merged over the defaults."""
    prefs = dict(DEFAULT_PREFS)
    try:
        raw = json.loads(prefs_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prefs
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in DEFAULT_PREFS:
                prefs[key] = _clean_scalar(key, value, DEFAULT_PREFS[key])
    return prefs


def write_prefs(partial: dict[str, Any]) -> dict[str, Any]:
    """Merge a partial update into the stored preferences and save them."""
    if not isinstance(partial, dict):
        raise ValueError("preferences must be an object")
    merged = read_prefs()
    changed = []
    for key, value in partial.items():
        if key not in DEFAULT_PREFS:
            continue
        clean = _clean_scalar(key, value, DEFAULT_PREFS[key])
        if merged.get(key) != clean:
            changed.append(key)
        merged[key] = clean
    ensure_root()
    paths.write_private(prefs_path(), json.dumps(merged, indent=2) + "\n")
    merged["_changed"] = changed
    return merged


def update_prefs(partial: dict[str, Any]) -> dict[str, Any]:
    """Alias for :func:`write_prefs` (kept explicit for readers)."""
    return write_prefs(partial)


def prefs_summary() -> dict[str, Any]:
    prefs = read_prefs()
    return {key: prefs[key] for key in ("titles", "locations", "remote",
                                        "daily_cap", "threshold")}


def contact() -> dict[str, Any]:
    """The apply step's contact fields (name/email/phone/location/links).

    Read from ``profile.json``; empty until the owner sets them. ``career_apply``
    fills only fields these values match, and never guesses the rest.
    """
    stored = read_prefs().get("contact")
    defaults = DEFAULT_PREFS["contact"]
    merged = {key: (stored or {}).get(key, defaults[key]) for key in _CONTACT_KEYS}
    merged["links"] = list(merged.get("links") or [])
    return merged


def contact_summary() -> dict[str, Any]:
    """What a card shows: which contact fields are present, never the values."""
    fields = contact()
    return {key: bool(fields.get(key)) for key in _CONTACT_KEYS}


def daily_cap() -> int:
    """The per-day scoring cap, env override first (``FREEDA_CAREER_DAILY_CAP``)."""
    import os

    raw = os.environ.get("FREEDA_CAREER_DAILY_CAP", "").strip()
    if raw:
        try:
            return max(1, min(500, int(raw)))
        except ValueError:
            pass
    return int(read_prefs().get("daily_cap") or DEFAULT_PREFS["daily_cap"])


def configure(cv: Optional[str] = None, prefs: Optional[dict[str, Any]] = None
              ) -> dict[str, Any]:
    """One call used by the tool after approval: write whichever parts were given."""
    result: dict[str, Any] = {}
    if cv is not None:
        result["cv"] = write_cv(cv)
    if prefs is not None:
        result["prefs"] = write_prefs(prefs)
    return result


def forget() -> bool:
    """Remove the whole career tree (CV, prefs, store, applications, browser profile)."""
    return _forget_tree()
