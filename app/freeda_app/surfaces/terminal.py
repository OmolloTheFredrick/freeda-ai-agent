"""Freeda Terminal: a frameless glass terminal with a real shell and Freeda built in.

Run:  freeda wake terminal        (or: python terminal.py [folder])

Every command runs in its own pseudo-terminal under your shell ($SHELL, zsh/bash
fallback), so colours, progress bars and prompts (y/n, passwords, input()) work.
`cd` and `export` persist per tab. Full-screen programs (vim, top, less, ssh,
REPLs, `git commit` without -m …) open in an embedded xterm; prefix a command
with `!` to force that.

Ask Freeda:   ? <question>   ·   ask <question>       (recent output is context)
Backend:      use terminal|opencode
Freeda mode:  mode terminal|chat|plan|work|code   (this terminal only)
Keys: Ctrl+C interrupt · Ctrl+D EOF · Ctrl+L clear · Tab complete · Up/Down history
      Cmd+T new tab · Cmd+W close tab · Cmd+1…9 switch tab · Cmd+K clear
"""
from __future__ import annotations

import codecs
import fcntl
import glob
import json
import os
import pty
import queue
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Any, Optional

from freeda_app.shared import macos_app
from freeda_app.runtime import inplace_restart
from freeda_app.runtime import prompts
from freeda_app.paths import assets_dir, repo_root

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

STATE_DIR = Path.home() / ".freeda"
HISTORY_FILE = STATE_DIR / "terminal_history"
PREFS_FILE = STATE_DIR / "terminal.json"
HISTORY_KEEP = 1000
BACKENDS = ("terminal", "opencode")
# Terminal mode is the default brain: full shell tools, its own model chain.
# The old brain names still work and land on terminal mode.
BACKEND_ALIASES = {"terminal": "terminal", "freeda": "terminal",
                   "opencode": "opencode", "oc": "opencode",
                   "chat": "terminal", "base": "terminal",
                   "think": "terminal", "plan": "terminal", "code": "terminal"}
MODE_FILE = STATE_DIR / "terminal_mode.json"


def terminal_mode() -> str:
    """The terminal's own Freeda mode (never the Mac's shared mode)."""
    try:
        data = json.loads(MODE_FILE.read_text())
        mode = str(data.get("mode") or "").strip().lower()
    except (OSError, ValueError):
        mode = ""
    try:
        from freeda_app.runtime import context  # type: ignore

        valid = set(context.VISIBLE_MODES)
    except Exception:  # noqa: BLE001
        valid = {"terminal", "chat", "plan", "work", "code"}
    return mode if mode in valid else "terminal"


def set_terminal_mode(mode: str) -> str:
    """Persist the terminal's own mode; leaves the Mac's mode untouched."""
    from freeda_app.runtime import context  # type: ignore

    mode = str(mode or "").strip().lower()
    if mode not in context.VISIBLE_MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {context.VISIBLE_MODES}")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    MODE_FILE.write_text(json.dumps({"mode": mode}) + "\n")
    return mode
POSIX_SHELLS = {"zsh", "bash", "sh", "dash", "ksh"}
COALESCE_S = 0.016

DOCK_IDENTITY = macos_app.Identity(
    name="Freeda Terminal",
    bundle_id="ai.freeda.terminal",
    icons=("terminal-icon.png", "freeda-avatar.png"),
    script=__file__,
)

# Runs one command, then records its exit code, cwd and environment so the
# next command in the tab starts where this one left off.
WRAPPER = (
    'eval "$__FREEDA_CMD"\n'
    '__freeda_rc=$?\n'
    '{ printf \'%s\\0%s\\0\' "$__freeda_rc" "$PWD"; env -0; } > "$__FREEDA_STATE" 2>/dev/null\n'
    'exit $__freeda_rc\n'
)

TERMINAL_PROMPT = prompts.get("terminal")

_ENV_DROP = ("__FREEDA_CMD", "__FREEDA_STATE", "_", "SHLVL", "OLDPWD")

# The terminal app runs with a ``PYTHONPATH`` pointing at its own interpreter's
# site-packages (its launcher sets it). A different Python launched in the shell
# — e.g. the Python 3.14 ``office-connect`` — would then import those wheels and
# fail with a pydantic/pydantic_core mismatch. Strip the *inherited* value only,
# so a login shell may still set its own PYTHONPATH if the user wants one.
_ENV_INHERIT_DROP = ("PYTHONPATH", "PYTHONHOME")


def _shell() -> str:
    for cand in (os.environ.get("SHELL"), shutil.which("zsh"), shutil.which("bash"), "/bin/sh"):
        if cand and os.path.basename(cand) in POSIX_SHELLS and os.path.exists(cand):
            return cand
    return "/bin/sh"


def _parse_env(blob: bytes) -> dict[str, str]:
    env = {}
    for item in blob.split(b"\0"):
        key, sep, val = item.decode("utf-8", "replace").partition("=")
        if sep and key and key not in _ENV_DROP:
            env[key] = val
    return env


def _login_env(shell: str) -> dict[str, str]:
    """The environment a login shell would have (PATH from .zprofile, brew, nvm…)."""
    env = dict(os.environ)
    for key in _ENV_INHERIT_DROP:
        env.pop(key, None)
    try:
        out = subprocess.run([shell, "-l", "-c", "env -0"], capture_output=True, timeout=8,
                             stdin=subprocess.DEVNULL, env=env).stdout
        parsed = _parse_env(out)
        if parsed.get("PATH"):
            env.update(parsed)
    except Exception:  # noqa: BLE001
        pass
    for key in _ENV_DROP:
        env.pop(key, None)
    return env


def _branch(cwd: str) -> str:
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True, timeout=1.5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def _project_root(cwd: str) -> str:
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, timeout=1.5)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return cwd


def _set_size(fd: int, cols: int, rows: int) -> None:
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(rows, 2), max(cols, 10), 0, 0))
    except OSError:
        pass


class Pusher:
    """Batches Python -> page events into one evaluate_js call per frame."""

    def __init__(self) -> None:
        self.win = None
        self._q: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        threading.Thread(target=self._loop, daemon=True, name="term-push").start()

    def __call__(self, kind: str, payload: dict) -> None:
        self._q.put((kind, payload))

    def _loop(self) -> None:
        while True:
            batch = [self._q.get()]
            time.sleep(COALESCE_S)
            while True:
                try:
                    batch.append(self._q.get_nowait())
                except queue.Empty:
                    break
            if self.win is None:
                continue
            try:
                self.win.evaluate_js("window.tev&&tev(%s)" % json.dumps(batch, ensure_ascii=False))
            except Exception:  # noqa: BLE001
                pass


class Session:
    def __init__(self, cwd: str, env: dict[str, str]) -> None:
        self.cwd = cwd
        self.env = dict(env)
        self.proc: Optional[subprocess.Popen] = None
        self.fd: Optional[int] = None
        self.done = True
        self.rc = 0
        self.started = 0.0
        self.state = os.path.join(tempfile.gettempdir(), f"freeda-term-{uuid.uuid4().hex}")
        self.freeda = None  # ide.Api, created on first question
        self.lock = threading.Lock()


class Api:
    def __init__(self, cwd: Optional[str] = None) -> None:
        self.win = None
        self.push = Pusher()
        self.shell = _shell()
        self.home = str(Path.home())
        start = os.path.realpath(os.path.expanduser(cwd or self.home))
        self.start_cwd = start if os.path.isdir(start) else self.home
        self._env: Optional[dict[str, str]] = None
        self._env_lock = threading.Lock()
        self.sessions: dict[str, Session] = {}
        self._full = None  # terminals.TerminalManager for full-screen programs
        self._full_owner: dict[str, str] = {}
        threading.Thread(target=self._base_env, daemon=True).start()

    # ------------------------------------------------------------- setup
    def _base_env(self) -> dict[str, str]:
        with self._env_lock:
            if self._env is None:
                self._env = _login_env(self.shell)
            return self._env

    def boot(self) -> dict:
        prefs = self._prefs()
        return {"home": self.home, "shell": os.path.basename(self.shell),
                "backend": prefs.get("backend") if prefs.get("backend") in BACKENDS else "terminal",
                "mode": self._mode(), "history": self.history()}

    @staticmethod
    def _mode() -> str:
        return terminal_mode()

    # ------------------------------------------------------------- tabs
    def new_session(self, cwd: str = "") -> dict:
        sid = uuid.uuid4().hex[:8]
        start = cwd if cwd and os.path.isdir(cwd) else (
            next(reversed(self.sessions.values())).cwd if self.sessions else self.start_cwd)
        s = Session(start, self._base_env())
        if self.sessions:
            s.env = dict(next(reversed(self.sessions.values())).env)
        self.sessions[sid] = s
        return {"id": sid, "cwd": s.cwd, "shell": os.path.basename(self.shell), "branch": _branch(s.cwd)}

    def close_session(self, sid: str) -> None:
        s = self.sessions.pop(sid, None)
        if not s:
            return
        self._kill(s, signal.SIGKILL)
        if s.freeda is not None:
            s.freeda.chat_stop()
        for tid, owner in list(self._full_owner.items()):
            if owner == sid and self._full:
                self._full.kill(tid)
        try:
            os.unlink(s.state)
        except OSError:
            pass

    def info(self, sid: str) -> dict:
        s = self.sessions.get(sid)
        return {"cwd": s.cwd, "branch": _branch(s.cwd)} if s else {}

    # ------------------------------------------------------------- commands
    def start(self, sid: str, cmd: str, cols: int = 100, rows: int = 30) -> dict:
        s = self.sessions.get(sid)
        if not s:
            return {"error": "no such tab"}
        if not s.done:
            return {"error": "busy"}
        env = dict(s.env)
        env.update(TERM="xterm-256color", COLORTERM="truecolor", CLICOLOR="1",
                   CLICOLOR_FORCE="1", FORCE_COLOR="1", TERM_PROGRAM="FreedaTerminal",
                   PAGER="cat", GIT_PAGER="cat", MANPAGER="cat", PYTHONUNBUFFERED="1",
                   COLUMNS=str(cols), LINES=str(rows),
                   __FREEDA_CMD=cmd, __FREEDA_STATE=s.state)
        try:
            os.unlink(s.state)
        except OSError:
            pass
        master, slave = pty.openpty()
        _set_size(master, cols, rows)
        try:
            proc = subprocess.Popen(
                [self.shell, "-c", WRAPPER], cwd=s.cwd, env=env,
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True, close_fds=True,
                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        except Exception as exc:  # noqa: BLE001
            os.close(master)
            os.close(slave)
            return {"error": f"{type(exc).__name__}: {exc}"}
        os.close(slave)
        with s.lock:
            s.proc, s.fd, s.done, s.rc, s.started = proc, master, False, 0, time.monotonic()
        threading.Thread(target=self._pump, args=(sid, s, proc, master), daemon=True).start()
        return {"ok": True}

    def _pump(self, sid: str, s: Session, proc: subprocess.Popen, fd: int) -> None:
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        pending, last = "", time.monotonic()
        while True:
            try:
                ready, _, _ = select.select([fd], [], [], 0.05)
            except (OSError, ValueError):
                break
            if ready:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                pending += dec.decode(chunk)
            now = time.monotonic()
            if pending and (now - last >= COALESCE_S or len(pending) > 32768):
                self.push("out", {"id": sid, "data": pending})
                pending, last = "", now
        pending += dec.decode(b"", final=True)
        if pending:
            self.push("out", {"id": sid, "data": pending})
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        try:
            os.close(fd)
        except OSError:
            pass
        rc = proc.returncode if proc.returncode is not None else 0
        if rc < 0:
            rc = 128 - rc
        try:
            blob = Path(s.state).read_bytes()
            rc_s, cwd, rest = blob.split(b"\0", 2)
            rc = int(rc_s or rc)
            cwd = cwd.decode("utf-8", "replace")
            if os.path.isdir(cwd):
                s.cwd = cwd
            env = _parse_env(rest)
            if env.get("PATH"):
                s.env = env
        except (OSError, ValueError):
            pass
        with s.lock:
            s.rc, s.done, s.proc, s.fd = rc, True, None, None
        self.push("done", {"id": sid, "rc": rc, "cwd": s.cwd, "branch": _branch(s.cwd),
                           "ms": int((time.monotonic() - s.started) * 1000)})

    def send(self, sid: str, data: str) -> bool:
        s = self.sessions.get(sid)
        if not s or s.fd is None or s.done:
            return False
        try:
            os.write(s.fd, str(data).encode("utf-8"))
            return True
        except OSError:
            return False

    def interrupt(self, sid: str, hard: bool = False) -> None:
        s = self.sessions.get(sid)
        if not s or s.done:
            return
        if hard:
            self._kill(s, signal.SIGKILL)
        elif not self.send(sid, "\x03"):
            self._kill(s, signal.SIGINT)

    @staticmethod
    def _kill(s: Session, sig: int) -> None:
        proc = s.proc
        if proc and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), sig)
            except Exception:  # noqa: BLE001
                pass

    def resize(self, sid: str, cols: int, rows: int) -> None:
        s = self.sessions.get(sid)
        if s and s.fd is not None:
            _set_size(s.fd, int(cols), int(rows))
            if s.proc:
                try:
                    os.killpg(os.getpgid(s.proc.pid), signal.SIGWINCH)
                except Exception:  # noqa: BLE001
                    pass

    # ------------------------------------------------------------- full-screen programs
    def _fullmgr(self):
        if self._full is None:
            from freeda_app.shared.terminals import TerminalManager
            self._full = TerminalManager(self._full_event)
        return self._full

    def _full_event(self, kind: str, payload: dict) -> None:
        if kind == "term_exit":
            sid = self._full_owner.pop(payload.get("id", ""), "")
            if sid:
                payload = {**payload, "info": self.info(sid)}
        self.push(kind, payload)

    def full_start(self, sid: str, cmd: str, cols: int = 100, rows: int = 30) -> dict:
        s = self.sessions.get(sid)
        if not s:
            return {"ok": False, "error": "no such tab"}
        env = dict(s.env)
        env.pop("PAGER", None)
        r = self._fullmgr().create(cwd=s.cwd, cols=cols, rows=rows, shell=self.shell,
                                    command=cmd, env=env)
        if r.get("ok"):
            self._full_owner[r["id"]] = sid
        return r

    def full_write(self, tid: str, data: str) -> bool:
        return bool(self._full and self._full.write(tid, data))

    def full_resize(self, tid: str, cols: int, rows: int) -> bool:
        return bool(self._full and self._full.resize(tid, int(cols), int(rows)))

    def full_kill(self, tid: str) -> bool:
        return bool(self._full and self._full.kill(tid))

    # ------------------------------------------------------------- completion
    def complete(self, sid: str, line: str) -> list:
        s = self.sessions.get(sid)
        if not s:
            return []
        word = line.split(" ")[-1]
        first = " " not in line.strip() or line.strip() == word
        base = os.path.expanduser(word)
        pat = base if os.path.isabs(base) else os.path.join(s.cwd, base)
        out = []
        for p in sorted(glob.glob(glob.escape(pat) + "*"))[:200]:
            if os.path.basename(p).startswith(".") and not os.path.basename(base).startswith("."):
                continue
            shown = p if os.path.isabs(base) else os.path.relpath(p, s.cwd)
            if word.startswith("~"):
                shown = "~" + p[len(self.home):]
            if word.startswith("./") and not shown.startswith("./"):
                shown = "./" + shown
            out.append(shown.replace(" ", "\\ ") + ("/" if os.path.isdir(p) else ""))
        if first and word and os.sep not in word:
            seen = set()
            for d in s.env.get("PATH", os.environ.get("PATH", "")).split(os.pathsep):
                try:
                    for n in os.listdir(d):
                        if n.startswith(word) and n not in seen and os.access(os.path.join(d, n), os.X_OK):
                            seen.add(n)
                except OSError:
                    continue
            out = sorted(seen)[:60] + out
        return sorted(set(out))[:120]

    # ------------------------------------------------------------- history & prefs
    def history(self) -> list:
        try:
            lines = HISTORY_FILE.read_text("utf-8", "replace").splitlines()
        except OSError:
            return []
        return [ln for ln in lines if ln.strip()][-HISTORY_KEEP:]

    def add_history(self, cmd: str) -> None:
        cmd = str(cmd or "").replace("\n", " ").strip()
        if not cmd:
            return
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            with HISTORY_FILE.open("a", encoding="utf-8") as fh:
                fh.write(cmd + "\n")
            if HISTORY_FILE.stat().st_size > 400_000:
                HISTORY_FILE.write_text("\n".join(self.history()) + "\n", "utf-8")
        except OSError:
            pass

    def _prefs(self) -> dict:
        try:
            return json.loads(PREFS_FILE.read_text())
        except (OSError, ValueError):
            return {}

    def set_pref(self, key: str, value: Any) -> None:
        prefs = self._prefs()
        prefs[str(key)] = value
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            PREFS_FILE.write_text(json.dumps(prefs, indent=2))
        except OSError:
            pass

    def open_url(self, url: str) -> None:
        if str(url).startswith(("http://", "https://", "file://")):
            webbrowser.open(url)

    # ------------------------------------------------------------- Freeda
    def backends(self) -> dict:
        try:
            from freeda_app.surfaces import ide
            return ide.Api(root=self.start_cwd).chat_backends()
        except Exception as exc:  # noqa: BLE001
            return {"backends": [], "error": f"{type(exc).__name__}: {exc}"}

    def ask(self, sid: str, text: str, context: str = "", backend: str = "terminal") -> dict:
        s = self.sessions.get(sid)
        if not s:
            return {"ok": False, "error": "no such tab"}
        try:
            from freeda_app.surfaces import ide
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Freeda is unavailable: {type(exc).__name__}: {exc}"}
        root = _project_root(s.cwd)
        mode = terminal_mode()
        if s.freeda is None:
            s.freeda = ide.Api(root=root, push=lambda k, p, _sid=sid: self.push(
                "chat", {**p, "id": _sid}) if k == "chat" else None)
            s.freeda.system_prompt = TERMINAL_PROMPT
            s.freeda.usage_source = "terminal"
            s.freeda.usage_session = s.freeda.usage_session.replace("ide-", "terminal-", 1)
        elif os.path.realpath(root) != s.freeda.root:
            s.freeda.set_root(root)
        # The turn claims the terminal's own surface and mode, so tools, the
        # system note and switch_mode all agree with the footer.
        s.freeda.chat_modes = {mode}
        s.freeda.surface_face = "terminal"
        s.freeda.surface_read = terminal_mode
        s.freeda.surface_write = set_terminal_mode
        s.freeda.folder_owner = "Freeda on the terminal (OpenCode)"
        backend = BACKEND_ALIASES.get(str(backend), "terminal")
        r = s.freeda.chat(text, {"terminal": context[-6000:], "cwd": s.cwd}, backend)
        return {**r, "backend": backend, "mode": mode}

    def stop_ask(self, sid: str) -> None:
        s = self.sessions.get(sid)
        if s and s.freeda is not None:
            s.freeda.chat_stop()

    def set_mode(self, mode: str) -> dict:
        """Switch the terminal's own mode (the Mac's mode is untouched)."""
        try:
            return {"ok": True, "mode": set_terminal_mode(mode)}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------- window
    def shutdown(self) -> None:
        for sid in list(self.sessions):
            self.close_session(sid)
        if self._full:
            self._full.close_all()

    def minimize(self) -> None:
        if self.win:
            self.win.minimize()

    def close(self) -> None:
        self.shutdown()
        if self.win:
            self.win.destroy()


PAGE = (assets_dir() / "terminal.html").read_text(encoding="utf-8")


def main() -> None:
    DOCK_IDENTITY.adopt(sys.argv[1:])
    DOCK_IDENTITY.prepare()
    import webview

    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    cwd = args[0] if args else os.environ.get("FREEDA_TERMINAL_CWD") or os.getcwd()
    api = Api(cwd)
    page = PAGE.replace("</head>", f"<script>window.HOME={json.dumps(api.home)};</script></head>", 1)
    geo = {"width": 1100, "height": 700}
    geo.update(inplace_restart.saved_geometry("terminal"))
    window = webview.create_window(
        "Freeda Terminal", html=page, min_size=(640, 400),
        frameless=True, easy_drag=False, transparent=True, resizable=True, js_api=api,
        **geo)
    api.win = window
    api.push.win = window
    window.events.closed += api.shutdown
    # An in-place restart (SIGHUP from `freeda restart terminal`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install("terminal")
    try:
        webview.start(DOCK_IDENTITY.on_gui_ready, debug=bool(os.environ.get("FREEDA_TERMINAL_DEBUG")))
    except KeyboardInterrupt:
        pass
    finally:
        api.shutdown()


if __name__ == "__main__":
    main()
