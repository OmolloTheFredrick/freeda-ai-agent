"""Route approval cards to the device that owns the live turn.

The desktop app and the mobile bridge are separate processes, each with its own
in-process :mod:`approvals` broker. A turn started on one surface can be taken
over by the other (see :func:`live_turn.claim`), but the tool that asks for
approval still runs inside the origin process. This module is the hand-off:
the origin publishes the card here and keeps waiting, the owner polls it, shows
it, and writes the answer back.

Files live under ``~/.freeda/approvals``; a request that nobody answers simply
times out in the broker, exactly like an unanswered card in the UI.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

# Faces that can show an approval card and answer it (see surface.LABELS).
SURFACE_DESKTOP = "workspace"
SURFACE_PHONE = "phone"
SURFACE_TELEGRAM = "telegram"
SURFACES = {SURFACE_DESKTOP, SURFACE_PHONE, SURFACE_TELEGRAM}

# A card older than this is abandoned: the broker has already timed out.
_MAX_AGE = 3600.0


def _root() -> Path:
    return Path(os.environ.get("FREEDA_APPROVAL_DIR") or
                (Path.home() / ".freeda" / "approvals"))


def _pending_path(request_id: str) -> Path:
    return _root() / f"{request_id}.pending.json"


def _answer_path(request_id: str) -> Path:
    return _root() / f"{request_id}.answer.json"


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".approval-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def owner(principal: Any = None) -> str:
    """The face that owns the live turn, or "" when there is none.

    Pass the asking ``principal`` so a concurrent turn routes its card to its
    own face; with no principal this is the owner's turn.
    """
    try:
        from freeda_app.runtime import live_turn
        return live_turn.owner(principal)
    except Exception:  # noqa: BLE001 - routing must never break a tool call
        return ""


def offer(payload: dict[str, Any], surface: str) -> bool:
    """Publish a card for ``surface``. False when it could not be written."""
    request_id = str((payload or {}).get("id") or "")
    surface = str(surface or "").strip()
    if not request_id or not surface:
        return False
    record = dict(payload)
    record.update({"surface": surface, "offered_at": time.time()})
    try:
        _write(_pending_path(request_id), record)
        return True
    except OSError:
        return False


def wait(request_id: str, timeout: float) -> Optional[dict[str, Any]]:
    """Block until the owner answers ``request_id``; None on timeout."""
    request_id = str(request_id or "")
    if not request_id:
        return None
    answer_path = _answer_path(request_id)
    deadline = time.monotonic() + max(0.0, float(timeout))
    while time.monotonic() < deadline:
        answer = _read(answer_path)
        if answer:
            _discard(request_id)
            return answer
        time.sleep(0.15)
    _discard(request_id)
    return None


def delegate(payload: dict[str, Any], surface: str, timeout: float) -> bool:
    """Offer a card to another surface and answer the local broker when it replies.

    Returns False when the card could not be published, so the caller can fall
    back to its own UI. The wait runs on a daemon thread because the approval
    sink is called from the turn's own thread, which must stay responsive.
    """
    request_id = str((payload or {}).get("id") or "")
    if not request_id or not offer(payload, surface):
        return False

    def _await() -> None:
        answer = wait(request_id, timeout)
        if not answer:
            return
        try:
            from freeda_app.runtime import approvals
            approvals.resolve(request_id, bool(answer.get("approved")),
                              str(answer.get("reason") or ""),
                              str(answer.get("option") or ""),
                              answer.get("answers") if isinstance(
                                  answer.get("answers"), dict) else {})
        except Exception:  # noqa: BLE001 - the broker may already have timed out
            pass

    threading.Thread(target=_await, daemon=True,
                     name=f"approval-relay-{request_id}").start()
    return True


def pending_for(surface: str) -> list[dict[str, Any]]:
    """Cards waiting for ``surface``, oldest first, in approval-card shape."""
    surface = str(surface or "").strip()
    if not surface:
        return []
    try:
        paths = sorted(_root().glob("*.pending.json"))
    except OSError:
        return []
    now = time.time()
    cards: list[tuple[float, dict[str, Any]]] = []
    for path in paths:
        record = _read(path)
        if not record or record.get("surface") != surface:
            continue
        request_id = str(record.get("id") or "")
        if not request_id:
            continue
        if _answer_path(request_id).exists():
            _discard(request_id)
            continue
        offered = float(record.get("offered_at") or 0)
        if now - offered > _MAX_AGE:
            _discard(request_id)
            continue
        cards.append((offered, {key: value for key, value in record.items()
                                if key not in {"surface", "offered_at"}}))
    cards.sort(key=lambda item: item[0])
    return [card for _, card in cards]


def answer(request_id: str, approved: bool, option: str = "", reason: str = "",
           surface: str = "", answers: Optional[dict[str, Any]] = None) -> bool:
    """Record the owner's decision for a card handed off by another process."""
    request_id = str(request_id or "")
    if not request_id or not _pending_path(request_id).exists():
        return False
    try:
        _write(_answer_path(request_id), {
            "id": request_id,
            "approved": bool(approved),
            "option": str(option or ""),
            "reason": str(reason or ""),
            "answers": dict(answers or {}),
            "surface": str(surface or ""),
            "answered_at": time.time(),
        })
        return True
    except OSError:
        return False


def withdraw(request_id: str) -> None:
    """Forget a card, e.g. after its relay timed out."""
    _discard(str(request_id or ""))


def _discard(request_id: str) -> None:
    if not request_id:
        return
    for path in (_pending_path(request_id), _answer_path(request_id)):
        try:
            path.unlink()
        except OSError:
            pass