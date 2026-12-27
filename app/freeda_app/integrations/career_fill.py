"""Values and field plan for the career apply flow.

Extracted from ``career_browser``: matching the approved profile values to the
snapshot fields, the file-picker, override application and the submit-button
choice. Pure form-analysis logic with no browser or store access.
"""
from __future__ import annotations

import re
from typing import Any, Optional


# ---------------------------------------------------- values and field plan
def _first(value: Any) -> str:
    parts = str(value or "").split()
    return parts[0] if parts else ""


def _last(value: Any) -> str:
    parts = str(value or "").split()
    return parts[-1] if parts else ""


#: Social profiles that are not a personal "website" when a form also offers one.
SOCIAL_LINKS = ("linkedin", "github", "twitter", "facebook", "instagram")


def _first_link(values: dict[str, Any], needle: str = "",
                exclude: tuple[str, ...] = ()) -> str:
    """The first approved link containing ``needle`` and none of ``exclude``."""
    links = values.get("links") or []
    if isinstance(links, str):
        links = [part.strip() for part in links.split(",")]
    for link in links:
        text = str(link or "").strip()
        low = text.lower()
        if not text:
            continue
        if needle and needle not in low:
            continue
        if any(bad in low for bad in exclude):
            continue
        return text
    return ""


def _country(location: Any) -> str:
    """The country part of a "City, Country" location (or the whole string)."""
    text = str(location or "").strip()
    if not text:
        return ""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return parts[-1] if parts else ""


def _match_value(label: str, field_id: str, ftype: str,
                 values: dict[str, Any]) -> Optional[tuple[str, str]]:
    """The single approved value a field matches, or ``None`` (leave blank)."""
    hay = f"{label} {field_id}".strip().lower().replace("_", " ").replace("-", " ").replace(".", " ")

    def pick(kind: str, value: Any) -> Optional[tuple[str, str]]:
        text = str(value or "").strip()
        return (kind, text) if text else None

    if ftype == "email" or "email" in hay or "e-mail" in hay:
        return pick("email", values.get("email"))
    if ftype == "tel" or any(w in hay for w in ("phone", "mobile", "telephone")):
        return pick("phone", values.get("phone"))
    if "linkedin" in hay:
        return pick("linkedin", _first_link(values, "linkedin"))
    if "github" in hay:
        return pick("link", _first_link(values, "github"))
    if any(w in hay for w in ("website", "portfolio", "homepage", "personal site", " url", "url")):
        return pick("link", _first_link(values, exclude=SOCIAL_LINKS))
    if "first name" in hay or "given name" in hay or "forename" in hay:
        return pick("first_name", _first(values.get("name")))
    if ("last name" in hay or "family name" in hay or "surname" in hay):
        return pick("last_name", _last(values.get("name")))
    if "full name" in hay or hay == "name" or "your name" in hay:
        return pick("name", values.get("name"))
    label_low = " ".join(str(label or "").lower().split())
    if (field_id.lower() in ("country", "nationality")
            or label_low in ("country", "country of residence", "country of citizenship",
                             "nationality", "your country")):
        return pick("country", _country(values.get("location")))
    if any(w in hay for w in ("location", "city", "address", "where are you based")):
        return pick("location", values.get("location"))
    if field_id in values:
        return pick(field_id, values.get(field_id))
    return None


def _match_file(label: str, field_id: str, files: dict[str, str]) -> Optional[tuple[str, str]]:
    hay = f"{label} {field_id}".lower().replace("_", " ").replace("-", " ").replace(".", " ")
    if "cover" in hay and files.get("cover"):
        return ("cover", files["cover"])
    if any(w in hay for w in ("resume", "curriculum", " cv", "cv ", "cv_", "upload cv")) \
            and files.get("cv"):
        return ("cv", files["cv"])
    if (label.strip().lower() in ("cv", "resume")) and files.get("cv"):
        return ("cv", files["cv"])
    return None


def plan_fill(fields: list[dict[str, Any]], values: dict[str, Any],
              files: Optional[dict[str, str]] = None) -> dict[str, list[dict[str, Any]]]:
    """Decide, field by field, what to type and what to leave blank.

    Nothing is guessed: a field with no approved value is skipped, and a required
    one is listed under ``blank`` so the owner sees it on the review card. Password
    inputs are never filled.
    """
    files = files or {}
    fill: list[dict[str, Any]] = []
    check: list[dict[str, Any]] = []
    blank: list[dict[str, Any]] = []
    skip: list[dict[str, Any]] = []
    for field in fields:
        field_id = str(field.get("id") or "")
        ftype = str(field.get("type") or "").lower()
        label = str(field.get("label") or field_id)
        if ftype == "file":
            matched = _match_file(label, field_id, files)
            if matched:
                fill.append({"field_id": field_id, "label": label, "kind": matched[0],
                             "value": matched[1]})
            else:
                skip.append({"field_id": field_id, "label": label, "reason": "no document matched"})
            continue
        if ftype in ("combobox", "select", "select-one"):
            skip.append({"field_id": field_id, "label": label,
                         "reason": "a dropdown the owner picks by hand"})
            continue
        if ftype in ("hidden", "submit", "button", "image", "reset"):
            skip.append({"field_id": field_id, "label": label, "reason": f"{ftype} input"})
            continue
        if ftype == "password":
            skip.append({"field_id": field_id, "label": label, "reason": "passwords are never filled"})
            continue
        matched = _match_value(label, field_id, ftype, values)
        if matched is None:
            if field.get("required"):
                blank.append({"field_id": field_id, "label": label, "required": True})
            else:
                skip.append({"field_id": field_id, "label": label, "reason": "no approved value"})
            continue
        row = {"field_id": field_id, "label": label, "kind": matched[0], "value": matched[1]}
        if ftype in ("checkbox", "radio"):
            check.append(row)
        else:
            fill.append(row)
    return {"fill": fill, "check": check, "blank": blank, "skip": skip}


#: Field types an owner override may set (never files or a dropdown's hidden state).
_OVERRIDE_TYPES = ("text", "email", "tel", "url", "number", "textarea", "search")


def _apply_overrides(plan: dict[str, list[dict[str, Any]]],
                     fields: list[dict[str, Any]],
                     overrides: Optional[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Let owner-typed values replace the plan for the fields they name.

    Used by the form preview: whatever the owner edits is what gets typed. An
    unknown field, an empty value, a file or a dropdown is ignored.
    """
    if not overrides:
        return plan
    meta = {str(f.get("id") or ""): f for f in fields}
    merged = {key: list(rows) for key, rows in plan.items()}
    for raw_id, raw_value in overrides.items():
        field_id = str(raw_id or "")
        text = str(raw_value or "").strip()
        field = meta.get(field_id)
        if not text or field is None:
            continue
        ftype = str(field.get("type") or "").lower()
        if ftype and ftype not in _OVERRIDE_TYPES:
            continue
        for bucket in ("fill", "blank", "skip"):
            merged[bucket] = [row for row in merged.get(bucket, [])
                              if row.get("field_id") != field_id]
        merged.setdefault("fill", []).append(
            {"field_id": field_id, "label": str(field.get("label") or field_id),
             "kind": "override", "value": text})
    return merged


def _pick_submit(buttons: list[dict[str, Any]]) -> str:
    for word in ("submit", "apply", "send"):
        for button in buttons:
            if word in str(button.get("label") or "").lower():
                return str(button.get("id") or "")
    return ""

