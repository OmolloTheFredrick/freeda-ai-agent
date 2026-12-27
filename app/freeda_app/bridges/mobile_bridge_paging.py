"""Chat history reading and paging for the mobile bridge.

Extracted from ``mobile_bridge`` — the transcript readers and the
cursor-paged history endpoint."""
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

def chat_history(mode: str, limit: int = 30, session: str = "") -> list:
    """Recent user/assistant messages of the shared conversation, oldest first."""
    rows: list = []
    journal_session = ""
    if _mb().client is None:
        return rows
    if mode == "code":
        from freeda_app.runtime import code_backend
        conv = _mb().client._code_conversation()
        requested = str(session or "")
        if requested.startswith("conv:"):
            requested = requested[5:]
        if requested:
            conv = requested
        journal_session = str(conv)
        sent = {}
        for slot in ((code_backend._load_sessions().get(conv) or {}).get("backends") or {}).values():
            if isinstance(slot, dict):
                sent.update(slot.get("prompts") or {})
        rows_turns = code_backend.read_turns(conv)
        try:
            from freeda_app.runtime import live_turn
            # A turn stopped, errored or cut by a restart wrote no _mb().assistant row;
            # refold it from the journal so the phone history keeps it too.
            rows_turns = live_turn.recover_turns(None, conv, rows_turns)
        except Exception:  # noqa: BLE001 - history must still render
            rows_turns = code_backend.read_turns(conv)
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import prompt_store
            captured = prompt_store.load(str(conv))
            user_texts = [_mb()._inject.request(str(row.get("content") or "")).casefold().strip()
                          for row in rows_turns if row.get("role") == "user"]
            added_missing = False
            for snapshot in live_turn.session_history(None, str(conv)):
                if str(snapshot.get("status") or "") not in {"error", "stopped"}:
                    continue
                prompt = str(snapshot.get("prompt") or "").strip()
                key = _mb()._inject.request(prompt).casefold().strip()
                if not key or any(key == old or (len(key) >= 48 and key in old)
                                  or (len(old) >= 48 and old in key) for old in user_texts):
                    continue
                detail = captured.get(f"turn:{snapshot.get('id')}")
                if not detail:
                    detail = prompt_store.backfill_legacy(
                        str(conv), f"turn:{snapshot.get('id')}", prompt)
                rows_turns.append({"backend": "opencode", "role": "user",
                                   "content": prompt, "ts": snapshot.get("started_at") or 0,
                                   "prompt_details": detail, "recovered": True})
                user_texts.append(key)
                added_missing = True
            if added_missing:
                rows_turns.sort(key=lambda row: float(row.get("ts") or 0))
                rows_turns = live_turn.recover_turns(None, conv, rows_turns)
        except Exception as exc:  # noqa: BLE001 - recovery details are optional
            _mb().log(f"missing code prompt recovery unavailable: {type(exc).__name__}")
        try:
            from freeda_app.runtime import prompt_store
            captured = prompt_store.load(str(conv))
            snapshots = live_turn.session_history(None, str(conv))
            for snapshot in snapshots:
                detail = captured.get(f"turn:{snapshot.get('id')}")
                prompt = _mb()._inject.request(str(snapshot.get("prompt") or "")).casefold().strip()
                if not detail or not prompt:
                    continue
                for row in rows_turns:
                    if row.get("role") != "user" or row.get("prompt_details"):
                        continue
                    key = _mb()._inject.request(str(row.get("content") or "")).casefold().strip()
                    if key and (key == prompt or (len(key) >= 48 and key in prompt)
                                or (len(prompt) >= 48 and prompt in key)):
                        row["prompt_details"] = detail
                        try:
                            code_backend.set_prompt_details(
                                conv, str(row.get("backend") or "opencode"),
                                str(row.get("content") or ""), detail)
                        except Exception:
                            pass
                        break
        except Exception as exc:  # noqa: BLE001 - prompt metadata is optional
            _mb().log(f"prompt history backfill unavailable: {type(exc).__name__}")
        # A native OpenCode transcript can preserve the complete prompt even
        # when an older canonical conversation row has no prompt_details yet.
        native_details: list[tuple[str, dict[str, Any]]] = []
        try:
            entry = code_backend._load_sessions().get(conv) or {}
            slot = (entry.get("backends") or {}).get("opencode") or {}
            native_id = str(slot.get("session") or "")
            if native_id:
                service = _mb()._project_service()
                page = service.session_transcript(native_id)
                native_items = list(page.get("items") or [])
                cursor = int(page.get("cursor") or 0)
                has_more = bool(page.get("has_more"))
                seen_cursors: set[int] = set()
                older_items: list[dict[str, Any]] = []
                while has_more and cursor not in seen_cursors:
                    seen_cursors.add(cursor)
                    older = service.transcript_page(native_id, cursor)
                    older_items.extend(older.get("items") or [])
                    next_cursor = int(older.get("cursor") or 0)
                    has_more = bool(older.get("has_more"))
                    if next_cursor == cursor:
                        break
                    cursor = next_cursor
                native_items = older_items + native_items
                native_details = [(str(item.get("text") or ""), item["prompt_details"])
                                  for item in native_items
                                  if item.get("kind") == "user"
                                  and isinstance(item.get("prompt_details"), dict)]
        except Exception as exc:  # noqa: BLE001 - native history is optional
            _mb().log(f"prompt history backfill unavailable: {type(exc).__name__}")

        claimed_native: set[int] = set()

        def native_prompt_detail(content: str):
            key = _mb()._inject.request(str(content or "").strip())
            for index, (native_text, detail) in enumerate(native_details):
                if index in claimed_native:
                    continue
                other = _mb()._inject.request(native_text)
                if key and (key == other or (len(key) >= 48 and key in other)
                            or (len(other) >= 48 and other in key)):
                    claimed_native.add(index)
                    return detail
            return None

        try:
            code_backend.backfill_prompt_details(conv, native_checked=True)
            persisted_rows = code_backend.read_turns(conv)
            persisted_by_text: dict[str, list[dict[str, Any]]] = {}
            for persisted in persisted_rows:
                if persisted.get("role") == "user" and persisted.get("prompt_details"):
                    key = _mb()._inject.request(str(persisted.get("content") or "")).casefold().strip()
                    persisted_by_text.setdefault(key, []).append(persisted["prompt_details"])
            for row in rows_turns:
                if row.get("role") != "user" or row.get("prompt_details"):
                    continue
                key = _mb()._inject.request(str(row.get("content") or "")).casefold().strip()
                if key and persisted_by_text.get(key):
                    row["prompt_details"] = persisted_by_text[key][0]
        except Exception as exc:  # noqa: BLE001 - history remains readable
            _mb().log(f"prompt metadata migration unavailable: {type(exc).__name__}")

        for row in rows_turns:
            text = str(row.get("content") or "")
            files: list = []
            if row.get("role") == "user":
                existing_detail = row.get("prompt_details")
                legacy_placeholder = (isinstance(existing_detail, dict)
                                      and not str(existing_detail.get("system_prompt") or "").strip()
                                      and "not saved" in str(existing_detail.get("system_note") or "").lower())
                if not isinstance(existing_detail, dict) or legacy_placeholder:
                    detail = native_prompt_detail(text)
                    if detail:
                        row["prompt_details"] = detail
                        try:
                            code_backend.set_prompt_details(
                                conv, str(row.get("backend") or "opencode"), text, detail)
                        except Exception:
                            pass
                text = code_backend.user_request(text, sent)
                # The prompt the model saw carries a trailing <_mb().attachments>
                # block; the owner's words and their thumbnails are what a
                # phone bubble shows.
                text, files = _mb().attachments.split(text)
            # A failed turn has no answer text, but its fold (blocks) still holds
            # the narration and the failure, so keep it rather than dropping it.
            has_fold = row.get("role") == "assistant" and bool(row.get("blocks"))
            if (text or files or has_fold) and row.get("role") in ("user", "assistant"):
                out = {"role": row["role"], "text": text,
                       "_ts": _mb()._history_timestamp(row.get("ts") or row.get("_ts"))}
                if row.get("role") == "user" and isinstance(row.get("prompt_details"), dict):
                    out["prompt_details"] = row["prompt_details"]
                if files:
                    out["files"] = [_mb()._file_chip(f) for f in files]
                if row.get("role") == "assistant":
                    turn = _mb()._history_turn(row, mode)
                    if turn:
                        out["turn"] = turn
                rows.append(out)
    else:
        if session:
            from freeda_app.runtime import freeda_sessions
            name = str(session)
            if name.startswith("chat:"):
                name = name[5:]
            path = freeda_sessions.session_path(name)
        else:
            _mb().client.sync_shared_chat()
            path = _mb().client.active_session_path()
        try:
            from freeda_app.runtime import live_turn
            journal_session = (Path(path).stem if session
                               else live_turn.session_for(mode, _mb().client))
        except Exception:  # noqa: BLE001 - journal enrichment is optional
            journal_session = ""
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except (OSError, TypeError):
            lines = []
        try:
            from freeda_app.runtime import prompt_store
            prompt_details_by_anchor = prompt_store.load(Path(path).stem) if path else {}
        except Exception:  # noqa: BLE001 - prompt details are optional history metadata
            prompt_details_by_anchor = {}
        for line in lines:
            try:
                entry = json.loads(line) or {}
                msg = entry.get("message") or {}
            except (ValueError, AttributeError):
                continue
            text = _mb()._plain(msg.get("content")).strip()
            if text and msg.get("role") in ("user", "assistant"):
                if msg.get("role") == "user":
                    anchor = str(entry.get("id") or "")
                    detail = prompt_details_by_anchor.get(anchor)
                    if not isinstance(detail, dict):
                        try:
                            from freeda_app.runtime import prompt_store
                            detail = prompt_store.backfill_legacy(Path(path).stem, anchor, text)
                            prompt_details_by_anchor[anchor] = detail
                        except Exception:
                            detail = None
                    text = _mb()._inject.request(text)
                if text:
                    out = {"role": msg["role"], "text": text,
                           "_ts": _mb()._history_timestamp(entry.get("ts") or entry.get("timestamp"))}
                    if msg.get("role") == "user":
                        if isinstance(detail, dict):
                            out["prompt_details"] = detail
                    if msg.get("model") or entry.get("model"):
                        out["_model"] = msg.get("model") or entry.get("model")
                    # Every finished turn keeps its fold, chat modes included, so
                    # the portrait and mode read at the start of each turn.
                    if msg.get("role") == "assistant":
                        out["turn"] = _mb()._history_turn(msg, mode)
                    rows.append(out)
    # Prompt metadata may have been captured before a failed turn reached the
    # transcript. Match its dedicated-store record back to the user turn here;
    # the prompt itself is deliberately never written into the event journal.
    if journal_session:
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import prompt_store
            saved = prompt_store.load(str(journal_session))
            for snapshot in live_turn.session_history(None, str(journal_session)):
                detail = saved.get(f"turn:{snapshot.get('id')}")
                prompt = _mb()._inject.request(str(snapshot.get("prompt") or "")).casefold().strip()
                if not detail or not prompt:
                    continue
                for row in rows:
                    if row.get("role") != "user" or row.get("prompt_details") or row.get("promptDetails"):
                        continue
                    candidate = _mb()._inject.request(str(row.get("text") or "")).casefold().strip()
                    if candidate and (candidate == prompt or
                                      (len(candidate) >= 48 and candidate in prompt) or
                                      (len(prompt) >= 48 and prompt in candidate)):
                        row["prompt_details"] = detail
                        row["promptDetails"] = detail
                        break
        except Exception as exc:  # noqa: BLE001 - history should remain available
            _mb().log(f"prompt journal merge unavailable: {type(exc).__name__}")
    _mb()._backfill_journal_turns(rows, mode, journal_session)
    if limit > 0:
        rows = rows[-limit:]
    import hashlib
    for row in rows:
        identity = "\0".join((str(session or journal_session), str(row.get("role") or ""),
                              str(row.get("_ts") or ""), str(row.get("text") or "")))
        row["history_id"] = hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:20]
    _mb()._attach_mobile_turn_metrics(rows, mode, journal_session or session)
    for row in rows:
        if row["role"] == "assistant":
            row["html"] = _mb().assistant._to_html(row["text"])
            turn = row.get("turn")
            if isinstance(turn, dict):
                meta = row.get("_mobile_turn_meta") or {}
                if (row.get("_model") or meta.get("model")) and not turn.get("model"):
                    turn["model"] = str(row.get("_model") or meta.get("model"))
                turn["response_at"] = meta.get("response_at") or row.get("_ts") or turn.get("ts")
                turn["tps"] = meta.get("tps", 0)
                turn["tps_estimated"] = bool(meta.get("tps_estimated"))
        else:
            row["text"], files = _mb().attachments.split(row["text"])
            if files:
                row["files"] = [_mb()._file_chip(f) for f in files]
        row.pop("_ts", None)
        row.pop("_model", None)
        row.pop("_mobile_turn_meta", None)
    return rows


def _history_session(mode: str) -> str:
    """Stable bridge history key for the currently selected chat or code session."""
    if _mb().client is None:
        return ""
    if mode == "code":
        try:
            return "conv:" + str(_mb().client._code_conversation())
        except Exception:
            return ""
    try:
        return "chat:" + Path(_mb().client.active_session_path() or "").name
    except Exception:
        return ""


_FLIGHTS: dict = {}
_FLIGHTS_LOCK = threading.Lock()


def _single_flight(key, fn, *args):
    """Run ``fn`` once for concurrent callers with the same ``key``.

    Phones re-ask for history/chats after a timeout or reconnect while the first
    (CPU-heavy) read is still running; each extra read held the GIL and starved
    the event loop until heartbeats failed. Joiners share the in-flight result;
    nothing is cached after it finishes, so a later call always reads fresh.
    """
    with _FLIGHTS_LOCK:
        flight = _FLIGHTS.get(key)
        leader = flight is None
        if leader:
            flight = _FLIGHTS[key] = {"done": threading.Event()}
    if not leader:
        flight["done"].wait()
        if "error" in flight:
            raise flight["error"]
        return flight["result"]
    try:
        flight["result"] = fn(*args)
        return flight["result"]
    except BaseException as exc:
        flight["error"] = exc
        raise
    finally:
        with _FLIGHTS_LOCK:
            _FLIGHTS.pop(key, None)
        flight["done"].set()


def chat_history_page(mode: str, cursor: int = 0, session: str = "",
                      turns_per_page: int = 8) -> dict:
    """Read a page of whole turns from the bridge's authoritative transcript."""
    target = str(session or _history_session(mode) or "")
    rows = _single_flight(("history", mode, target), _mb().chat_history, mode, 0, target)
    total = len(rows)
    try:
        shown = max(0, min(total, int(cursor)))
    except (TypeError, ValueError):
        shown = 0
    end = total - shown if shown else total
    starts = [i for i, row in enumerate(rows[:end]) if row.get("role") == "user"]
    try:
        page_turns = max(1, min(32, int(turns_per_page)))
    except (TypeError, ValueError):
        page_turns = 8
    start = starts[max(0, len(starts) - page_turns)] if starts else 0
    page = rows[start:end]
    return {"ok": True, "messages": page, "session": target,
            "cursor": total - start, "has_more": start > 0,
            "loaded_messages": len(page), "total_messages": total}


def _stage_phone_files(raw) -> list:
    """Save files sent from the phone where every brain can read them."""
    files = []
    for item in (raw if isinstance(raw, list) else [])[:_mb().MAX_PHONE_FILES]:
        if isinstance(item, dict) and item.get("data"):
            files.append(_mb().attachments.stage(str(item.get("name") or ""), str(item["data"]),
                                           str(item.get("mime") or "")))
    return files



