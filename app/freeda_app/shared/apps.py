"""The desktop apps Freeda can open, focus and close.

One registry shared by every surface. A surface that owns a window for an app
(the dashboard's workspace, media players or big orb) registers an in-process
*presenter* here; anything else is found by its script on the process table and
raised or started as its own process, exactly like a launcher-fan icon.

An app that watches for commands (today, only Jira) is driven through a small
file mailbox in ``~/.freeda``: :func:`send_command` writes it, the app's own
loop reads it with :func:`take_command` and acts. That is how a tool running in
one process reaches a widget running in another.

Ships behind ``FREEDA_APP_TOOL`` (default off): when the flag is off the tool
is not offered (see :mod:`app_tools`), and nothing here runs.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from typing import Any, Callable, Dict, List, Optional

try:
    import psutil
except Exception:  # noqa: BLE001 - detection is best effort without it
    psutil = None  # type: ignore

ENV_FLAG = "FREEDA_APP_TOOL"
_TRUE = {"1", "true", "yes", "on"}

from freeda_app.paths import repo_root as _repo_root
_ROOT = str(_repo_root())
#: App scripts migrated into freeda_app/surfaces; the launcher fan, process
#: matching and spawns all resolve them there.
_SURFACES = os.path.join(_ROOT, "app", "freeda_app", "surfaces")
_LOG_DIR = os.path.join(os.path.expanduser("~"), ".freeda", "logs")
_COMMAND_DIR = os.path.join(os.path.expanduser("~"), ".freeda")
_FREEDA_SCRIPT = "freeda.py"


def enabled() -> bool:
    """True when the app tool is turned on (``FREEDA_APP_TOOL``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


#: The apps Freeda knows, keyed by the id the tool takes. ``script`` is resolved
#: beside this file; ``args`` are passed after it. ``exclude`` markers rule a
#: process out (a launcher is a ``freeda.py --mini``, not a big orb). The fan's
#: registry (``freeda.MINI_APP_SCRIPTS``) mirrors the shared ids; a test keeps
#: them in step.
APPS: Dict[str, Dict[str, Any]] = {
    "jira": {"label": "Jira", "script": "jira_widget.py"},
    "github": {"label": "GitHub", "script": "github.py"},
    "terminal": {"label": "Terminal", "script": "terminal.py"},
    "radio": {"label": "Radio", "script": "radio_player.py"},
    "music": {"label": "Music", "script": "music_player.py"},
    "video": {"label": "Video", "script": "video_player.py"},
    "movie": {"label": "Movie", "script": "video_player.py", "args": ["--movies"]},
    "workspace": {"label": "Workspace", "script": "workspace-improved.py"},
    "ide": {"label": "IDE", "script": "ide.py"},
    "github": {"label": "GitHub", "script": "github.py"},
    "orb": {"label": "Freeda", "script": _FREEDA_SCRIPT, "exclude": ["--mini"]},
}

_lock = threading.RLock()
# A surface that owns an app's window in this process registers a presenter
# here (returns True when it showed the window); a closer quits it in-process.
_presenters: Dict[str, Callable[[], bool]] = {}
_closers: Dict[str, Callable[[], bool]] = {}


# ---------------------------------------------------------------------------
# In-process windows
# ---------------------------------------------------------------------------
def register_presenter(name: str, fn: Callable[[], bool]) -> None:
    """Let this process show ``name`` itself instead of starting a process."""
    _presenters[name] = fn


def register_closer(name: str, fn: Callable[[], bool]) -> None:
    """Let this process quit ``name`` itself instead of signalling a process."""
    _closers[name] = fn


# ---------------------------------------------------------------------------
# Discovery (the process table, the way the fan finds its apps)
# ---------------------------------------------------------------------------
def _app_pids(name: str) -> List[int]:
    """PIDs of one app's own processes (empty when it is not running)."""
    spec = APPS.get(name)
    if spec is None or psutil is None:
        return []
    want = os.path.join(_SURFACES, spec["script"])
    args = list(spec.get("args") or [])
    exclude = list(spec.get("exclude") or [])
    # An app that shares its script with a sibling (video/movie) is told apart by
    # its own flag; the one with no flag must not claim the sibling's process.
    siblings = [a for other, s in APPS.items()
                if other != name and s["script"] == spec["script"]
                for a in (s.get("args") or [])]
    mine = os.getpid()
    found: List[int] = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            cmdline = [part for part in (proc.info.get("cmdline") or []) if part]
        except (psutil.Error, TypeError, ValueError):
            continue
        if pid == mine:
            continue
        if want not in {os.path.abspath(part) for part in cmdline}:
            continue
        if any(flag in cmdline for flag in exclude):
            continue
        if args:
            if all(arg in cmdline for arg in args):
                found.append(pid)
        elif not any(arg in cmdline for arg in siblings):
            found.append(pid)
    return found


def _frontmost_pid() -> int:
    """The PID of the app macOS has in front, or 0 when it cannot be read."""
    try:
        from AppKit import NSWorkspace  # type: ignore

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(app.processIdentifier()) if app is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def state(name: str) -> Dict[str, Any]:
    """One app's ``open`` / ``front`` / ``pids``, for the tool's report."""
    pids = _app_pids(name)
    return {
        "open": bool(pids),
        "front": bool(pids) and _frontmost_pid() in pids,
        "pids": pids,
    }


def states() -> Dict[str, Dict[str, Any]]:
    """Every known app's state, in one process-table pass per app."""
    return {name: state(name) for name in APPS}


# ---------------------------------------------------------------------------
# Open / focus / close
# ---------------------------------------------------------------------------
def _start(name: str) -> subprocess.Popen:
    """Start one app, detached, logging to ``~/.freeda/logs/<app>.log``."""
    spec = APPS[name]
    os.makedirs(_LOG_DIR, exist_ok=True)
    env = os.environ.copy()
    extra = [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if os.path.isdir(p)]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
    log = open(os.path.join(_LOG_DIR, f"{name}.log"), "ab")
    proc = subprocess.Popen(
        [sys.executable, os.path.join(_SURFACES, spec["script"]), *spec.get("args", [])],
        env=env, cwd=_ROOT,
        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    threading.Thread(target=proc.wait, daemon=True).start()
    print(f"[apps] opened {name} (pid {proc.pid})", flush=True)
    return proc


def _raise(pids: List[int]) -> None:
    """Bring another process's windows to the front, the way ``open -a`` does."""
    def work() -> None:
        try:
            from AppKit import (  # type: ignore
                NSApplicationActivateIgnoringOtherApps,
                NSRunningApplication,
            )
        except Exception:  # noqa: BLE001
            return
        for pid in pids:
            try:
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app is None:
                    continue
                app.unhide()
                app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
            except Exception:  # noqa: BLE001
                continue

    try:
        from PyObjCTools import AppHelper  # type: ignore

        AppHelper.callAfter(work)
    except Exception:  # noqa: BLE001
        work()


def _terminate(pid: int) -> None:
    """Ask one process to quit (the app's own close path, not SIGKILL)."""
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def open_app(name: str) -> Dict[str, Any]:
    """Open ``name``, or raise it when it is already up.

    A window this process owns is shown by its presenter; otherwise a running
    process of ours is raised, and only when there is none is the app started,
    so a click never leaves two copies running.
    """
    if name not in APPS:
        return {"app": name, "open": False, "error": "Unknown app."}
    presenter = _presenters.get(name)
    if presenter is not None:
        try:
            if presenter():
                return {"app": name, "open": True, "raised": True}
        except Exception:  # noqa: BLE001 - fall through to the process path
            pass
    with _lock:
        pids = _app_pids(name)
        if pids:
            _raise(pids)
            return {"app": name, "open": True, "raised": True, "pids": pids}
        try:
            proc = _start(name)
        except OSError as exc:
            return {"app": name, "open": False, "error": str(exc)}
    return {"app": name, "open": True, "pid": proc.pid}


def focus_app(name: str) -> Dict[str, Any]:
    """Bring ``name`` to the front, starting it when it is not running."""
    return open_app(name)


def close_app(name: str) -> Dict[str, Any]:
    """Quit ``name`` (its own windows close; nothing is force-killed)."""
    if name not in APPS:
        return {"app": name, "open": False, "error": "Unknown app."}
    closer = _closers.get(name)
    if closer is not None:
        try:
            if closer():
                return {"app": name, "open": False, "closed": True}
        except Exception:  # noqa: BLE001 - fall through to the process path
            pass
    with _lock:
        pids = _app_pids(name)
    if not pids:
        return {"app": name, "open": False, "closed": False}
    for pid in pids:
        _terminate(pid)
    return {"app": name, "open": False, "closed": True, "pids": pids}


# ---------------------------------------------------------------------------
# The command mailbox (how a tool reaches a widget in another process)
# ---------------------------------------------------------------------------
def command_path(app: str) -> str:
    """Where the ``{app}.command.json`` mailbox lives for one app."""
    return os.path.join(_COMMAND_DIR, f"{app}.command.json")


def send_command(app: str, command: Dict[str, Any]) -> None:
    """Leave one command for ``app`` to pick up (atomic: write, then rename)."""
    os.makedirs(_COMMAND_DIR, exist_ok=True)
    path = command_path(app)
    fd, tmp = tempfile.mkstemp(dir=_COMMAND_DIR, prefix=f".{app}.cmd-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(command, fh)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def take_command(app: str) -> Optional[Dict[str, Any]]:
    """Read and remove ``app``'s pending command, or None when there is none."""
    path = command_path(app)
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    try:
        os.unlink(path)
    except OSError:
        pass
    return data if isinstance(data, dict) else None
