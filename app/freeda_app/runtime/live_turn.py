"""Small cross-process journal of Freeda's live chat turns.

The desktop, the phone bridge and the Telegram bridge have separate model
clients. This file lets any connected surface recover a turn's prompt and its
streamed progress after a socket or window reconnects.

Two views are kept:

* a **per-session journal**, ``~/.freeda/live/<principal>/<session>.jsonl`` --
  one line per mutation (``turn`` -> ``text``/``reasoning``/``tool_start``/... ->
  ``finish``), append-only and ``seq``-numbered. ``snapshot(session)`` folds the
  newest turn; ``since(session, seq)`` streams the deltas a reconnecting client
  missed; ``sessions()`` lists the journals this principal holds. This is what
  makes two sessions (or two devices on one session) coherent at once.
* a **per-principal snapshot**, ``live_turn.json`` (and ``live_turn.<id>.json``
  for a resolved non-owner), the legacy single-document view ``snapshot()``
  without a session still reads for one release. A session turn is mirrored into
  it, so an old client that never names a session keeps working.

The snapshot is kept **per principal**: the owner keeps ``live_turn.json`` and a
resolved non-owner principal (today, a Telegram family/partner) gets their own
``live_turn.<id>.json``. One person's prompt can therefore never surface in
another person's window -- the desktop only ever reads the owner's file.
"""
from __future__ import annotations

import fcntl
import json
import os
import pickle
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from freeda_core.access import principal_key


_BUFFER_LOCK = threading.RLock()
_PENDING: dict[str, dict[str, Any]] = {}
# turn id -> the file that turn belongs to, so event()/finish() land in the
# right principal's _facade().snapshot without the caller re-stating the principal.
_TURN_PATHS: dict[str, Path] = {}
# turn id -> (journal path, session id), for a session-scoped turn.
_TURN_JOURNAL: dict[str, tuple[Path, str]] = {}
# Turn ids we have already seen a cross-surface stop request for.
_STOPPED: set[str] = set()
_FLUSH_INTERVAL = 0.35
# A turn whose driver process is gone is stale at once; a legacy turn (one
# written before ``driver_pid`` existed) is only treated as abandoned after this
# long with no activity, to leave room for a long single tool call.
_STALE_AFTER_NO_PID = 900.0


def session_for(mode: str, client: Any = None) -> str:
    """The session a turn belongs to.

    Code turns share the Freeda conversation (the same key the phone reads, so a
    desktop code turn and a phone code turn land in one journal). Other modes
    use the client's active transcript; with no client, the mode name.
    """
    try:
        if str(mode or "") == "code":
            from freeda_app.runtime import code_backend

            return str(code_backend.conversation())
    except Exception:
        pass
    try:
        path = client.active_session_path() if client is not None else ""
        if path:
            return Path(str(path)).stem
    except Exception:
        pass
    return str(mode or "chat")


def _path(principal: Any = None) -> Path:
    """The snapshot file for ``principal`` (the owner's file when unset/owner)."""
    base = _facade()._base_path()
    key = principal_key(principal)
    if key == "owner":
        return base
    return base.with_name(f"{base.stem}.{_facade()._safe_key(key)}{base.suffix}")


def _turn_path(turn_id: str) -> Path:
    with _BUFFER_LOCK:
        return _TURN_PATHS.get(turn_id) or _facade()._base_path()


def _locked(path: Path):
    class Lock:
        def __enter__(self):
            path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = path.with_suffix(path.suffix + ".lock").open("a+")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
            return self

        def __exit__(self, *_exc):
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
    return Lock()


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    fd, name = tempfile.mkstemp(prefix=".live-turn-", suffix=".tmp", dir=path.parent)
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


def _merge_stream(prev: str, chunk: str) -> str:
    """Fold a streamed chunk, mirroring the phone's ``mergeLiveText``.

    OpenCode re-sends a part's whole text (cumulative), other backends send a
    delta: a chunk that already starts with what we hold replaces it, a repeat of
    the tail is ignored, anything else appends -- so nothing is doubled.
    """
    prev = str(prev or "")
    nxt = str(chunk or "")
    if not nxt:
        return prev
    if nxt.startswith(prev):
        return nxt
    if prev.endswith(nxt):
        return prev
    return prev + nxt


# The explicit status a surface shows while a turn runs. Deriving it here, from
# the same records every producer already journals, keeps the live socket, the
# phone's poll and history in step instead of each surface guessing.
PHASE_LABELS = {
    "thinking": "Thinking",
    "routing": "Routing",
    "reasoning": "Reasoning",
    "responding": "Responding",
    "tool": "Running a tool",
    "waiting": "Waiting for delegated work",
    "notice": "Notice",
    "brain_switch": "Switching brain",
    "complete": "Completed",
    "error": "Failed",
    "stopped": "Stopped",
}

_TOOL_LABELS = {
    "read": "Reading a file",
    "edit": "Editing a file",
    "write": "Editing a file",
    "patch": "Editing a file",
    "multiedit": "Editing a file",
    "shell": "Running a command",
    "bash": "Running a command",
    "exec": "Running a command",
    "terminal": "Running a command",
    "grep": "Searching the code",
    "search": "Searching the code",
    "glob": "Listing files",
    "list": "Listing files",
    "ls": "Listing files",
    "task": "Working on a task",
    "webfetch": "Fetching a page",
    "fetch": "Fetching a page",
    "websearch": "Fetching a page",
    "todo": "Updating the plan",
    "todowrite": "Updating the plan",
}


def _tool_label(name: str) -> str:
    return _TOOL_LABELS.get(str(name or "").lower()) or (
        f"Calling {name}" if name else "Calling a tool")


def _short_detail(value: Any, limit: int = 80) -> str:
    """A one-line hint for the status row: a command, a file name, an argument."""
    if value in (None, ""):
        return ""
    if isinstance(value, dict):
        for key in ("cmd", "command", "path", "file", "pattern", "query", "url", "target"):
            item = value.get(key)
            if item:
                text = str(item)
                if key in ("path", "file"):
                    text = os.path.basename(text)
                return text[:limit]
        try:
            return json.dumps(value, ensure_ascii=False, default=str)[:limit]
        except (TypeError, ValueError):
            return ""
    return str(value)[:limit].replace("\n", " ")


def phase_for(name: str, payload: Any = None) -> Optional[dict[str, Any]]:
    """The turn status one record puts the surface in, or None to keep the last.

    ``text``/``reasoning`` deltas arrive per chunk; returning the same phase is
    intentional -- callers dedupe on ``phase`` so a status is sent once per
    transition, while every delta still streams.
    """
    info = payload if isinstance(payload, dict) else {}
    if name == "delegation_wait":
        agents = info.get("agents") if isinstance(info.get("agents"), list) else []
        count = len(agents)
        label = (f"Waiting for {count} delegated "
                 f"{'report' if count == 1 else 'reports'}" if count
                 else "Waiting for delegated reports")
        return {"phase": "waiting", "label": label}
    if name == "text":
        return {"phase": "responding", "label": PHASE_LABELS["responding"]}
    if name == "reasoning":
        return {"phase": "reasoning", "label": PHASE_LABELS["reasoning"]}
    if name == "tool_start":
        tool = str(info.get("name") or "tool")
        return {"phase": "tool", "label": _tool_label(tool), "tool": tool,
                "detail": _short_detail(info.get("args"))}
    if name == "tool_end":
        tool = str(info.get("name") or "tool")
        return {"phase": "tool", "label": f"{tool} finished", "tool": tool,
                "detail": _short_detail(info.get("result"))}
    if name == "route":
        label = str(info.get("label") or "").strip()
        return {"phase": "routing",
                "label": f"Routing to {label}" if label else PHASE_LABELS["routing"]}
    if name == "notice":
        return {"phase": "notice",
                "label": str(info.get("label") or info.get("detail") or "Notice"),
                "detail": str(info.get("detail") or "")}
    if name == "brain_switch":
        label = str(info.get("label") or "").strip()
        return {"phase": "brain_switch",
                "label": f"Switching to {label}" if label else PHASE_LABELS["brain_switch"]}
    if name == "state":
        state = str(info.get("name") or "thinking").strip().lower()
        phase = state if state in PHASE_LABELS else "thinking"
        return {"phase": phase, "label": PHASE_LABELS[phase]}
    if name == "error":
        return {"phase": "error", "label": PHASE_LABELS["error"],
                "detail": str(info.get("error") or "")[:120]}
    return None


def _apply_ops(data: dict[str, Any], ops: list[tuple[str, Any]]) -> None:
    """Fold buffered stream events into ``data['blocks']``, in arrival order.

    The fold reads an ordered list of parts (thoughts, response streams, tool
    calls), so an in-between response is its own `Response` foldable once the
    turn lands in history or on another surface. Text/reasoning rewrite the
    trailing block of their own kind in place; every other event opens a block.
    """
    blocks = data.setdefault("blocks", [])
    for name, value in ops:
        status = phase_for(name, value)
        if status:
            data["phase"] = status["phase"]
            data["activity"] = {**status, "at": time.time()}
        if name == "text":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "text":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "text", "text": str(value)})
        elif name == "reasoning":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "reasoning":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "reasoning", "text": str(value)})
        elif name == "tool_start":
            info = value if isinstance(value, dict) else {}
            block: dict[str, Any] = {
                "kind": "tool", "name": str(info.get("name") or "tool"),
                "args": info.get("args")}
            # C5b: keep a sub-agent step's provenance on the block so an adopted
            # or reopened turn can nest it under its parent code_task card.
            for key in ("parent_call_id", "agent", "child_session"):
                if info.get(key):
                    block[key] = info[key]
            blocks.append(block)
        elif name == "tool_end":
            info = value if isinstance(value, dict) else {}
            tool = str(info.get("name") or "tool")
            result = info.get("result")
            result = "" if result is None else (
                result if isinstance(result, str)
                else json.dumps(result, ensure_ascii=False, default=str))
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "tool" and last.get("name") == tool:
                last["result"] = result[:240]
                last["error"] = info.get("error") is True
            else:
                blocks.append({"kind": "tool", "name": tool, "result": result[:240],
                               "error": info.get("error") is True})
        elif name in {"notice", "route", "brain_switch"}:
            info = value if isinstance(value, dict) else {}
            block: dict[str, Any] = {"kind": name,
                                     "name": str(info.get("label") or name),
                                     "data": info}
            if name == "notice":
                block["text"] = str(info.get("detail") or "")
            blocks.append(block)
        else:
            # Preserve every other non-content event in turn order too. The
            # journal's `events` array remains the raw source; this block makes
            # it available to transcript renderers after a restart/reopen.
            info = value if isinstance(value, dict) else {"value": value}
            event_name = (str(info.get("label") or name)
                          if str(name).startswith("delegation_") else str(name))
            blocks.append({"kind": "event", "name": event_name, "data": info})
    del blocks[:-200]


def _journal_lines(turn_id: str, at: float,
                   ops: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    """Turn a flush's ordered ops into journal records."""
    rows: list[dict[str, Any]] = []
    for name, value in ops:
        if name in ("text", "reasoning"):
            rows.append({"at": at, "turn": turn_id, "type": name,
                         "data": {"text": value}})
        else:
            rows.append({"at": at, "turn": turn_id, "type": name, "data": value})
    return rows


def begin(prompt: str, source: str, mode: str = "chat",
          principal: Any = None, session: Any = None) -> Optional[str]:
    """Start a new live turn for ``principal`` and return its identifier.

    With ``session`` the turn is also journaled to that session's append-only
    file, so another surface on the same conversation can fold and follow it; the
    per-principal snapshot is still written as the compatibility read.
    """
    path = _path(principal)
    session = str(session or "").strip()
    turn_id = uuid.uuid4().hex
    now = time.time()
    data = {
        "id": turn_id, "source": str(source or "desktop"),
        "origin": str(source or "desktop"), "owner": str(source or "desktop"),
        "mode": str(mode or "chat"), "prompt": str(prompt or "")[:100_000],
        "status": "active", "started_at": now, "updated_at": now,
        "driver_pid": os.getpid(),
        "text": "", "reasoning": "", "events": [], "blocks": [],
        "phase": "thinking",
        "activity": {"phase": "thinking", "label": PHASE_LABELS["thinking"], "detail": ""},
    }
    if session:
        data["session"] = session
    try:
        journal = _facade()._journal_path(principal, session) if session else None
        with _BUFFER_LOCK:
            _TURN_PATHS[turn_id] = path
            if journal is not None:
                _TURN_JOURNAL[turn_id] = (journal, session)
        with _locked(path):
            _write(path, data)
        if journal is not None:
            _facade()._append_records(journal, [{
                "at": now, "turn": turn_id, "type": "turn", "id": turn_id,
                "session": session, "prompt": data["prompt"], "source": data["source"],
                "origin": data["origin"], "owner": data["owner"], "mode": data["mode"],
                "status": "active", "started_at": now,
                "driver_pid": data["driver_pid"],
            }])
        return turn_id
    except OSError:
        with _BUFFER_LOCK:
            _TURN_PATHS.pop(turn_id, None)
            _TURN_JOURNAL.pop(turn_id, None)
        return None


def event(turn_id: Optional[str], name: str, payload: Optional[dict] = None) -> None:
    """Append one progress event if this turn is still the current snapshot."""
    if not turn_id:
        return
    path = _turn_path(turn_id)
    try:
        info = payload if isinstance(payload, dict) else {}
        safe = json.loads(json.dumps(info, ensure_ascii=False, default=str))
        now = time.time()
        with _BUFFER_LOCK:
            pending = _PENDING.setdefault(
                turn_id,
                {"text": "", "reasoning": "", "events": [], "ops": [], "last_flush": 0.0})
            if name in {"text", "reasoning"}:
                chunk = str(info.get("text") or "")
                pending[name] = (pending[name] + chunk)[-(100_000 if name == "text" else 40_000):]
                pending["ops"].append((name, chunk))
                if now - pending["last_flush"] < _FLUSH_INTERVAL:
                    return
            else:
                pending["events"].append({"type": str(name), "data": safe, "at": now})
                pending["ops"].append((str(name), safe))
            pending["last_flush"] = now
            flush = {key: pending[key] for key in ("text", "reasoning", "events", "ops")}
            pending.update(text="", reasoning="", events=[], ops=[])
            with _BUFFER_LOCK:
                journal = _TURN_JOURNAL.get(turn_id)
            with _locked(path):
                data = _read(path)
                if data.get("id") == turn_id and data.get("status") == "active":
                    data["text"] = (data.get("text", "") + flush["text"])[-100_000:]
                    data["reasoning"] = (data.get("reasoning", "") + flush["reasoning"])[-40_000:]
                    data.setdefault("events", []).extend(flush["events"])
                    data["events"] = data["events"][-500:]
                    _apply_ops(data, flush["ops"])
                    data["updated_at"] = now
                    _write(path, data)
            if journal is not None:
                _facade()._append_records(journal[0], _journal_lines(turn_id, now, flush["ops"]))
    except OSError:
        return


def finish(turn_id: Optional[str], status: str = "complete", reply: str = "",
           error: str = "", note: str = "") -> None:
    """Mark a turn complete while retaining its final streamed context.

    ``error`` is for a turn that failed or was cut unexpectedly. ``note`` is a
    neutral, non-error closing line (for example a deliberate restart), so a
    planned end is not shown to the owner as a failure.
    """
    if not turn_id:
        return
    path = _turn_path(turn_id)
    status = status if status in {"complete", "error", "stopped"} else "complete"
    now = time.time()
    try:
        with _BUFFER_LOCK:
            pending = _PENDING.pop(turn_id, None)
            _TURN_PATHS.pop(turn_id, None)
            journal = _TURN_JOURNAL.pop(turn_id, None)
            _STOPPED.discard(turn_id)
        with _locked(path):
            data = _read(path)
            if data.get("id") == turn_id:
                if pending:
                    data["text"] = (data.get("text", "") + pending["text"])[-100_000:]
                    data["reasoning"] = (data.get("reasoning", "") + pending["reasoning"])[-40_000:]
                    data.setdefault("events", []).extend(pending["events"])
                    data["events"] = data["events"][-500:]
                    _apply_ops(data, pending.get("ops", []))
                data["status"] = status
                data["phase"] = status
                data["activity"] = {
                    "phase": status,
                    "label": PHASE_LABELS.get(status, str(status).title()),
                    "detail": str(error or "")[:120],
                    "at": now,
                }
                if reply:
                    data["reply"] = str(reply)[-100_000:]
                    if not data.get("text"):
                        data["text"] = data["reply"]
                elif status == "complete":
                    # A completed turn always has an answer: the last text block
                    # is the response (earlier text is narration). Recording it
                    # here keeps a surface that folds the journal from having to
                    # guess, and keeps narration out of the reply after a restart.
                    answer = _facade()._last_text_block(data.get("blocks") or [])
                    if answer:
                        data["reply"] = answer[-100_000:]
                if error:
                    data["error"] = str(error)[:4000]
                    # Recovery guidance is opt-in and status-only until every
                    # backend can prove its entire work tree has stopped.
                    try:
                        from freeda_app.runtime import turn_recovery

                        if turn_recovery.enabled() and status == "error":
                            data["recovery"] = turn_recovery.classify_failure(
                                error, str(data.get("mode") or "chat"))
                        else:
                            data.pop("recovery", None)
                    except Exception:
                        # A guidance renderer must never prevent a turn ending.
                        data.pop("recovery", None)
                if note:
                    data["note"] = str(note)[:4000]
                data["finished_at"] = now
                data["updated_at"] = now
                _write(path, data)
                # Carry the derived answer into the journal too, so a surface
                # that folds the journal sees the reply a completed turn got.
                reply = str(data.get("reply") or reply)
        if journal is not None:
            records = _journal_lines(turn_id, now, (pending or {}).get("ops", []))
            records.append({"at": now, "turn": turn_id, "type": "finish",
                            "status": status, "reply": str(reply or ""),
                            "error": str(error or ""), "note": str(note or ""),
                            "recovery": data.get("recovery") if error and status == "error" else None,
                            "cleanup_ack": (data.get("recovery") or {}).get("cleanup_ack")
                                if error and status == "error" else None,
                            "finished_at": now})
            _facade()._append_records(journal[0], records)
    except OSError:
        return


def record_recovery_status(turn_id: str, recovery: dict[str, Any],
                           principal: Any = None, session: Any = None) -> bool:
    """Persist a checked recovery state so live and history readers agree."""
    turn_id = str(turn_id or "").strip()
    if not turn_id or not isinstance(recovery, dict):
        return False
    session = str(session or "").strip()
    journal = _facade()._journal_path(principal, session) if session else None
    path = _path(principal)
    now = time.time()
    try:
        if journal is not None:
            latest = _facade().snapshot(principal, session)
            if (str(latest.get("id") or "") != turn_id
                    or str(latest.get("status") or "") not in {"error", "stopped"}):
                return False
            _facade()._append_records(journal, [{
                "at": now, "turn": turn_id, "type": "recovery_status",
                "data": {"recovery": recovery},
            }])
            stored = _facade().snapshot(principal, session)
            if stored.get("recovery") != recovery:
                return False
        with _locked(path):
            data = _read(path)
            if (data.get("id") == turn_id
                    and str(data.get("status") or "") in {"error", "stopped"}):
                data["recovery"] = recovery
                data["updated_at"] = now
                _write(path, data)
        return True
    except OSError:
        return False


def finish_all_local(status: str = "stopped", error: str = "",
                     note: str = "") -> int:
    """Finish every turn this process still owns; return how many were closed.

    A surface calls this just before a re-exec or shutdown: an in-place restart
    replaces the process without returning through the callers' ``finally``, so
    without it a turn would be left ``active`` in the snapshot and every window
    (and the phone) would show it as still running forever. Only turns begun in
    *this* process are touched, so another surface's turn is never disturbed.
    """
    with _BUFFER_LOCK:
        turn_ids = list(_TURN_PATHS.keys())
    closed = 0
    for turn_id in turn_ids:
        if _TURN_PATHS.get(turn_id) is None:
            continue
        finish(turn_id, status=status, error=error, note=note)
        if turn_id not in _TURN_PATHS:
            closed += 1
    return closed


def _driver_alive(pid: Any) -> bool:
    """Whether the process that began a turn is still running.

    Unknown or malformed pids read as alive, so a snapshot is never reconciled
    on a bad value; only a definite ``ProcessLookupError`` counts as gone.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _reconcile(data: dict[str, Any]) -> dict[str, Any]:
    """Return ``data`` with a turn left ``active`` by a dead driver closed.

    A process that exits mid-turn (a crash, or an in-place restart that skips the
    stream's ``finally``) never calls ``finish``, so its turn would otherwise
    read ``active`` forever and a reconnecting window would keep adopting it.

    Two signals close it. First, a turn whose ``driver_pid`` names *this* process
    but is not in this process's live registry was stranded by an earlier image
    of the same PID -- an in-place restart (``os.execv``) keeps the PID -- so it
    is stale now. Second, a turn whose driver process is gone is stale; a legacy
    turn with no pid is only abandoned after a long quiet period. A definite
    reconcile is then persisted by :func:`snapshot`, so every reader -- the
    desktop window and the phone -- sees the same end.
    """
    if str(data.get("status")) != "active" or not data.get("id"):
        return data
    error = data.get("error") or "interrupted (the process running it exited)"
    stale = {"status": "error", "stale": True, "error": error}
    try:
        from freeda_app.runtime import turn_recovery

        if turn_recovery.enabled():
            stale["recovery"] = turn_recovery.classify_failure(
                error, str(data.get("mode") or "chat"))
    except Exception:  # noqa: BLE001 - guidance must never block a reconcile
        pass
    pid = data.get("driver_pid")
    if pid is not None:
        try:
            pid_int = int(pid)
        except (TypeError, ValueError):
            pid_int = None
        if pid_int == os.getpid():
            with _BUFFER_LOCK:
                running = str(data.get("id")) in _TURN_PATHS
            return data if running else {**data, **stale}
        return data if _driver_alive(pid_int) else {**data, **stale}
    last = data.get("updated_at") or data.get("started_at")
    try:
        last = float(last)
    except (TypeError, ValueError):
        return data
    if last and (time.time() - last) > _STALE_AFTER_NO_PID:
        return {**data, **stale}
    return data


def _persist_finish(journal: Path, data: dict[str, Any]) -> None:
    """Record a reconciled turn's end in its journal, so every reader agrees.

    Only called for a turn already judged stale (its driver is gone, or it was
    stranded by a same-PID restart), so a live turn is never touched. The
    recovery guidance travels with it, so the history fold shows the card.
    """
    now = time.time()
    _facade()._append_records(journal, [{
        "at": now, "turn": data.get("id"), "type": "finish",
        "status": data.get("status") or "error",
        "error": data.get("error") or "", "note": data.get("note") or "",
        "recovery": data.get("recovery") if isinstance(data.get("recovery"), dict) else None,
        "cleanup_ack": (data.get("recovery") or {}).get("cleanup_ack")
            if isinstance(data.get("recovery"), dict) else None,
        "finished_at": now,
    }])



# Re-exported lazily (PEP 562): the leaves reach state helpers back in this
# module, so top-level imports here would circularly break a direct leaf
# import.
_LEAF_NAMES = {'_append_records': 'freeda_app.runtime.live_turn_journal', '_base_path': 'freeda_app.runtime.live_turn_journal', '_block_from_journal': 'freeda_app.runtime.live_turn_journal', '_cached_fold': 'freeda_app.runtime.live_turn_journal', '_ended_segments': 'freeda_app.runtime.live_turn_journal', '_fold_journal': 'freeda_app.runtime.live_turn_journal', '_journal_dir': 'freeda_app.runtime.live_turn_journal', '_journal_path': 'freeda_app.runtime.live_turn_journal', '_last_text_block': 'freeda_app.runtime.live_turn_journal', '_live_dir': 'freeda_app.runtime.live_turn_journal', '_read_journal': 'freeda_app.runtime.live_turn_journal', '_row_from_turn': 'freeda_app.runtime.live_turn_journal', '_safe_key': 'freeda_app.runtime.live_turn_journal', '_session_history': 'freeda_app.runtime.live_turn_journal', '_split_turns': 'freeda_app.runtime.live_turn_journal', 'fold_step_count': 'freeda_app.runtime.live_turn_journal', 'recover_turns': 'freeda_app.runtime.live_turn_journal', 'session_history': 'freeda_app.runtime.live_turn_journal', 'turn_answer': 'freeda_app.runtime.live_turn_journal', '_claim_legacy': 'freeda_app.runtime.live_turn_inquiry', '_stop_path': 'freeda_app.runtime.live_turn_inquiry', 'claim': 'freeda_app.runtime.live_turn_inquiry', 'elsewhere': 'freeda_app.runtime.live_turn_inquiry', 'owner': 'freeda_app.runtime.live_turn_inquiry', 'request_stop': 'freeda_app.runtime.live_turn_inquiry', 'sessions': 'freeda_app.runtime.live_turn_inquiry', 'since': 'freeda_app.runtime.live_turn_inquiry', 'snapshot': 'freeda_app.runtime.live_turn_inquiry', 'stop_requested': 'freeda_app.runtime.live_turn_inquiry', 'work_stopped': 'freeda_app.runtime.live_turn_inquiry'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
