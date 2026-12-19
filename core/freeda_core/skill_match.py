"""M6: connect skills to experience — matching, outcomes and candidates.

Three cheap, model-free connections (tiers doc §3.4):

  * **matching** — the input's significant words are compared with each active
    skill's "use when" line. At most :data:`MAX_SUGGESTIONS` lines are offered,
    ``[Skill match: <id>, use when: ...]``, appended to the user input. The
    always-loaded prompt index is unchanged.
  * **outcomes** — the ``skill_used`` events already written to
    ``skill_tools.HISTORY`` are read back as per-skill uses, successes, failures
    and last-used. A skill whose last two runs failed produces a *proposal* to
    revise it; nothing is edited automatically.
  * **candidates** — the same ordered tool calls seen in three or more sessions
    become a skill-draft candidate with the evidence pointers. Writing the draft
    still goes through ``skill_add`` and its approval card.

Standard library only. The catalog itself stays in :mod:`skill_tools`.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional, Sequence

from . import archive, session_model

#: Matching offers no more than two lines, so a turn is never flooded.
MAX_SUGGESTIONS = 2

#: A procedure has to recur in this many sessions before it is a candidate.
MIN_REPEATS = 3

_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_STOP = frozenset(
    "the and for you your with that this have was were are but not can could "
    "would should what when where which who how why did does about into from "
    "then than them they there here please thanks thank".split())


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _WORD_RE.findall(str(text or ""))
            if len(t) >= 3 and t.lower() not in _STOP}


def _overlap(query: str, use_when: str) -> float:
    """Fraction of the query's significant words that appear in ``use_when``."""
    q = _tokens(query)
    if not q:
        return 0.0
    w = _tokens(use_when)
    if not w:
        return 0.0
    return len(q & w) / len(q)


def _norm_id(skill_id: str) -> str:
    return re.sub(r"\s+", "-", str(skill_id or "").strip().lower())


def active_entries() -> list[tuple[str, dict[str, Any]]]:
    """Every active skill as ``(scope, skill)`` across the catalogs."""
    from freeda_app.tools import skill_tools

    return [(scope, skill) for scope, skill in skill_tools.all_skills()
            if skill.get("fields", {}).get("status") == skill_tools.STATUS_ACTIVE]


def match(query: str, *, limit: int = MAX_SUGGESTIONS) -> list[dict[str, Any]]:
    """Active skills whose "use when" overlaps the input, best first."""
    if limit <= 0:
        return []
    out: list[dict[str, Any]] = []
    for scope, skill in active_entries():
        use_when = str((skill.get("fields") or {}).get("use when") or "")
        score = _overlap(query, use_when)
        if score <= 0:
            continue
        out.append({
            "id": str(skill.get("id") or ""),
            "use_when": use_when,
            "scope": scope,
            "score": score,
        })
    out.sort(key=lambda item: (item["score"], item["id"]), reverse=True)
    return out[:limit]


def lines(query: str, *, limit: int = MAX_SUGGESTIONS) -> list[str]:
    """The ``[Skill match: ...]`` lines for one turn (at most ``limit``)."""
    return [f"[Skill match: {item['id']}, use when: {item['use_when']}]"
            for item in match(query, limit=limit)]


# --------------------------------------------------------------------------- outcomes

def history() -> list[dict[str, Any]]:
    """Every parsed line of the skill outcome log, oldest first."""
    from freeda_app.tools import skill_tools

    try:
        raw = skill_tools.HISTORY.read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out: list[dict[str, Any]] = []
    for line in raw:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def uses(skill_id: str = "") -> list[dict[str, Any]]:
    """``skill_used`` events, optionally for one skill, oldest first."""
    wanted = _norm_id(skill_id)
    out: list[dict[str, Any]] = []
    for entry in history():
        if entry.get("event") != "skill_used":
            continue
        name = _norm_id(entry.get("name", ""))
        if not name or (wanted and name != wanted):
            continue
        out.append(entry)
    return out


def stats(*, skill_id: str = "") -> list[dict[str, Any]]:
    """Per-skill use counts, most failures first."""
    acc: dict[str, dict[str, Any]] = {}
    for entry in uses(skill_id):
        name = _norm_id(entry.get("name", ""))
        row = acc.setdefault(name, {
            "id": name, "uses": 0, "successes": 0, "failures": 0,
            "partial": 0, "last_used": 0, "last_outcome": "",
        })
        outcome = str(entry.get("outcome") or "").strip().lower()
        row["uses"] += 1
        if outcome == "success":
            row["successes"] += 1
        elif outcome == "failed":
            row["failures"] += 1
        elif outcome == "partial":
            row["partial"] += 1
        try:
            row["last_used"] = max(row["last_used"], int(float(entry.get("ts") or 0)))
        except (TypeError, ValueError):
            pass
        row["last_outcome"] = outcome
    rows = list(acc.values())
    rows.sort(key=lambda row: (row["failures"], row["uses"]), reverse=True)
    return rows


def _failure_streak(skill_id: str, threshold: int) -> list[dict[str, Any]]:
    recent = uses(skill_id)[-threshold:]
    if len(recent) < threshold:
        return []
    if any(str(e.get("outcome") or "").lower() != "failed" for e in recent):
        return []
    return recent


def failure_proposal(skill_id: str, *, threshold: int = 2) -> Optional[dict[str, Any]]:
    """A revision proposal when the last ``threshold`` runs all failed.

    Returns ``None`` otherwise. The proposal is shown, not applied: approving a
    revision is what creates a new draft, so an active recipe is never edited
    silently (P3).
    """
    from freeda_app.tools import skill_tools

    found = skill_tools.find(skill_id)
    if not found:
        return None
    scope, _path, skill = found
    streak = _failure_streak(skill_id, threshold)
    if not streak:
        return None
    evidence = [str(entry.get("evidence") or "").strip() for entry in streak]
    evidence = [item for item in evidence if item]
    return {
        "id": _norm_id(skill_id),
        "scope": scope,
        "use_when": str((skill.get("fields") or {}).get("use when") or ""),
        "failures": len(streak),
        "evidence": evidence,
        "action": "revise",
    }


def proposals() -> list[dict[str, Any]]:
    """Every active skill that needs a revision, newest failure streak first."""
    out = []
    for scope, skill in active_entries():
        proposal = failure_proposal(str(skill.get("id") or ""))
        if proposal:
            out.append(proposal)
    return out


# ----------------------------------------------------------------------- candidates

def _pointer(session: str, calls: Sequence[dict[str, Any]]) -> str:
    first, last = calls[0], calls[-1]
    return (f"{session}#{first.get('segment') or ''}"
            f"#{first.get('seq')}-{last.get('seq')}")


def _kebab(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return slug[:48] or "procedure"


def repeated_procedures(principal: str = session_model.OWNER, *,
                        min_repeats: int = MIN_REPEATS, min_len: int = 2,
                        max_len: int = 6, limit: int = 8,
                        sequences: Optional[dict[str, list[dict[str, Any]]]] = None
                        ) -> list[dict[str, Any]]:
    """Ordered tool-call runs seen in ``min_repeats`` sessions, as candidates.

    ``sequences`` is the ``archive.tool_calls`` map; passing it in keeps tests
    independent of the archive. Returns the longest, most-repeated runs first,
    with the episode pointers that evidence each occurrence. This only proposes:
    the draft goes through ``skill_add`` and its approval card.
    """
    if sequences is None:
        sequences = archive.tool_calls(principal)

    occurrences: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for session, calls in sequences.items():
        names = [str(call.get("name") or "") for call in calls]
        names = [name for name in names if name]
        if len(names) < min_len:
            continue
        size_max = min(max_len, len(names))
        for size in range(min_len, size_max + 1):
            for start in range(0, len(names) - size + 1):
                steps = tuple(names[start:start + size])
                if len(set(steps)) == 1:
                    continue                      # one tool hammered, not a recipe
                span = calls[start:start + size]
                occurrences.setdefault(steps, []).append({
                    "session": session, "pointer": _pointer(session, span),
                })

    found: list[dict[str, Any]] = []
    for steps, hits in occurrences.items():
        sessions = {hit["session"] for hit in hits}
        if len(sessions) < min_repeats:
            continue
        found.append({
            "steps": list(steps),
            "repeats": len(sessions),
            "evidence": [hit["pointer"] for hit in hits],
        })

    # Keep maximal runs: a shorter run fully contained in a kept one is noise.
    found.sort(key=lambda item: (len(item["steps"]), item["repeats"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for candidate in found:
        steps = candidate["steps"]
        if any(_contains(other["steps"], steps) for other in kept):
            continue
        kept.append(candidate)
        if len(kept) >= limit:
            break

    out: list[dict[str, Any]] = []
    for candidate in kept:
        steps = candidate["steps"]
        out.append({
            "steps": steps,
            "use_when": "when a task needs " + ", then ".join(steps),
            "repeats": candidate["repeats"],
            "evidence": candidate["evidence"][:max(3, min_repeats)],
            "suggested_id": _kebab("auto " + " ".join(steps[:3])),
            "message": (f"This {len(steps)}-step sequence ran in "
                        f"{candidate['repeats']} sessions. Draft it with "
                        "skill_add if it is worth repeating."),
        })
    return out


def _contains(longer: Sequence[str], shorter: Sequence[str]) -> bool:
    """True when ``shorter`` is a contiguous run inside ``longer``."""
    n, m = len(longer), len(shorter)
    if m > n:
        return False
    return any(tuple(longer[i:i + m]) == tuple(shorter) for i in range(n - m + 1))


def suggest(task: str, *, principal: str = session_model.OWNER,
            limit: int = MAX_SUGGESTIONS,
            sequences: Optional[dict[str, list[dict[str, Any]]]] = None
            ) -> dict[str, Any]:
    """What the catalog offers for ``task``: matches, drafts and candidates."""
    from freeda_app.tools import skill_tools

    drafts = []
    if _tokens(task):
        for scope, skill in skill_tools.all_skills():
            if skill.get("fields", {}).get("status") == skill_tools.STATUS_ACTIVE:
                continue
            use_when = str((skill.get("fields") or {}).get("use when") or "")
            if _overlap(task, use_when) > 0:
                drafts.append({"id": str(skill.get("id") or ""),
                               "use_when": use_when, "scope": scope})
    return {
        "matches": match(task, limit=limit),
        "drafts": drafts,
        "candidates": repeated_procedures(principal, sequences=sequences),
    }