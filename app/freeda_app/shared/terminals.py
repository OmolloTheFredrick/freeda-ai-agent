"""Real shell terminals for the IDE: one PTY-backed login shell per tab.

``TerminalManager`` owns the shells. Output is decoded incrementally,
coalesced for a few milliseconds and handed to ``push(kind, payload)``;
``kind`` is ``"term_data"`` (``{id, data}``) or ``"term_exit"`` (``{id, code}``).
"""
from __future__ import annotations

import codecs
import fcntl
import itertools
import os
import pty
import select
import signal
import struct
import subprocess
import termios
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

Push = Callable[[str, dict[str, Any]], None]

_COALESCE_S = 0.016
_MAX_CHUNK = 64 * 1024


class _Term:
    def __init__(self, tid: str, proc: subprocess.Popen, fd: int, cwd: str, title: str):
        self.id = tid
        self.proc = proc
        self.fd = fd
        self.cwd = cwd
        self.title = title
        self.closed = False


class TerminalManager:
    def __init__(self, push: Push):
        self._push = push
        self._terms: dict[str, _Term] = {}
        self._lock = threading.Lock()
        self._seq = itertools.count(1)

    def create(self, cwd: Optional[str] = None, cols: int = 80, rows: int = 24,
               shell: Optional[str] = None, command: Optional[str] = None,
               env: Optional[dict[str, str]] = None) -> dict[str, Any]:
        cwd = str(Path(cwd).expanduser()) if cwd else str(Path.home())
        if not os.path.isdir(cwd):
            cwd = str(Path.home())
        shell = shell or os.environ.get("SHELL") or "/bin/zsh"
        master, slave = pty.openpty()
        self._set_size(master, cols, rows)
        env = dict(env if env is not None else os.environ)
        env.update(TERM="xterm-256color", COLORTERM="truecolor",
                   TERM_PROGRAM="FreedaIDE", PWD=cwd)
        env.pop("PYTHONSTARTUP", None)
        try:
            proc = subprocess.Popen(
                [shell, "-l", "-c", command] if command else [shell, "-l"], stdin=slave, stdout=slave, stderr=slave,
                cwd=cwd, env=env, start_new_session=True, close_fds=True,
                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
            )
        except Exception as exc:
            os.close(master)
            os.close(slave)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        os.close(slave)
        tid = f"term{next(self._seq)}"
        term = _Term(tid, proc, master, cwd,
                     command.split()[0] if command else os.path.basename(shell))
        with self._lock:
            self._terms[tid] = term
        threading.Thread(target=self._reader, args=(term,), daemon=True,
                         name=f"pty-{tid}").start()
        return {"ok": True, "id": tid, "title": term.title, "cwd": cwd,
                "pid": proc.pid}

    def write(self, tid: str, data: str) -> bool:
        term = self._terms.get(tid)
        if not term or term.closed:
            return False
        raw = (data or "").encode("utf-8", "replace")
        try:
            while raw:
                n = os.write(term.fd, raw)
                raw = raw[n:]
        except OSError:
            return False
        return True

    def resize(self, tid: str, cols: int, rows: int) -> bool:
        term = self._terms.get(tid)
        if not term or term.closed:
            return False
        self._set_size(term.fd, cols, rows)
        try:
            os.killpg(term.proc.pid, signal.SIGWINCH)
        except OSError:
            pass
        return True

    def kill(self, tid: str) -> bool:
        with self._lock:
            term = self._terms.pop(tid, None)
        if not term:
            return False
        self._close(term)
        return True

    def close_all(self) -> None:
        with self._lock:
            terms = list(self._terms.values())
            self._terms.clear()
        for term in terms:
            self._close(term)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"id": t.id, "title": t.title, "cwd": t.cwd} for t in self._terms.values()]

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _set_size(fd: int, cols: int, rows: int) -> None:
        cols = max(2, min(int(cols or 80), 1000))
        rows = max(1, min(int(rows or 24), 500))
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def _close(self, term: _Term) -> None:
        if term.closed:
            return
        term.closed = True
        try:
            os.killpg(term.proc.pid, signal.SIGHUP)
        except OSError:
            pass
        try:
            term.proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(term.proc.pid, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.close(term.fd)
        except OSError:
            pass

    def _reader(self, term: _Term) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        buf: list[str] = []
        size = 0
        last = time.monotonic()
        while not term.closed:
            try:
                ready, _, _ = select.select([term.fd], [], [], _COALESCE_S)
            except (OSError, ValueError):
                break
            if ready:
                try:
                    chunk = os.read(term.fd, _MAX_CHUNK)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                text = decoder.decode(chunk)
                if text:
                    buf.append(text)
                    size += len(text)
            now = time.monotonic()
            if buf and (not ready or size >= _MAX_CHUNK or now - last >= _COALESCE_S):
                self._emit("term_data", {"id": term.id, "data": "".join(buf)})
                buf, size, last = [], 0, now
        tail = decoder.decode(b"", final=True)
        if tail:
            buf.append(tail)
        if buf:
            self._emit("term_data", {"id": term.id, "data": "".join(buf)})
        code = term.proc.poll()
        if code is None:
            try:
                code = term.proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                code = None
        with self._lock:
            self._terms.pop(term.id, None)
        if not term.closed:
            term.closed = True
            try:
                os.close(term.fd)
            except OSError:
                pass
        self._emit("term_exit", {"id": term.id, "code": code})

    def _emit(self, kind: str, payload: dict[str, Any]) -> None:
        try:
            self._push(kind, payload)
        except Exception:
            pass
