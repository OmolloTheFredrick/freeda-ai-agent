"""WorkspaceApi transcript construction and paging methods.
Extracted methods of ``WorkspaceApi``."""
from __future__ import annotations

import base64
import subprocess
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


def _merge_native_blocks(cls, canonical: Any, detailed: Any) -> list[dict[str, Any]]:
    """Add a native row's extra blocks without reordering the canonical turn.

    The canonical log records a turn in stream order and its last text block
    is the reply. A backend can split one turn into several native messages
    (a timeout followed by an auto-continue), so the matched native row may
    begin mid-turn: its blocks are the continuation, not the whole turn.
    Prepending them moved the reply into the fold body and left a narration
    line as the visible answer (incident 012, decision 0112).

    Keep the canonical order and insert only the blocks the canonical log
    lacks, after the native block they followed. The canonical turn's final
    text block always stays last, so the reply stays the answer bubble.
    """
    base = [dict(b) for b in canonical if isinstance(b, dict)] \
        if isinstance(canonical, list) else []
    extra_blocks = [dict(b) for b in detailed if isinstance(b, dict)] \
        if isinstance(detailed, list) else []
    if not extra_blocks:
        return base
    index_of: dict[tuple[Any, ...], int] = {}
    for i, block in enumerate(base):
        index_of.setdefault(cls._block_key(block), i)
    before: list[dict[str, Any]] = []
    after: dict[int, list[dict[str, Any]]] = {}
    anchor = -1
    for block in extra_blocks:
        key = cls._block_key(block)
        if key in index_of:
            anchor = index_of[key]
            continue
        if anchor < 0:
            before.append(block)
        else:
            after.setdefault(anchor, []).append(block)
    if not before and not after:
        return base
    last = len(base) - 1
    keep_final_text = last >= 0 and str(base[last].get("type") or "") == "text"
    merged: list[dict[str, Any]] = list(before)
    for i, block in enumerate(base):
        if i == last and keep_final_text:
            # The canonical reply is the turn's answer; new detail belongs
            # in the fold above it, never after it.
            merged.extend(after.get(i, []))
            merged.append(block)
        else:
            merged.append(block)
            merged.extend(after.get(i, []))
    return merged


def _conversation_page(self, rows: list[dict[str, Any]], cursor: int = 0,
                       turns_per_page: int = 8, conversation: str = "") -> dict[str, Any]:
    """Return a suffix or preceding page containing whole user turns."""
    total = len(rows)
    try:
        shown = max(0, min(total, int(cursor)))
    except (TypeError, ValueError):
        shown = 0
    end = total - shown if shown else total
    starts = [i for i, row in enumerate(rows[:end]) if row.get("role") == "user"]
    if not starts:
        start = 0
    else:
        start = starts[max(0, len(starts) - max(1, turns_per_page))]
    page = rows[start:end]
    if conversation:
        self._hydrate_conversation_page(conversation, page)
    return {"ok": True, "items": _facade()._OpenCodeProjectService._transcript_items(
                _facade()._OpenCodeProjectService.woven_messages(
                    "", include_opencode=True, rows_override=page)),
            "cursor": total - start, "loaded_messages": len(page),
            "has_more": start > 0, "unreachable": False}


def _recover_lost_turn(conv: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold a code turn the log lost to an error, a stop or a restart back in.

    A turn's user row is written before it runs and its assistant row only
    when it succeeds, so an interrupted turn leaves the prompt with nothing
    under it (incident 005). The live journal kept the turn's blocks, reply
    and end, so recover it on read. Best effort: a recovery failure must
    never break the history page.
    """
    try:
        from freeda_app.runtime import live_turn

        return live_turn.recover_turns(None, conv, rows)
    except Exception as exc:  # noqa: BLE001 - history must still render
        print(f"[workspace] recover {conv}: {exc}", flush=True)
        return rows


def _open_conversation(self, conv: str, folder: str) -> dict[str, Any]:
    """Open the canonical cross-backend conversation from its shared log."""
    from freeda_app.runtime import code_backend

    rows = code_backend.read_turns(conv)
    rows = self._recover_lost_turn(conv, rows)
    if not rows:
        return {"ok": False, "error": "That conversation has no messages.", "items": []}
    page = self._conversation_page(rows, conversation=conv)
    code_backend.adopt_conversation(conv, folder)
    self._continue_code(conv)
    last = next((str(r.get("backend") or "") for r in reversed(rows)
                 if r.get("role") == "assistant"), "")
    cp_session = code_backend.session_for(conv, last)
    title = " ".join(next((r["content"] for r in rows if r.get("role") == "user"), "").split())[:80]
    return {"ok": True, "session": {"id": self._CONV_PREFIX + conv, "title": title},
            "items": page["items"], "cursor": page["cursor"],
            "has_more": page["has_more"],
            "loaded_messages": page["loaded_messages"], "conversation": conv,
            "model": None,
            "context": _facade()._usage_context(last, cp_session) if last and cp_session else None}


def load_transcript_page(self, session_id: str, cursor: int = 0) -> dict[str, Any]:
    """Older messages for the open transcript, loaded as the user scrolls up."""
    session_id = str(session_id or "")
    if session_id.startswith("chat:"):
        try:
            from freeda_app.runtime import freeda_sessions as sessions

            name = session_id[len("chat:"):]
            data = sessions.open_session(name, cursor=cursor)
            return {"ok": True, **self._restore_failed_chat_activity(data)}
        except Exception as exc:
            return {"ok": False, "error": f"Could not load earlier chat turns: {exc}",
                    "items": [], "has_more": False}
    if session_id.startswith(self._CONV_PREFIX):
        try:
            from freeda_app.runtime import code_backend
            conv = session_id[len(self._CONV_PREFIX):]
            rows = self._recover_lost_turn(conv, code_backend.read_turns(conv))
            return self._conversation_page(rows, cursor, conversation=conv)
        except Exception as exc:
            return {"ok": False, "error": f"Could not load previous conversation: {exc}",
                    "items": [], "has_more": False}
    try:
        return self._opencode_projects.transcript_page(session_id, cursor)
    except Exception as exc:
        message = f"Could not load earlier turns: {type(exc).__name__}: {exc}"
        print(f"[workspace] {message}", flush=True)
        return {"ok": False, "error": message, "items": [], "has_more": False}


def pick_attachments(self) -> dict[str, Any]:
    """Native file picker for the composer's paperclip."""
    win = self._window
    if win is None:
        return {"ok": False, "error": "No window.", "files": []}
    kind = getattr(getattr(_facade().webview, "FileDialog", None), "OPEN", None)
    if kind is None:
        kind = getattr(_facade().webview, "OPEN_DIALOG", 10)
    try:
        paths = win.create_file_dialog(kind, allow_multiple=True) or []
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "files": []}
    from freeda_app.runtime import attachments

    files, errors = [], []
    for path in paths:
        try:
            files.append(attachments.describe(path))
        except Exception as exc:
            errors.append(str(exc))
    return {"ok": True, "files": files, "errors": errors}


def browse_locations(self, projects: Any = None) -> dict[str, Any]:
    """Sidebar for the workspace's own file dialog."""
    try:
        from freeda_app.runtime import attachments

        rows = [{"name": "Freeda", "path": str(Path(__file__).resolve().parent)}]
        for item in projects if isinstance(projects, list) else []:
            if isinstance(item, dict) and item.get("path"):
                rows.append({"name": str(item.get("name") or ""), "path": str(item["path"])})
        return {"ok": True, **attachments.locations(rows)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def browse_dir(self, path: str = "", show_hidden: bool = False) -> dict[str, Any]:
    try:
        from freeda_app.runtime import attachments

        if str(path or "") == ":recent":
            return {"ok": True, **attachments.recent()}
        return {"ok": True, **attachments.list_dir(str(path or ""), bool(show_hidden))}
    except (FileNotFoundError, NotADirectoryError) as exc:
        return {"ok": False, "error": str(exc)}
    except PermissionError:
        return {"ok": False, "error": "Freeda isn't allowed to read this folder. "
                                      "Grant access in System Settings › Privacy & Security."}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def file_thumbnail(self, path: str) -> dict[str, Any]:
    try:
        from freeda_app.runtime import attachments

        return {"ok": True, **attachments.thumbnail(str(path or ""))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def file_text_preview(self, path: str) -> dict[str, Any]:
    try:
        from freeda_app.runtime import attachments

        return {"ok": True, **attachments.text_preview(str(path or ""))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def choose_files(self, paths: Any) -> dict[str, Any]:
    """The dialog's picks, described like native-picker results."""
    from freeda_app.runtime import attachments

    files, errors = [], []
    for path in paths if isinstance(paths, list) else []:
        try:
            files.append(attachments.describe(str(path)))
        except Exception as exc:
            errors.append(str(exc))
    attachments.remember(f["path"] for f in files)
    return {"ok": True, "files": files, "errors": errors}


def reveal_path(self, path: str) -> bool:
    """Show a file in Finder (or open its folder elsewhere)."""
    target = Path(str(path or "")).expanduser()
    if not target.exists():
        return False
    try:
        if os.uname().sysname == "Darwin":
            subprocess.Popen(["open", "-R", str(target)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            folder = target if target.is_dir() else target.parent
            subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def stage_attachment(self, name: str, data: str, mime: str = "") -> dict[str, Any]:
    """Save a pasted or dropped file so it has a path the model can open."""
    try:
        from freeda_app.runtime import attachments

        return {"ok": True, "file": attachments.stage(str(name or ""), str(data or ""),
                                                      str(mime or ""))}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def attachment_preview(self, path: str) -> dict[str, Any]:
    try:
        from freeda_app.runtime import attachments

        return {"ok": True, **attachments.preview(str(path or ""))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def project_attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
    """Thumbnail data for a file part stored in an OpenCode session."""
    try:
        return {"ok": True, **self._opencode_projects.attachment(session_id, message_id,
                                                                 int(index))}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def open_attachment(self, path: str) -> bool:
    """Open an attached file with its default app."""
    p = Path(str(path or "")).expanduser()
    if not p.is_file():
        self._log(f"attachment missing: {p}")
        return False
    opener = ["open"] if os.uname().sysname == "Darwin" else ["xdg-open"]
    try:
        subprocess.Popen([*opener, str(p)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except Exception as exc:
        self._log(f"could not open {p.name}: {exc}")
        return False


def watch_project_session(self, session_id: str) -> bool:
    """Tail ``/api/event`` and stream updates for one open session."""
    session_id = str(session_id or "").strip()
    if not session_id or session_id.startswith(self._CONV_PREFIX):
        return False
    with self._live_lock:
        if self._live_stop is not None:
            self._live_stop.set()
        stop = threading.Event()
        self._live_stop = stop
        self._live_session = session_id
        self._live_text = {}
        self._live_reason = {}
        self._live_closed = set()
        self._live_models = {}
        self._live_compact = ""
        self._live_last_error = ""
        self._live_flush.clear()
        self._live_turn_id = ""
        self._live_turn_session = ""
        self._live_turn_tools = {}
    threading.Thread(target=self._live_reader, args=(session_id, stop),
                     daemon=True).start()
    threading.Thread(target=self._live_flusher, args=(stop,),
                     daemon=True).start()
    self._log(f"live: watching {session_id}")
    return True


def unwatch_project_session(self) -> bool:
    """Stop tailing the OpenCode event stream."""
    with self._live_lock:
        stop = self._live_stop
        if stop is None:
            return False
        stop.set()
        self._live_stop = None
        self._live_session = ""
        self._live_text = {}
        self._live_reason = {}
        published = self._live_turn_id
        self._live_turn_id = ""
        self._live_turn_session = ""
        self._live_turn_tools = {}
    if published:
        self._live_turn_finish("stopped")
    return True


def watch_code_compactions(self, session_id: str, conv: str) -> bool:
    """Persist and display compaction summaries for the active Code turn."""
    session_id, conv = str(session_id or "").strip(), str(conv or "").strip()
    if not session_id or not conv:
        return False
    with self._compaction_watch_lock:
        if (session_id == self._compaction_watch_session
                and self._compaction_watch_stop is not None
                and not self._compaction_watch_stop.is_set()):
            return True
        if self._compaction_watch_stop is not None:
            self._compaction_watch_stop.set()
        stop = threading.Event()
        self._compaction_watch_stop = stop
        self._compaction_watch_session = session_id

    def receive(event: dict[str, Any]) -> None:
        if stop.is_set():
            return
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if str(data.get("sessionID") or "") != session_id:
            return
        kind = str(event.get("type") or "")
        def emit_live(phase: str, **payload: Any) -> None:
            with self._lock:
                active = self._active and not self._stop
            if active:
                self._emit("compaction", {"phase": phase, **payload})

        if kind == "session.compaction.started":
            emit_live("start", reason=str(data.get("reason") or ""))
        elif kind == "session.compaction.delta":
            delta = str(data.get("text") or "")
            if delta:
                emit_live("delta", delta=delta)
        elif kind == "session.compaction.ended":
            summary = str(data.get("text") or data.get("summary") or "").strip()
            if summary:
                from freeda_app.runtime import code_backend
                code_backend.append_turn(conv, "opencode", "compaction", summary,
                                         model=_facade()._oc_model_label(data.get("model")))
            emit_live("end", item=_facade()._oc_compaction_item(data, data.get("text")))
        elif kind == "session.compaction.failed":
            error = _facade()._oc_error_text(data.get("error") or "Context compaction failed")
            if error:
                from freeda_app.runtime import code_backend
                code_backend.append_turn(conv, "opencode", "compaction_error", error)
            item = _facade()._oc_error_item(data.get("error") or "Context compaction failed")
            if item.get("kind") == "error":
                item["title"] = "Context compaction failed"
            emit_live("failed", item=item)

    def run() -> None:
        try:
            self._opencode_projects.stream_events(stop, receive)
        except Exception as exc:  # pragma: no cover - defensive
            if not stop.is_set():
                print(f"[workspace] compaction watch failed: {exc}", flush=True)

    threading.Thread(target=run, daemon=True).start()
    return True


def stop_compaction_watch(self) -> bool:
    with self._compaction_watch_lock:
        stop = self._compaction_watch_stop
        self._compaction_watch_stop = None
        self._compaction_watch_session = ""
    if stop is None:
        return False
    stop.set()
    return True


def _live_reader(self, session_id: str, stop: threading.Event) -> None:
    def handle(event: dict[str, Any]) -> None:
        if stop.is_set():
            return
        try:
            self._live_event(session_id, event)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] live event failed: {exc}", flush=True)

    def state(up: bool, detail: str) -> None:
        if not stop.is_set():
            self._live_call("liveConn", {"up": up, "detail": detail})
            if not up:
                self._log(f"live: lost OpenCode event stream ({detail}); reconnecting")
            else:
                self._log("live: reconnected to OpenCode")

    try:
        self._opencode_projects.stream_events(stop, handle, state)
    except Exception as exc:  # pragma: no cover - defensive
        if not stop.is_set():
            print(f"[workspace] live stream stopped: {exc}", flush=True)


def _part_key(prefix: str, data: dict[str, Any]) -> str:
    # OpenCode keys a part by (message id, ordinal). One text and one
    # reasoning part per message is the norm, but carrying the ordinal
    # keeps the correlation correct if that ever changes.
    ordinal = data.get("ordinal")
    try:
        ordinal = int(ordinal)
    except (TypeError, ValueError):
        ordinal = 0
    return f"{prefix}:{data.get('assistantMessageID') or ''}:{ordinal}"


def _error_text(value: Any) -> str:
    return _facade()._oc_error_text(value)


def _tool_output(cls, data: dict[str, Any]) -> str:
    content = data.get("content")
    if isinstance(content, list):
        chunks = [
            str(c.get("text"))
            for c in content
            if isinstance(c, dict) and isinstance(c.get("text"), str)
        ]
        return "\n".join(chunks)
    return ""


def _status_label(self, model_id: str, data: dict[str, Any]) -> str:
    finish = str(data.get("finish") or "").strip()
    if finish.lower() in {"success", "succeeded", "completed"}:
        finish = ""
    bits = [b for b in (model_id, finish) if b]
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    try:
        out = int(tokens.get("output") or 0)
        if out:
            bits.append(f"{out} tok")
    except (TypeError, ValueError):
        pass
    return " · ".join(bits)

