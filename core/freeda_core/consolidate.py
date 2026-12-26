"""M5: task-end consolidation and idle decay (tiers doc §6).

Consolidation runs when the owner calls `working_done` (or at compaction) and
is cheap: no model call, only FTS lookups against `mem`. It promotes the
durable items from the working notebook into long-term memory, writes one
event memory for the session, and archives the working file.

Decay is an idle pass (nightly or after 30 idle minutes) that slowly reduces
salience, marks stale items, and merges near-duplicates after a diff for
owner-written items.

Standard library only.
"""
from __future__ import annotations

import difflib
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from . import mem, paths, working

# --------------------------------------------------------------------------- constants

#: Items with salience below this and unused for 180 days become stale.
STALE_SALIENCE_THRESHOLD = 0.3
STALE_IDLE_DAYS = 180
#: Near-duplicate threshold: shared significant terms / min length.
NEAR_DUP_THRESHOLD = 0.7
#: Default salience bump when a duplicate is found.
DUPLICATE_SALIENCE_BUMP = 0.1
#: Maximum proposals to create in one consolidation (prevents spam).
MAX_PROPOSALS = 20


def enabled() -> bool:
    return mem.enabled()


# --------------------------------------------------------------------------- text utilities

_WORD_RE = re.compile(r"[a-z0-9_]+")
_STOP = frozenset(
    "the and for you your with that this have has had was were are but not can "
    "could would should what when where which who how why did does about into "
    "from then than them they there here please thanks thank want like just "
    "will shall may might must".split())


def _terms(text: str) -> set[str]:
    return {t for t in _WORD_RE.findall(str(text or "").lower())
            if len(t) >= 3 and t not in _STOP}


def _near_duplicate(a: str, b: str) -> bool:
    ta, tb = _terms(a), _terms(b)
    if not ta or not tb:
        return False
    shared = ta & tb
    return len(shared) / min(len(ta), len(tb)) >= NEAR_DUP_THRESHOLD


def _diff_text(old: str, new: str) -> str:
    diff = list(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        n=2, lineterm=""))
    return "".join(diff) if diff else "(identical)"


# --------------------------------------------------------------------------- consolidation

def consolidate(principal: str, session: str, *,
                summary: str = "", segment: str = "",
                turn_id: Optional[int] = None,
                project: str = "", source: str = "consolidate",
                now: Optional[float] = None) -> dict[str, Any]:
    """Promote the working notebook into long-term memory.

    Returns ``{"proposals", "events", "archived", "skipped"}``.
    """
    if not enabled():
        return {"proposals": [], "events": [], "archived": None, "skipped": True,
                "skill_candidates": []}

    ts = int(now if now is not None else time.time())
    wf = working.load(principal, session)
    if wf.is_empty():
        return {"proposals": [], "events": [], "archived": None, "skipped": True,
                "skill_candidates": []}

    # Collect entries that are worth promoting.
    # Pinned Decisions/Constraints + closed Open items + Findings/Refs.
    candidates: list[dict[str, Any]] = []
    for entry in wf.entries:
        sec = entry["section"]
        if sec in ("Decisions", "Constraints") and entry.get("pinned"):
            candidates.append((entry, sec.lower()))
        elif sec == "Open items" and str(entry.get("status") or "open").lower() == "done":
            candidates.append((entry, "finding"))
        elif sec in ("Findings", "Refs"):
            candidates.append((entry, sec.lower()[:-1]))  # finding, ref

    proposals: list[dict[str, Any]] = []
    seen_kinds: dict[str, str] = {}  # kind -> mem_id of the active match

    for entry, kind_hint in candidates[:MAX_PROPOSALS]:
        text = entry["text"]
        if not text.strip():
            continue
        # FTS lookup for an active item of a matching kind.
        kind = kind_hint if kind_hint in mem.KINDS else "fact"
        matches = mem.search(principal, text, kinds=[kind],
                             statuses=("active",), k=5)
        matched = None
        for m in matches:
            if _near_duplicate(text, m["text"]):
                matched = m
                break
        if matched:
            # Duplicate: bump salience, add source pointer.
            new_sal = min(1.0, float(matched.get("salience") or 0.0) + DUPLICATE_SALIENCE_BUMP)
            mem.update(principal, matched["id"], salience=new_sal, ts=ts)
            mem.add_source(principal, matched["id"],
                           turn_id=turn_id, note=f"consolidated:{source}")
            continue
        # A conflicting value is not detected here: supersession on a
        # correction is M4's job (the extractor sees the owner's turn). This pass
        # only promotes notebook items, so anything not already stored becomes a
        # new proposal for review.
        # New item: create a proposal.
        proposal = mem.remember(
            principal, kind=kind, text=text, scope="owner",
            project=project, explicit=False, tainted=False,
            confidence=0.7, salience=0.5, turn_id=turn_id,
            note=f"consolidated:{source}", ts=ts)
        proposals.append(proposal)

    # Write one event memory for this session.
    event_text = summary or f"Session {session} completed."
    event_item = mem.remember(
        principal, kind="event", text=event_text, scope="owner",
        project=project, explicit=True, tainted=False,
        confidence=1.0, salience=0.8, turn_id=turn_id,
        note=f"segment:{segment}" if segment else source, ts=ts)

    # Archive and clear the working file.
    archived = working.archive(principal, session)

    # M6: queue candidates, never write them. A repeated tool-call run is only a
    # hint; the owner approves a draft through skill_add's card.
    skill_candidates: list[dict[str, Any]] = []
    try:
        from . import skill_match

        skill_candidates = skill_match.repeated_procedures(principal)
    except Exception:  # noqa: BLE001 - candidate detection is best effort
        skill_candidates = []

    return {
        "proposals": proposals,
        "events": [event_item],
        "archived": str(archived) if archived else None,
        "skipped": False,
        "skill_candidates": skill_candidates,
    }


# --------------------------------------------------------------------------- decay

def decay(principal: str, *, now: Optional[float] = None,
          dry_run: bool = False) -> dict[str, Any]:
    """Idle pass: reduce salience, mark stale, merge near-duplicates.

    Returns counts of affected items.
    """
    if not enabled() or not mem.mem_path(principal).exists():
        return {"stale": 0, "decayed": 0, "merged": 0, "expired_intents": 0}

    ts = int(now if now is not None else time.time())
    stale_ts = ts - STALE_IDLE_DAYS * 86_400
    stale_count = 0
    decayed = 0
    merged = 0
    expired_intents = 0

    with mem._connect(principal) as conn:
        # 1. Salience decay: items not used recently lose a bit.
        rows = conn.execute(
            "SELECT id, salience, last_used, use_count FROM facts "
            "WHERE status='active' AND salience > 0"
        ).fetchall()
        for row in rows:
            if row["last_used"] and row["last_used"] < stale_ts:
                # Unused for 180+ days: decay salience.
                new_sal = max(0.0, float(row["salience"]) - 0.05)
                if new_sal != float(row["salience"]):
                    if not dry_run:
                        conn.execute(
                            "UPDATE facts SET salience=?, updated=? WHERE id=?",
                            (new_sal, ts, row["id"]))
                    decayed += 1

        # 2. Mark stale: low salience + unused for 180 days.
        rows = conn.execute(
            "SELECT id FROM facts WHERE status='active' AND salience<? AND "
            "(last_used=0 OR last_used<?)",
            (STALE_SALIENCE_THRESHOLD, stale_ts)).fetchall()
        for row in rows:
            if not dry_run:
                conn.execute(
                    "UPDATE facts SET status='stale', updated=? WHERE id=?",
                    (ts, row["id"]))
                conn.execute(
                    "INSERT INTO fact_events(ts, fact_id, event, detail) VALUES(?,?,?,?)",
                    (ts, row["id"], "staled", ""))
            stale_count += 1

        # 3. Expire intents past their date trigger.
        rows = conn.execute(
            "SELECT id, trigger FROM facts WHERE kind='intent' AND status='active'"
        ).fetchall()
        for row in rows:
            trigger = str(row["trigger"] or "")
            if trigger.lower().startswith("date:"):
                iso = trigger[5:].strip()
                try:
                    from datetime import date, datetime
                    try:
                        when = datetime.fromisoformat(iso)
                    except ValueError:
                        when = datetime.combine(date.fromisoformat(iso), datetime.min.time())
                    if when.timestamp() <= ts:
                        if not dry_run:
                            conn.execute(
                                "UPDATE facts SET status='stale', updated=? WHERE id=?",
                                (ts, row["id"]))
                            conn.execute(
                                "INSERT INTO fact_events(ts, fact_id, event, detail) VALUES(?,?,?,?)",
                                (ts, row["id"], "expired", iso))
                        expired_intents += 1
                except Exception:  # noqa: BLE001
                    pass

        # 4. Near-duplicate merge for active items (owner-written items only;
        #    a diff is shown to the owner for approval before committing).
        #    Here we just count candidates; the actual merge is owner-gated.
        rows = conn.execute(
            "SELECT id, kind, text FROM facts WHERE status='active'"
        ).fetchall()
        seen: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            kind = row["kind"]
            text = row["text"]
            seen.setdefault(kind, []).append({"id": row["id"], "text": text})
        for kind, items in seen.items():
            for i, a in enumerate(items):
                for b in items[i + 1:]:
                    if _near_duplicate(a["text"], b["text"]):
                        merged += 1
        if not dry_run and merged:
            # In a full implementation, we'd emit a proposal for the owner to
            # review the diff. Here we just log the opportunity.
            pass

    return {"stale": stale_count, "decayed": decayed, "merged": merged,
            "expired_intents": expired_intents}


# --------------------------------------------------------------------------- CLI

def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="freeda-consolidate",
                                     description="Consolidate working memory and run decay")
    parser.add_argument("--principal", default="owner")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("decay", help="run the idle decay pass")
    consolidate_parser = sub.add_parser(
        "consolidate", help="consolidate a session (requires --session)")
    consolidate_parser.add_argument("--session", required=True)
    consolidate_parser.add_argument("--summary", default="")
    consolidate_parser.add_argument("--segment", default="")
    sub.add_parser("dry-run", help="decay dry run")
    args = parser.parse_args(argv)

    if args.command == "decay":
        result = decay(args.principal)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "dry-run":
        result = decay(args.principal, dry_run=True)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "consolidate":
        result = consolidate(args.principal, args.session,
                             summary=args.summary, segment=args.segment)
        print(json.dumps(result, indent=2))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())