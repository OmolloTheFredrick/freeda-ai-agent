"""The websocket request dispatcher for the mobile bridge.

Extracted from ``mobile_bridge`` — the per-message RPC switchboard."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

async def handle_request(websocket, data: dict) -> None:
    req_id = data.get("id")
    method = data.get("method")
    params = data.get("params") or {}
    try:
        if method == "audio.transcribe":
            audio = params.get("audio", "")
            _mb().log(f"audio.transcribe: req={req_id}, base64_chars={len(audio)}")
            text = await asyncio.to_thread(_mb().transcribe_mobile_audio, audio,
                                           params.get("format", "m4a"))
            _mb().log(f"Transcribed: {text!r}")
            await _mb()._reply(websocket, req_id, result={"text": text})
        elif method == "chat.send":
            text = str(params.get("message") or "").strip()
            mode = params.get("mode") or _mb().phone_mode()
            if mode not in _mb().phone_modes():
                await _mb()._reply(websocket, req_id, False, error=f"unknown mode: {mode!r}")
                return
            if mode != _mb().phone_mode():
                # The selector on the phone is the truth for this device: remember
                # it so modes.get, chat.history and switch_mode all agree with it.
                _mb().set_phone_mode(mode)
                _mb().log(f"mode -> {mode} (selected on the phone)")
                _mb().push_modes()
            try:
                files = await asyncio.to_thread(_mb()._stage_phone_files, params.get("attachments"))
            except Exception as exc:
                await _mb()._reply(websocket, req_id, False, error=f"Could not attach: {exc}")
                return
            if files:
                # Same block as the desktop composer: code brains open the files
                # themselves, the others also get readable text inlined.
                text = (text or "See the attached files.") + _mb().attachments.format_block(
                    files, inline_text=(mode != "code"))
                _mb().log(f"attached {len(files)} file(s) from the phone")
            if not text:
                await _mb()._reply(websocket, req_id, False, error="empty message")
                return
            await _mb().run_chat(websocket, req_id, text, mode,
                           session=str(params.get("session") or "") or None)
        elif method == "chat.stop":
            stopped = bool(_mb().client is not None and _mb().client.abort())
            if not stopped:
                # The turn is owned by another process (the desktop). Drop a
                # stop marker the owner notices at its next stream event.
                from freeda_app.runtime import live_turn
                snap = await asyncio.to_thread(live_turn.snapshot, None,
                                               _mb()._live_session(params))
                turn_id = str(snap.get("id") or "")
                if turn_id and str(snap.get("status")) == "active":
                    stopped = await asyncio.to_thread(live_turn.request_stop, turn_id)
            await _mb()._reply(websocket, req_id, result={"stopped": stopped})
        elif method == "chat.live":
            from freeda_app.runtime import live_turn
            session = _mb()._live_session(params)
            # This session's turn, plus the newest turn in *another* session (if
            # any), so the phone can badge "live in another chat" instead of
            # adopting a foreign turn.
            turn = await asyncio.to_thread(live_turn.snapshot, None, session)
            if str(turn.get("status") or "") in {"error", "stopped"}:
                turn = await asyncio.to_thread(_mb()._refresh_turn_recovery, turn, session)
            turn["elsewhere"] = await asyncio.to_thread(
                live_turn.elsewhere, None, session)
            await _mb()._reply(websocket, req_id, result=turn)
        elif method == "chat.live.since":
            from freeda_app.runtime import live_turn
            session = _mb()._live_session(params)
            records = await asyncio.to_thread(
                live_turn.since, None, session, params.get("seq") or 0)
            await _mb()._reply(websocket, req_id, result={"records": records})
        elif method == "turn.recovery.action":
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import turn_recovery

            action = str(params.get("action") or "").strip()
            turn_id = str(params.get("id") or "").strip()
            session = _mb()._live_session(params)
            if not turn_recovery.enabled():
                await _mb()._reply(websocket, req_id, result={"ok": False, "message": "Turn recovery is currently off."})
                return
            if not turn_id or (action != "check_status" and action not in turn_recovery.STARTERS) or action == "fresh_session":
                await _mb()._reply(websocket, req_id, result={"ok": False, "message": "That recovery action is not available."})
                return
            stopped, snapshot = await asyncio.to_thread(live_turn.work_stopped, None, session)
            if str(snapshot.get("id") or "") != turn_id:
                await _mb()._reply(websocket, req_id, result={"ok": False, "message": "This is no longer the current saved turn."})
                return
            recovery = snapshot.get("recovery")
            if not isinstance(recovery, dict):
                recovery = turn_recovery.classify_failure(snapshot.get("error"), str(snapshot.get("mode") or "chat"))
            if action == "check_status":
                recovery = turn_recovery.after_status(recovery, stopped=stopped,
                    active=str(snapshot.get("status") or "") == "active")
                snapshot["recovery"] = recovery
                saved = await asyncio.to_thread(
                    live_turn.record_recovery_status, turn_id, recovery, None, session)
                if not saved:
                    await _mb()._reply(websocket, req_id, result={"ok": False,
                        "message": "The saved turn changed while status was being checked."})
                    return
                await _mb()._reply(websocket, req_id, result={"ok": True, "turn": snapshot,
                    "message": "Turn status updated."})
                return
            if not stopped or str(snapshot.get("status") or "") != "error" or _mb().any_turn_active():
                await _mb()._reply(websocket, req_id, result={"ok": False,
                    "message": "Previous work is not confirmed stopped, so nothing was started.", "turn": snapshot})
                return
            category = str(recovery.get("category") or "unknown")
            available = {item.get("id") for item in turn_recovery.planned_actions(category)}
            if action not in available:
                await _mb()._reply(websocket, req_id, result={"ok": False, "message": "That action is not recommended for this error."})
                return
            if action == "retry":
                prompt = str(snapshot.get("prompt") or "").strip()
                if not prompt:
                    await _mb()._reply(websocket, req_id, result={"ok": False, "message": "The original request was not saved, so it cannot be retried."})
                    return
            else:
                original = str(snapshot.get("prompt") or "").strip()
                partial = str(snapshot.get("stream") or snapshot.get("text") or "").strip()
                activity = []
                for event in snapshot.get("events") or []:
                    if not isinstance(event, dict):
                        return
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    label = data.get("name") or data.get("label") or event.get("type")
                    if label and str(label) not in activity:
                        activity.append(str(label))
                prompt = ("Continue the interrupted request. First inspect the current state and recorded activity. "
                    "Avoid repeating actions with side effects unless you verify they are still needed.\n\n"
                    f"Original request:\n{original or '(not recorded)'}\n\n"
                    f"Visible partial response:\n{partial or '(none)'}\n\n"
                    f"Recorded activity:\n{', '.join(activity) if activity else '(none recorded)'}")
            with _mb()._RECOVERY_LOCK:
                if turn_id in _mb()._RECOVERED_TURN_IDS:
                    await _mb()._reply(websocket, req_id, result={"ok": False, "message": "This turn already has a recovery attempt."})
                    return
                _mb()._RECOVERED_TURN_IDS.add(turn_id)
            await _mb()._reply(websocket, req_id, result={"ok": True, "started": True,
                "prompt": prompt, "mode": snapshot.get("mode") or _mb().phone_mode(),
                "message": "Recovery prompt prepared. Starting it now."})
        elif method == "live_turn_claim":
            from freeda_app.runtime import live_turn
            turn_id = str(params.get("id") or "")
            session = _mb()._live_session(params)
            claimed = await asyncio.to_thread(live_turn.claim, turn_id, "phone",
                                             None, session)
            await _mb()._reply(websocket, req_id, result={
                "claimed": bool(claimed),
                "turn": claimed or await asyncio.to_thread(
                    live_turn.snapshot, None, session),
            })
        elif method == "approvals.pending":
            from freeda_app.runtime import approval_relay
            cards = await asyncio.to_thread(approval_relay.pending_for, "phone")
            await _mb()._reply(websocket, req_id, result={"items": cards})
        elif method == "chat.history":
            mode = params.get("mode") or _mb().phone_mode()
            rows = await asyncio.to_thread(_mb().chat_history, mode, int(params.get("limit") or 30),
                                           str(params.get("session") or ""))
            await _mb()._reply(websocket, req_id, result={"messages": rows, "mode": mode})
        elif method == "chat.history.page":
            mode = params.get("mode") or _mb().phone_mode()
            page = await asyncio.to_thread(
                _mb().chat_history_page, mode, params.get("cursor") or 0,
                str(params.get("session") or ""), params.get("turns_per_page") or 8)
            await _mb()._reply(websocket, req_id, result={**page, "mode": mode})
        elif method == "response.feedback.save":
            from freeda_app.runtime import response_feedback
            result = await asyncio.to_thread(
                response_feedback.save,
                str(params.get("feedback_id") or ""),
                str(params.get("rating") or ""),
                session=str(params.get("session") or ""),
                mode=str(params.get("mode") or ""),
                model=str(params.get("model") or ""),
            )
            await _mb()._reply(websocket, req_id, result=result)
        elif method == "response.feedback.get":
            from freeda_app.runtime import response_feedback
            ids = params.get("feedback_ids")
            if not isinstance(ids, list):
                ids = []
            ratings = await asyncio.to_thread(response_feedback.get_many, ids[:1000])
            await _mb()._reply(websocket, req_id, result={"ratings": ratings})
        elif method == "modes.get":
            await _mb()._reply(websocket, req_id, result=_mb().modes_info())
        elif method == "modes.set":
            _mb().set_phone_mode(str(params.get("mode") or ""))
            _mb().push_modes()
            await _mb()._reply(websocket, req_id, result=_mb().modes_info())
        elif method == "chats.list":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb()._single_flight, ("chats",), _mb().list_chats))
        elif method in ("chats.open", "chats.new", "chats.follow",
                        "projects.list", "projects.sessions", "projects.open"):
            if _mb().client is None:
                raise RuntimeError("The model client failed to start.")
            if _mb().TURN_LOCK.locked() and method not in ("projects.list", "projects.sessions"):
                raise RuntimeError("Freeda is still working; try again when the turn finishes.")
            calls = {
                "chats.open": lambda: _mb().open_chat(params.get("name")),
                "chats.new": _mb().new_chat,
                "chats.follow": _mb().follow_desktop,
                "projects.list": _mb().list_projects,
                "projects.sessions": lambda: _mb().project_sessions(str(params.get("id") or ""),
                                                              str(params.get("path") or ""),
                                                              ids=str(params.get("ids") or "")),
                "projects.open": lambda: _mb().open_project_session(str(params.get("id") or ""),
                                                              str(params.get("path") or "")),
            }
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(calls[method]))
        elif method == "media.radio":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.radio_stations))
        elif method == "media.search":
            result = await asyncio.to_thread(_mb().mobile_media.search, str(params.get("kind") or ""),
                                             str(params.get("query") or ""))
            await _mb()._reply(websocket, req_id, result=result)
        elif method == "media.link":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.link, str(params.get("kind") or "music"),
                str(params.get("query") or ""), int(params.get("limit") or 1)))
        elif method == "media.queue":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.queue))
        elif method == "media.queue.set":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.queue_set, params.get("items") or [], params.get("index") or 0))
        elif method == "media.queue.add":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.queue_add, params.get("items") or []))
        elif method == "media.queue.remove":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.queue_remove, str(params.get("target") or "")))
        elif method == "media.queue.clear":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.queue_clear))
        elif method == "media.like":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.toggle_like, params.get("item") or {}))
        elif method == "media.video.queue":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_queue, params.get("kind") or "video"))
        elif method == "media.video.queue.set":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_queue_set, params.get("items") or [], params.get("index") or 0,
                params.get("kind") or "video"))
        elif method == "media.video.queue.add":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_queue_add, params.get("items") or [], params.get("kind") or "video"))
        elif method == "media.video.queue.remove":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_queue_remove, str(params.get("target") or ""), params.get("kind") or "video"))
        elif method == "media.video.queue.clear":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_queue_clear, params.get("kind") or "video"))
        elif method == "media.video.like":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_toggle_like, params.get("item") or {}, params.get("kind") or "video"))
        elif method == "media.video.library":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_library, params.get("kind") or "video"))
        elif method == "media.video.playlist":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_playlist, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.video.playlist.add":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_playlist_add, str(params.get("name") or ""), params.get("item") or {},
                params.get("kind") or "video"))
        elif method == "media.video.playlist.remove":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_playlist_remove, str(params.get("name") or ""), str(params.get("target") or ""),
                params.get("kind") or "video"))
        elif method == "media.video.playlist.create":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_playlist_create, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.video.playlist.delete":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.video_playlist_delete, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.info":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.info, params.get("item") or {}, bool(params.get("refresh"))))
        elif method == "media.info.cached":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.info_cached, params.get("items") or []))
        elif method == "media.tags":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.tags))
        elif method == "media.genre":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.genre, str(params.get("tag") or ""), str(params.get("exclude") or ""),
                str(params.get("kind") or "genre")))
        elif method == "media.ask":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.ask, str(params.get("question") or ""), str(params.get("kind") or "music"),
                params.get("item"), str(params.get("station") or "")))
        elif method == "media.now":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.now_playing, params.get("item"), bool(params.get("playing", True)),
                str(params.get("device") or "phone")))
        elif method == "media.progress":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.report_progress, params.get("item"), params.get("sec") or 0,
                params.get("duration") or 0, str(params.get("kind") or ""),
                bool(params.get("playing", True)), bool(params.get("completed", False)),
                str(params.get("device") or "phone")))
        elif method == "media.resume":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.resume, str(params.get("target") or "")))
        elif method == "media.library":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.library))
        elif method == "media.playlist":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.playlist, str(params.get("name") or "")))
        elif method == "media.playlist.add":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.playlist_add, str(params.get("name") or ""), params.get("item") or {}))
        elif method == "media.playlist.remove":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.playlist_remove, str(params.get("name") or ""), str(params.get("target") or "")))
        elif method == "media.playlist.create":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.playlist_create, str(params.get("name") or "")))
        elif method == "media.playlist.delete":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(
                _mb().mobile_media.playlist_delete, str(params.get("name") or "")))
        elif method == "media.play":
            kind, target = str(params.get("kind") or ""), str(params.get("target") or "")
            _mb().log(f"media.play: {kind} {target[:80]!r}")
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().mobile_media.play, kind, target))
        elif method == "code.config":
            await _mb()._reply(websocket, req_id, result=await asyncio.to_thread(_mb().code_config))
        elif method == "code.setBackend":
            await _mb()._reply(websocket, req_id,
                         result=await asyncio.to_thread(_mb().set_code_backend,
                                                        str(params.get("backend") or "")))
        elif method == "code.setModel":
            await _mb()._reply(websocket, req_id,
                         result=await asyncio.to_thread(_mb().set_code_model,
                                                        str(params.get("backend") or ""),
                                                        str(params.get("model") or "")))
        elif method == "code.models":
            await _mb()._reply(websocket, req_id,
                         result=await asyncio.to_thread(_mb().code_models,
                                                        str(params.get("backend") or "")))
        elif method == "bridge.info":
            await _mb()._reply(websocket, req_id, result=_mb().bridge_info())
        elif method == "client.log":
            # Diagnostics from the phone (it has no console we can read).
            line = f"{time.strftime('%H:%M:%S')} {str(params.get('msg') or '')[:2000]}\n"
            with open(os.path.expanduser("~/.pyclaw/phone.log"), "a", encoding="utf-8") as fh:
                fh.write(line)
            await _mb()._reply(websocket, req_id, result={"ok": True})
        elif method == "bridge.restart":
            info = _mb().bridge_info()
            scheduled = _mb().request_restart(str(params.get("reason") or "phone"),
                                        float(params.get("delay") or 1.0))
            await _mb()._reply(websocket, req_id, result={**info, "scheduled": scheduled})
        elif method == "approval.resolve":
            request_id = str(params.get("id") or "")
            approved = bool(params.get("approved"))
            reason = str(params.get("reason") or "")
            option = str(params.get("option") or "")
            answers = params.get("answers") if isinstance(params.get("answers"), dict) else {}
            ok = _mb().approvals.BROKER.resolve(request_id, approved, reason, option, answers)
            if not ok:
                # A card handed over by the desktop: answer it in the relay.
                from freeda_app.runtime import approval_relay
                ok = await asyncio.to_thread(
                    approval_relay.answer, request_id, approved, option, reason, "phone", answers)
            _mb().PENDING_APPROVALS.pop(request_id, None)
            if ok:
                await _mb()._broadcast({"type": "event", "name": "approval_closed",
                                  "data": {"id": request_id, "reason": "answered"}})
            await _mb()._reply(websocket, req_id, ok, error=None if ok else "approval is no longer pending")
        else:
            await _mb()._reply(websocket, req_id, False, error=f"unknown method: {method}")
    except Exception as exc:
        _mb().log(f"{method} failed: {type(exc).__name__}: {exc}")
        await _mb()._reply(websocket, req_id, False, error=str(exc))



