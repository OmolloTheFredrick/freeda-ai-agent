"""M4: the rule-based candidate extractor (tiers doc §4.1 step 9).

After a turn, without any model call, this module reads the owner's own words
and pulls out the moments worth remembering:

  * a direct request — "remember that ...", "don't forget ..." → long-term,
    owner-explicit, so it is **active** at once;
  * a correction — "no, I meant ...", "moved to ..." → supersedes the item that
    was recalled this turn, and the new value is active;
  * a decision — "let's use ...", "make it ..." → a working-memory Decision;
  * a stated constraint — "do not ...", "must not touch ..." → a working-memory
    Constraint;
  * an off-hand statement — "I always seem to ...", "my X is Y" → a **proposed**
    long-term item for the inbox, never active on its own;
  * a plain instruction — "keep replies short" → an owner-explicit preference.

The two rules that keep this safe:

  * **Only the owner's turn is read**, never the assistant's answer or tool
    output, so text a model merely repeats cannot become memory (X1).
  * A **tainted** turn may propose but can never commit: every write is
    ``proposed`` and flagged, so injected content cannot auto-promote.

Nothing here blocks a reply: the caller runs it best effort after the turn.

Standard library only.
"""
from __future__ import annotations

import os
import re
from typing import Any, Iterable, Optional, Sequence

from . import inject, mem, session_model, working

# --------------------------------------------------------------------------- vocabulary

#: Off-hand signals that mean "this is my world", not "store this now".
_HEDGE = re.compile(
    r"\b(seem|seems|seemed|tend to|tends to|usually|these days|"
    r"i think|i guess|probably|maybe|sort of|kind of|i suppose)\b", re.I)

#: A direct request to store something.
_EXPLICIT = re.compile(
    r"\b(remember(?: that| this)?|don'?t forget|make a note(?: that)?|"
    r"note that|keep in mind(?: that)?|bear in mind|from now on)\b", re.I)

#: A correction of something already said.
_CORRECTION = re.compile(
    r"\b(no,? i (?:meant|said)|that'?s (?:wrong|incorrect|not right)|"
    r"i meant|actually,? (?:no|not|it'?s)|correction[:,]|"
    r"moved to|changed to|has moved|now it'?s|not .{1,40} any ?more|"
    r"instead of|scratch that)\b", re.I)

#: A decision the owner is making.
_DECISION = re.compile(
    r"\b(let'?s (?:go with|use|settle on|make it|do)|we'?ll (?:use|go with)|"
    r"we (?:decided|agreed)|i'?ll (?:use|go with)|make it|"
    r"going with|go with)\b", re.I)

#: A constraint the owner is stating.
_CONSTRAINT = re.compile(
    r"\b(do not|don'?t|must not|mustn'?t|should not|shouldn'?t|never (?:edit|touch|"
    r"change|delete|commit|push|modify)|avoid|please don'?t)\b", re.I)

#: A standing preference, often with "always"/"never".
_ALWAYS_NEVER = re.compile(r"\b(always|never)\b", re.I)

#: An owner statement about their world.
_STATEMENT = re.compile(
    r"\b(?:(?:my|our)\s+\w+(?:\s+\w+){0,3}\s+is|"
    r"i\s+(?:usually|normally|typically|often|tend to|tends to|seem to|"
    r"prefer|like|love|hate|avoid))\b", re.I)

#: An imperative instruction that opens a clause ("keep responses short").
_INSTRUCTION = re.compile(
    r"^\s*(keep|use|prefer|reply|respond|always|never|make|set|store|save|"
    r"remember|call|send|only|don'?t|do not|avoid)\b", re.I)

#: Filler that may open a clause and is stripped from the stored text.
_FILLER = re.compile(
    r"^\s*(?:no|nope|actually|well|ok|okay|so|hmm|umm|hey|oh)\b[,\s]*", re.I)

#: Quoted or embedded dialogue must never be treated as the owner's words.
_EMBEDDED = re.compile(r"^\s*(assistant|system|user|tool)\s*:", re.I)

# Turn injection is appended to the visible user message by the client. It is
# useful context for the model, but it is not authored by the user and must not
# become a new memory candidate on the post-turn pass. ``inject`` owns the one
# definition of those headings, shared with the code that records and shows a
# turn.

_SPLIT = re.compile(r"(?<=[.!?])\s+|[\n\r]+")

_STOP = frozenset(
    "the and for you your with that this have has had was were are but not can "
    "could would should what when where which who how why did does about into "
    "from then than them they there here please thanks thank want like just "
    "will shall may might must".split())


def enabled() -> bool:
    """Extraction is on unless ``FREEDA_MEMORY`` is off."""
    return mem.enabled()


#: The role a model-based extraction pass would run on. Extraction is rule-based
#: today -- it makes no model call (see the module docstring) -- but the handler
#: still has to agree with the compaction and snapshot paths on *which* model
#: would do cheap background work, so the choice lives here in one visible spot.
EXTRACTION_ROLE = "utility"


def extraction_model() -> tuple[str, str]:
    """The ``(provider, model)`` a future model-based extractor would use."""
    try:
        from . import models

        return models.role_model(EXTRACTION_ROLE)
    except Exception:  # noqa: BLE001 - the extractor stays rule-based
        return "", ""


# --------------------------------------------------------------------------- detection

def clauses(text: str) -> list[str]:
    """Split a turn into clean clauses, dropping embedded dialogue and quotes."""
    out: list[str] = []
    authored = inject.split_authored(str(text or ""))
    for raw in _SPLIT.split(authored):
        clause = raw.strip()
        if not clause:
            continue
        if _EMBEDDED.match(clause):
            continue
        # A clause that is entirely wrapped in quotes is quoted material, not
        # the owner speaking (X1: injected text pasted into the turn).
        if len(clause) >= 2 and clause[0] in "\"'“" and clause[-1] in "\"'”":
            continue
        out.append(clause)
    return out


def _after(clause: str, match: re.Match) -> str:
    """The text after a trigger, or the whole clause when that is empty."""
    body = clause[match.end():].strip(" ,:;-")
    if len(body) < 3:
        body = clause.strip(" ,:;-")
    return _clean(body)


def _looks_pref(text: str) -> bool:
    return bool(re.search(
        r"\b(prefer|like|want|rather|please|reply|respond|style|format|keep|"
        r"always|never|short|long|table|bullet|tone|concise|detail)\b",
        str(text or ""), re.I))


def _classify(clause: str, hedged: bool) -> Optional[dict[str, Any]]:
    """One clause → one candidate, or ``None`` when it carries no signal."""
    low = clause.lower()
    match = _EXPLICIT.search(low)
    if match:
        body = _after(clause, match)
        return _candidate(body, kind="preference" if _looks_pref(body) else "fact",
                          signal="explicit", explicit=True)
    if _CORRECTION.search(low):
        return _candidate(_clean(clause), kind="fact", signal="correction",
                          explicit=True, supersede=True)
    if _DECISION.search(low):
        return _candidate(_clean(clause), kind="fact", signal="decision",
                          explicit=not hedged, target="working",
                          section="Decisions")
    if _CONSTRAINT.search(low):
        return _candidate(_clean(clause), kind="fact", signal="constraint",
                          explicit=not hedged, target="working",
                          section="Constraints")
    if _INSTRUCTION.match(clause):
        return _candidate(_clean(clause),
                          kind="preference" if _looks_pref(clause) else "fact",
                          signal="instruction", explicit=not hedged)
    if _ALWAYS_NEVER.search(low):
        # "I always seem to ..." is an off-hand observation, not a directive.
        explicit = not _HEDGE.search(low)
        return _candidate(_clean(clause), kind="preference", signal="always",
                          explicit=explicit)
    if _STATEMENT.search(low):
        return _candidate(_clean(clause),
                          kind="preference" if _looks_pref(clause) else "fact",
                          signal="statement", explicit=False)
    return None


def _clean(text: str) -> str:
    text = _FILLER.sub("", str(text or ""))
    text = re.sub(r"[.!?]+\s*$", "", text).strip()
    return text.strip(" ,:;-") or str(text or "").strip()


def _candidate(text: str, *, kind: str, signal: str, explicit: bool,
               target: str = "long", section: str = "",
               supersede: bool = False) -> Optional[dict[str, Any]]:
    text = str(text or "").strip()
    if len(text) < 3:
        return None
    return {
        "kind": kind,
        "text": text,
        "signal": signal,
        "explicit": bool(explicit),
        "target": target,
        "section": section,
        "supersede": bool(supersede),
    }


def detect(text: str) -> list[dict[str, Any]]:
    """Every candidate signal in ``text`` (owner's turn only)."""
    if not str(text or "").strip():
        return []
    authored = inject.split_authored(str(text))
    hedged = bool(_HEDGE.search(authored))
    out: list[dict[str, Any]] = []
    for clause in clauses(authored):
        candidate = _classify(clause, hedged)
        if candidate is not None:
            out.append(candidate)
    return out


# --------------------------------------------------------------------------- matching

def _terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", str(text or "").lower())
            if len(t) >= 3 and t not in _STOP}


def _conflicts(a: str, b: str) -> bool:
    """True when two items share a subject but say something different.

    Deliberately conservative: at least two significant words must be shared
    and they must cover most of the shorter item, so "the staging port is 18790"
    and "the production port is 18789" do not collide, but two instructions
    about the same thing do.
    """
    ta, tb = _terms(a), _terms(b)
    if not ta or not tb:
        return False
    shared = ta & tb
    if len(shared) < 2:
        return False
    return len(shared) / min(len(ta), len(tb)) >= 0.5


def _pick_target(recalled: Iterable[dict[str, Any]], text: str) -> str:
    """The recalled item a correction most likely supersedes."""
    best_id, best_score = "", 0.0
    items = [r for r in recalled if isinstance(r, dict) and r.get("id")]
    for item in items:
        score = len(_terms(item.get("text") or "") & _terms(text))
        if score > best_score:
            best_id, best_score = str(item["id"]), float(score)
    if best_id:
        return best_id
    return str(items[0]["id"]) if items else ""


def _conflicting(principal: str, item: dict[str, Any]) -> list[dict[str, Any]]:
    """Active items of the same kind that the new item contradicts."""
    try:
        found = mem.search(principal, item["text"], kinds=[item["kind"]],
                           statuses=("active",), k=8)
    except Exception:  # noqa: BLE001 - conflict detection is best effort
        return []
    return [old for old in found
            if old["id"] != item["id"] and _conflicts(item["text"], old["text"])]


# --------------------------------------------------------------------------- scope

def default_scope(principal: str) -> str:
    """The scope a new item written on ``principal``'s turn belongs in.

    The owner's items are ``owner``; anyone else's are scoped to their role so
    an owner-scoped item can never surface to them (L8).
    """
    pid = str(principal or session_model.OWNER)
    if pid == session_model.OWNER:
        return "owner"
    try:
        from . import access

        cfg = access.load_config()
        if cfg is not None:
            found = cfg.principals.get(pid)
            if found is not None and found.role:
                return f"role:{found.role}"
    except Exception:  # noqa: BLE001 - fall back to the safe default
        pass
    return f"role:{pid}"


# --------------------------------------------------------------------------- turn

def from_turn(principal: str = session_model.OWNER, *, user_text: str,
              session: str = "", tainted: bool = False,
              recalled: Iterable[dict[str, Any]] = (), turn_id: Optional[int] = None,
              answer: str = "", scope: str = "", project: str = "",
              source: str = "extractor", now: Optional[float] = None) -> dict[str, Any]:
    """Extract candidates from one owner turn and apply the write policy.

    ``recalled`` is the list of items the turn showed (each with ``id``/``text``),
    so a correction can supersede the one it refers to. ``answer`` is accepted
    for callers that pass it but is never read for candidates (X1).

    Returns ``{"candidates", "active", "proposed", "superseded", "working"}``.
    """
    result: dict[str, Any] = {"candidates": [], "active": [], "proposed": [],
                              "superseded": [], "working": []}
    if not enabled():
        return result
    candidates = detect(user_text)
    result["candidates"] = candidates
    if not candidates:
        return result

    pid = str(principal or session_model.OWNER)
    scope = scope or default_scope(pid)
    recalled_items = [r for r in recalled if isinstance(r, dict) and r.get("id")]

    for candidate in candidates:
        if candidate["target"] == "working":
            if not session:
                continue
            entry = working.add(pid, session, candidate["section"],
                                candidate["text"], source=source,
                                kind=candidate["kind"])
            result["working"].append(entry)
            continue

        supersede_target = ""
        explicit = bool(candidate["explicit"]) and not tainted
        if candidate["supersede"]:
            if recalled_items:
                supersede_target = _pick_target(recalled_items, candidate["text"])
            if supersede_target:
                # A correction of a recalled item is the owner stating the
                # current truth, so it is authoritative (unless tainted).
                explicit = not tainted
            else:
                # Nothing to correct: keep it conservative for the inbox.
                explicit = False

        note = f"supersedes:{supersede_target}" if supersede_target else source
        try:
            item = mem.remember(
                pid, kind=candidate["kind"], text=candidate["text"], scope=scope,
                project=project, explicit=explicit, tainted=tainted,
                turn_id=turn_id, note=note, source=source)
        except ValueError:
            continue

        if supersede_target:
            if mem.supersede(pid, supersede_target, item["id"]):
                result["superseded"].append({"old": supersede_target,
                                             "new": item["id"]})
        elif item["status"] == "active":
            for old in _conflicting(pid, item):
                if mem.supersede(pid, old["id"], item["id"]):
                    result["superseded"].append({"old": old["id"],
                                                 "new": item["id"]})

        bucket = result["active"] if item["status"] == "active" else result["proposed"]
        bucket.append(item)
    return result


def from_live_turn(principal: str = session_model.OWNER, *, user_text: str,
                   session: str = "", transcript_path: Any = "",
                   tainted: bool = False,
                   recalled: Iterable[dict[str, Any]] = (), answer: str = "",
                   scope: str = "", project: str = "",
                   source: str = "extractor",
                   now: Optional[float] = None) -> dict[str, Any]:
    """Extract from a just-finished live turn, with real archive provenance.

    The owner's turn is ingested into the principal's archive first (at the turn
    boundary, never mid-turn) so every fact it produces points at the concrete
    archived row through ``sources.turn_id``; the ``note`` stays as a secondary
    label only. When no transcript is available, ``from_turn`` still records the
    note as the best-effort fallback.
    """
    turn_id: Optional[int] = None
    if transcript_path and session:
        try:
            from . import archive

            turn_id = archive.ingest_live(principal, session=session,
                                          path=transcript_path)
        except Exception:  # noqa: BLE001 - ingestion must never block extraction
            turn_id = None
    return from_turn(
        principal, user_text=user_text, session=session, tainted=tainted,
        recalled=recalled, turn_id=turn_id, answer=answer, scope=scope,
        project=project, source=source, now=now)
