"""Log routing for `freeda wake`.

The desktop app and the fallback inference backend each print a stream of
``[tag] ...`` diagnostics. `freeda wake` captures their output into a per-run
log file so the terminal stays clean, and — with ``--debug-mode`` — also streams
it live, each process grouped under a banner that names it. Separate processes
therefore never blur together, in the terminal or in the file.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import IO

LOG_DIR = Path.home() / ".freeda" / "logs"

_KEEP = 20      # per-run logs retained on disk
_WIDTH = 64     # banner width in the terminal
_TAIL = 40      # lines replayed when a process fails


def short_path(path: Path) -> str:
    """Render a path under $HOME with a leading ``~``."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _prune(directory: Path) -> None:
    """Keep only the most recent runs so the log directory cannot grow forever."""
    try:
        logs = sorted(directory.glob("wake-*.log"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for stale in logs[_KEEP:]:
        try:
            stale.unlink()
        except OSError:
            pass


class WakeLog:
    """Record child-process output in one readable log; echo it on demand.

    A "process section" is opened with :meth:`open_process` and closed with
    :meth:`close_process`; both write a divider to the log file, and in debug
    mode they also draw a banner around the echoed lines.
    """

    def __init__(self, debug: bool) -> None:
        self.debug = debug
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _prune(LOG_DIR)
        base = f"wake-{time.strftime('%Y%m%d-%H%M%S')}"
        self.path = LOG_DIR / f"{base}.log"
        # Timestamps have one-second resolution; two runs in the same second
        # must not share (and interleave into) one file.
        suffix = 1
        while self.path.exists():
            suffix += 1
            self.path = LOG_DIR / f"{base}-{suffix}.log"
        self._fh = self.path.open("a", encoding="utf-8", buffering=1)
        self._lock = threading.RLock()
        self._tail: deque[str] = deque(maxlen=_TAIL)
        self._fh.write(f"=== freeda · {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        self._fh.write(f"cmd: {' '.join(sys.argv)}\n")
        self._fh.write(f"host pid {os.getpid()}\n")

    # -- the CLI's own clean output -----------------------------------------
    def note(self, text: str = "") -> None:
        """A line from `freeda wake` itself: always shown, also logged."""
        print(text)
        self._log_line(text)

    def err(self, text: str) -> None:
        """An error from `freeda wake` itself: to stderr, also logged."""
        print(text, file=sys.stderr)
        self._log_line(text)

    def _log_line(self, text: str) -> None:
        with self._lock:
            self._fh.write(f"[freeda] {text}\n")

    # -- process sections ---------------------------------------------------
    @staticmethod
    def _title(label: str, pid: int | None) -> str:
        return label + (f" · pid {pid}" if pid else "")

    @staticmethod
    def _bar(opener: bool, title: str) -> str:
        head = f"┌── debug ── {title} " if opener else f"└── end {title} "
        return head + "─" * max(2, _WIDTH - len(head))

    def open_process(self, label: str, pid: int | None = None) -> None:
        """Start a section for a child process."""
        title = self._title(label, pid)
        with self._lock:
            self._fh.write(f"--- {title} ---\n")
            if self.debug:
                print(self._bar(True, title), flush=True)

    def close_process(self, label: str, pid: int | None = None) -> None:
        """End a child process section."""
        if not self.debug:
            return
        with self._lock:
            print(self._bar(False, self._title(label, pid)), flush=True)

    def line(self, label: str, text: str) -> None:
        """Record one line from a child, tagged with its process label."""
        entry = f"[{label}] {text}"
        with self._lock:
            self._fh.write(entry + "\n")
            self._tail.append(entry)
            if self.debug:
                print(f"│ {text}", flush=True)

    def tail_block(self, label: str, pid: int | None = None) -> None:
        """Replay the captured tail so a failure is debuggable without debug mode."""
        if self.debug or not self._tail:
            return
        title = self._title(label, pid) + " · last lines"
        with self._lock:
            print(self._bar(True, title) + "\n"
                  + "\n".join(f"│ {entry}" for entry in self._tail) + "\n"
                  + self._bar(False, title),
                  file=sys.stderr)

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:  # noqa: BLE001
            pass

    @property
    def has_output(self) -> bool:
        """True once any child has written a line."""
        return bool(self._tail)


def pump(pipe: IO[str], log: WakeLog, label: str) -> None:
    """Forward a child's output to the log until EOF. Run it in a thread."""
    with pipe:
        for raw in pipe:
            log.line(label, raw.rstrip("\r\n"))
