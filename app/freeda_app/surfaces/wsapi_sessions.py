"""WorkspaceApi session lifecycle and ide methods.
Extracted methods of ``WorkspaceApi``."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def open_session(self, name: str, cursor: int = 0) -> dict[str, Any]:
    """Load a transcript for display and continue it on the next turn."""
    with self._lock:
        if self._active:
            return {"ok": False, "error": "Freeda is still working."}
    try:
        from freeda_app.runtime import freeda_sessions as sessions
    except Exception as exc:  # pragma: no cover - defensive
        return {"ok": False, "error": str(exc)}
    try:
        data = sessions.open_session(name, cursor=cursor)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    data = self._restore_failed_chat_activity(data)
    # Remember which chat transcript is now live, so a later mode change can
    # name it in the confirmation card (the chat-session anchor).
    self._chat_title = str(data.get("title") or name or "")
    client = self._client()
    if client is not None:
        try:
            info = client.resume_session(sessions.session_path(name))
            dropped = int(info.get("dropped") or 0) if isinstance(info, dict) else 0
            if dropped:
                data["warning"] = (
                    f"resumed with the last {info.get('kept')} messages in context "
                    f"({dropped} older messages stay on disk)"
                )
        except Exception as exc:
            data["warning"] = str(exc)
    measured = _facade()._usage_context("freeda", str(data.get("id") or ""))
    if measured:
        if isinstance(data.get("context"), dict) and data["context"].get("tps"):
            measured.setdefault("tps", data["context"]["tps"])
        data["context"] = measured
    self._log(f"session: {data.get('title') or name}")
    return {"ok": True, **data}


def rename_session(self, name: str, title: str) -> bool:
    try:
        from freeda_app.runtime import freeda_sessions as sessions

        return sessions.rename(name, title)
    except Exception as exc:
        print(f"[workspace] rename session failed: {exc}", flush=True)
        return False


def _ide_api(self) -> Any:
    if self._ide is None:
        from freeda_app.surfaces import ide

        self._ide = ide.Api(push=lambda kind, payload: self._emit(
            "ide", {"kind": kind, "payload": payload}))
    return self._ide


def _close_ide(self) -> None:
    ide_api, self._ide = self._ide, None
    if ide_api is not None:
        try:
            ide_api.chat_stop()
            ide_api.close_terminals()
        except Exception:
            pass


def ide_open(self, path: str, session: str = "") -> dict[str, Any]:
    """Point the IDE at a project folder (and optionally an OpenCode session)."""
    try:
        result = self._ide_api().set_root(str(path or ""), str(session or ""))
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if result.get("ok"):
        self._log(f"IDE: {result.get('path')}")
    return result


def ide_call(self, name: str, args: Optional[list] = None) -> Any:
    name = str(name or "")
    if name not in self._IDE_METHODS:
        return {"ok": False, "error": f"unknown IDE call: {name}"}
    try:
        return getattr(self._ide_api(), name)(*(args or []))
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _live_view_session(self) -> str:
    """The journal session this window is showing, or ``""`` for the legacy doc.

    A turn is published under the session the next turn would join
    (:func:`live_turn.session_for`): the resumed chat transcript, else the
    open project conversation, else the code folder's conversation. Reading
    with the same key is what keeps the desktop from adopting a turn running
    in another chat.
    """
    client = self._client()
    if self._chat_session_resumed():
        try:
            path = client.active_session_path() if client is not None else ""
        except Exception:  # noqa: BLE001
            path = ""
        return Path(str(path)).stem if path else ""
    if self._open_conv:
        return str(self._open_conv)
    if str(getattr(self, "_mode", "") or "") == "code":
        try:
            from freeda_app.runtime import code_backend

            return str(code_backend.conversation())
        except Exception:  # noqa: BLE001
            return ""
    try:
        path = client.active_session_path() if client is not None else ""
    except Exception:  # noqa: BLE001
        path = ""
    return Path(str(path)).stem if path else ""


def live_turn_snapshot(self, session: str = "") -> dict[str, Any]:
    """Read the live turn for ``session`` (else the one this window shows).

    With a session this folds that session's journal instead of the legacy
    per-principal document, so a turn in another conversation is neither
    lost nor mistaken for this window's.
    """
    try:
        from freeda_app.runtime import live_turn

        session = str(session or "") or self._live_view_session()
        return live_turn.snapshot(None, session or None)
    except Exception as exc:
        return {"status": "idle", "events": [],
                "error": f"{type(exc).__name__}: {exc}"}


def turn_recovery_html(self, turn_id: str = "") -> dict[str, Any]:
    """Render the Extra actions block for this session's failed turn.

    The planned actions render at once, with Continue and Retry disabled by
    the component because ``cleanup`` starts as ``unknown``. A status check
    is what later enables them.
    """
    try:
        from freeda_app.runtime import turn_recovery

        if not turn_recovery.enabled():
            return {"html": ""}
        from freeda_app.runtime import live_turn
        from freeda_app.runtime.turn_recovery_component import render_extra_actions

        snapshot = live_turn.snapshot(None, self._live_view_session() or None)
        expected = str(turn_id or "")
        if expected and str(snapshot.get("id") or "") != expected:
            return {"html": ""}
        if snapshot.get("status") != "error" or not snapshot.get("error"):
            return {"html": ""}
        recovery = snapshot.get("recovery")
        if not isinstance(recovery, dict):
            recovery = turn_recovery.classify_failure(
                snapshot.get("error"), str(snapshot.get("mode") or "chat"))
        recovery = {
            **recovery,
            "actions": turn_recovery.planned_actions(str(recovery.get("category") or "")),
            "turn_id": str(snapshot.get("id") or ""),
        }
        return {"html": render_extra_actions(recovery)}
    except Exception:
        return {"html": ""}


def _turn_running(self) -> bool:
    """Whether a turn is running in this window right now."""
    with self._lock:
        if getattr(self, "_active", False):
            return True
    try:
        from freeda_app.runtime import assistant

        return bool(getattr(assistant.Z, "b", False))
    except Exception:  # noqa: BLE001 - a missing client cannot be busy
        return False


def _continue_prompt(snapshot: Optional[dict[str, Any]] = None) -> str:
    """Build a compact handover for a user-approved continuation.

    The live journal keeps the original request, visible partial response,
    and a structured activity timeline. Use those as handover material, but
    never include hidden reasoning or raw tool arguments/results. A timeout
    can happen after a remote provider accepted the request, so the next
    turn is explicitly asked to inspect current state before repeating any
    side effect.
    """
    snap = snapshot if isinstance(snapshot, dict) else {}
    original = " ".join(str(snap.get("prompt") or "").split())
    if len(original) > 12_000:
        original = original[:8_000] + "\n[Middle of the original request omitted]\n" + original[-4_000:]
    partial = str(snap.get("text") or "").strip()[-6_000:]
    blocks = snap.get("blocks") if isinstance(snap.get("blocks"), list) else []
    activity: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("kind") or "")
        if kind == "tool":
            name = " ".join(str(block.get("name") or "tool").split())[:80]
            state = "failed" if block.get("error") else "ran"
            item = f"{name} ({state})"
        elif kind == "event":
            item = " ".join(str(block.get("name") or "event").split())[:80]
        else:
            continue
        if item and item not in activity:
            activity.append(item)
    activity_text = "; ".join(activity[-20:])
    recovery = snap.get("recovery") if isinstance(snap.get("recovery"), dict) else {}
    category = str(recovery.get("category") or "").replace("_", " ")
    timeout_note = (
        "The previous request may have completed remotely even though its "
        "response timed out. Verify the current state before repeating work.\n\n"
        if category == "timeout" else ""
    )
    handover = [
        "Continue the interrupted turn from the saved conversation and current workspace state.",
        timeout_note.rstrip(),
        "First inspect what actually completed. Treat the saved timeline and partial response as clues, "
        "not proof that a side effect succeeded. Do not repeat completed edits, commands, commits, "
        "messages, or other external actions. If an action's outcome is uncertain, check its current "
        "state before doing it again. Then complete the remaining parts of the original request and "
        "report what is done and anything still blocked.",
    ]
    if original:
        handover.extend(["Original user request:", original])
    if activity_text:
        handover.extend(["Recorded activity (tool names/status only):", activity_text])
    if partial:
        handover.extend(["Partial visible response (may be incomplete):", partial])
    return "\n\n".join(part for part in handover if part)


def turn_recovery_action(self, turn_id: str, action: str) -> dict[str, Any]:
    """Refresh the turn status, or start its approved recovery action.

    ``check_status`` re-reads the journal and returns the re-rendered block,
    with Continue and Retry enabled only when the turn is finished and
    nothing is running here. ``continue``, ``retry`` and ``fresh_session``
    start a new turn only after the same validation, and only once per turn
    id. Every refusal changes nothing.
    """
    action = str(action or "").strip()
    try:
        from freeda_app.runtime import live_turn
        from freeda_app.runtime import turn_recovery

        if not turn_recovery.enabled():
            return {"ok": False, "message": "Turn recovery is currently off."}
        if action != "check_status" and action not in turn_recovery.STARTERS:
            return {"ok": False, "message": "That action is not available."}
        from freeda_app.runtime.turn_recovery_component import render_extra_actions

        session = self._live_view_session() or ""
        stopped, snapshot = live_turn.work_stopped(None, session or None)
    except Exception:  # noqa: BLE001 - a guidance renderer never raises
        return {"ok": False, "message": "Could not read this turn's status."}
    turn_id = str(turn_id or "")
    if str(snapshot.get("id") or "") != turn_id:
        return {"ok": False, "message": "This turn is no longer the current saved turn."}
    recovery = snapshot.get("recovery")
    if not isinstance(recovery, dict):
        recovery = turn_recovery.classify_failure(
            snapshot.get("error"), str(snapshot.get("mode") or "chat"))
    recovery = {**recovery, "turn_id": turn_id}
    active = str(snapshot.get("status") or "") == "active"
    if action == "check_status":
        busy = self._turn_running()
        updated = turn_recovery.after_status(
            recovery, stopped=stopped, active=active or busy)
        message = ("Freeda is still finishing the previous turn."
                   if (active or busy)
                   else "No work is running. Continue or retry when you are ready.")
        return {"ok": True, "cleanup": updated.get("cleanup"),
                "html": render_extra_actions(updated), "message": message}

    # Everything below starts a new turn, so re-validate the whole gate.
    if active or self._turn_running():
        return {"ok": False,
                "message": "Freeda is still finishing the previous turn, so nothing was started."}
    if str(snapshot.get("status") or "") != "error":
        return {"ok": False, "message": "This turn is no longer in a failed state."}
    if turn_id in self._recovered:
        return {"ok": False, "message": "This turn was already recovered."}
    if session and session != (self._live_view_session() or ""):
        return {"ok": False, "message": "Open the conversation this turn belongs to first."}
    mode = str(snapshot.get("mode") or "chat").lower()
    if mode not in self._TOGGLES:
        mode = "chat"
    if action == "fresh_session":
        text = self._continue_prompt(snapshot)
        with self._lock:
            if self._active:
                return {"ok": False,
                        "message": "Freeda is still working, so nothing was started."}
            if turn_id in self._recovered:
                return {"ok": False, "message": "This turn was already recovered."}
            self._recovered.add(turn_id)
        self.new_session()
        self.ask(text, mode)
        return {"ok": True, "started": True, "mode": mode,
                "message": "Continuing with a handover in a fresh session."}
    if action == "retry":
        text = str(snapshot.get("prompt") or "").strip()
        if not text:
            return {"ok": False,
                    "message": "The original request was not saved, so there is nothing to retry."}
    else:
        text = self._continue_prompt(snapshot)
    with self._lock:
        if self._active:
            return {"ok": False,
                    "message": "Freeda is still working, so nothing was started."}
        if turn_id in self._recovered:
            return {"ok": False, "message": "This turn was already recovered."}
        self._recovered.add(turn_id)
    self.ask(text, mode)
    return {"ok": True, "started": True, "mode": mode,
            "message": "Continuing this conversation."}


def live_turn_since(self, session: str = "", seq: int = 0) -> dict[str, Any]:
    """Journal records newer than ``seq`` for a reconnecting client."""
    try:
        from freeda_app.runtime import live_turn

        session = str(session or "") or self._live_view_session()
        records = live_turn.since(None, session or None, seq)
        return {"records": records}
    except Exception as exc:
        return {"records": [], "error": f"{type(exc).__name__}: {exc}"}


def live_turn_claim(self, turn_id: str) -> dict[str, Any]:
    """JS -> Python: this window takes over the turn's approval cards."""
    try:
        from freeda_app.runtime import live_turn

        claimed = live_turn.claim(str(turn_id or ""), "workspace",
                                  None, self._live_view_session() or None)
        return {"claimed": bool(claimed),
                "turn": claimed or live_turn.snapshot(
                    None, self._live_view_session() or None)}
    except Exception as exc:
        return {"claimed": False, "turn": {"status": "idle", "events": []},
                "error": f"{type(exc).__name__}: {exc}"}


def _js(self, code: str) -> bool:
    win = self._window
    if win is None:
        return False
    try:
        win.evaluate_js(code)
        return True
    except Exception:
        return False


def _emit(self, kind: str, payload: Optional[dict[str, Any]] = None) -> bool:
    data = dict(payload or {})
    with self._emit_lock:
        self._emit_seq += 1
        data.setdefault("seq", self._emit_seq)
    data.setdefault("at", time.time())
    with self._lock:
        journal_turn = self._chat_journal_turn_id
    if journal_turn and kind not in {"prompt_details", "status"}:
        try:
            from freeda_app.runtime import live_turn

            live_turn.event(journal_turn, kind, data)
        except Exception:
            pass
    return self._js(
        "window.FreedaBridge && FreedaBridge.onEvent("
        f"{json.dumps(kind)}, {json.dumps(data, default=str)})"
    )


def _on_approval_request(self, payload: dict[str, Any]) -> bool:
    """Presenter for ``approvals``: raise the window, then render the card.

    Return True only if the card reached the page, so the broker falls back
    to the terminal (or a denial) instead of waiting on an unseen request.
    """
    if self._relay_approval(payload):
        return True
    if self._presenter is not None:
        try:
            self._presenter()
        except Exception:
            pass
    return self._emit("approval_request", payload)


def _relay_approval(self, payload: dict[str, Any]) -> bool:
    """Hand a card to the phone when the turn was handed over to it."""
    try:
        from freeda_app.runtime import approvals
        from freeda_app.runtime import approval_relay

        if approval_relay.owner() != approval_relay.SURFACE_PHONE:
            return False
        if approval_relay.delegate(payload, approval_relay.SURFACE_PHONE,
                                   approvals.DEFAULT_TIMEOUT):
            self._log("approval sent to the phone")
            return True
    except Exception as exc:  # noqa: BLE001 - fall back to the local card
        print(f"[workspace] approval relay failed: {exc}", flush=True)
    return False


def _watch_relayed_approvals(self) -> None:
    """Show cards another process handed to this window (a phone turn)."""
    seen: set[str] = set()
    while True:
        try:
            from freeda_app.runtime import approval_relay
            cards = approval_relay.pending_for(approval_relay.SURFACE_DESKTOP)
        except Exception:
            cards = []
        waiting: set[str] = set()
        for card in cards:
            request_id = str(card.get("id") or "")
            if not request_id:
                continue
            waiting.add(request_id)
            if request_id in seen:
                continue
            if self._emit("approval_request", card):
                seen.add(request_id)
        seen &= waiting
        time.sleep(1.0)


def _on_approval_closed(self, request_id: str, reason: str) -> None:
    """A request was withdrawn (e.g. its OpenCode turn stopped): drop the card."""
    try:
        from freeda_app.runtime import approval_relay
        approval_relay.withdraw(request_id)
    except Exception:
        pass
    self._emit("approval_closed", {"id": request_id, "reason": reason})


def resolve_approval(self, request_id: str, approved: bool,
                     option: str = "",
                     answers: Optional[dict[str, Any]] = None) -> bool:
    """JS -> Python: the user answered an approval card."""
    payload = answers if isinstance(answers, dict) else {}
    try:
        from freeda_app.runtime import approvals

        ok = approvals.resolve(str(request_id or ""), bool(approved),
                               option=str(option or ""), answers=payload)
        if not ok:
            # A card handed over by the phone: answer it in the relay.
            from freeda_app.runtime import approval_relay
            ok = approval_relay.answer(str(request_id or ""), bool(approved),
                                       str(option or ""), "", "workspace",
                                       answers=payload)
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[workspace] resolve approval failed: {exc}", flush=True)
        return False
    self._log(("approved " if approved else "denied ") + str(request_id or ""))
    return ok


def _log(self, msg: str) -> None:
    self._js(f"window.FreedaBridge && log({json.dumps(str(msg))})")


def _begin_chat_journal(self, prompt: str) -> str:
    """Start durable progress capture for ordinary desktop chat turns."""
    mode = self._current_mode()
    # OpenCode/code turns publish their own session-scoped journal from the
    # native event stream; do not record that same activity a second time.
    if mode == "code":
        return ""
    session = ""
    try:
        from freeda_app.runtime import assistant
        from freeda_app.runtime import freeda_sessions as sessions

        client = getattr(assistant.Z, "c", None)
        path = client.active_session_path() if client is not None else ""
        if path:
            session = str(sessions.describe(Path(path)).get("id") or "")
    except Exception as exc:  # noqa: BLE001 - journaling stays best effort
        print(f"[workspace] chat journal session unavailable: {exc}", flush=True)
    try:
        from freeda_app.runtime import live_turn

        turn_id = live_turn.begin(prompt, "desktop", mode, session=session)
    except Exception:
        turn_id = None
    turn_id = str(turn_id or "")
    with self._lock:
        self._chat_journal_turn_id = turn_id
    return turn_id


def _finish_chat_journal(self, status: str, reply: str = "", error: str = "",
                         note: str = "") -> None:
    with self._lock:
        turn_id = self._chat_journal_turn_id
        self._chat_journal_turn_id = ""
    if not turn_id:
        return
    try:
        from freeda_app.runtime import live_turn

        live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
    except Exception:
        pass

