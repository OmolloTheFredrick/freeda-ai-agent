"""The workspace's OpenCode project service: HTTP transport, projects, sessions
and transcript weaving.

Extracted wholesale from ``workspace`` — the class is self-contained (no
module-state dependencies); the facade re-exports it lazily.
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _leaf_sessions():
    import importlib
    return importlib.import_module("freeda_app.surfaces.workspace_ps_sessions")


def _leaf_transcript():
    import importlib
    return importlib.import_module("freeda_app.surfaces.workspace_ps_transcript")


class _OpenCodeProjectService:
    """Read OpenCode's project registry through its local HTTP API.

    OpenCode v2 serves JSON under ``/api``. Freeda normally talks to the server
    it starts itself (``freeda power up`` -> ``opencode serve``, whose URL and
    password arrive as ``FREEDA_OPENCODE_SERVER_URL`` /
    ``FREEDA_OPENCODE_PASSWORD``); failing that it falls back to OpenCode's
    background service (``opencode service``) and its password in
    ``~/.config/opencode/service.json``. Every ``/api`` route requires HTTP
    Basic auth, and there is no "/project/current" endpoint: the active project
    is whichever one has the most recent ``time.active`` stamp.
    """

    _PROJECTS_PATH = "/api/project"
    _SESSIONS_PATH = "/api/session"
    _EVENTS_PATH = "/api/event"
    # ``/api/session`` answers one page (50 rows by default) plus a
    # ``cursor.next``. Asking for a bigger page covers most histories, and the
    # cursor is followed for the rest, so no project is ever listed as empty
    # just because its sessions fell off the first page.
    _SESSIONS_PAGE = 200
    _SESSIONS_MAX_PAGES = 40
    # A long session can hold thousands of message records. The transcript is a
    # read-only replay, so it pages by messages: the newest page on open, older
    # pages on scroll-up. Pages prefer to start at a user message (so a reply
    # is not split) but still chunk a single very long assistant run.
    _TRANSCRIPT_TURNS = 8  # recent user turns shown per transcript page

    def __init__(self) -> None:
        self._configured_url = os.environ.get("FREEDA_OPENCODE_SERVER_URL", "").strip().rstrip("/")
        self._background: Optional[tuple[str, dict[str, str]]] = None
        self._base_url: Optional[str] = None
        self._lock = threading.RLock()
        self._transcript_cache: dict[str, dict[str, Any]] = {}
        self._transcript_lock = threading.Lock()  # guards the lock table only
        self._transcript_locks: dict[str, threading.RLock] = {}

    # -- server discovery --------------------------------------------------
    @staticmethod
    def _opencode_bin() -> Optional[str]:
        """Absolute path to the opencode CLI, tolerating a minimal PATH.

        Freeda is often launched from Finder/launchd, which does not include
        ``~/.local/bin`` or Homebrew in ``PATH``.
        """
        found = shutil.which("opencode")
        if found:
            return found
        for candidate in (
            Path.home() / ".local" / "bin" / "opencode",
            Path("/opt/homebrew/bin/opencode"),
            Path("/usr/local/bin/opencode"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    @staticmethod
    def _status_url(executable: str) -> Optional[str]:
        """URL of the running background service, or None when it is stopped."""
        try:
            result = subprocess.run(
                [executable, "service", "status"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except Exception:
            return None
        for token in (result.stdout or "").split():
            if token.startswith("http://") or token.startswith("https://"):
                return token.rstrip("/")
        return None

    def _service_url(self) -> str:
        """Resolve the base URL of OpenCode's API server."""
        if self._configured_url:
            return self._configured_url

        executable = self._opencode_bin()
        if executable is None:
            raise RuntimeError(
                "OpenCode CLI not found. Install OpenCode, or point Freeda at a "
                "running server with FREEDA_OPENCODE_SERVER_URL."
            )

        url = self._status_url(executable)
        if url is None:
            # The background service is stopped; ask OpenCode to start it.
            try:
                subprocess.run(
                    [executable, "service", "start"],
                    capture_output=True, text=True, timeout=30, check=False,
                )
            except Exception:
                pass
            url = self._status_url(executable)
        if url is None:
            raise RuntimeError(
                "OpenCode's background service is not running. Start it with "
                "`opencode service start`, or set FREEDA_OPENCODE_SERVER_URL."
            )
        return url

    def _ensure_server(self) -> str:
        with self._lock:
            if self._base_url is None:
                self._base_url = self._service_url()
            return self._base_url

    def _invalidate(self) -> None:
        with self._lock:
            self._base_url = None

    # -- auth / transport --------------------------------------------------
    def _service_password(self) -> str:
        # FREEDA_OPENCODE_PASSWORD is set by `freeda wake` for the server Freeda
        # runs itself; it takes precedence over the background service's secret.
        for key in ("FREEDA_OPENCODE_PASSWORD", "OPENCODE_SERVER_PASSWORD"):
            password = os.environ.get(key, "").strip()
            if password:
                return password
        # Otherwise the background service stores its shared password here.
        path = Path.home() / ".config" / "opencode" / "service.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return ""
        if isinstance(data, dict):
            return str(data.get("password") or "")
        return ""

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        password = self._service_password()
        if password:
            username = os.environ.get("OPENCODE_SERVER_USERNAME", "").strip() or "opencode"
            token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    def _get_json(self, base_url: str, path: str, timeout: float = 4.0,
                  headers: Optional[dict[str, str]] = None) -> Any:
        request = urllib.request.Request(
            f"{base_url}{path}", headers=headers or self._headers(), method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # OpenCode's 500 response usually includes a useful structured
            # error (for example a corrupt message row or a project mismatch).
            # Preserve a short, single-line version so the workspace log can
            # explain the failure instead of only reporting the status code.
            try:
                detail = exc.read(1200).decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            if detail:
                try:
                    parsed_detail = json.loads(detail)
                    if isinstance(parsed_detail, dict):
                        detail = str(
                            parsed_detail.get("message")
                            or parsed_detail.get("error")
                            or parsed_detail.get("_tag")
                            or detail
                        )
                except ValueError:
                    pass
                detail = " ".join(detail.split())[:500]
            if exc.code in (401, 403):
                raise _OpenCodeTransportError(
                    "OpenCode rejected the request (HTTP 401/403). The shared "
                    "password in ~/.config/opencode/service.json may be stale.",
                    status=exc.code, transient=False,
                ) from exc
            raise _OpenCodeTransportError(
                f"OpenCode returned HTTP {exc.code} for {path}"
                f"{': ' + detail if detail else '.'}",
                status=exc.code, transient=exc.code >= 500,
            ) from exc
        except Exception as exc:
            # Timeouts, refused connections, and resets: the server may have
            # restarted, so the caller is allowed to re-resolve its port.
            raise _OpenCodeTransportError(
                f"Could not reach OpenCode at {base_url}: {exc}", status=0,
            ) from exc
        try:
            return json.loads(payload)
        except ValueError as exc:
            raise RuntimeError(f"OpenCode returned a non-JSON response for {path}.") from exc

    def _fetch_json(self, path: str, timeout: float = 4.0, attempts: int = 3) -> Any:
        """GET ``path``, retrying transient failures with a short backoff.

        OpenCode occasionally answers 500 while a session is being written, and
        a restarted service can briefly refuse connections. Those are retried
        in place. A 4xx (bad id, stale password) is permanent and raised at
        once. The resolved port is only discarded for connection-level
        failures, since a 5xx still means the server is up.
        """
        last: Optional[Exception] = None
        for attempt in range(max(1, attempts)):
            base_url = self._ensure_server()
            try:
                return self._get_json(base_url, path, timeout=timeout)
            except _OpenCodeTransportError as exc:
                last = exc
                if exc.status == 0:
                    self._invalidate()  # the port may have changed
                if not exc.transient:
                    raise
            if attempt + 1 < attempts:
                time.sleep(min(0.4 * (2 ** attempt), 2.0))
        raise RuntimeError(f"OpenCode did not answer {path} ({last}).") from last

    def _cli_json(self, path: str) -> Any:
        """Fallback: let the CLI talk to its own service (it handles auth)."""
        executable = self._opencode_bin()
        if executable is None:
            return None
        try:
            result = subprocess.run(
                [executable, "api", "GET", path],
                capture_output=True, text=True, timeout=20, check=False,
            )
        except Exception:
            return None
        if result.returncode != 0:
            return None
        text = (result.stdout or "").strip()
        if not text or text.startswith("<"):
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    # -- shaping -----------------------------------------------------------
    @staticmethod
    def _timestamp(*args, **kwargs):
        return _leaf_sessions()._timestamp(*args, **kwargs)

    @classmethod
    def _normalise_projects(cls, *args, **kwargs): return _leaf_sessions()._normalise_projects(cls, *args, **kwargs)
    # -- shaping: sessions + transcripts ----------------------------------
    @staticmethod
    def _age(*args, **kwargs):
        return _leaf_sessions()._age(*args, **kwargs)

    @classmethod
    def _normalise_sessions(cls, *args, **kwargs): return _leaf_sessions()._normalise_sessions(cls, *args, **kwargs)
    @classmethod
    def _tool_item(cls, *args, **kwargs): return _leaf_transcript()._tool_item(cls, *args, **kwargs)
    @staticmethod
    def _page_starts(*args, **kwargs):
        return _leaf_sessions()._page_starts(*args, **kwargs)

    @staticmethod
    def _user_files(*args, **kwargs):
        return _leaf_sessions()._user_files(*args, **kwargs)

    def attachment(self, *args, **kwargs):
        return _leaf_sessions().attachment(self, *args, **kwargs)

    @classmethod
    def _transcript_items(cls, *args, **kwargs): return _leaf_transcript()._transcript_items(cls, *args, **kwargs)
    @staticmethod
    def _recover_opencode_prompt_details(*args, **kwargs):
        return _leaf_transcript()._recover_opencode_prompt_details(*args, **kwargs)

    @classmethod
    def _woven_items(cls, *args, **kwargs): return _leaf_transcript()._woven_items(cls, *args, **kwargs)
    @staticmethod
    def _push_unique(*args, **kwargs):
        return _leaf_transcript()._push_unique(*args, **kwargs)

    @staticmethod
    def _model_summary(*args, **kwargs):
        return _leaf_transcript()._model_summary(*args, **kwargs)

    @staticmethod
    def _assistant_status(*args, **kwargs):
        return _leaf_transcript()._assistant_status(*args, **kwargs)

    # -- public ------------------------------------------------------------
    def list_projects(self, *args, **kwargs):
        return _leaf_sessions().list_projects(self, *args, **kwargs)

    def list_sessions(self, *args, **kwargs):
        return _leaf_sessions().list_sessions(self, *args, **kwargs)

    def _all_sessions(self, *args, **kwargs):
        return _leaf_sessions()._all_sessions(self, *args, **kwargs)

    @staticmethod
    def _session_page(*args, **kwargs):
        return _leaf_sessions()._session_page(*args, **kwargs)

    def delete_session(self, *args, **kwargs):
        return _leaf_sessions().delete_session(self, *args, **kwargs)

    def _session_lock(self, *args, **kwargs):
        return _leaf_sessions()._session_lock(self, *args, **kwargs)

    _FETCH_PAGE = 100  # messages per OpenCode request; usually covers eight turns

    def _fetch_older(self, *args, **kwargs):
        return _leaf_sessions()._fetch_older(self, *args, **kwargs)

    def _background_service(self, *args, **kwargs):
        return _leaf_sessions()._background_service(self, *args, **kwargs)

    def _load_export(self, *args, **kwargs):
        return _leaf_sessions()._load_export(self, *args, **kwargs)

    def _session_info(self, *args, **kwargs):
        return _leaf_sessions()._session_info(self, *args, **kwargs)

    def _transcript_entry(self, *args, **kwargs):
        return _leaf_transcript()._transcript_entry(self, *args, **kwargs)

    _BACKEND_NAMES = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}

    @staticmethod
    def _created(*args, **kwargs):
        return _leaf_sessions()._created(*args, **kwargs)

    @classmethod
    def woven_messages(cls, *args, **kwargs): return _leaf_transcript().woven_messages(cls, *args, **kwargs)
    def _weave(self, *args, **kwargs):
        return _leaf_transcript()._weave(self, *args, **kwargs)

    @staticmethod
    def native_rows(*args, **kwargs):
        return _leaf_transcript().native_rows(*args, **kwargs)

    def cached_messages(self, *args, **kwargs):
        return _leaf_sessions().cached_messages(self, *args, **kwargs)

    def _ensure_turns(self, *args, **kwargs):
        return _leaf_sessions()._ensure_turns(self, *args, **kwargs)

    def _transcript_page(self, *args, **kwargs):
        return _leaf_sessions()._transcript_page(self, *args, **kwargs)

    def session_transcript(self, *args, **kwargs):
        return _leaf_sessions().session_transcript(self, *args, **kwargs)

    def transcript_page(self, *args, **kwargs):
        return _leaf_sessions().transcript_page(self, *args, **kwargs)

    def stream_events(self, *args, **kwargs):
        return _leaf_sessions().stream_events(self, *args, **kwargs)

    def close(self, *args, **kwargs):
        return _leaf_sessions().close(self, *args, **kwargs)


class _OpenCodeTransportError(RuntimeError):
    """An HTTP or connection failure talking to the OpenCode API.

    ``status`` is the HTTP status code, or 0 when the request never got a
    response (timeout, refused connection, reset). ``transient`` marks the
    failures worth retrying: 5xx responses and dropped connections.
    """

    def __init__(self, message: str, *, status: int = 0, transient: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.transient = transient

