"""Inquiry side of live turns: snapshots, listing, claiming and stop requests.

Extracted from ``live_turn`` — the read-mostly accessors other surfaces use to
render or steer live work. State helpers are reached back in ``live_turn``;
the facade re-exports these names lazily (PEP 562).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from freeda_app.runtime.live_turn import (
    _STOPPED,
    _locked,
    _path,
    _persist_finish,
    _read,
    _reconcile,
    _write,
)
from freeda_app.runtime.live_turn_journal import (
    _append_records,
    _fold_journal,
    _journal_dir,
    _journal_path,
    _live_dir,
    _read_journal,
    _safe_key,
    fold_step_count,
)

def snapshot(principal: Any = None, session: Any = None) -> dict[str, Any]:
    """Return ``principal``'s latest turn snapshot, or an empty idle record.

    With no principal this is the owner's own snapshot: a caller that has not
    named a principal (the desktop, the phone) never reads another person's turn.
    With ``session`` the per-session journal's newest turn is folded instead, so
    two conversations no longer overwrite one another.
    """
    if session:
        path = _journal_path(principal, session)
        data = _fold_journal(_read_journal(path))
        if not data:
            return {"status": "idle", "events": []}
        out = _reconcile(data)
        if out.get("stale"):
            _persist_finish(path, out)
        out["step_count"] = fold_step_count(out.get("blocks") or [])
        return out
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
        if not data:
            return {"status": "idle", "events": []}
        # Reconcile outside the file lock: `_reconcile` takes `_BUFFER_LOCK`,
        # and `event` holds `_BUFFER_LOCK` while it waits for this file lock,
        # so nesting them here in the opposite order deadlocks both threads.
        out = _reconcile(data)
        if out.get("stale"):
            with _locked(path):
                current = _read(path)
                # Only close the turn we judged stale, and only if no writer
                # finished or replaced it while the lock was released.
                if (current and current.get("id") == data.get("id")
                        and str(current.get("status")) == "active"):
                    current.update({"status": out["status"], "stale": True,
                                    "error": out.get("error") or current.get("error") or "",
                                    "finished_at": time.time()})
                    if isinstance(out.get("recovery"), dict):
                        current["recovery"] = out["recovery"]
                    _write(path, current)
        out["step_count"] = fold_step_count(out.get("blocks") or [])
        return out
    except OSError:
        return {"status": "idle", "events": []}


def work_stopped(principal: Any = None, session: Any = None) -> tuple[bool, dict[str, Any]]:
    """Whether the newest turn's work is finished, with the snapshot it read.

    ``snapshot`` already reconciles a turn whose driver exited, so a status of
    ``complete``, ``error`` or ``stopped`` means the stream's caller returned and
    no local work is left to overlap. Only ``active`` still has work running.
    """
    snap = snapshot(principal, session)
    return (str(snap.get("status")) != "active"), snap


def elsewhere(principal: Any = None, session: Any = None) -> dict[str, Any]:
    """The newest active turn that belongs to a *different* session than ``session``.

    The per-principal document holds the latest ``begin`` across every
    conversation, so it is the cross-session view a client needs to notice a turn
    running in another chat while this one is idle. Returns an idle record when the
    newest turn is this session's, is finished, or carries no session.
    """
    data = snapshot(principal)
    mine = str(session or "").strip()
    theirs = str(data.get("session") or "").strip()
    if (str(data.get("status")) == "active" and data.get("id")
            and theirs and theirs != mine):
        return data
    return {"status": "idle", "events": []}


def since(principal: Any = None, session: Any = None,
          seq: Any = 0) -> list[dict[str, Any]]:
    """Journal records newer than ``seq`` for a reconnecting client.

    Returns the raw lines (each with its ``seq``), so a client can fold or apply
    only what it missed.
    """
    if not session:
        return []
    try:
        after = int(seq or 0)
    except (TypeError, ValueError):
        after = 0
    return [line for line in _read_journal(_journal_path(principal, session))
            if int(line.get("seq") or 0) > after]


def sessions(principal: Any = None) -> list[dict[str, Any]]:
    """The sessions ``principal`` has a journal for, newest first."""
    directory = _journal_dir(principal)
    try:
        files = list(directory.glob("*.jsonl"))
    except OSError:
        return []
    out = []
    for path in files:
        try:
            updated = path.stat().st_mtime
        except OSError:
            continue
        out.append({"session": path.stem, "updated": updated})
    out.sort(key=lambda row: row["updated"], reverse=True)
    return out


def owner(principal: Any = None) -> str:
    """The face that currently drives the latest turn, or "" when idle."""
    data = snapshot(principal)
    if not data.get("id"):
        return ""
    return str(data.get("owner") or data.get("source") or "")


def claim(turn_id: str, surface: str,
          principal: Any = None, session: Any = None) -> Optional[dict[str, Any]]:
    """Give ``surface`` ownership of an active turn (the "Work from here" button).

    The origin device keeps streaming; ownership only decides where approval
    cards are shown. Returns the updated snapshot, or None when the turn is
    gone, finished, or ``surface`` is empty.

    With ``session`` the claim is recorded in that conversation's journal, so a
    turn that is not the newest across sessions (the per-principal document only
    holds the latest) can still be taken over. Without it the legacy document is
    claimed, as before.
    """
    surface = str(surface or "").strip()
    if not turn_id or not surface:
        return None
    now = time.time()
    session = str(session or "").strip()
    if session:
        journal = _journal_path(principal, session)
        try:
            current = _fold_journal(_read_journal(journal))
            if current.get("id") != turn_id or current.get("status") != "active":
                return None
            _append_records(journal, [{
                "at": now, "turn": turn_id, "type": "claim",
                "owner": surface, "taken_over_at": now,
            }])
            _claim_legacy(turn_id, surface, principal, now)
            return _fold_journal(_read_journal(journal))
        except OSError:
            return None
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
            if data.get("id") != turn_id or data.get("status") != "active":
                return None
            data["owner"] = surface
            data["taken_over_at"] = now
            data["updated_at"] = now
            _write(path, data)
            return data
    except OSError:
        return None


def _claim_legacy(turn_id: str, surface: str, principal: Any, now: float) -> None:
    """Mirror a session claim into the per-principal document when it holds the
    same turn, so approval routing that still reads it sees the new owner."""
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
            if data.get("id") == turn_id and data.get("status") == "active":
                data["owner"] = surface
                data["taken_over_at"] = now
                data["updated_at"] = now
                _write(path, data)
    except OSError:
        pass


def _stop_path(turn_id: str) -> Path:
    return _live_dir() / f"stop-{_safe_key(str(turn_id))}"


def request_stop(turn_id: Optional[str]) -> bool:
    """Ask the process that owns ``turn_id`` to abort it.

    Any surface can drop this marker; the owner's event loop notices it at its
    next stream event and aborts the turn. This is how a turn started on one
    device is stopped from another.
    """
    if not turn_id:
        return False
    try:
        path = _stop_path(turn_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(turn_id), encoding="utf-8")
        return True
    except OSError:
        return False


def stop_requested(turn_id: Optional[str]) -> bool:
    """True once a stop was requested for ``turn_id``; clears the marker."""
    if not turn_id:
        return False
    if turn_id in _STOPPED:
        return True
    path = _stop_path(turn_id)
    try:
        if not path.exists():
            return False
    except OSError:
        return False
    _STOPPED.add(turn_id)
    try:
        path.unlink()
    except OSError:
        pass
    return True

