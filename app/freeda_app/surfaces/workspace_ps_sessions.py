"""Project/session listing, paging and deletion for the project service.
Extracted methods of ``_OpenCodeProjectService``."""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _normalise_projects(cls, raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        items = raw.get("projects") or raw.get("data") or []
    elif isinstance(raw, list):
        items = raw
    else:
        items = []

    # "Current" = the project OpenCode touched most recently.
    active_id = ""
    newest = -1.0
    for item in items:
        if not isinstance(item, dict):
            continue
        stamp = cls._timestamp(item)
        if stamp > newest:
            newest = stamp
            active_id = str(item.get("id") or "")

    # OpenCode can list the same folder more than once: a git project and a
    # directory project share a canonical path but have different ids. The
    # browser is folder-oriented, so fold those into one row and keep every
    # id in ``ids`` so no session is lost when it loads that folder.
    rows: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        path = str(
            item.get("canonical") or item.get("worktree")
            or item.get("path") or item.get("directory") or ""
        )
        project_id = str(item.get("id") or "")
        name = str(item.get("name") or "").strip() or (Path(path).name if path else "")
        vcs = item.get("vcs")
        if isinstance(vcs, dict):
            vcs = vcs.get("type") or vcs.get("name")
        key = os.path.realpath(path) if path else ""
        row = index.get(key)
        if row is None:
            row = {
                "id": "", "ids": [], "name": "OpenCode project", "path": path,
                "vcs": "", "active": 0.0, "current": False,
            }
            index[key] = row
            rows.append(row)
        if project_id and project_id not in row["ids"]:
            row["ids"].append(project_id)
        if not row["id"]:
            row["id"] = project_id
        if row["name"] == "OpenCode project" and name:
            row["name"] = name
        if not row["vcs"] and isinstance(vcs, str) and vcs:
            row["vcs"] = vcs
        row["active"] = max(row["active"], cls._timestamp(item))
        if bool(active_id) and project_id == active_id:
            row["current"] = True

    rows.sort(key=lambda row: (
        not row["current"], -row["active"], row["name"].casefold(), row["path"].casefold(),
    ))
    for row in rows:
        # Keep the OpenCode activity timestamp so project browsers can
        # display when each folder was last used. The value is Unix ms,
        # matching OpenCode's project time fields.
        row["last_active"] = row.pop("active", 0.0)
    return rows


def _normalise_sessions(cls, raw: Any, project_id: str) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        items = raw.get("data") or raw.get("sessions") or []
    elif isinstance(raw, list):
        items = raw
    else:
        items = []

    # ``project_id`` may hold one id or a comma-joined list of ids, because
    # one folder can map to several OpenCode projects (see
    # ``_normalise_projects``); a session belongs to the folder if it
    # matches any of them.
    wanted = {p for p in (str(project_id or "").split(",")) if p}
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("projectID") or item.get("project_id") or "")
        if wanted and pid not in wanted:
            continue
        # A subagent runs in a child session (it carries a ``parentID``);
        # it is not a conversation the reader can continue, so it is never
        # listed. Showing it invited opening it, which linked the child and
        # moved the conversation's OpenCode session pointer onto a
        # read-only run (incident 001).
        parent = str(item.get("parentID") or item.get("parent_id")
                     or item.get("parentId") or "").strip()
        if parent:
            continue
        title = str(item.get("title") or "").strip() or "Untitled session"
        model = item.get("model")
        model_id = model.get("id") if isinstance(model, dict) else ""
        agent = str(item.get("agent") or "")
        outcome = str(item.get("outcome") or "").strip()
        bits = [b for b in (agent, model_id) if b]
        subtitle = " · ".join(bits)
        if outcome:
            subtitle = f"{subtitle} · {outcome}" if subtitle else outcome
        stamp = item.get("time")
        updated = 0.0
        if isinstance(stamp, dict):
            try:
                updated = float(stamp.get("updated") or stamp.get("created") or 0.0)
            except (TypeError, ValueError):
                updated = 0.0
        rows.append({
            "id": str(item.get("id") or ""),
            "directory": str(item.get("directory") or ""),
            "title": title,
            "subtitle": subtitle,
            "outcome": outcome,
            "updated": updated,
            "age": cls._age(updated),
        })

    rows.sort(key=lambda row: row["updated"], reverse=True)
    return rows


def _age(ms: float) -> str:
    """Compact relative age ("now", "5m", "3h", "2d", else a date)."""
    if not ms:
        return ""
    seconds = max(0.0, time.time() - (ms / 1000.0))
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    if seconds < 604800:
        return f"{int(seconds // 86400)}d"
    return time.strftime("%b %d", time.localtime(ms / 1000.0))


def _timestamp(project: dict[str, Any]) -> float:
    value = project.get("time")
    if isinstance(value, dict):
        value = value.get("active") or value.get("updated") or value.get("created")
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _page_starts(messages: list[Any], size: int) -> list[int]:
    """Ascending start indices for message pages (``[0, ..., total]``).

    Walking back from the newest message in ``size`` chunks, each page is
    nudged forward to begin at a user message when one falls within a short
    window. A single very long assistant run, which has no user boundary to
    align to, is still chunked so it can load progressively.
    """
    total = len(messages)
    if total <= 0:
        return [0]
    starts = [total]
    end = total
    while end > 0:
        start = max(0, end - size)
        if start > 0:
            limit = min(end, start + max(4, size // 4))
            j = start
            while j < limit and str(messages[j].get("type") or "").lower() != "user":
                j += 1
            if j < limit:
                start = j
        starts.append(start)
        end = start
    starts.reverse()
    return starts


def _user_files(msg: dict[str, Any]) -> list[dict[str, Any]]:
    """Chip metadata for a user message's file parts (bytes stay server-side)."""
    out: list[dict[str, Any]] = []
    for index, f in enumerate(msg.get("files") or []):
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or f.get("filename") or "")
        source = f.get("source") if isinstance(f.get("source"), dict) else {}
        uri = str(source.get("uri") or f.get("url") or "")
        path = ""
        if uri.startswith("file://"):
            path = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
        elif name.startswith("/"):
            path = name
        data = f.get("data")
        size = (len(data) * 3) // 4 if isinstance(data, str) else 0
        out.append({"name": Path(name or path or uri).name or f"file {index + 1}",
                    "mime": str(f.get("mime") or ""), "size": size,
                    "path": path, "index": index,
                    "inline": isinstance(data, str) and bool(data)})
    return out


def attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
    """One file part of a user message, as a data URL for previews."""
    session_id, message_id = str(session_id or ""), str(message_id or "")
    msg = None
    entry = self._transcript_cache.get(session_id)
    for row in reversed((entry or {}).get("messages") or []):
        if isinstance(row, dict) and row.get("id") == message_id:
            msg = row
            break
    if msg is None:
        path = (f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
                f"/message/{urllib.parse.quote(message_id, safe='')}")
        raw = self._fetch_json(path, timeout=15.0, attempts=1)
        msg = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
    files = msg.get("files") if isinstance(msg, dict) else None
    if not isinstance(files, list) or not 0 <= int(index) < len(files):
        raise RuntimeError("That attachment is not in the session any more.")
    f = files[int(index)]
    mime = str(f.get("mime") or "application/octet-stream")
    data = f.get("data")
    if isinstance(data, str) and data:
        return {"mime": mime, "url": f"data:{mime};base64,{data}"}
    uri = str((f.get("source") or {}).get("uri") or "")
    if uri.startswith("file://"):
        from freeda_app.runtime import attachments

        return attachments.preview(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
    raise RuntimeError("OpenCode kept no copy of this attachment.")


def list_projects(self) -> dict[str, Any]:
    last_error: Optional[Exception] = None
    raw: Any = None
    try:
        raw = self._fetch_json(self._PROJECTS_PATH)
    except Exception as exc:
        last_error = exc
    if raw is not None:
        return {
            "ok": True,
            "projects": self._normalise_projects(raw),
            "server": self._ensure_server(),
        }

    # HTTP failed; when a URL was explicitly configured we respect it and
    # report the failure rather than silently using a different server.
    if not self._configured_url:
        raw = self._cli_json(self._PROJECTS_PATH)
        if raw is not None:
            return {
                "ok": True,
                "projects": self._normalise_projects(raw),
                "server": self._configured_url or "",
            }
    raise RuntimeError(
        f"OpenCode did not return a project list ({last_error}). "
        "Check that `opencode service status` reports a running server."
    )


def list_sessions(self, project_id: str = "") -> dict[str, Any]:
    last_error: Optional[Exception] = None
    rows: Optional[list[dict[str, Any]]] = None
    try:
        rows = self._all_sessions()
    except Exception as exc:
        last_error = exc
    if rows is not None:
        return {
            "ok": True,
            "sessions": self._normalise_sessions({"data": rows}, project_id),
            "server": self._ensure_server(),
        }

    if not self._configured_url:
        raw = self._cli_json(f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}")
        if raw is not None:
            return {
                "ok": True,
                "sessions": self._normalise_sessions(raw, project_id),
                "server": self._configured_url or "",
            }
    raise RuntimeError(
        f"OpenCode did not return a session list ({last_error}). "
        "Check that `opencode service status` reports a running server."
    )


def _all_sessions(self) -> list[dict[str, Any]]:
    """Every session the server knows, newest first.

    OpenCode pages ``/api/session``: a fixed-size list plus
    ``cursor.next``. Reading only the first page hides older projects
    entirely, which the workspace then shows as "No sessions in this
    project yet." Follow the cursor until it runs out, de-duplicating by
    id because a row can move between pages while sessions are written.
    """
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    path = f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
    for page in range(self._SESSIONS_MAX_PAGES):
        try:
            raw = self._fetch_json(path, timeout=8.0)
        except Exception:
            if page == 0:
                raise  # first page failed: let the caller fall back
            break  # keep the pages already read rather than lose them all
        items, cursor = self._session_page(raw)
        added = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            key = str(item.get("id") or "")
            if key and key in seen:
                continue
            seen.add(key)
            rows.append(item)
            added += 1
        if not cursor or not added:
            break
        path = (f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
                f"&cursor={urllib.parse.quote(cursor, safe='')}")
    return rows


def _session_page(raw: Any) -> tuple[list[Any], str]:
    """Split one ``/api/session`` response into rows and its next cursor."""
    cursor: Any = None
    if isinstance(raw, dict):
        items = raw.get("data") or raw.get("sessions") or []
        cursor = raw.get("cursor")
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    if not isinstance(items, list):
        items = []
    if isinstance(cursor, dict):
        cursor = cursor.get("next")
    return items, str(cursor or "")


def delete_session(self, session_id: str) -> bool:
    """Permanently delete an OpenCode session and its child sessions."""
    session_id = str(session_id or "").strip()
    if not session_id:
        raise ValueError("A session id is required.")
    path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
    request = urllib.request.Request(
        f"{self._ensure_server()}{path}",
        headers=self._headers(),
        method="DELETE",
    )
    try:
        # Do not retry a destructive request after a lost connection: the
        # server may already have completed the deletion.
        with urllib.request.urlopen(request, timeout=15.0) as response:
            if response.status not in (200, 202, 204):
                raise RuntimeError(
                    f"OpenCode returned HTTP {response.status} deleting session."
                )
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(800).decode("utf-8", errors="replace").strip()
        except Exception:
            detail = ""
        if detail:
            try:
                data = json.loads(detail)
                if isinstance(data, dict):
                    detail = str(data.get("message") or data.get("error") or detail)
            except ValueError:
                pass
            detail = " ".join(detail.split())[:300]
        raise RuntimeError(
            f"OpenCode returned HTTP {exc.code} deleting session"
            f"{': ' + detail if detail else '.'}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"Could not delete OpenCode session: {exc}") from exc

    with self._session_lock(session_id):
        self._transcript_cache.pop(session_id, None)
    return True


def _session_lock(self, session_id: str) -> "threading.RLock":
    """One lock per session, so a slow history fetch never blocks other sessions."""
    with self._transcript_lock:
        return self._transcript_locks.setdefault(session_id, threading.RLock())


def _fetch_older(self, session_id: str, entry: dict[str, Any]) -> None:
    """Pull one more (older) page from OpenCode into ``entry['messages']``.

    Pages run newest-first and are prepended, so the list stays oldest-first
    and indices measured from its end never shift. A page the server cannot
    serialize (HTTP 500) is retried with a smaller limit to isolate the bad
    record; if it still fails, older history is marked unreachable.
    """
    path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
    while True:
        query: dict[str, str] = {"limit": str(entry["limit"])}
        if entry["cursor"]:
            # OpenCode rejects ``order`` once a cursor is supplied.
            query["cursor"] = entry["cursor"]
        else:
            query["order"] = "desc"
        try:
            page = self._fetch_json(
                f"{path}?{urllib.parse.urlencode(query)}", timeout=15.0, attempts=3,
            )
        except Exception as exc:
            if entry["limit"] > 5:
                entry["limit"] = 5
                continue
            if entry["limit"] > 1:
                entry["limit"] = 1
                continue
            # Transient or poisoned page: stay retryable (scroll up / click
            # the banner) instead of ending history for good.
            entry["error"] = exc
            return
        entry["error"] = None
        entry["limit"] = min(self._FETCH_PAGE, entry["limit"] * 5)
        if isinstance(page, dict):
            rows = page.get("data") or []
            cur = page.get("cursor")
            nxt = cur.get("next") if isinstance(cur, dict) else None
        else:
            rows = page if isinstance(page, list) else []
            nxt = None
        if isinstance(rows, list):
            entry["messages"][:0] = list(reversed(rows))
        nxt = str(nxt or "")
        if not nxt or nxt == entry["cursor"] or not rows:
            entry["done"] = True
        entry["cursor"] = nxt
        return


def _load_export(self, session_id: str, entry: dict[str, Any]) -> bool:
    path = (f"/api/experimental/session/"
            f"{urllib.parse.quote(session_id, safe='')}/export")
    try:
        raw = self._fetch_json(path, timeout=30.0, attempts=1)
    except Exception:
        raw = None
        fallback = self._background_service()
        if fallback is not None:
            try:
                raw = self._get_json(fallback[0], path, timeout=30.0, headers=fallback[1])
            except Exception:
                raw = None
    data = raw.get("data") if isinstance(raw, dict) else None
    rows = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return False
    entry.update(messages=[m for m in rows if isinstance(m, dict)],
                 done=True, error=None, info=data.get("info"))
    return True


def _session_info(self, session_id: str, entry: dict[str, Any]) -> Any:
    """Session metadata (selected model, agent); comes free with the export."""
    if isinstance(entry.get("info"), dict):
        return entry["info"]
    path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
    try:
        raw = self._fetch_json(path, timeout=5.0, attempts=1)
    except Exception:
        return None
    info = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
    entry["info"] = info if isinstance(info, dict) else None
    return entry["info"]


def _created(msg: Any) -> float:
    stamp = msg.get("time") if isinstance(msg, dict) else None
    try:
        return float((stamp or {}).get("created") or 0) / 1000.0
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _background_service(self) -> Optional[tuple[str, dict[str, str]]]:
    """The OpenCode background service, when Freeda is pinned to another server.

    ``FREEDA_OPENCODE_SERVER_URL`` can point at an older ``opencode serve``
    that shares the database with a newer OpenCode (the desktop app). The
    older server then fails to decode records the newer one wrote, so
    transcript reads fall back to the background service, which uses its
    own password from ``service.json`` rather than Freeda's.
    """
    if not self._configured_url:
        return None
    if self._background is None:
        url = ""
        executable = self._opencode_bin()
        if executable:
            url = self._status_url(executable) or ""
        if url.rstrip("/") == self._configured_url:
            url = ""
        headers = {"Accept": "application/json"}
        try:
            data = json.loads((Path.home() / ".config" / "opencode" / "service.json")
                              .read_text(encoding="utf-8"))
            password = str(data.get("password") or "") if isinstance(data, dict) else ""
        except Exception:
            password = ""
        if password:
            token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        self._background = (url, headers)
    url, headers = self._background
    return (url, headers) if url else None


def _ensure_turns(self, session_id: str, entry: dict[str, Any], shown: int,
                  turns: int) -> None:
    """Fetch pages until the visible window contains ``turns`` user turns."""
    with self._session_lock(session_id):
        while not entry["done"]:
            messages = entry["messages"]
            end = max(0, len(messages) - shown)
            user_turns = sum(
                1 for msg in messages[:end]
                if str(msg.get("type") or "").lower() == "user"
            )
            if user_turns >= turns:
                break
            self._fetch_older(session_id, entry)
            if entry["error"] is not None:
                break


def _transcript_page(
    self, session_id: str, entry: dict[str, Any], shown: int,
) -> dict[str, Any]:
    """The page ending ``shown`` messages before the newest one.

    ``cursor`` is the count of newest messages displayed so far (distance
    from the end), which stays valid as older history is fetched lazily.
    """
    with self._session_lock(session_id):
        self._ensure_turns(session_id, entry, shown, self._TRANSCRIPT_TURNS)
        messages = entry["messages"]
        end = max(0, len(messages) - shown)
        starts = [i for i, msg in enumerate(messages[:end])
                  if str(msg.get("type") or "").lower() == "user"]
        start = starts[-self._TRANSCRIPT_TURNS] if len(starts) >= self._TRANSCRIPT_TURNS else 0
        window = messages[start:end]
        has_more = start > 0 or not entry["done"]
        return {
            "ok": True,
            "session": {"id": session_id},
            "items": self._transcript_items(window),
            "cursor": len(messages) - start,
            "has_more": has_more and (bool(window) or entry["error"] is not None),
            "loaded_messages": len(window),
            "unreachable": entry["error"] is not None and start == 0,
            "error_detail": str(entry["error"])[:300] if entry["error"] is not None else "",
        }


def session_transcript(self, session_id: str) -> dict[str, Any]:
    """Newest page of a session's transcript, plus a cursor for older pages."""
    session_id = str(session_id or "").strip()
    if not session_id:
        raise RuntimeError("A session id is required.")
    entry = self._transcript_entry(session_id, refresh=True)
    page = self._transcript_page(session_id, entry, 0)
    info = self._session_info(session_id, entry)
    page["model"] = self._model_summary(info, entry["messages"])
    # A subagent runs in a child session, which carries a ``parentID``; the
    # caller must not open it as a project conversation (incident 001).
    page["parentID"] = (str((info or {}).get("parentID") or "")
                        if isinstance(info, dict) else "")
    try:
        page["server"] = self._ensure_server()
    except Exception:
        page["server"] = ""
    return page


def transcript_page(self, session_id: str, cursor: int) -> dict[str, Any]:
    """The page of messages older than the ``cursor`` newest (for scroll-up)."""
    session_id = str(session_id or "").strip()
    if not session_id:
        raise RuntimeError("A session id is required.")
    try:
        shown = max(0, int(cursor))
    except (TypeError, ValueError):
        shown = 0
    entry = self._transcript_entry(session_id, refresh=False)
    return self._transcript_page(session_id, entry, shown)


def stream_events(self, stop: threading.Event, on_event: Any,
                  on_state: Any = None) -> None:
    """Read ``/api/event`` (SSE) and pass each decoded event to ``on_event``.

    Runs until ``stop`` is set. A dropped connection re-resolves the
    server and reconnects with backoff, so a restarted service is picked
    up without the caller doing anything. ``on_state(up, detail)`` is
    told when the connection is lost and when it comes back.
    """
    down = False
    delay = 1.0
    while not stop.is_set():
        try:
            base_url = self._ensure_server()
            request = urllib.request.Request(
                f"{base_url}{self._EVENTS_PATH}",
                headers=self._headers(), method="GET",
            )
            # Heartbeats keep this connection warm; the timeout only fires
            # when the server has gone quiet for over a minute.
            with urllib.request.urlopen(request, timeout=70) as response:
                if down and on_state is not None:
                    on_state(True, "")
                down = False
                delay = 1.0
                for raw in response:
                    if stop.is_set():
                        return
                    line = raw.decode("utf-8", "replace").strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        on_event(event)
            raise ConnectionError("OpenCode closed the event stream")
        except Exception as exc:
            if stop.is_set():
                return
            if not down and on_state is not None:
                on_state(False, f"{type(exc).__name__}: {exc}"[:200])
            down = True
            self._invalidate()
            stop.wait(delay)
            delay = min(delay * 2, 15.0)


def cached_messages(self, session_id: str) -> list[Any]:
    entry = self._transcript_cache.get(session_id) or {}
    return [m for m in entry.get("messages") or []
            if not (isinstance(m, dict) and m.get("type") == "woven")]


def close(self) -> None:
    self._invalidate()

