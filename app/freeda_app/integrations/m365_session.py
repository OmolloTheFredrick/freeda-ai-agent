"""Microsoft 365 transport: one office-connect MCP session.

Behind ``FREEDA_OFFICE_365`` (default off). Spawns the installed
``office-connect`` server over stdio and exposes :func:`call` / :func:`tools`.
The same session serves the ``email`` tool's Outlook account now and a broader
``office_365`` tool later, so the subprocess starts once per process.

The Graph token lives at ``~/.config/office-connect/token.json`` (outside
``$FREEDA_HOME``); sign in once with
``office-connect login --client-id <APP_ID> --tenant-id <TENANT_ID>``.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, List, Optional

from freeda_app.runtime import mcp_stdio

ENV_FLAG = "FREEDA_OFFICE_365"
_TRUE = {"1", "true", "yes", "on"}

#: Overridable for tests or a non-pipx install.
BIN_ENV = "FREEDA_OFFICE_CONNECT_BIN"
TOKEN_ENV = "FREEDA_OFFICE_CONNECT_TOKEN"

#: Sends need office-connect's top tier; Freeda's own approval card still gates
#: every write, so the tier is defence in depth, not the gate.
PERMISSION = "all"


def enabled() -> bool:
    """True when the Microsoft 365 tool is turned on (``FREEDA_OFFICE_365``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def keyfile() -> Path:
    override = os.environ.get(TOKEN_ENV)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "office-connect" / "token.json"


def launcher() -> Optional[List[str]]:
    """The ``office-connect`` command to spawn, or None when not installed."""
    override = os.environ.get(BIN_ENV)
    if override:
        return [override]
    found = shutil.which("office-connect")
    if found:
        return [found]
    fallback = Path.home() / ".local" / "bin" / "office-connect"
    if fallback.is_file():
        return [str(fallback)]
    return None


def available() -> bool:
    """True when a keyfile and a launcher exist. No network call."""
    try:
        return keyfile().is_file() and launcher() is not None
    except Exception:  # noqa: BLE001 - readiness must never raise
        return False


def setup_hint() -> str:
    """Why Microsoft 365 cannot run yet; empty when it can."""
    if launcher() is None:
        return ("office-connect is not installed; run "
                "`pipx install --python /opt/homebrew/bin/python3.14 office-connect`.")
    if not keyfile().is_file():
        return (f"No office-connect token at {keyfile()}; run `office-connect "
                "login --client-id <APP_ID> --tenant-id <TENANT_ID>` once.")
    return ""


def _params() -> Any:
    from mcp import StdioServerParameters

    cmd = launcher() or ["office-connect"]
    # A leaked PYTHONPATH from the host app would make the 3.14 server import
    # 3.12 wheels (see the terminal fix); the child gets a clean interpreter env.
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    return StdioServerParameters(
        command=cmd[0],
        args=[*cmd[1:], "--keyfile", str(keyfile()), "--permission-level", PERMISSION],
        env=env,
    )


_SESSION = mcp_stdio.MCPSession("office-connect", _params)


def call(tool: str, args: dict) -> Any:
    """Call one ``o365_*`` tool and return the raw MCP result (blocking)."""
    return mcp_stdio.run_blocking(lambda: _SESSION.call(tool, args))


def call_text(tool: str, args: dict) -> str:
    """Call one ``o365_*`` tool and return its flattened text."""
    return mcp_stdio.flatten(call(tool, args))


def tools() -> List[str]:
    """The tool names the server advertises (``tools/list``)."""
    return mcp_stdio.run_blocking(_SESSION.list_tools)


def owner_only_error() -> str:
    """An error string when the caller is not the owner, else ''."""
    try:
        from freeda_core import access

        principal = access.effective()
    except Exception:  # noqa: BLE001 - an unset principal is the local owner
        return ""
    if str(getattr(principal, "role", "") or "") != "owner":
        return "Microsoft 365 is owner-only."
    return ""


def gate() -> str:
    """The first reason M365 cannot run now (off / not ready / not owner), else ''."""
    if not enabled():
        return "The Microsoft 365 account is off (set FREEDA_OFFICE_365=1)."
    if not available():
        return setup_hint() or "office-connect is not ready."
    return owner_only_error()
