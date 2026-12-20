"""The ``skills.md`` file format: parse, render, compose and field cleaning.

Leaf layer of the skill catalog — pure text processing with no knowledge of
paths, locking or consumers. :mod:`freeda_app.tools.skill_tools` builds the
store on top and imports the helpers (and the shared constants) from here.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

SKILL_MARKER = "## Skill: "
SKILL_RE = re.compile(r"^## Skill:\s+([a-z0-9][a-z0-9-]*)\s*$")
FIELD_RE = re.compile(r"^- \*\*([^*]+):\*\*\s*(.*)$")

MAX_ID = 64
MAX_USE_WHEN = 300
MAX_STEPS = 4000

STATUS_DRAFT = "draft"

SKELETON = (
    "# Freeda Skills\n"
    "\n"
    "<!-- Drafts are recorded by skill_add and need review:\n"
    "     python skill_tools.py promote <id> --evidence \"...\" -->\n"
)

# ---------------------------------------------------------------------------
# Parsing and rendering
# ---------------------------------------------------------------------------
def _parse(text: str) -> List[Dict[str, Any]]:
    """Parse the markdown catalog into ``{id, fields, steps}`` records.

    Only lines matching ``## Skill: <id>`` open a block, so a heading inside a
    recipe's steps cannot forge a new skill.
    """
    skills: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    in_steps = False

    for raw in text.splitlines():
        match = SKILL_RE.match(raw)
        if match:
            current = {"id": match.group(1), "fields": {}, "steps": []}
            skills.append(current)
            in_steps = False
            continue
        if current is None:
            continue

        stripped = raw.strip()
        if not in_steps:
            field = FIELD_RE.match(stripped)
            if field:
                current["fields"][field.group(1).strip().lower()] = field.group(2).strip()
                continue
            if stripped.lower() in {"**steps:**", "**steps**:"}:
                in_steps = True
            continue

        current["steps"].append(raw.rstrip())

    for skill in skills:
        lines = skill["steps"]
        while lines and not lines[-1].strip():
            lines.pop()
        skill["steps"] = "\n".join(lines).strip()
    return skills


def _render(skill: Dict[str, Any]) -> str:
    fields = skill["fields"]
    lines = [
        f"{SKILL_MARKER}{skill['id']}",
        f"- **Use when:** {fields.get('use when', '')}",
        f"- **Status:** {fields.get('status', STATUS_DRAFT) or STATUS_DRAFT}",
        f"- **Scope:** {fields.get('scope', 'global')}",
        f"- **Learned:** {fields.get('learned', '')}",
    ]
    for key in ("verified", "last used"):
        if fields.get(key):
            lines.append(f"- **{key.title()}:** {fields[key]}")
    lines += ["", "**Steps:**", skill["steps"]]
    return "\n".join(lines).rstrip()


def _preamble(text: str) -> str:
    head: List[str] = []
    for line in text.splitlines():
        if SKILL_RE.match(line):
            break
        head.append(line)
    return "\n".join(head).strip() or SKELETON.strip()


def _compose(preamble: str, skills: List[Dict[str, Any]]) -> str:
    if not skills:
        return preamble.rstrip() + "\n"
    blocks = "\n\n".join(_render(skill) for skill in skills)
    return preamble.rstrip() + "\n\n" + blocks + "\n"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _clean_id(value: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return slug[:MAX_ID].strip("-")


def _clean_use_when(value: Any) -> str:
    # Collapsed to one line on purpose: a multi-line value could otherwise
    # inject a ``## Skill:`` heading into the catalog.
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:MAX_USE_WHEN].rstrip()


def _clean_steps(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines: List[str] = []
    for line in text.splitlines():
        if SKILL_RE.match(line):            # cannot forge a new block
            continue
        if line.strip().lower() in {"**steps:**", "**steps**:"}:
            continue
        lines.append(line.rstrip())
    text = "\n".join(lines).strip()
    return text[:MAX_STEPS].rstrip()



