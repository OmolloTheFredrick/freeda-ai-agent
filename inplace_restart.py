"""Restart a Freeda desktop app in place, keeping its PID.

The pywebview apps here are launched detached with ``start_new_session=True``
and record their PID (see ``freeda-cli``). The mobile bridge already shows how
to reload one without tearing it down: it re-executes itself with ``os.execv``
on SIGHUP, so the PID, the process group and every recorded file survive (see
``mobile_bridge`` and the "Restart in place" note in ``README``). This module
brings the same trick to the rest of the desktop surfaces:

* :func:`install` arms a SIGHUP handler before ``webview.start`` and re-executes
  the same interpreter with the same argv when the signal arrives.
* :func:`saved_geometry` / :func:`track` remember the window's place on screen,
  so the fresh window opens where the old one was.

The signal is caught reliably even while a Cocoa run loop owns the main thread:
``signal.set_wakeup_fd`` writes to a pipe from the C handler, and a daemon
thread — which the run loop never blocks — performs the restart. The CLI asks
for it by sending SIGHUP to the PID it recorded (``freeda restart <surface>``).
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

# Where the remembered window geometry lives. Like the run-state files, one
# small JSON per surface; ``FREEDA_INPLACE_DIR`` overrides it (tests).
def _state_dir() -> Path:
    return Path(os.environ.get("FREEDA_INPLACE_DIR") or (Path.home() / ".freeda"))


def _geo_path(name: str) -> Path:
    return _state_dir() / f"{name}-window.json"


# The surface's name (for the geometry file) and a callable that returns the
# live window rect ``(x, y, width, height)``, read just before the restart.
_name: Optional[str] = None
_geometry: Optional[Callable[[], Optional[Sequence[int]]]] = None
# Some surfaces (the media players) have two very different layouts — a full
# player and a compact mini bar — and the mode can change while they run. The
# callable reports the live mode so the geometry is remembered per mode and a
# restart in one mode can never restore the other mode's rectangle.
_mode: Optional[Callable[[], Optional[str]]] = None
_restarting = False

# True once the wakeup-fd path is armed (i.e. ``set_wakeup_fd`` succeeded on the
# main thread), so the restart is caught even while a GUI run loop owns the main
# thread. Exposed for tests.
USING_WAKEUP_FD = False


def saved_geometry(name: str) -> dict:
    """Window kwargs (``x``/``y``/``width``/``height``) from the last restart.

    Empty when there is nothing remembered yet, so callers can spread it over
    their defaults: ``webview.create_window(..., **inplace_restart.saved_geometry("radio"))``.
    """
    try:
        data = json.loads(_geo_path(name).read_text())
        rect = {k: int(data[k]) for k in ("x", "y", "width", "height")}
    except Exception:  # noqa: BLE001 - a missing/garbled file just means "no memory"
        return {}
    return rect


def track(geometry: Callable[[], Optional[Sequence[int]]]) -> None:
    """Register a callable returning the live window rect ``(x, y, w, h)``."""
    global _geometry
    _geometry = geometry


def _stem() -> str:
    """Geometry-file stem: the surface name, plus the live UI mode if any.

    ``install(..., mode=...)`` supplies a callable returning the current mode
    (``"full"``/``"mini"`` for the media players). Prefixing the file with it
    keeps the full and mini rectangles apart, so restarting a minimised player
    and then reopening it full cannot strand the window at the mini bar's size.
    Without a mode callable the stem is just the surface name, as before.
    """
    if _name is None or _mode is None:
        return _name or ""
    try:
        mode = _mode()
    except Exception:  # noqa: BLE001 - a bad mode must not block the restart
        return _name
    return f"{_name}-{mode}" if mode else _name


def _save_geometry() -> None:
    if _name is None or _geometry is None:
        return
    try:
        rect = _geometry()
        x, y, w, h = (int(v) for v in (rect or ()))
    except Exception:  # noqa: BLE001 - never let a bad rect block the restart
        return
    try:
        _state_dir().mkdir(parents=True, exist_ok=True)
        _geo_path(_stem()).write_text(json.dumps(
            {"x": x, "y": y, "width": w, "height": h}, indent=2))
    except OSError:
        pass


def _exec_self(entry: Path, argv: Sequence[str]) -> None:
    """Replace this process with a fresh copy, keeping the PID.

    ``sys.executable`` may be the branded app bundle's interpreter (see
    ``macos_app``), in which case this re-execs back into the same bundle.
    """
    os.execv(sys.executable, [sys.executable, str(entry), *argv])


def install(name: str, *, entry=None, argv=None,
            before_restart: Optional[Callable[[], None]] = None,
            mode: Optional[Callable[[], Optional[str]]] = None,
            delay: float = 0.15) -> None:
    """Arm the in-place restart for this process.

    ``entry`` defaults to ``sys.argv[0]`` (the app script) and ``argv`` to
    ``sys.argv[1:]``, so the fresh process runs exactly the same command. Call
    this from the main thread before ``webview.start``.

    ``before_restart`` runs just before the exec (e.g. to flush state).

    ``mode`` is an optional callable returning the surface's current UI mode
    (the media players use ``"full"``/``"mini"``). When given, the remembered
    geometry is keyed by mode — ``music-full-window.json`` versus
    ``music-mini-window.json`` — so a restart in one mode never restores the
    other mode's rectangle.
    """
    global _name, _mode
    _name = name
    _mode = mode

    sighup = getattr(signal, "SIGHUP", None)
    if sighup is None:            # pragma: no cover - Windows, not a target here
        return

    entry_path = Path(entry or (sys.argv[0] if sys.argv else "")).resolve()
    rest = list(sys.argv[1:] if argv is None else argv)

    def _restart() -> None:
        global _restarting
        if _restarting:
            return
        _restarting = True
        # Let the signal sender return and any in-flight UI event settle.
        time.sleep(max(0.0, delay))
        _save_geometry()
        if before_restart is not None:
            try:
                before_restart()
            except Exception:  # noqa: BLE001
                pass
        _exec_self(entry_path, rest)

    # A Python handler keeps SIGHUP from terminating the app; the wakeup fd does
    # the real work, so the handler itself is intentionally a no-op.
    signal.signal(sighup, lambda *_: None)

    read_fd = write_fd = None
    try:
        read_fd, write_fd = os.pipe()
        os.set_blocking(read_fd, True)
        os.set_blocking(write_fd, False)
        # Must run on the main thread (raises ValueError otherwise). The return
        # value is the *previous* wakeup fd (-1 when none), not a status.
        signal.set_wakeup_fd(write_fd)
    except (ValueError, OSError):
        # Not the main thread (or unsupported): fall back to a plain handler,
        # which still fires whenever the interpreter runs bytecode.
        for fd in (read_fd, write_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        signal.signal(sighup, lambda *_: _restart())
        return

    def _watch() -> None:
        while True:
            try:
                data = os.read(read_fd, 1)
            except OSError:
                return
            if data:
                _restart()

    global USING_WAKEUP_FD
    USING_WAKEUP_FD = True
    threading.Thread(target=_watch, name=f"freeda-{name}-restart",
                     daemon=True).start()


# A tiny CLI so a launcher can ask a surface to restart without knowing how to
# signal it: ``python inplace_restart.py <pid>`` sends SIGHUP.
def _main(argv: Sequence[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit():
        print("usage: python inplace_restart.py <pid>", file=sys.stderr)
        return 2
    sighup = getattr(signal, "SIGHUP", None)
    if sighup is None:
        return 1
    try:
        os.kill(int(argv[1]), sighup)
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
