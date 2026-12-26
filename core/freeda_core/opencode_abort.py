"""Server-side abort for OpenCode turns (Phase C2, spec §22).

C2 pre-check 0a found that ``opencode run`` attaches to OpenCode's long-lived
background service, and that killing the ``opencode run`` child stops only the
client: work the server already started keeps running. OpenCode v2 exposes
``POST /api/session/{sessionID}/interrupt`` (operation ``session.interrupt``)
for exactly that. :func:`interrupt_session` is the small HTTP client for it.

Nothing here starts or restarts the service; the URL is read from
``opencode service status`` and the credentials from
``~/.config/opencode/service.json`` (Basic ``opencode:<password>``), the same
pair :mod:`opencode_permissions` uses.

Standard library only.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request

#: How long to wait for the interrupt call. It must never hold a turn up.
DEFAULT_TIMEOUT = 5.0


def service_url(executable: str = "opencode") -> str:
    """The background service URL, or "" when it is not running.

    Read-only: it asks ``opencode service status`` and never starts a service
    (unlike :func:`opencode_permissions.background_service_url`).
    """
    exe = shutil.which(executable) or executable
    try:
        result = subprocess.run([exe, "service", "status"], capture_output=True,
                                text=True, timeout=10, check=False)
    except Exception:  # noqa: BLE001 - a probe never breaks a turn
        return ""
    for token in (result.stdout or "").split():
        if token.startswith(("http://", "https://")):
            return token.rstrip("/")
    return ""


def auth_headers() -> dict[str, str]:
    """Basic-auth headers for the service, or ``{}`` when it has no password."""
    try:
        from freeda_app.runtime.opencode_permissions import _service_auth

        return _service_auth()
    except Exception:  # noqa: BLE001
        return {}


def interrupt_session(session_id: str, *, base_url: str = "",
                      headers: dict[str, str] | None = None,
                      timeout: float = DEFAULT_TIMEOUT) -> bool:
    """Interrupt a running OpenCode session. True when one was interrupted.

    A missing session id, an unreachable service, or any HTTP error returns
    False rather than raising: an abort is best effort and must never mask the
    original cancellation.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return False
    url = str(base_url or service_url()).rstrip("/")
    if not url:
        return False
    endpoint = f"{url}/api/session/{urllib.parse.quote(sid, safe='')}/interrupt"
    send = auth_headers() if headers is None else dict(headers)
    send.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(endpoint, data=b"", method="POST", headers=send)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return False
    text = body.strip()
    if not text:
        # A 200 with no body still means the interrupt was accepted.
        return True
    try:
        data = json.loads(text)
    except ValueError:
        return True
    if isinstance(data, dict) and "interrupted" in data:
        return bool(data.get("interrupted"))
    return True
