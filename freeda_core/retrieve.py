"""M3: automatic cross-tier retrieval for the turn (tiers doc §4.1 steps 3–4).

Before a turn, one cheap pass (no model call, under the wall-clock budget)
gathers candidates from every tier:

  * long-term — FTS over ``mem`` for the input and the working Goal/Open items;
  * intents — ``mem`` items whose trigger fires (project, keyword or date);
  * episodes — segment summaries first, then raw turns, from the archive;
  * skills — "use when" match against the input.

Candidates are ranked with one score, ``match x recency x usefulness x tier
weight``, and filled into a single ``[Relevant memory]`` block appended to the
user input (never the system prompt). Injected long-term items count as *shown*.
Retrieval is best effort: any error or overrun returns no injection rather than
delaying the turn, and ``FREEDA_MEMORY=off`` switches it off.

Standard library only.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Optional

from . import inject, session_model

#: Relative strength of each tier in the one ranking score.
TIER_WEIGHTS = {"long": 1.0, "intent": 0.95, "episodes": 0.7, "skill": 0.6}
DEFAULT_BUDGET_RATIO = 0.08
DEFAULT_BUDGET_MS = 200
DEFAULT_WINDOW = 4_096
DEFAULT_ITEMS = 8
#: One candidate may not exceed this many characters, so a single long item
#: cannot blow the whole block budget (X4).
MAX_LINE_CHARS = 320

_NESTED_MEMORY_PREFIX = re.compile(r"^\(memory\s+m_[a-f0-9]+,\s*[^)]+\)\s*", re.I)

#: The long-term items the last block showed, per ``(principal, session)``, so a
#: correction on the following turn can supersede the item it refers to (M4).
#: Process-local: a restart simply has no recalled target to supersede.
_LAST_SHOWN: dict[tuple[str, str], list[dict[str, Any]]] = {}


def last_shown(principal: str, session: str = "") -> list[dict[str, Any]]:
    """The long-term items the most recent :func:`for_turn` injected."""
    return list(_LAST_SHOWN.get((str(principal), str(session)), []))


def clear_last_shown() -> None:
    """Forget which items were shown (tests and a hard reset)."""
    _LAST_SHOWN.clear()


def budget_ratio() -> float:
    try:
        return float(os.environ.get("FREEDA_MEMORY_BUDGET", str(DEFAULT_BUDGET_RATIO)))
    except (TypeError, ValueError):
        return DEFAULT_BUDGET_RATIO


def _window(provider: str, model: str) -> int:
    if not provider:
        return DEFAULT_WINDOW
    try:
        from freeda_app.runtime import context_utils

        return int(context_utils.get_context_window(provider, model))
    except Exception:  # noqa: BLE001
        return DEFAULT_WINDOW


def _reader(principal: str):
    """The principal a block is being built *for*, or ``None`` if unknown.

    Visibility is a property of the reader, not of whatever principal happens
    to be ambient. ``mem``/``archive`` scope their queries against the current
    access principal, so a block built outside a turn's ``access.use`` (or from
    a different one) could otherwise show the wrong scopes. Resolving the reader
    here lets :func:`for_turn` bind it for the whole candidate pass.
    """
    try:
        from . import access

        cfg = access.load_config()
        if cfg is None:
            return None
        return cfg.principals.get(str(principal or ""))
    except Exception:  # noqa: BLE001 - an invalid config must not widen scope
        return None


def _recency(ts: int, now: float) -> float:
    if not ts:
        return 1.0
    age_days = max(0.0, (now - float(ts)) / 86_400.0)
    return 1.0 / (1.0 + age_days / 90.0)


def _trigger_fires(trigger: str, *, project: str, text: str, now: float) -> bool:
    value = str(trigger or "").strip()
    if not value:
        return False
    low = value.lower()
    if low.startswith("project:"):
        want = low[len("project:"):].strip()
        return bool(want) and want in str(project or "").lower()
    if low.startswith("keyword:"):
        want = low[len("keyword:"):].strip()
        return bool(want) and want in str(text or "").lower()
    if low.startswith("date:"):
        return _date_due(low[len("date:"):].strip(), now)
    return False


def _date_due(iso: str, now: float) -> bool:
    if not iso:
        return False
    try:
        from datetime import date, datetime

        try:
            when = datetime.fromisoformat(iso)
        except ValueError:
            when = datetime.combine(date.fromisoformat(iso), datetime.min.time())
        return when.timestamp() <= now
    except Exception:  # noqa: BLE001 - an unparseable date never fires
        return False


def candidates(principal: str = session_model.OWNER, query: str = "", *,
               session: str = "", project: str = "", k: int = DEFAULT_ITEMS,
               now: Optional[float] = None) -> list[dict[str, Any]]:
    """Ranked candidates across all tiers; the one list the block is built from."""
    now = time.time() if now is None else float(now)
    out: list[dict[str, Any]] = []

    from . import mem

    try:
        items = mem.search(principal, query, statuses=("active",), k=k * 2,
                           include_tainted=True)
    except Exception:  # noqa: BLE001 - retrieval is best effort
        items = []
    for item in items:
        if _NESTED_MEMORY_PREFIX.match(str(item.get("text") or "").strip()):
            # This is a copy of an injected context line learned by an earlier
            # extraction pass, not a standalone user-authored memory.
            continue
        if inject.has_injected(str(item.get("text") or "")):
            # Learned before injected blocks were filtered out of extraction.
            continue
        if item["kind"] == "intent":
            continue                       # handled below, by trigger
        out.append({
            "tier": "long", "id": item["id"], "kind": item["kind"],
            "text": item["text"], "tainted": bool(item["tainted"]),
            "status": str(item.get("status") or "active"),
            "why": str(item.get("why") or ""),
            "pointer": "", "ts": int(item["created"] or 0),
            "score": float(item["score"]) * TIER_WEIGHTS["long"],
        })

    # Intents fire on their trigger, not on a text match (tiers doc §4.1 step 3).
    try:
        intents = mem.search(principal, "", kinds=["intent"], statuses=("active",),
                             k=k * 4, include_tainted=True)
    except Exception:  # noqa: BLE001
        intents = []
    for item in intents:
        if not _trigger_fires(item.get("trigger") or "", project=project,
                              text=query, now=now):
            continue
        out.append({
            "tier": "intent", "id": item["id"], "kind": "intent",
            "text": item["text"], "tainted": bool(item["tainted"]),
            "trigger": str(item.get("trigger") or ""),
            "repeat": bool(item.get("repeat")),
            "why": f"intent trigger {item.get('trigger') or ''}",
            "pointer": "", "ts": int(item["created"] or 0),
            "score": float(item["score"]) * TIER_WEIGHTS["intent"],
        })

    try:
        from . import recall as _recall

        if _recall.archive.enabled():
            _recall._ensure_ingested(principal)
            found = _recall.session_recall(principal, query, k=k, scope="auto",
                                           depth="summary", session=session,
                                           project=project)
            for row in found.get("results") or []:
                text = inject.strip(str(row.get("text") or ""))
                if not text:
                    # A turn that held nothing but injected context.
                    continue
                ts = int(row.get("ts") or 0)
                base = 1.0 / (1.0 + abs(float(row.get("score") or 0.0)))
                out.append({
                    "tier": "episodes", "id": "", "kind": str(row.get("level") or "turn"),
                    "text": text,
                    "tainted": bool(row.get("tainted")),
                    "pointer": str(row.get("pointer") or ""),
                    "label": _recall._label(row), "ts": ts,
                    "score": base * _recency(ts, now) * TIER_WEIGHTS["episodes"],
                })
    except Exception:  # noqa: BLE001 - one tier failing never blocks the rest
        pass

    try:
        from . import skill_match

        for hit in skill_match.match(query, limit=skill_match.MAX_SUGGESTIONS):
            out.append({
                "tier": "skill", "id": hit["id"], "kind": "skill",
                "text": hit["use_when"], "tainted": False, "pointer": "", "ts": 0,
                "score": hit["score"] * TIER_WEIGHTS["skill"],
            })
    except Exception:  # noqa: BLE001
        pass

    out.sort(key=lambda c: c["score"], reverse=True)
    # Suppress duplicate clean memories, keeping the best-ranked row.
    seen_memory: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for candidate in out:
        if candidate["tier"] in ("long", "intent"):
            text = " ".join(str(candidate.get("text") or "").split())
            key = (str(candidate.get("kind") or ""), text.casefold())
            if key in seen_memory:
                continue
            seen_memory.add(key)
        unique.append(candidate)
    return unique


def _line(candidate: dict[str, Any]) -> str:
    text = " ".join(str(candidate.get("text") or "").split())
    if len(text) > MAX_LINE_CHARS:
        text = text[:MAX_LINE_CHARS].rstrip() + " …"
    tier = candidate["tier"]
    if tier == "skill":
        return f"[Skill match: {candidate['id']}, use when: {text}]"
    if tier == "episodes":
        label = candidate.get("label") or ""
        return f"- ({candidate.get('pointer') or 'archive'}, {label}) {text}"
    # Decision 0015: a proposal is shown but labelled, so an unapproved item is
    # never presented as a settled fact.
    mark = ""
    if candidate.get("tainted"):
        mark = " (tainted, unverified)"
    elif candidate.get("status") == "proposed":
        mark = " (proposed, unverified)"
    return f"- (memory {candidate['id']}, {candidate['kind']}) {text}{mark}"


def for_turn(user_text: str, principal: str = session_model.OWNER, *,
             session: str = "", project: str = "", open_items: str = "",
             provider: str = "", model: str = "", max_items: int = DEFAULT_ITEMS,
             budget_ms: Optional[int] = None,
             budget_ratio_: Optional[float] = None,
             now: Optional[float] = None) -> str:
    """Return the ``[Relevant memory]`` block for a turn, or ``""``.

    Cheap, bounded (items, ~8% of the window, a wall-clock ceiling) and never
    blocking. The block is data, not instructions; tainted items are marked.
    """
    from . import mem
    from . import recall as _recall

    # FREEDA_MEMORY=off switches automatic retrieval off entirely.
    if not mem.enabled():
        return ""
    if _recall.is_trivial(user_text):
        return ""
    if budget_ms is None:
        budget_ms = DEFAULT_BUDGET_MS
    ratio = budget_ratio_ if budget_ratio_ is not None else budget_ratio()
    started = time.monotonic()
    query = " ".join(part for part in (user_text, open_items) if part)
    try:
        # Bind the reader so mem/archive filter to their scopes, never to
        # whatever principal the caller happened to run under.
        reader = _reader(principal)
        if reader is not None:
            from . import access

            with access.use(reader):
                cands = candidates(principal, query, session=session,
                                   project=project, k=max_items, now=now)
        else:
            cands = candidates(principal, query, session=session,
                               project=project, k=max_items, now=now)
    except Exception as exc:  # noqa: BLE001 - retrieval must never block a turn
        print(f"[freeda] pre-turn retrieval skipped: {type(exc).__name__}: {exc}",
              flush=True)
        return ""
    if not cands:
        return ""

    window = _window(provider, model)
    budget_tokens = max(64, int(window * ratio))
    lines: list[str] = []
    used_tokens = 0
    shown: list[str] = []
    shown_items: list[dict[str, Any]] = []
    intents: list[str] = []
    for candidate in cands[:max_items]:
        # The wall-clock ceiling stops a long fill, but a candidate already in
        # hand is effectively free to render: never drop everything (which is
        # what a cold first turn under load otherwise did) just because the
        # pass as a whole overran. The token budget below still bounds the block.
        if (time.monotonic() - started) * 1000.0 > budget_ms and lines:
            break
        line = _line(candidate)
        used_tokens += max(1, len(line) // 4)
        if used_tokens > budget_tokens and lines:
            break
        lines.append(line)
        if candidate["tier"] in ("long", "intent") and candidate["id"]:
            shown.append(candidate["id"])
            shown_items.append({"id": candidate["id"],
                                "kind": candidate["kind"],
                                "text": candidate["text"]})
            if candidate["tier"] == "intent":
                intents.append(candidate["id"])
    if not lines:
        return ""
    _LAST_SHOWN[(str(principal), str(session))] = shown_items
    if shown:
        try:
            mem.note_shown(principal, shown)
        except Exception:  # noqa: BLE001
            pass
    # A one-shot intent retires once it has actually been injected (X5).
    for mem_id in intents:
        try:
            mem.fire_intent(principal, mem_id)
        except Exception:  # noqa: BLE001 - firing is best effort
            pass
    return "[Relevant memory]\n" + "\n".join(lines)
