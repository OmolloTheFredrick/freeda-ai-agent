"""Render, read and headline one day's career briefing.

Files live beside the rest of the career tree:
``career/briefings/YYYY-MM-DD.md`` (0600) with a ``.json`` sidecar carrying the
same data for the tools and the UI. The markdown is what a person reads; the
JSON is what ``career_briefing`` and the workspace panel return.
"""
from __future__ import annotations

import datetime as _dt
import json
import time
from pathlib import Path
from typing import Any, Optional

from .. import paths
from . import ensure_root, root

HEADLINE = "Career briefing"


def briefings_dir() -> Path:
    return root() / "briefings"


def path_for(day: str) -> Path:
    return briefings_dir() / f"{_day_key(day)}.md"


def json_path_for(day: str) -> Path:
    return briefings_dir() / f"{_day_key(day)}.json"


def _day_key(day: Any) -> str:
    text = str(day or "").strip()
    if text in ("", "today"):
        return _dt.date.today().isoformat()
    try:
        return _dt.date.fromisoformat(text).isoformat()
    except ValueError:
        return text


def exists(day: str) -> bool:
    return json_path_for(day).is_file() or path_for(day).is_file()


def headline(counts: dict[str, Any]) -> str:
    new = int(counts.get("new") or 0)
    return f"{HEADLINE}: {new} new match{'es' if new != 1 else ''}"


def render(data: dict[str, Any]) -> str:
    """The markdown a person reads."""
    counts = data.get("counts") or {}
    lines = [f"# {HEADLINE} — {data.get('day', '')}", ""]
    if data.get("setup"):
        lines += ["The career profile is not set up yet.",
                  "Add your CV and preferences (`career_profile set_cv`, "
                  "`set_prefs`), then the next run will search.", ""]
        return "\n".join(lines)
    lines.append(f"Seen {counts.get('seen', 0)} posting(s): "
                 f"{counts.get('new', 0)} new, {counts.get('known', 0)} already known"
                 + (f", {counts.get('dismissed', 0)} dismissed" if counts.get("dismissed") else "")
                 + f". Scored {counts.get('scored', 0)} "
                   f"(cap {counts.get('cap', 0)}).")
    if data.get("note"):
        lines += ["", data["note"]]
    jobs = data.get("jobs") or []
    if not jobs:
        lines += ["", "No role met the threshold today.", ""]
        return "\n".join(lines)
    lines += ["", f"## {len(jobs)} match{'es' if len(jobs) != 1 else ''}", ""]
    for job in jobs:
        title = job.get("title") or "(no title)"
        company = job.get("company") or "?"
        lines.append(f"- **{title}** — {company}"
                     + (f" ({job['location']})" if job.get("location") else "")
                     + f" — score {job.get('score')}")
        for reason in (job.get("reasons") or [])[:3]:
            lines.append(f"  - {reason}")
        if job.get("url"):
            lines.append(f"  - {job['url']}")
        lines.append(f"  - id: `{job.get('id')}`")
    lines.append("")
    return "\n".join(lines)


def write(day: str, data: dict[str, Any]) -> dict[str, Any]:
    """Write the markdown and its sidecar (both 0600). Returns the data."""
    ensure_root()
    paths.ensure_private_dir(briefings_dir())
    payload = dict(data)
    payload["day"] = _day_key(day)
    payload.setdefault("generated_at", int(time.time()))
    paths.write_private(path_for(day), render(payload))
    paths.write_private(json_path_for(day), json.dumps(payload, indent=2) + "\n")
    return payload


def read(day: str = "today") -> Optional[dict[str, Any]]:
    """The briefing's data, or ``None`` when there is none for that day."""
    try:
        data = json.loads(json_path_for(day).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def text(day: str = "today") -> str:
    """The briefing markdown, or ``""`` when there is none."""
    try:
        return path_for(day).read_text(encoding="utf-8")
    except OSError:
        return ""
