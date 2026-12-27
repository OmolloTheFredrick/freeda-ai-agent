"""Freeda's mini-app process management and orb wake/relayout helpers.

Extracted from ``freeda`` — the process-scanning, window-frontmost and
mini-app launch family. The suite patches these on the facade; every state
access and every intra-family call must route through ``_facade()``.
"""
from __future__ import annotations

import base64
import os
import threading
import re
import subprocess
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.freeda") or sys.modules.get("freeda")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.freeda", fromlist=["x"])


def _wake_mode() -> str:
    """Which windows to open, from the launch arguments.

    ``orb``       the big orb page only, with its full UI (the default).
    ``mini``      the launcher orb only.
    ``full``      both orbs (launcher + big).
    ``dashboard`` everything: both orbs, the clock/system/Jira/news/recent
                  widgets, and the workspace overlay.
    """
    args = {arg.lstrip("-") for arg in sys.argv[1:]}
    for mode in ("dashboard", "full", "mini"):
        if mode in args:
            return mode
    return "orb"


def _relayout_orb() -> None:
    """Re-fit the lone big orb to the current screen (assistant 'L')."""
    if _facade().orb_window is None:
        return
    x, y, w, h = _facade().compute_layout()["orb"]
    try:
        _facade().orb_window.resize(w, h)
        _facade().orb_window.move(x, y)
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _relayout_mini() -> None:
    """Re-fit the lone launcher orb to the current screen (assistant 'L')."""
    if _facade().mini_window is None:
        return
    try:
        if _facade().mini_orb.SPLIT and _facade().mini_surface_window is not None:
            # The orb's box is fixed; only the fan and prompt-box windows follow
            # the screen (`_place` refits both).
            x, y, w, h = _facade().mini_geometry(False)
            _facade().mini_window.resize(w, h)
            _facade().mini_window.move(x, y)
            _facade().mini_orb._place()
        else:
            x, y, w, h = _facade().mini_geometry(_facade().mini_orb.panel_open, _facade().mini_orb.radial_open)
            _facade().mini_window.resize(w, h)
            _facade().mini_window.move(x, y)
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _orb_pids() -> List[int]:
    """PIDs of a big orb on disk, from the same table the other markers use.

    ``freeda.py --mini`` is this launcher, not an orb, so it is never counted;
    any other ``freeda.py`` (the bare orb, ``--full``, ``--dashboard``) has a
    big orb in it.
    """
    want = os.path.join(_facade()._MINI_APP_ROOT, _facade()._ORB_SCRIPT)
    mine = os.getpid()
    found: List[int] = []
    for proc in _facade().psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            cmdline = [part for part in (proc.info.get("cmdline") or []) if part]
        except (_facade().psutil.Error, TypeError, ValueError):
            continue
        if pid == mine:
            continue
        if want not in {os.path.abspath(part) for part in cmdline}:
            continue
        if any(flag in cmdline for flag in _facade()._ORB_NOT_ORB_FLAGS):
            continue
        found.append(pid)
    return found


def _mini_app_pids_map() -> Dict[str, List[int]]:
    """PIDs of every fan app, from one pass over the process table.

    Apps are found by their command line rather than by remembered handles, so
    an app started from the CLI (or the Dock) is raised (and shown as open) by
    its icon too, instead of a second copy being opened on top of it. Apps that
    share a script are told apart by their own flag.
    """
    wants = {script: os.path.join(_facade()._MINI_APP_ROOT, script)
             for script in set(_facade().MINI_APP_SCRIPTS.values())}
    runs: List[Tuple[str, int, List[str]]] = []
    mine = os.getpid()
    for proc in _facade().psutil.process_iter(["pid", "cmdline"]):
        try:
            pid = int(proc.info["pid"])
            cmdline = [part for part in (proc.info.get("cmdline") or []) if part]
        except (_facade().psutil.Error, TypeError, ValueError):
            continue
        if pid == mine:
            continue
        # Compare absolute paths for the script, but keep the raw arguments:
        # abspath() would turn a flag like --movies into a path.
        paths = {os.path.abspath(part) for part in cmdline}
        for script, want in wants.items():
            if want in paths:
                runs.append((script, pid, cmdline))
                break
    found: Dict[str, List[int]] = {name: [] for name in _facade().MINI_APP_SCRIPTS}
    for name, script in _facade().MINI_APP_SCRIPTS.items():
        flags = _facade().MINI_APP_ARGS.get(name, [])
        # An app with no flag of its own must not claim a sibling's process:
        # the movie player is the video player started with --movies.
        siblings = [flag
                    for other, same in _facade().MINI_APP_SCRIPTS.items() if same == script and other != name
                    for flag in _facade().MINI_APP_ARGS.get(other, [])]
        for run_script, pid, cmdline in runs:
            if run_script != script:
                continue
            if flags:
                if all(flag in cmdline for flag in flags):
                    found[name].append(pid)
            elif not any(flag in cmdline for flag in siblings):
                found[name].append(pid)
    return found


def _mini_app_pids(app: str) -> List[int]:
    """PIDs of one fan app (a key of ``MINI_APP_SCRIPTS``)."""
    return _facade()._mini_app_pids_map().get(app, [])


def _frontmost_pid() -> int:
    """The PID of the app macOS has in front, or 0 when it cannot be read."""
    try:
        from AppKit import NSWorkspace  # type: ignore
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(app.processIdentifier()) if app is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def _owned_app_window(name: str) -> Any:
    """A window this process already has for ``name``, if any.

    On the dashboard the workspace, the media players and the big orb are
    windows here, so they count as open even though no separate process runs.
    """
    if name == "workspace":
        return _facade().workspace_window
    if name == _facade().ORB_APP:
        return _facade().orb_window
    if name in ("music", "video"):
        hub = _facade().media_player.HUB
        return hub.music if name == "music" else hub.video
    return None


def _window_in_front(win: Any) -> bool:
    """True when this process owns ``win`` and it is the key window."""
    try:
        from AppKit import NSApp  # type: ignore
        ns = _facade().mini_orb._ns_window(win)
        key = NSApp.keyWindow() if NSApp is not None else None
        return ns is not None and key is not None and bool(ns.isEqual_(key))
    except Exception:  # noqa: BLE001
        return False


def _app_state(win: Any, pids: List[int], front_pid: int) -> Dict[str, bool]:
    """One marker's ``open``/``front``, from a window here or pids on disk."""
    return {
        "open": win is not None or bool(pids),
        "front": _facade()._window_in_front(win) if win is not None
                 else bool(pids) and front_pid in pids,
    }


def mini_app_states() -> Dict[str, Dict[str, bool]]:
    """Open/front state for the markers, so the fan can show what is running.

    ``open`` is an app this process owns (the dashboard's workspace, media
    players and big orb) or a process of ours on disk; ``front`` is the one the
    user is actually looking at, which the marker shows by standing a little
    taller.
    """
    pids = _facade()._mini_app_pids_map()
    front_pid = _facade()._frontmost_pid()
    states: Dict[str, Dict[str, bool]] = {}
    for name, script in _facade().MINI_APP_SCRIPTS.items():
        states[name] = _facade()._app_state(_facade()._owned_app_window(name), pids.get(name, []), front_pid)
    # The Freeda marker: this process's own big orb (on the dashboard), else a
    # `freeda.py` on disk that is not another launcher (decision 0076).
    states[_facade().ORB_APP] = _facade()._app_state(_facade()._owned_app_window(_facade().ORB_APP), _facade()._orb_pids(), front_pid)
    return states


def _raise_mini_app(pids: List[int]) -> None:
    """Bring another process's windows to the front, the way ``open -a`` does.

    ``NSRunningApplication`` activation needs no accessibility permission, and
    the call belongs on the GUI thread, so it goes through the main queue when
    there is one.
    """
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


def _start_mini_app(name: str, script: str) -> subprocess.Popen:
    """Start one fan app, detached, logging to ~/.freeda/logs/<app>.log."""
    log_dir = os.path.join(os.path.expanduser("~"), ".freeda", "logs")
    os.makedirs(log_dir, exist_ok=True)
    env = os.environ.copy()
    extra = [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if os.path.isdir(p)]
    if extra:
        env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
    with open(os.path.join(log_dir, f"{name}.log"), "wb") as log:
        proc = subprocess.Popen(
            [sys.executable, os.path.join(_facade()._MINI_APP_ROOT, script), *_facade().MINI_APP_ARGS.get(name, [])],
            env=env, cwd=_facade()._MINI_APP_ROOT,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    # Reap it when it quits, so a closed app leaves no zombie behind.
    threading.Thread(target=proc.wait, daemon=True).start()
    print(f"[apps] opened {name} (pid {proc.pid})", flush=True)
    return proc


def _minimize_orb() -> None:
    """Minimize the large orb while leaving the launcher as the way back."""
    win = _facade().orb_window
    if win is None:
        return
    try:
        if _facade().mini_window is not None and _facade().WINDOW_MODE in ("full", "dashboard"):
            _facade().mini_orb.set_minimized("orb", True)
            win.hide()
        else:
            win.minimize()
    except Exception:  # noqa: BLE001
        pass


def _present_orb() -> None:
    """Show and raise this process's own big orb (the dashboard's)."""
    win = _facade().orb_window
    if win is None:
        return
    _facade().mini_orb.set_minimized("orb", False)
    try:
        win.show()
        _facade().mini_orb.raise_window(win, _facade().mini_orb.LEVEL_ORB)
    except Exception:  # noqa: BLE001
        pass


def open_mini_app(name: str) -> Dict[str, Any]:
    """Start the app behind a launcher fan icon, or raise it if it is already up.

    A click never starts a second copy: an app that is already running (or
    already a window here) is just brought to the front, so the icons behave
    like Dock tiles. Closing stays with the app's own window (its close button,
    or Cmd+W).
    """
    if name == "workspace" and _facade().workspace_window is not None:
        _facade()._present_workspace()
        return {"app": name, "open": True, "raised": True}
    if name in ("music", "video") and _facade().media_player.present(name):
        print(f"[apps] raised the dashboard's {name} player", flush=True)
        return {"app": name, "open": True, "raised": True}
    if name == _facade().ORB_APP:
        # The big orb, which is `freeda.py` itself: raise the one running (this
        # process's own on the dashboard, or a standalone one on disk), or start
        # a standalone orb when there is none.
        win = _facade()._owned_app_window(name)
        if win is not None:
            print("[apps] raised this window's big orb", flush=True)
            _facade()._present_orb()
            return {"app": name, "open": True, "raised": True}
        with _facade()._mini_apps_lock:
            pids = _facade()._orb_pids()
            if pids:
                print(f"[apps] raising the big orb (pid {pids[0]})", flush=True)
                _facade()._raise_mini_app(pids)
                return {"app": name, "open": True, "raised": True, "pids": pids}
            try:
                _facade()._start_mini_app(name, _facade()._ORB_SCRIPT)
            except OSError as exc:
                print(f"[apps] could not open the big orb: {exc}", flush=True)
                return {"app": name, "open": False, "error": str(exc)}
        return {"app": name, "open": True}
    script = _facade().MINI_APP_SCRIPTS.get(name)
    if script is None:
        return {"app": name, "open": False, "error": "Unknown app."}
    with _facade()._mini_apps_lock:
        pids = _facade()._mini_app_pids(name)
        if pids:
            print(f"[apps] raising {name} (pid {pids[0]})", flush=True)
            _facade()._raise_mini_app(pids)
            return {"app": name, "open": True, "raised": True, "pids": pids}
        try:
            _facade()._start_mini_app(name, script)
        except OSError as exc:
            print(f"[apps] could not open {name}: {exc}", flush=True)
            return {"app": name, "open": False, "error": str(exc)}
    return {"app": name, "open": True}


def _mini_split_enabled() -> bool:
    """Whether the launcher runs as several windows (the default).

    The multi-window launcher is the default (decisions 0075 and 0078). Set
    ``FREEDA_MINI_SPLIT=0`` (or ``false``/``off``/``no``) to fall back to the
    single window.
    """
    value = os.environ.get("FREEDA_MINI_SPLIT")
    if value is None:
        return True
    return value.strip().lower() not in ("0", "false", "off", "no")


def _launcher_face_uri() -> str:
    """The launcher's Dock icon as a data URI, for the fan's Freeda marker.

    The same icon files the Dock identity uses, so the two cannot drift apart
    (decision 0076). Downscaled for the 32 px marker: the committed avatar is
    ~100 KB, which has no business inside the page text.
    """
    identity = _facade().FREEDA_IDENTITY
    icon_path = getattr(identity, "icon_path", None)
    path = None
    if callable(icon_path):
        try:
            found = icon_path()
            path = str(found) if found is not None else None
        except Exception:  # noqa: BLE001 - a missing icon must not break the fan
            path = None
    if path is None:
        roots = [_facade()._MINI_APP_ROOT]
        try:
            from freeda_app.paths import assets_dir, repo_root
            roots.extend([str(assets_dir()), str(repo_root())])
        except Exception:  # noqa: BLE001 - path helper is absent only in partial imports
            pass
        path = next((os.path.join(root, name)
                     for name in identity.icons
                     for root in roots
                     if os.path.isfile(os.path.join(root, name))), None)
    if path is None:
        return ""
    converted = False
    try:
        from PIL import Image  # type: ignore
        import io

        with Image.open(path) as image:
            small = image.convert("RGBA")
            small.thumbnail((128, 128))
            buffer = io.BytesIO()
            small.save(buffer, format="PNG", optimize=True)
        data = buffer.getvalue()
        converted = True
    except Exception:  # noqa: BLE001 - a missing Pillow must not break the fan
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return ""
    mime = "image/png" if converted or not str(path).lower().endswith((".jpg", ".jpeg")) else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

