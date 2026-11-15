"""Ask the user before OpenCode does something its permission rules mark "ask".

``opencode run`` is non-interactive: whenever OpenCode raises a permission
request it answers on its own -- ``once`` with ``--auto``, ``reject``
without it. Freeda wants the user to decide instead, so Code-mode turns talk to
OpenCode through :class:`PermissionProxy`, a small loopback HTTP proxy in
front of the background service:

* every request and response (including the ``/api/event`` SSE stream) is
  streamed through unchanged, with the upstream's credentials attached;
* ``run``'s permission *reply* is held back, the request is shown on the
  workspace approval card (:mod:`approvals`), and the user's answer
  (``once`` / ``always`` / ``reject``) is forwarded in its place.

``run`` awaits that reply before handling more events, so the turn simply
pauses while the card is open. The proxy only serves 127.0.0.1 and demands a
per-process password, so it does not expose OpenCode to other local users.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

# Reply routes, v2 (``/api/session/{sid}/permission/{rid}/reply``) and the v1
# compatibility forms (``/session/{sid}/permissions/{rid}``,
# ``/permission/{rid}/reply``).
_REPLY_RE = re.compile(
    r"^(?:/api)?(?:/session/(?P<sid>[^/]+))?/permissions?/(?P<rid>per[^/]+)(?:/reply)?$"
)
_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
    "authorization", "accept-encoding",
}
_CODE_KEYS = ("command", "diff", "patch", "content", "url", "query", "pattern")
_MAX_CODE = 6000
_VERBS = {
    "bash": "run a shell command", "shell": "run a shell command",
    "edit": "edit a file", "write": "write a file", "patch": "patch files",
    "read": "read a file", "list": "list a folder", "glob": "search for files",
    "grep": "search file contents", "webfetch": "fetch a web page",
    "websearch": "search the web", "external_directory": "work outside the project folder",
    "task": "start a subagent", "doom_loop": "keep repeating the same tool call",
    "skill": "load a skill", "todowrite": "update its todo list",
}


def _service_auth() -> dict[str, str]:
    """Basic-auth header for OpenCode's background service, if it has one."""
    password = ""
    try:
        data = json.loads((Path.home() / ".config" / "opencode" / "service.json")
                          .read_text(encoding="utf-8"))
        if isinstance(data, dict):
            password = str(data.get("password") or "")
    except Exception:
        password = ""
    if not password:
        return {}
    token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def background_service_url(executable: str = "opencode") -> str:
    """URL of the background service ``opencode run`` would use, or ""."""
    exe = shutil.which(executable) or executable
    for attempt in range(2):
        try:
            result = subprocess.run([exe, "service", "status"], capture_output=True,
                                    text=True, timeout=10, check=False)
        except Exception:
            return ""
        for token in (result.stdout or "").split():
            if token.startswith(("http://", "https://")):
                return token.rstrip("/")
        if attempt == 0:
            try:
                subprocess.run([exe, "service", "start"], capture_output=True,
                               text=True, timeout=30, check=False)
            except Exception:
                return ""
    return ""


def _clip(text: str, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe(request: dict[str, Any]) -> dict[str, Any]:
    """Approval-card fields for an OpenCode ``Permission.Request``."""
    action = str(request.get("action") or request.get("permission") or "act")
    resources = [str(r) for r in (request.get("resources") or request.get("patterns") or []) if r]
    save = [str(r) for r in (request.get("save") or request.get("always") or []) if r]
    metadata = request.get("metadata") if isinstance(request.get("metadata"), dict) else {}

    code = ""
    for key in _CODE_KEYS:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            code = value
            break
    if not code and resources:
        code = "\n".join(resources)

    target = ""
    for key in ("filePath", "filepath", "path", "file", "url"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            target = value
            break

    message = str(request.get("message") or "").strip()
    if not message:
        what = target or (resources[0] if len(resources) == 1 else "")
        verb = _VERBS.get(action.lower())
        if verb:
            message = f"OpenCode wants to {verb}" + (f": {_clip(what, 120)}" if what else "") + "."
        else:
            label = action.replace("_", " ")
            message = f"OpenCode wants permission to {label}" + (f" ({_clip(what, 120)})" if what else "") + "."

    meta = [{"label": "Permission", "value": action, "icon": "shield-check"}]
    if target:
        meta.append({"label": "Target", "value": _clip(target, 160), "icon": "file-code"})
    if resources and code != "\n".join(resources):
        meta.append({"label": "Resources", "value": _clip(", ".join(resources), 200), "icon": "list"})
    if save:
        meta.append({"label": "Always allows", "value": _clip(", ".join(save), 200), "icon": "repeat"})
    session_id = str(request.get("sessionID") or "")
    if session_id:
        meta.append({"label": "Session", "value": session_id, "icon": "square-terminal"})

    return {
        "title": "OpenCode needs your permission",
        "message": message,
        "code": _clip(code, _MAX_CODE),
        "meta": meta,
        "question": "Allow OpenCode to do this?",
        "approve_label": "Allow once",
        "deny_label": "Reject",
        "options": [{"id": "always", "label": "Always allow"}],
    }


class PermissionProxy:
    """Loopback proxy that routes OpenCode permission replies to the user."""

    def __init__(self, upstream: str, headers: Optional[dict[str, str]] = None,
                 on_log: Any = None, on_notice: Any = None) -> None:
        parsed = urllib.parse.urlsplit(upstream)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"bad OpenCode URL: {upstream!r}")
        self.upstream = upstream.rstrip("/")
        self._scheme = parsed.scheme
        self._host = parsed.hostname
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._prefix = parsed.path.rstrip("/")
        self._auth = dict(headers or {})
        self.password = secrets.token_urlsafe(24)
        self._expected = "Basic " + base64.b64encode(
            f"opencode:{self.password}".encode("utf-8")).decode("ascii")
        self._on_log = on_log
        self._on_notice = on_notice
        self._ask_lock = threading.Lock()   # one card at a time
        self._state = threading.Lock()
        self._pending: set[str] = set()     # approval ids currently shown
        self.asking = 0                     # replies held right now
        self._ask_started = 0.0
        self.waited = 0.0                   # seconds spent waiting on the user
        self.asked = 0
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args: Any) -> None:  # silence stderr access log
                return

            def _handle(self) -> None:
                proxy._serve(self)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _handle

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        name="opencode-permission-proxy", daemon=True)
        self._thread.start()

    # -- lifecycle ---------------------------------------------------------
    def close(self, reason: str = "the OpenCode turn ended") -> None:
        self.cancel_pending(reason)
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def paused_seconds(self) -> float:
        """Seconds spent waiting on the user, including a card open right now."""
        with self._state:
            current = time.monotonic() - self._ask_started if self.asking else 0.0
            return self.waited + current

    def cancel_pending(self, reason: str) -> None:
        import approvals
        with self._state:
            ids = list(self._pending)
        for request_id in ids:
            approvals.cancel(request_id, reason)

    def _notice(self, tone: str, label: str, detail: str) -> None:
        if self._on_notice is not None:
            try:
                self._on_notice({"tone": tone, "icon": "shield", "label": label, "detail": detail})
            except Exception:
                pass

    def _log(self, text: str) -> None:
        if self._on_log is not None:
            try:
                self._on_log(text)
            except Exception:
                pass

    # -- upstream ----------------------------------------------------------
    def _connection(self, timeout: Optional[float]) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self._scheme == "https" else http.client.HTTPConnection
        return cls(self._host, self._port, timeout=timeout)

    def _get_json(self, path: str, extra: dict[str, str]) -> Any:
        conn = self._connection(10)
        try:
            headers = {"Accept": "application/json", **extra, **self._auth}
            conn.request("GET", self._prefix + path, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status >= 400:
                return None
            return json.loads(body.decode("utf-8") or "null")
        except Exception:
            return None
        finally:
            conn.close()

    def _lookup(self, session_id: str, request_id: str, extra: dict[str, str]) -> dict[str, Any]:
        """Fetch the pending permission request so the card can describe it."""
        candidates = []
        if session_id:
            candidates.append(f"/api/session/{session_id}/permission/{request_id}")
        candidates.append("/api/permission/request")
        for path in candidates:
            data = self._get_json(path, extra)
            if isinstance(data, dict) and isinstance(data.get("data"), (dict, list)):
                data = data["data"]
            if isinstance(data, dict) and str(data.get("id") or "") == request_id:
                return data
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and str(item.get("id") or "") == request_id:
                        return item
        return {"id": request_id, "sessionID": session_id, "action": "act", "resources": []}

    # -- the user's decision -----------------------------------------------
    def decide(self, request: dict[str, Any]) -> tuple[str, str]:
        """Show the approval card; returns ``(decision, message)``."""
        import approvals
        fields = describe(request)
        req = approvals.ApprovalRequest(kind="opencode_permission", **fields)
        req.id = f"oc-{request.get('id') or secrets.token_hex(4)}-{int(time.time() * 1000)}"
        self._notice("info", "Waiting for your approval", fields.get("message", ""))
        with self._ask_lock:
            with self._state:
                self._pending.add(req.id)
                self.asking += 1
                self.asked += 1
                started = self._ask_started = time.monotonic()
            try:
                decision = approvals.BROKER.request(req)
            finally:
                with self._state:
                    self._pending.discard(req.id)
                    self.asking -= 1
                    self.waited += time.monotonic() - started
        if decision.approved:
            return ("always" if decision.option == "always" else "once"), ""
        reason = (decision.reason or "").strip()
        message = "The user rejected this permission request. Do not retry it; continue without this action or ask how to proceed."
        if decision.source == "ui" and reason and reason not in ("declined", "approved"):
            message = f"The user rejected this permission request: {reason}"
        elif decision.source in ("timeout", "no-ui", "cancelled") or "closed" in reason:
            message = f"The permission request was not approved ({reason}). Continue without this action."
        self._notice("warn", "Permission denied", fields.get("message", ""))
        return "reject", message

    # -- request handling --------------------------------------------------
    def _serve(self, handler: BaseHTTPRequestHandler) -> None:
        if not secrets.compare_digest(handler.headers.get("Authorization", ""), self._expected):
            handler.send_response(401)
            handler.send_header("WWW-Authenticate", 'Basic realm="freeda-opencode"')
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return

        length = int(handler.headers.get("Content-Length") or 0)
        body = handler.rfile.read(length) if length > 0 else b""
        path = handler.path
        forward = {k: v for k, v in handler.headers.items() if k.lower() not in _HOP_HEADERS}

        if handler.command == "POST":
            match = _REPLY_RE.match(urllib.parse.urlsplit(path).path)
            if match:
                body = self._intercept(match.group("sid") or "", match.group("rid"), body, forward)

        headers = {**forward, **self._auth}
        if body or handler.command in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = str(len(body))
        streaming = "text/event-stream" in handler.headers.get("Accept", "") or \
            urllib.parse.urlsplit(path).path.rstrip("/").endswith("/event")
        conn = self._connection(None if streaming else 600)
        try:
            conn.request(handler.command, self._prefix + path, body=body or None, headers=headers)
            response = conn.getresponse()
        except Exception as exc:
            conn.close()
            message = f"OpenCode is unreachable: {type(exc).__name__}: {exc}".encode("utf-8")
            try:
                handler.send_response(502)
                handler.send_header("Content-Type", "text/plain; charset=utf-8")
                handler.send_header("Content-Length", str(len(message)))
                handler.end_headers()
                handler.wfile.write(message)
            except Exception:
                pass
            return
        try:
            handler.send_response(response.status, response.reason)
            for key, value in response.getheaders():
                if key.lower() not in _HOP_HEADERS:
                    handler.send_header(key, value)
            handler.send_header("Connection", "close")
            handler.end_headers()
            if handler.command == "HEAD":
                return
            while True:
                chunk = response.read1(65536)
                if not chunk:
                    break
                handler.wfile.write(chunk)
                handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            pass
        finally:
            conn.close()

    def _intercept(self, session_id: str, request_id: str, body: bytes,
                   forward: dict[str, str]) -> bytes:
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            return body
        if not isinstance(payload, dict):
            return body
        key = "decision" if "decision" in payload else "reply" if "reply" in payload else ""
        if not key:
            return body
        extra = {k: v for k, v in forward.items() if k.lower().startswith("x-opencode")}
        request = self._lookup(session_id, request_id, extra)
        self._log(f"opencode asks permission: {request.get('action') or 'act'}")
        decision, message = self.decide(request)
        self._log(f"opencode permission -> {decision}")
        payload[key] = decision
        if message:
            payload["message"] = message
        else:
            payload.pop("message", None)
        return json.dumps(payload).encode("utf-8")


def start_proxy(on_log: Any = None, on_notice: Any = None) -> Optional[PermissionProxy]:
    """Start a proxy in front of OpenCode's background service, or None.

    ``FREEDA_OPENCODE_UPSTREAM`` overrides the upstream (mainly for tests).
    """
    upstream = os.environ.get("FREEDA_OPENCODE_UPSTREAM", "").strip() or background_service_url()
    if not upstream:
        return None
    return PermissionProxy(upstream, _service_auth(), on_log=on_log, on_notice=on_notice)
