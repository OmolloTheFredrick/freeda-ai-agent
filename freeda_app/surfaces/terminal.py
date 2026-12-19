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


PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Freeda Terminal</title>
<style>
:root{--h:214;--text:#eaf1ff;--dim:#8ea0c4;--faint:#55658a;--acc:#8ab4ff;--ah:hsl(var(--h),100%,78%);--line:rgba(90,140,230,.2);--hi:rgba(120,180,255,.5);--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:transparent;color:var(--text);font:12.5px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;overflow:hidden}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
::-webkit-scrollbar{width:5px}::-webkit-scrollbar-thumb{background:#2a3146;border-radius:3px}
#win{position:absolute;inset:0;display:grid;grid-template-rows:40px minmax(0,1fr) 24px;border-radius:18px;overflow:hidden;background:radial-gradient(120% 90% at 15% 0%,rgba(16,28,60,.8),rgba(5,9,20,.84) 62%);border:1px solid rgba(80,130,220,.3);box-shadow:0 0 30px rgba(30,90,200,.2),inset 0 0 0 1px rgba(255,255,255,.02);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
header{display:flex;align-items:center;border-bottom:1px solid var(--line);padding:0 8px 0 10px;gap:2px}
#tabs{display:flex;gap:2px;min-width:0;overflow:hidden}
.tab{display:flex;align-items:center;gap:8px;padding:5px 12px;border-radius:9px;color:var(--dim);font-size:12px;white-space:nowrap;max-width:190px}
.tab span.t{overflow:hidden;text-overflow:ellipsis}.tab:hover{color:var(--text)}
.tab.on{color:var(--text);background:rgba(138,180,255,.1);box-shadow:inset 0 0 0 1px rgba(138,180,255,.3)}
.tab .d{width:6px;height:6px;border-radius:50%;background:var(--faint);flex:none}.tab.run .d{background:#c3b8ff;box-shadow:0 0 8px #c3b8ff}.tab.ask .d{background:#7fe0d0;box-shadow:0 0 8px #7fe0d0}.tab.on:not(.run):not(.ask) .d{background:var(--ah)}
.tab .x{color:var(--faint);font-size:10px;visibility:hidden}.tab:hover .x{visibility:visible}.tab .x:hover{color:var(--text)}
#add{width:26px;height:26px;border-radius:50%;color:var(--dim);font-size:15px}#add:hover{color:var(--text);background:rgba(138,180,255,.12)}
#drag{flex:1;align-self:stretch;min-width:30px}
#oc{width:30px;height:30px}
.wb{width:24px;height:24px;border-radius:50%;color:var(--faint);font-size:11px;margin-left:2px}.wb:hover{color:#fff;background:rgba(138,180,255,.18)}#cl:hover{background:rgba(248,113,113,.35)}
#views{position:relative;min-height:0}
.view{position:absolute;inset:0;display:none;overflow:auto;padding:14px 18px 18px;font:12.5px/1.6 var(--mono);-webkit-user-select:text;user-select:text;cursor:text}
.view.on{display:block}
.ln{white-space:pre-wrap;word-break:break-word}
.pr{color:var(--acc)}.pr b{font-weight:400;color:var(--ah)}.pr i{font-style:normal;color:var(--dim)}.pr em{font-style:normal;color:#c3b8ff}
.cmd{color:#fff}
.o{white-space:pre-wrap;word-break:break-word;color:#cfdcff;margin:2px 0 6px}
.o>div{min-height:1.6em}
.o a{color:#9fd3ff;text-decoration:underline;text-decoration-color:rgba(159,211,255,.4)}
.meta{display:flex;align-items:center;gap:10px;margin:0 0 10px;font:10.5px -apple-system,sans-serif;color:var(--faint)}
.rc{color:#fca5a5;font-size:11px}
.fx{display:inline-block;padding:2px 11px;border-radius:999px;border:1px solid rgba(138,180,255,.35);color:var(--acc);font:11px -apple-system,sans-serif}.fx:hover{background:rgba(138,180,255,.15)}
.fa{margin:4px 0 12px;padding:8px 14px;border-left:2px solid var(--ah);background:rgba(138,180,255,.06);border-radius:0 10px 10px 0;font:12.5px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Text",sans-serif;white-space:normal;-webkit-user-select:text;user-select:text}
.fa .w{display:flex;gap:8px;align-items:center;font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--ah);margin-bottom:3px}.fa .w span{letter-spacing:0;text-transform:none;color:var(--faint)}
.fa code{font-family:var(--mono);font-size:11.5px;background:rgba(0,0,0,.35);border:1px solid var(--line);border-radius:5px;padding:0 5px;color:#9fd3ff}
.fa pre{position:relative;margin:6px 0;padding:8px 10px;background:rgba(0,0,0,.4);border:1px solid var(--line);border-radius:8px;overflow:auto;font:11.5px/1.5 var(--mono);color:#dbe6ff;white-space:pre}
.fa pre code{background:none;border:0;padding:0;color:inherit}
.fa .cb{display:flex;gap:4px;justify-content:flex-end;margin:-2px 0 6px}.fa .cb button{font:10.5px -apple-system,sans-serif;padding:1px 9px;border-radius:999px;border:1px solid var(--line);color:var(--dim)}.fa .cb button:hover{color:var(--text);border-color:var(--hi)}.fa .cb button.go{color:var(--acc);border-color:rgba(138,180,255,.4)}
.fa h1,.fa h2,.fa h3,.fa h4{font-size:13px;margin:8px 0 4px}.fa p{margin:4px 0}.fa ul,.fa ol{margin:4px 0;padding-left:20px}.fa a{color:#9fd3ff}
.fa.err{border-color:#f87171}.fa .er{color:#fca5a5;font-size:11.5px;margin-top:4px}.fa .nt{color:#e8d29a;font-size:11px}
.fa details{margin:2px 0 4px;color:var(--faint);font-size:11.5px}.fa details summary{cursor:pointer}.fa details div{white-space:pre-wrap;padding:4px 0 0 12px;border-left:1px solid var(--line);margin-top:3px}
.fa .tl{display:inline-flex;gap:6px;align-items:center;margin:2px 6px 2px 0;padding:1px 9px;border-radius:999px;background:rgba(0,0,0,.3);border:1px solid var(--line);font:10.5px var(--mono);color:var(--dim)}.fa .tl.run{color:#c3b8ff}.fa .tl.bad{color:#fca5a5}
.fa .dots::after{content:'';animation:dots 1.2s steps(4) infinite}@keyframes dots{0%{content:''}25%{content:'.'}50%{content:'..'}75%{content:'...'}}
.row{display:flex;align-items:center;gap:8px}.row .pr{white-space:nowrap}
.in{flex:1;min-width:0;background:none;border:0;outline:0;color:#fff;font:inherit;caret-color:var(--ah);padding:0}
.view.busy .row .pr{color:#c3b8ff}
.view.ask .row{display:none}
.hint{color:var(--faint)}.k{color:var(--acc)}
.full{position:absolute;inset:0;display:none;background:rgba(5,9,20,.96);padding:8px 6px 6px 12px;z-index:5}.full.on{display:block}
.full .xt{position:absolute;inset:8px 6px 26px 12px}.full .fb{position:absolute;left:12px;right:10px;bottom:4px;display:flex;justify-content:space-between;font:10.5px -apple-system,sans-serif;color:var(--faint)}
.full .fb button{color:var(--dim)}.full .fb button:hover{color:#fca5a5}
#meas{position:absolute;visibility:hidden;font:12.5px/1.6 var(--mono);white-space:pre}
footer{display:flex;align-items:center;gap:16px;padding:0 14px;border-top:1px solid var(--line);font-size:10.5px;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden}
footer .sp{flex:1}footer i{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ah);box-shadow:0 0 8px var(--ah);margin-right:6px}
footer button{font-size:10.5px;color:var(--dim)}footer button:hover{color:var(--text)}
</style></head>
<body>
<div id="win">
  <header><div id="tabs"></div><button id="add" title="New tab (Cmd+T)">＋</button><div id="drag" class="pywebview-drag-region"></div><canvas id="oc" width="60" height="60"></canvas><button id="mn" class="wb" title="Minimize">–</button><button id="cl" class="wb" title="Close">✕</button></header>
  <div id="views"></div>
  <footer><span id="fcwd">~</span><span id="fbr"></span><span id="frc"></span><span class="sp"></span><button id="fbk" title="Who answers ? questions (use terminal|opencode)">Freeda · Terminal</button><button id="fmode" title="Freeda's mode">mode</button><span id="fsh">zsh</span><span><i></i><span id="fst">ready</span></span></footer>
</div>
<span id="meas">MMMMMMMMMM</span>
<script>
const $=id=>document.getElementById(id),TAU=Math.PI*2;
const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
const escA=s=>esc(s).replace(/"/g,'&quot;');
const api=()=>window.pywebview&&window.pywebview.api?window.pywebview.api:null;
let tabs=[],cur=null,mode='',started=false,ostate='idle',shell='zsh',backend='opencode',gHist=[];
const BK={terminal:'Freeda · Terminal',opencode:'OpenCode'};
const BKA={terminal:'terminal',freeda:'terminal',opencode:'opencode',oc:'opencode',chat:'terminal',base:'terminal',think:'terminal',plan:'terminal',code:'terminal'};
const short=c=>{c=c||'~';const h=window.HOME;return h&&(c===h||c.startsWith(h+'/'))?'~'+c.slice(h.length):c};

/* ---------- screen: a small VT renderer for one command's output ---------- */
const PAL=['#5d6f94','#f4a3b0','#8fd9c4','#e8d29a','#7aa2ff','#c3b8ff','#9fd3ff','#cfdcff','#7c8db3','#ffb8c4','#a6ecd8','#f3e2b0','#9db8ff','#d6cdff','#b7e2ff','#ffffff'];
function c256(n){if(n<16)return PAL[n];if(n>=232){const v=8+(n-232)*10;return 'rgb('+v+','+v+','+v+')'}n-=16;const L=[0,95,135,175,215,255];return 'rgb('+L[Math.floor(n/36)]+','+L[Math.floor(n/6)%6]+','+L[n%6]+')'}
const MAXL=4000,URL_RE=/(https?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]])/g;
class Screen{
 constructor(el,rows){this.el=el;this.L=[];this.D=[];this.r=0;this.c=0;this.rows=rows||30;this.sg={};this.css='';this.carry='';this.dirty=new Set();this.raf=0;this.line(0)}
 line(r){while(this.L.length<=r){this.L.push({t:[],s:[]});const d=document.createElement('div');this.el.appendChild(d);this.D.push(d)}return this.L[r]}
 put(ch){const l=this.line(this.r);while(l.t.length<this.c){l.t.push(' ');l.s.push('')}l.t[this.c]=ch;l.s[this.c]=this.css;this.c++;this.dirty.add(this.r)}
 erase(l,a,b){for(let i=a;i<Math.min(b,l.t.length);i++){l.t[i]=' ';l.s[i]=''}if(b>=l.t.length){l.t.length=Math.min(a,l.t.length);l.s.length=l.t.length}}
 sgr(p){const ps=p===''?[0]:p.split(/[;:]/).map(x=>+x||0),g=this.sg;
  for(let i=0;i<ps.length;i++){const n=ps[i];
   if(n===0)this.sg={};else if(n===1)g.b=1;else if(n===2)g.d=1;else if(n===3)g.i=1;else if(n===4)g.u=1;else if(n===7)g.v=1;else if(n===9)g.x=1;
   else if(n===22){g.b=0;g.d=0}else if(n===23)g.i=0;else if(n===24)g.u=0;else if(n===27)g.v=0;else if(n===29)g.x=0;
   else if(n>=30&&n<=37)g.f=PAL[n-30];else if(n>=90&&n<=97)g.f=PAL[n-82];else if(n===39)g.f='';
   else if(n>=40&&n<=47)g.k=PAL[n-40];else if(n>=100&&n<=107)g.k=PAL[n-92];else if(n===49)g.k='';
   else if(n===38||n===48){let col='';if(ps[i+1]===5){col=c256(ps[i+2]&255);i+=2}else if(ps[i+1]===2){col='rgb('+(ps[i+2]|0)+','+(ps[i+3]|0)+','+(ps[i+4]|0)+')';i+=4}if(n===38)g.f=col;else g.k=col}
   if(n===0)break}
  const s=this.sg;let f=s.f||'',k=s.k||'';if(s.v){const t=f||'#cfdcff';f=k||'#0b1222';k=t}
  this.css=(f?'color:'+f+';':'')+(k?'background:'+k+';':'')+(s.b?'font-weight:600;':'')+(s.d?'opacity:.6;':'')+(s.i?'font-style:italic;':'')+(s.u||s.x?'text-decoration:'+(s.u?'underline ':'')+(s.x?'line-through':'')+';':'')}
 csi(p,f){const priv=p[0]==='?';if(priv||p[0]==='>'||p[0]==='=')return;const a=p.split(';').map(x=>parseInt(x,10)),n=a[0]>0?a[0]:1;let l;
  switch(f){case 'm':return this.sgr(p);
   case 'K':l=this.line(this.r);if(!a[0])this.erase(l,this.c,1e9);else if(a[0]===1)this.erase(l,0,this.c+1);else this.erase(l,0,1e9);this.dirty.add(this.r);return;
   case 'A':this.r=Math.max(Math.max(0,this.L.length-this.rows),this.r-n);return;
   case 'B':case 'E':this.r+=n;this.line(this.r);if(f==='E')this.c=0;return;
   case 'F':this.r=Math.max(0,this.r-n);this.c=0;return;
   case 'C':this.c+=n;return;case 'D':this.c=Math.max(0,this.c-n);return;
   case 'G':this.c=n-1;return;
   case 'H':case 'f':{const base=Math.max(0,this.L.length-this.rows);this.r=base+(n-1);this.c=(a[1]>0?a[1]:1)-1;this.line(this.r);return}
   case 'J':if(a[0]===2||a[0]===3){this.clear();return}if(!a[0]){l=this.line(this.r);this.erase(l,this.c,1e9);this.dirty.add(this.r);for(let i=this.r+1;i<this.L.length;i++){this.L[i]={t:[],s:[]};this.dirty.add(i)}}return;
   case 'P':l=this.line(this.r);l.t.splice(this.c,n);l.s.splice(this.c,n);this.dirty.add(this.r);return;
   case 'X':l=this.line(this.r);this.erase(l,this.c,this.c+n);this.dirty.add(this.r);return;
   case '@':l=this.line(this.r);if(this.c<l.t.length){l.t.splice(this.c,0,...' '.repeat(n));l.s.splice(this.c,0,...Array(n).fill(''))}this.dirty.add(this.r);return}}
 clear(){this.el.innerHTML='';this.L=[];this.D=[];this.r=0;this.c=0;this.dirty.clear();this.line(0)}
 write(data){let s=this.carry+data;this.carry='';const N=s.length;let i=0;
  while(i<N){const ch=s[i],cc=s.charCodeAt(i);
   if(cc===27){const nx=s[i+1];if(nx===undefined){this.carry=s.slice(i);break}
    if(nx==='['){let j=i+2;while(j<N){const q=s.charCodeAt(j);if(q>=0x40&&q<=0x7e)break;j++}if(j>=N){this.carry=s.slice(i);break}this.csi(s.slice(i+2,j),s[j]);i=j+1;continue}
    if(nx===']'||nx==='P'||nx==='_'||nx==='^'){let j=i+2,end=-1;while(j<N){if(s.charCodeAt(j)===7){end=j+1;break}if(s.charCodeAt(j)===27&&s[j+1]==='\\'){end=j+2;break}j++}if(end<0){if(N-i<8192)this.carry=s.slice(i);break}i=end;continue}
    if(nx==='('||nx===')'||nx==='#'){i+=3;continue}
    if(nx==='M'){this.r=Math.max(0,this.r-1)}i+=2;continue}
   if(cc<32||cc===127){if(cc===13)this.c=0;else if(cc===10){this.r++;this.c=0;this.line(this.r)}else if(cc===8)this.c=Math.max(0,this.c-1);else if(cc===9){const to=(Math.floor(this.c/8)+1)*8;while(this.c<to)this.put(' ')}i++;continue}
   this.put(ch);i++}
  this.trim();this.sched()}
 trim(){const over=this.L.length-MAXL;if(over>0){this.L.splice(0,over);this.D.splice(0,over).forEach(d=>d.remove());this.r=Math.max(0,this.r-over);const nd=new Set();this.dirty.forEach(x=>{if(x>=over)nd.add(x-over)});this.dirty=nd}}
 sched(){if(!this.raf)this.raf=requestAnimationFrame(()=>{this.raf=0;this.paint()})}
 paint(){this.dirty.forEach(r=>{const l=this.L[r],d=this.D[r];if(!l||!d)return;let h='',run='',st=null;
   const flush=()=>{if(!run)return;let x=esc(run);if(x.indexOf('http')>=0)x=x.replace(URL_RE,'<a href="$1">$1</a>');h+=st?'<span style="'+st+'">'+x+'</span>':x;run=''};
   for(let i=0;i<l.t.length;i++){if(l.s[i]!==st){flush();st=l.s[i]}run+=l.t[i]}flush();d.innerHTML=h});this.dirty.clear();if(this.onpaint)this.onpaint()}
 text(){return this.L.map(l=>l.t.join('').replace(/\s+$/,'')).join('\n').replace(/\n+$/,'')}
 last(){for(let i=this.L.length-1;i>=0;i--){const t=this.L[i].t.join('');if(t.trim())return t}return ''}
}

/* ---------- markdown for Freeda's answers ---------- */
const SHELL_LANG=/^(bash|sh|zsh|shell|console|terminal|fish)?$/i;
function inl(s){return esc(s).replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/(^|[^*])\*([^*\s][^*]*)\*/g,'$1<i>$2</i>').replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2">$1</a>')}
function mdRender(src){const out=[],lines=String(src).split('\n');let i=0,list=null;
 const close=()=>{if(list){out.push('</'+list+'>');list=null}};
 while(i<lines.length){const l=lines[i];const f=l.match(/^\s*```\s*([\w+-]*)/);
  if(f){close();const lang=f[1]||'';const body=[];i++;while(i<lines.length&&!/^\s*```/.test(lines[i]))body.push(lines[i++]);i++;
   const code=body.join('\n');out.push('<pre><code>'+esc(code)+'</code></pre>');
   if(SHELL_LANG.test(lang)&&code.trim())out.push('<div class="cb" data-code="'+escA(code)+'"><button class="go" data-a="run">▶ Run</button><button data-a="ins">Insert</button><button data-a="cp">Copy</button></div>');
   else if(code.trim())out.push('<div class="cb" data-code="'+escA(code)+'"><button data-a="cp">Copy</button></div>');continue}
  const h=l.match(/^(#{1,4})\s+(.*)/);if(h){close();out.push('<h'+h[1].length+'>'+inl(h[2])+'</h'+h[1].length+'>');i++;continue}
  const ul=l.match(/^\s*[-*+]\s+(.*)/),ol=l.match(/^\s*\d+[.)]\s+(.*)/);
  if(ul||ol){const k=ul?'ul':'ol';if(list!==k){close();out.push('<'+k+'>');list=k}out.push('<li>'+inl((ul||ol)[1])+'</li>');i++;continue}
  close();if(l.trim())out.push('<p>'+inl(l)+'</p>');i++}
 close();return out.join('')}

/* ---------- tabs ---------- */
function mk(info){const v=document.createElement('div');v.className='view';
 const t={id:info.id,cwd:info.cwd,branch:info.branch||'',view:v,hi:-1,draft:'',run:false,asking:false,rc:0,title:short(info.cwd).split('/').pop()||'~',recent:'',scr:null,cmd:'',full:null,stick:true};
 v.innerHTML='<div class="out"></div><div class="row"><span class="pr"></span><input class="in" spellcheck="false" autocomplete="off" autocapitalize="off"></div><div class="full"><div class="xt"></div><div class="fb"><span class="fn"></span><button>✕ end</button></div></div>';
 t.out=v.querySelector('.out');t.pr=v.querySelector('.pr');t.in=v.querySelector('.in');t.fullEl=v.querySelector('.full');
 t.fullEl.querySelector('button').onclick=()=>{const a=api();if(a&&t.full&&t.full.tid)a.full_kill(t.full.tid);else endFull(t,-1)};
 v.addEventListener('click',e=>{const a=e.target.closest('a[href]');if(a){e.preventDefault();const p=api();if(p)p.open_url(a.getAttribute('href'));return}
  const b=e.target.closest('.cb button');if(b)return codeAct(t,b);if(!getSelection().toString()&&!t.full)t.in.focus()});
 v.addEventListener('scroll',()=>{t.stick=v.scrollTop+v.clientHeight>=v.scrollHeight-24});
 t.in.addEventListener('keydown',e=>keys(t,e));$('views').appendChild(v);tabs.push(t);prompt(t);return t}
function promptHTML(t){return '<b>❯</b> <i>'+esc(short(t.cwd))+'</i>'+(t.branch?' <em>⎇ '+esc(t.branch)+'</em>':'')}
function prompt(t){if(t.run){t.pr.innerHTML='<b>›</b>';t.in.placeholder='input to '+t.cmd.split(/\s+/)[0]+' · Enter sends · Ctrl+C stops'}else{t.pr.innerHTML=promptHTML(t);t.in.placeholder='';t.in.type='text'}}
function newTab(){const a=api();const go=i=>{const t=mk(i);select(t.id);if(tabs.length===1)banner(t)};
 if(a)a.new_session(cur?cur.cwd:'').then(i=>{shell=i.shell||shell;$('fsh').textContent=shell;go(i)});else go({id:'t'+Date.now(),cwd:'~',branch:''})}
function select(id){cur=tabs.find(t=>t.id===id)||cur;tabs.forEach(t=>t.view.classList.toggle('on',t===cur));renderTabs();status();focusCur()}
function focusCur(){if(!cur)return;if(cur.full&&cur.full.xt)cur.full.xt.focus();else cur.in.focus()}
function closeTab(id){const t=tabs.find(x=>x.id===id);if(!t)return;const a=api();if(a)a.close_session(id);if(t.full&&t.full.xt)t.full.xt.dispose();t.view.remove();tabs=tabs.filter(x=>x!==t);
 if(!tabs.length){cur=null;return newTab()}if(cur===t)select(tabs[tabs.length-1].id);else renderTabs()}
function renderTabs(){$('tabs').innerHTML=tabs.map(t=>'<button class="tab'+(t===cur?' on':'')+(t.run||t.full?' run':'')+(t.asking?' ask':'')+'" data-i="'+t.id+'" title="'+escA(t.cwd)+'"><i class="d"></i><span class="t">'+esc(t.title)+'</span><span class="x" data-x="'+t.id+'">✕</span></button>').join('');
 $('tabs').querySelectorAll('.tab').forEach(b=>b.onclick=e=>e.target.dataset.x?closeTab(e.target.dataset.x):select(b.dataset.i))}
function status(){if(!cur)return;$('fcwd').textContent=short(cur.cwd);$('fbr').textContent=cur.branch?'⎇ '+cur.branch:'';
 $('frc').textContent=cur.rc?'exit '+cur.rc:'';$('frc').style.color='#fca5a5';
 $('fst').textContent=cur.full?'full-screen':cur.run?'running…':cur.asking?'Freeda is answering…':'ready';$('fmode').textContent=mode?mode+' mode':'mode';$('fbk').textContent='? → '+(BK[backend]||backend);
 ostate=tabs.some(t=>t.asking)?'think':tabs.some(t=>t.run||t.full)?'busy':'idle'}

/* ---------- output helpers ---------- */
function line(t,html,cls){const d=document.createElement('div');d.className=cls||'ln';d.innerHTML=html;t.out.appendChild(d);scroll(t);return d}
function scroll(t,force){if(force||t.stick)t.view.scrollTop=t.view.scrollHeight}
function echo(t,cmd){line(t,promptHTML(t)+' <span class="cmd">'+esc(cmd)+'</span>','ln pr')}
function banner(t){line(t,'<span class="pr"><b>Freeda</b></span> <span class="hint">terminal · '+esc(shell)+'</span>');
 line(t,'<span class="hint">Your real shell. Ask Freeda with <span class="k">? your question</span>; type <span class="k">help</span> for more. Failed commands get an “Explain” button.</span>');line(t,'&nbsp;')}
function helpText(t){line(t,['<span class="k">? &lt;q&gt;</span> · <span class="k">ask &lt;q&gt;</span>   ask Freeda (recent output is context; Ctrl+C stops)',
 '<span class="k">use terminal|opencode</span>   who answers (now: '+esc(BK[backend])+')',
 '<span class="k">mode terminal|chat|plan|work|code</span>   this terminal’s mode (the Mac keeps its own)',
 '<span class="k">!&lt;cmd&gt;</span>   run in a full-screen terminal (vim, top, ssh, REPLs open there automatically)',
 '<span class="k">clear</span> · <span class="k">history</span> · <span class="k">help</span>   everything else runs in your shell; cd/export persist per tab',
 '<span class="hint">Ctrl+C interrupt · Ctrl+D end input · Ctrl+L clear · Tab complete · ↑↓ history · Cmd+T/W tabs · Cmd+1…9 switch</span>'].join('<br>'))}
function remember(t,s){t.recent=(t.recent+'\n'+s).slice(-8000)}
function cellSize(){const m=$('meas');return {w:m.getBoundingClientRect().width/10||7.5,h:m.getBoundingClientRect().height||20}}
function geom(t){const cs=cellSize(),v=t.view;return {cols:Math.max(20,Math.floor((v.clientWidth-40)/cs.w)),rows:Math.max(8,Math.floor((v.clientHeight-30)/cs.h))}}

/* ---------- run ---------- */
const FULL_RE=/^(sudo\s+)?(vim?|nvim|nano|pico|emacs|top|htop|btop|less|more|man|ssh|mosh|tmux|screen|watch|lazygit|tig|fzf|mc|ranger|nnn|k9s|ncdu|iftop|vimdiff)\b/;
const REPL_RE=/^(python3?|ipython|node|deno|bun\s+repl|sqlite3(\s+\S+)?|psql|mysql|redis-cli|mongosh|bash|zsh|sh|fish|irb|ghci|lua|R|julia|opencode|claude|ollama\s+run\s+\S+)\s*$/;
function wantsFull(c){if(FULL_RE.test(c)||REPL_RE.test(c))return true;
 if(/^git\s+(rebase\s+(-i|--interactive)|add\s+(-p|--patch|-i|--interactive))\b/.test(c))return true;
 if(/^git\s+commit\b/.test(c))return !/\s(-[a-zA-Z]*[mFC]|--message|--file|--no-edit|--fixup|--reuse-message)/.test(c);
 return false}
function runCmd(t,raw){const cmd=raw.trim();if(!cmd)return;
 const m=cmd.match(/^(?:\?|ask)(?:\s+([\s\S]+))?$/i);
 if(cmd==='clear'||cmd==='cls'){t.out.innerHTML='';return}
 echo(t,cmd);
 if(cmd==='help')return helpText(t);
 if(cmd==='history'){const h=gHist.slice(-40);return line(t,'<span class="hint">'+h.map((x,i)=>String(gHist.length-h.length+i+1).padStart(5)+'  '+esc(x)).join('<br>')+'</span>')}
 if(/^use(\s|$)/.test(cmd)){const v=BKA[(cmd.split(/\s+/)[1]||'').toLowerCase()];if(!v)return line(t,'<span class="hint">usage: use terminal|opencode   (now: '+esc(BK[backend])+')</span>');
  backend=v;const a=api();if(a)a.set_pref('backend',v);status();return line(t,'<span class="hint">? questions now go to '+esc(BK[v])+'</span>')}
 if(/^mode(\s|$)/.test(cmd)){const v=cmd.split(/\s+/)[1];if(!['terminal','chat','plan','work','research','review','voice','guest','code'].includes(v))return line(t,'<span class="hint">usage: mode terminal|chat|plan|work|research|review|voice|guest|code   (now: '+esc(mode||'unknown')+')</span>');
  const a=api();if(!a){mode=v;status();return}a.set_mode(v).then(r=>{if(r.error)return line(t,'<span class="rc">'+esc(r.error)+'</span>');mode=r.mode||v;status();line(t,'<span class="hint">Freeda is now in '+esc(mode)+' mode</span>')});return}
 if(m){if(!m[1])return line(t,'<span class="hint">usage: ? your question</span>');return askFreeda(t,m[1])}
 const a=api();if(!a){line(t,'<div class="o">demo: no shell attached ('+esc(cmd)+')</div>');return}
 if(cmd[0]==='!'&&cmd.length>1)return startFull(t,cmd.slice(1).trim());
 if(wantsFull(cmd))return startFull(t,cmd);
 const el=document.createElement('div');el.className='o';t.out.appendChild(el);const g=geom(t);
 t.scr=new Screen(el,g.rows);t.scr.onpaint=()=>{scroll(t);pwCheck(t)};t.cmd=cmd;t.run=true;t.rc=0;t.stick=true;t.title=cmd.split(/\s+/)[0];t.view.classList.add('busy');
 prompt(t);renderTabs();status();scroll(t,true);
 a.start(t.id,cmd,g.cols,g.rows).then(r=>{if(r&&r.error)fin(t,{rc:127,cwd:t.cwd,err:r.error})}).catch(e=>fin(t,{rc:1,cwd:t.cwd,err:String(e)}))}
function pwCheck(t){if(!t.run||!t.scr)return;const pw=/(pass(word|phrase)?|passcode|pin|token)[^:\n]*:\s*$/i.test(t.scr.last());const want=pw?'password':'text';if(t.in.type!==want){t.in.type=want}}
function fin(t,p){const scr=t.scr,el=scr?scr.el:null;if(p.err&&scr)scr.write('\x1b[31m'+p.err+'\x1b[0m');if(scr)scr.paint();
 const text=scr?scr.text():'';if(el&&!text.trim())el.remove();
 remember(t,'$ '+t.cmd+'\n'+text.slice(-4000));
 t.run=false;t.scr=null;t.rc=p.rc||0;if(p.cwd)t.cwd=p.cwd;if(p.branch!==undefined)t.branch=p.branch||'';t.title=short(t.cwd).split('/').pop()||'~';t.view.classList.remove('busy');
 if(t.rc||(p.ms||0)>3000){const meta=document.createElement('div');meta.className='meta';
  if(t.rc)meta.innerHTML='<span class="rc">exit '+t.rc+'</span>';if((p.ms||0)>3000)meta.innerHTML+='<span>'+(p.ms/1000).toFixed(1)+'s</span>';
  if(t.rc&&t.rc!==130){const b=document.createElement('button');b.className='fx';b.textContent='✦ Explain this error';const cmd=t.cmd;
   b.onclick=()=>{b.remove();askFreeda(t,'Why did `'+cmd+'` fail (exit '+p.rc+') and how do I fix it?')};meta.appendChild(b)}
  t.out.appendChild(meta)}
 prompt(t);renderTabs();status();scroll(t);if(t===cur)t.in.focus()}

/* ---------- full-screen programs (xterm) ---------- */
let xtP=null;
function loadXterm(){if(window.Terminal&&window.FitAddon)return Promise.resolve();if(xtP)return xtP;
 const add=(tag,attrs)=>new Promise((ok,no)=>{const e=document.createElement(tag);Object.assign(e,attrs);e.onload=ok;e.onerror=()=>no(new Error('could not load '+(attrs.src||attrs.href)));document.head.appendChild(e)});
 const B='https://cdn.jsdelivr.net/npm/';
 xtP=Promise.all([add('link',{rel:'stylesheet',href:B+'@xterm/xterm@5.5.0/css/xterm.css'}),add('script',{src:B+'@xterm/xterm@5.5.0/lib/xterm.js'})]).then(()=>add('script',{src:B+'@xterm/addon-fit@0.10.0/lib/addon-fit.js'})).catch(e=>{xtP=null;throw e});return xtP}
function startFull(t,cmd){const a=api();t.full={tid:null,xt:null,cmd};t.cmd=cmd;t.title=cmd.split(/\s+/)[0];renderTabs();status();
 loadXterm().then(()=>{if(!t.full)return;t.fullEl.classList.add('on');t.fullEl.querySelector('.fn').textContent=cmd+' · runs until it exits';
  const xt=new Terminal({fontFamily:'"SF Mono",ui-monospace,Menlo,monospace',fontSize:12.5,cursorBlink:true,allowProposedApi:true,scrollback:5000,macOptionIsMeta:true,
   theme:{background:'#05091400',foreground:'#dbe6ff',cursor:'#8ab4ff',selectionBackground:'rgba(138,180,255,.3)',black:PAL[0],red:PAL[1],green:PAL[2],yellow:PAL[3],blue:PAL[4],magenta:PAL[5],cyan:PAL[6],white:PAL[7],brightBlack:PAL[8],brightRed:PAL[9],brightGreen:PAL[10],brightYellow:PAL[11],brightBlue:PAL[12],brightMagenta:PAL[13],brightCyan:PAL[14],brightWhite:PAL[15]}});
  const fit=new FitAddon.FitAddon();xt.loadAddon(fit);const host=t.fullEl.querySelector('.xt');host.innerHTML='';xt.open(host);fit.fit();t.full.xt=xt;t.full.fit=fit;t.full.buf=[];
  xt.onData(d=>{if(t.full&&t.full.tid)a.full_write(t.full.tid,d)});
  xt.onResize(s=>{if(t.full&&t.full.tid)a.full_resize(t.full.tid,s.cols,s.rows)});
  return a.full_start(t.id,cmd,xt.cols,xt.rows).then(r=>{if(!r||!r.ok){endFull(t,-1,(r&&r.error)||'could not start');return}t.full.tid=r.id;(t.full.buf||[]).forEach(d=>xt.write(d));t.full.buf=null;xt.focus()})})
 .catch(e=>{line(t,'<span class="hint">full-screen terminal unavailable ('+esc(e.message||e)+'); running inline instead</span>');t.full=null;status();
  const el=document.createElement('div');el.className='o';t.out.appendChild(el);const g=geom(t);t.scr=new Screen(el,g.rows);t.scr.onpaint=()=>{scroll(t);pwCheck(t)};t.run=true;t.view.classList.add('busy');prompt(t);renderTabs();
  a.start(t.id,cmd,g.cols,g.rows).then(r=>{if(r&&r.error)fin(t,{rc:127,cwd:t.cwd,err:r.error})})})}
function endFull(t,code,err,info){const f=t.full;if(!f)return;t.full=null;let tail='';
 if(f.xt){const b=f.xt.buffer.active;const L=[];for(let i=Math.max(0,b.length-40);i<b.length;i++){const l=b.getLine(i);if(l)L.push(l.translateToString(true))}tail=L.join('\n').replace(/\n+$/,'');f.xt.dispose()}
 t.fullEl.classList.remove('on');t.fullEl.querySelector('.xt').innerHTML='';
 remember(t,'$ '+f.cmd+'\n'+tail.slice(-3000));
 t.rc=code>0?code:0;if(info){t.branch=info.branch||t.branch;if(info.cwd)t.cwd=info.cwd}
 line(t,'<span class="hint">'+(err?esc(err):esc(f.cmd.split(/\s+/)[0])+' exited'+(code>0?' with code '+code:''))+'</span>');
 t.title=short(t.cwd).split('/').pop()||'~';prompt(t);renderTabs();status();if(t===cur)t.in.focus()}
window.addEventListener('resize',()=>{clearTimeout(window._rz);window._rz=setTimeout(()=>{const a=api();tabs.forEach(t=>{if(t.full&&t.full.fit)try{t.full.fit.fit()}catch(e){}
 if(t.run&&a){const g=geom(t);a.resize(t.id,g.cols,g.rows);if(t.scr)t.scr.rows=g.rows}})},120)});

/* ---------- Freeda ---------- */
function askFreeda(t,q){const a=api();
 const d=line(t,'<div class="w">Freeda <span>'+esc(BK[backend]||backend)+'</span></div><div class="bd"></div><span class="hint dots">thinking</span>','fa');
 const ans={el:d,bd:d.querySelector('.bd'),dots:d.querySelector('.dots'),text:'',rs:null,seg:null,segs:[],tools:{},turn:null,raf:0};
 t.ans=ans;t.asking=true;t.view.classList.add('ask');t.stick=true;renderTabs();status();scroll(t,true);
 if(!a){setTimeout(()=>{chatEv(t,{type:'text',text:'Demo reply: run `freeda wake terminal` for real answers.\n```bash\necho hello\n```'});chatEv(t,{type:'done'})},600);return}
 a.ask(t.id,q,t.recent,backend).then(r=>{if(!r||!r.ok){chatEv(t,{type:'error',error:(r&&r.error)||'Freeda did not answer'});chatEv(t,{type:'done'})}else if(t.ans===ans)ans.turn=r.turn})
  .catch(e=>{chatEv(t,{type:'error',error:String(e)});chatEv(t,{type:'done'})})}
function segNode(ans){if(!ans.seg){ans.seg={el:document.createElement('div'),text:''};ans.bd.appendChild(ans.seg.el);ans.rs=null}return ans.seg}
function paintSeg(ans){ans.raf=0;if(ans.seg)ans.seg.el.innerHTML=mdRender(ans.seg.text);const t=tabs.find(x=>x.ans===ans);if(t)scroll(t)}
function chatEv(t,p){const ans=t.ans;if(!ans)return;if(p.turn!=null&&ans.turn!=null&&p.turn!==ans.turn)return;
 if(p.type==='start'){const w=ans.el.querySelector('.w span');if(w&&p.model)w.textContent=(BK[p.backend]||p.backend||'')+' · '+p.model}
 else if(p.type==='brain_model'||p.type==='brain_switch'){const w=ans.el.querySelector('.w span');if(w&&p.label)w.textContent=(BK[backend]||backend)+' · '+p.label}
 else if(p.type==='text'){segNode(ans).text+=p.text||'';ans.text+=p.text||'';ans.dots.textContent='';if(!ans.raf)ans.raf=requestAnimationFrame(()=>paintSeg(ans))}
 else if(p.type==='reasoning'){if(!p.text)return;if(!ans.rs){ans.rs=document.createElement('details');ans.rs.innerHTML='<summary>Thinking…</summary><div></div>';ans.bd.appendChild(ans.rs);ans.seg=null}ans.rs.lastChild.textContent+=p.text}
 else if(p.type==='tool_start'){const c=document.createElement('span');c.className='tl run';c.textContent='⚙ '+p.name;if(p.args)c.title=typeof p.args==='string'?p.args:JSON.stringify(p.args).slice(0,600);ans.bd.appendChild(c);ans.tools[p.id||p.name]=c;ans.seg=null;ans.rs=null}
 else if(p.type==='tool_end'){const c=ans.tools[p.id||p.name];if(c){c.classList.remove('run');if(p.error)c.classList.add('bad');c.textContent=(p.error?'✕ ':'✓ ')+p.name;if(p.result)c.title=String(p.result).slice(0,600)}}
 else if(p.type==='notice'){const n=document.createElement('div');n.className='nt';n.textContent='↻ '+(p.label||p.detail||p.error||'');ans.bd.appendChild(n);ans.seg=null}
 else if(p.type==='error'){const n=document.createElement('div');n.className='er';n.textContent=p.stopped?'stopped':p.error;ans.bd.appendChild(n);if(!p.stopped&&!ans.text)ans.el.classList.add('err');ans.seg=null}
 else if(p.type==='done'){if(ans.raf){cancelAnimationFrame(ans.raf);paintSeg(ans)}ans.dots.remove();t.ans=null;t.asking=false;t.view.classList.remove('ask');
  if(ans.text)remember(t,'Freeda: '+ans.text.slice(-2000));renderTabs();status();if(t===cur)t.in.focus()}
 scroll(t)}
function codeAct(t,b){const code=b.parentElement.dataset.code||'',act=b.dataset.a;
 if(act==='cp'){navigator.clipboard&&navigator.clipboard.writeText(code).then(()=>{b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1200)},()=>{});return}
 const cmds=code.split('\n').map(s=>s.replace(/^\s*[$❯]\s+/,'')).filter(s=>s.trim()&&!/^\s*#/.test(s));
 if(act==='ins'){t.in.value=cmds.join(' && ');t.in.focus();return}
 if(act==='run'){if(t.run||t.full||t.asking)return;const c=cmds.length>1?cmds.join('\n'):cmds[0];if(!c)return;addHist(c.replace(/\n/g,' && '));runCmd(t,c)}}

/* ---------- events from Python ---------- */
window.tev=function(batch){for(const [k,p] of batch){
 if(k==='out'){const t=tabs.find(x=>x.id===p.id);if(t&&t.scr)t.scr.write(p.data)}
 else if(k==='done'){const t=tabs.find(x=>x.id===p.id);if(t&&t.run)fin(t,p)}
 else if(k==='chat'){const t=tabs.find(x=>x.id===p.id);if(t)chatEv(t,p)}
 else if(k==='term_data'){const t=tabs.find(x=>x.full&&x.full.tid===p.id);if(t){if(t.full.xt)t.full.xt.write(p.data)}else{const w=tabs.find(x=>x.full&&!x.full.tid&&x.full.buf);if(w)w.full.buf.push(p.data)}}
 else if(k==='term_exit'){const t=tabs.find(x=>x.full&&x.full.tid===p.id);if(t)endFull(t,p.code,null,p.info)}}};

/* ---------- keys ---------- */
function addHist(c){if(gHist[gHist.length-1]!==c)gHist.push(c);const a=api();if(a)a.add_history(c)}
function keys(t,e){const i=t.in,a=api();
 if(t.run){
  if(e.key==='Enter'){e.preventDefault();if(a)a.send(t.id,i.value+'\r');i.value='';return}
  if(e.ctrlKey&&!e.metaKey){const k=e.key.toLowerCase();
   if(k==='c'){e.preventDefault();if(a)a.interrupt(t.id,e.shiftKey);return}
   if(k==='d'){e.preventDefault();if(a)a.send(t.id,(i.value||'')+'\x04');i.value='';return}
   if(k==='z'||k==='\\'){e.preventDefault();if(a)a.send(t.id,k==='z'?'\x1a':'\x1c');return}}
  if(!i.value){const map={ArrowUp:'\x1b[A',ArrowDown:'\x1b[B',ArrowRight:'\x1b[C',ArrowLeft:'\x1b[D',Tab:'\t',Escape:'\x1b',Backspace:'\x7f'};
   if(map[e.key]&&!e.metaKey){e.preventDefault();if(a)a.send(t.id,map[e.key]);return}
   if(e.key.length===1&&!e.metaKey&&!e.ctrlKey&&/^[yYnNqQ ]$/.test(e.key)&&/[\[(]\s*[yY](es)?\s*\/\s*[nN]/.test(t.scr?t.scr.last():'')){e.preventDefault();if(a)a.send(t.id,e.key);return}}
  return}
 if(e.key==='Enter'){e.preventDefault();const c=i.value;i.value='';t.hi=-1;if(!c.trim()){echo(t,'');return}addHist(c.trim());runCmd(t,c)}
 else if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();if(!gHist.length)return;const pre=t.hi<0?i.value:t.draft;if(t.hi<0)t.draft=i.value;
  let j=t.hi<0?gHist.length:t.hi;const up=e.key==='ArrowUp';
  for(j+=up?-1:1;j>=0&&j<gHist.length;j+=up?-1:1)if(gHist[j].startsWith(pre)&&gHist[j]!==i.value)break;
  if(j<0)return;if(j>=gHist.length){t.hi=-1;i.value=t.draft;return}t.hi=j;i.value=gHist[j];setTimeout(()=>i.setSelectionRange(i.value.length,i.value.length))}
 else if(e.key==='Tab'){e.preventDefault();if(!a)return;a.complete(t.id,i.value).then(c=>{if(!c||!c.length)return;const w=i.value.split(' ').pop(),pre=i.value.slice(0,i.value.length-w.length);
  if(c.length===1)i.value=pre+c[0]+(c[0].endsWith('/')?'':' ');else{let p=c[0];c.forEach(x=>{while(!x.startsWith(p))p=p.slice(0,-1)});if(p.length>w.length)i.value=pre+p;else line(t,'<span class="hint">'+c.slice(0,80).map(esc).join('   ')+(c.length>80?'   …':'')+'</span>')}})}
 else if(e.ctrlKey&&!e.metaKey&&e.key==='c'){e.preventDefault();if(t.asking){if(a)a.stop_ask(t.id)}else{echo(t,i.value+'^C');i.value=''}}
 else if(e.ctrlKey&&!e.metaKey&&e.key==='l'){e.preventDefault();t.out.innerHTML=''}
 else if(e.ctrlKey&&!e.metaKey&&e.key==='u'){e.preventDefault();i.value=''}}
document.addEventListener('keydown',e=>{const a=api();
 if(cur&&cur.asking&&e.ctrlKey&&e.key==='c'){e.preventDefault();if(a)a.stop_ask(cur.id);return}
 if(cur&&cur.run&&e.target!==cur.in&&e.ctrlKey&&e.key==='c'&&!getSelection().toString()){e.preventDefault();if(a)a.interrupt(cur.id);return}
 if(e.metaKey&&!e.ctrlKey&&!e.altKey){const k=e.key.toLowerCase();
  if(k==='t'){e.preventDefault();newTab()}else if(k==='w'){e.preventDefault();if(cur)closeTab(cur.id)}
  else if(k==='k'){e.preventDefault();if(cur&&!cur.full)cur.out.innerHTML=''}
  else if(/^[1-9]$/.test(k)){e.preventDefault();const t=tabs[Math.min(+k,tabs.length)-1];if(t)select(t.id)}
  else if(k==='['||k===']'){e.preventDefault();if(cur&&e.shiftKey){const i=tabs.indexOf(cur);const t=tabs[(i+(k===']'?1:-1)+tabs.length)%tabs.length];select(t.id)}}}
 else if(cur&&!cur.full&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&e.key.length===1&&document.activeElement!==cur.in&&!getSelection().toString())cur.in.focus()},true);
$('add').onclick=newTab;$('cl').onclick=()=>{const a=api();if(a)a.close()};$('mn').onclick=()=>{const a=api();if(a)a.minimize()};
$('fbk').onclick=()=>{const order=['terminal','opencode'];backend=order[(order.indexOf(backend)+1)%order.length];const a=api();if(a)a.set_pref('backend',backend);status()};
$('fmode').onclick=()=>{if(cur){cur.in.value='mode ';cur.in.focus()}};

/* ---------- orb: idle blue, running purple, Freeda thinking teal ---------- */
const HUE={idle:214,busy:268,think:172};let hue=214,rot=0;const oc=$('oc').getContext('2d'),PT=[];
for(let i=0;i<90;i++){const y=1-2*i/89,r=Math.sqrt(1-y*y),a=i*2.39996;PT.push([Math.cos(a)*r,y,Math.sin(a)*r])}
function orb(){const s=30,R=11.5,h=hue.toFixed(0);hue+=(HUE[ostate]-hue)*.06;rot+=ostate==='idle'?.008:.035;document.documentElement.style.setProperty('--h',h);
 oc.setTransform(2,0,0,2,0,0);oc.clearRect(0,0,s,s);let g=oc.createRadialGradient(15,15,0,15,15,R);g.addColorStop(0,'rgba(4,10,28,.7)');g.addColorStop(.85,'hsla('+h+',100%,42%,.3)');g.addColorStop(1,'hsla('+h+',100%,58%,.5)');oc.fillStyle=g;oc.beginPath();oc.arc(15,15,R,0,TAU);oc.fill();
 oc.globalCompositeOperation='lighter';const c=Math.cos(rot),n=Math.sin(rot);PT.forEach(p=>{const x=p[0]*c+p[2]*n,z=-p[0]*n+p[2]*c;oc.fillStyle='hsla('+h+',95%,72%,'+(.15+.85*(z+1)/2)+')';oc.beginPath();oc.arc(15+x*R,15+p[1]*R,.5,0,TAU);oc.fill()});
 oc.lineWidth=1;oc.strokeStyle='hsla('+h+',100%,72%,.9)';oc.beginPath();oc.arc(15,15,R,0,TAU);oc.stroke();oc.globalCompositeOperation='source-over';requestAnimationFrame(orb)}
requestAnimationFrame(orb);

function start(){if(started)return;started=true;const a=api();
 if(!a)return newTab();
 a.boot().then(b=>{window.HOME=b.home||window.HOME;shell=b.shell||shell;backend=b.backend||backend;mode=b.mode||'';gHist=b.history||[];$('fsh').textContent=shell;newTab()}).catch(()=>newTab())}
window.addEventListener('pywebviewready',start);setTimeout(()=>{if(window.pywebview&&window.pywebview.api)start();else if(!window.pywebview)start()},600);
</script></body></html>
"""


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
