"""Freeda Code: a frameless, glass IDE that lives beside the rest of Freeda's widgets.

Run:  python ide.py            (edits the current folder)
      FREEDA_PROJECT="/path/to/project" python ide.py

The same page is embedded by the workspace (``workspace.py``) as an overlay;
it then talks to ``WorkspaceApi.ide_call`` instead of its own window bridge.

Keys: Cmd/Ctrl+K palette · S save · R run · B files · G git · J panel · L Freeda panel ·
      Ctrl+` new terminal
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
import types
from typing import Any, Callable, Optional

import webview

from freeda_app.runtime import prompts
from freeda_app.paths import assets_dir, repo_root

try:  # shared git helpers; without them the git panel hides itself and the tree stays plain
    from freeda_app.shared import gitkit

    _GitMixin = gitkit.GitApiMixin
except Exception as _gk_exc:  # noqa: BLE001 - the IDE must still open
    gitkit = None  # type: ignore[assignment]
    print(f"[ide] git panel unavailable: {_gk_exc}", flush=True)

    class _GitMixin:  # type: ignore[no-redef]
        pass

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".idea", ".vscode", "dist", "build"}
EXTS = {".py", ".md", ".yaml", ".yml", ".json", ".html", ".js", ".ts", ".tsx", ".jsx", ".txt",
        ".toml", ".css", ".sh", ".cfg", ".ini", ".sql", ".rs", ".go"}
MAX_BYTES = 400_000
MAX_CONTEXT_CHARS = 16_000
HISTORY_MESSAGES = 16

SYSTEM_PROMPT = prompts.get("code.ide")

Push = Callable[[str, dict], None]


def _opencode_model() -> str:
    """The model OpenCode runs by default (opencode.json), or '' for its own default."""
    override = os.environ.get("FREEDA_IDE_OPENCODE_MODEL")
    if override:
        return override
    try:
        from freeda_app.runtime import brains

        with open(brains._opencode_path(), encoding="utf-8") as fh:
            return str(json.load(fh).get("model") or "")
    except Exception:
        return ""


class Api(_GitMixin):
    def __init__(self, root: Optional[str] = None, push: Optional[Push] = None) -> None:
        self.root = os.path.realpath(root or os.environ.get("FREEDA_PROJECT") or os.getcwd())
        self.win = None
        self._push = push
        self._terms = None
        self._lock = threading.Lock()
        self._turn = 0
        self._stop = False
        self._cancel: Optional[Callable[[], None]] = None
        self._history: dict[str, list[dict[str, str]]] = {}
        self._oc_session = ""
        self.system_prompt = SYSTEM_PROMPT
        # Usage ledger identity: one conversation per window (the terminal
        # re-tags its own instances).
        self.usage_source = "ide"
        self.usage_session = f"ide-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
        # Terminal mode: the terminal sets these so its turns run with the
        # terminal's tools/brain and claim the terminal's surface.
        self.chat_modes: Optional[set[str]] = None
        self.surface_face = ""
        self.surface_read: Optional[Callable[[], str]] = None
        self.surface_write: Optional[Callable[[str], None]] = None
        self.folder_owner = ""
        self._terminal_client: Any = None

    # -- events (Python -> page) ---------------------------------------------
    def _emit(self, kind: str, payload: dict) -> None:
        if self._push is not None:
            self._push(kind, payload)
        elif self.win is not None:
            self.win.evaluate_js(
                f"window.ideEvent&&ideEvent({json.dumps(kind)},{json.dumps(payload)})")

    def _safe(self, rel: str) -> str:
        p = os.path.realpath(os.path.join(self.root, rel))
        if p != self.root and not p.startswith(self.root + os.sep):
            raise PermissionError("outside the project")
        return p

    # -- project ---------------------------------------------------------------
    def info(self) -> dict:
        return {"root": os.path.basename(self.root) or self.root, "path": self.root,
                "session": self._oc_session}

    def set_root(self, root: str, session: str = "") -> dict:
        path = os.path.realpath(os.path.expanduser(str(root or "")))
        if not os.path.isdir(path):
            return {"ok": False, "error": f"Not a folder: {root}"}
        if path != self.root:
            self.chat_stop()
            self._history.clear()
            self._oc_session = ""
            self.root = path
        if session:
            self._oc_session = str(session)
        return {"ok": True, **self.info()}

    def list_files(self) -> dict:
        """Every project file for the tree (git's own list when this is a repo, so .gitignore is respected)."""
        if gitkit is not None:
            try:
                data = self._repo_obj().files(cap=5000)
                return {**self.info(), "files": data["files"], "git": data["git"], "truncated": data["truncated"]}
            except Exception as exc:  # noqa: BLE001 - fall back to the plain walk below
                print(f"[ide] file list via git failed: {exc}", flush=True)
        out = []
        for dp, dn, fn in os.walk(self.root):
            dn[:] = sorted(d for d in dn if d not in SKIP_DIRS and not d.startswith("."))
            if dp[len(self.root):].count(os.sep) > 5:
                dn[:] = []
            for f in sorted(fn):
                if os.path.splitext(f)[1].lower() in EXTS:
                    out.append(os.path.relpath(os.path.join(dp, f), self.root))
            if len(out) > 2000:
                break
        return {**self.info(), "files": out, "git": False, "truncated": len(out) > 2000}

    def read(self, rel: str) -> dict:
        try:
            p = self._safe(rel)
            if os.path.getsize(p) > MAX_BYTES:
                return {"error": "File is larger than 400 KB"}
            with open(p, encoding="utf-8", errors="replace") as fh:
                return {"text": fh.read()}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def write(self, rel: str, text: str) -> dict:
        try:
            with open(self._safe(rel), "w", encoding="utf-8") as fh:
                fh.write(text)
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def new_file(self, rel: str) -> dict:
        """Create an empty file (and any missing folders) inside the project. Never overwrites."""
        try:
            rel = str(rel or "").strip().replace("\\", "/").lstrip("/")
            if not rel or rel.endswith("/"):
                return {"error": "Give the file a name"}
            if ".git" in rel.split("/"):
                return {"error": "Files inside .git cannot be created here"}
            p = self._safe(rel)
            if os.path.exists(p):
                return {"error": "That file already exists"}
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "x", encoding="utf-8"):
                pass
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def run(self, rel: str) -> dict:
        try:
            p = self._safe(rel)
            r = subprocess.run([sys.executable, p], cwd=self.root, capture_output=True,
                               text=True, timeout=30)
            return {"out": (r.stdout + r.stderr).strip(), "code": r.returncode}
        except subprocess.TimeoutExpired:
            return {"out": "Timed out after 30s", "code": -1}
        except Exception as exc:  # noqa: BLE001
            return {"out": f"{type(exc).__name__}: {exc}", "code": -1}

    # -- terminals ---------------------------------------------------------------
    def _manager(self):
        if self._terms is None:
            from freeda_app.shared import terminals

            self._terms = terminals.TerminalManager(self._emit)
        return self._terms

    def term_create(self, cols: int = 80, rows: int = 24) -> dict:
        return self._manager().create(self.root, cols, rows)

    def term_write(self, tid: str, data: str) -> bool:
        return self._manager().write(tid, data)

    def term_resize(self, tid: str, cols: int, rows: int) -> bool:
        return self._manager().resize(tid, cols, rows)

    def term_kill(self, tid: str) -> bool:
        return self._manager().kill(tid)

    def close_terminals(self) -> None:
        if self._terms is not None:
            self._terms.close_all()

    # -- chat ----------------------------------------------------------------------
    def chat_backends(self) -> dict:
        """OpenCode plus each Freeda brain, labelled with the model it would use."""
        out = [{"id": "opencode", "label": "OpenCode", "model": _opencode_model() or "default",
                "session": self._oc_session}]
        try:
            from freeda_app.runtime import brains

            for brain, label in (("base", "Freeda · Chat"), ("think", "Freeda · Think"),
                                 ("code", "Freeda · Code")):
                cand = brains.current(brain)
                if cand is not None:
                    out.append({"id": brain, "label": label, "model": cand.model})
        except Exception as exc:  # noqa: BLE001
            print(f"[ide] brains unavailable: {exc}", flush=True)
        return {"backends": out, "default": "opencode"}

    def chat_new(self) -> dict:
        self.chat_stop()
        self._history.clear()
        self._oc_session = ""
        return {"ok": True}

    def chat_stop(self) -> bool:
        with self._lock:
            self._stop = True
            cancel, self._cancel = self._cancel, None
        if cancel:
            try:
                cancel()
            except Exception:
                pass
        return bool(cancel)

    def chat(self, text: str, ctx: Optional[dict] = None, backend: str = "opencode") -> dict:
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "error": "empty message"}
        self.chat_stop()
        with self._lock:
            self._turn += 1
            turn = self._turn
            self._stop = False
        if backend == "opencode":
            target = self._run_opencode
        elif backend == "terminal":
            target = self._run_terminal
        else:
            target = self._run_freeda
        threading.Thread(target=target, args=(turn, text, ctx or {}, backend),
                         daemon=True, name=f"ide-chat-{turn}").start()
        return {"ok": True, "turn": turn}

    def _chat_event(self, turn: int, kind: str, **data: Any) -> None:
        self._emit("chat", {"turn": turn, "type": kind, **data})

    def _live(self, turn: int) -> bool:
        with self._lock:
            return turn == self._turn and not self._stop

    def _context_block(self, ctx: dict, inline_file: bool) -> str:
        rel = str(ctx.get("file") or "")
        sel = str(ctx.get("selection") or "")
        lang = str(ctx.get("lang") or "")
        bits = []
        if rel:
            line = f" (from line {ctx['line']})" if ctx.get("line") else ""
            bits.append(f"Current file: {rel}{line}")
        term = str(ctx.get("terminal") or "")
        if term.strip():
            where = f" in {ctx['cwd']}" if ctx.get("cwd") else ""
            bits.append(f"Recent terminal output{where}:\n```console\n{term[-MAX_CONTEXT_CHARS // 2:]}\n```")
        if sel:
            bits.append(f"Selected code:\n```{lang}\n{sel[:MAX_CONTEXT_CHARS]}\n```")
        elif rel and inline_file:
            body = self.read(rel).get("text") or ""
            if body:
                clipped = body[:MAX_CONTEXT_CHARS]
                note = "" if len(body) <= MAX_CONTEXT_CHARS else "\n(truncated)"
                bits.append(f"File contents:\n```{lang}\n{clipped}\n```{note}")
        return "\n\n".join(bits)

    def _run_opencode(self, turn: int, text: str, ctx: dict, _backend: str) -> None:
        block = self._context_block(ctx, inline_file=False)
        prompt = f"{text}\n\n{block}" if block else text
        model = _opencode_model()
        self._chat_event(turn, "start", backend="opencode", model=model or "default")
        try:
            from freeda_app.cli import agent
        except Exception as exc:  # noqa: BLE001
            self._chat_event(turn, "error", error=f"OpenCode is unavailable: {exc}")
            self._chat_event(turn, "done")
            return

        async def pump() -> None:
            from freeda_app.runtime import code_backend

            def waiting(other: str) -> None:
                self._chat_event(turn, "reasoning",
                                 text=f"Waiting for {other} to finish its turn in this folder…\n")

            owner = self.folder_owner or "Freeda in the IDE (OpenCode)"
            async with code_backend.hold(str(self.root), owner, waiting):
                await stream()

        async def stream() -> None:
            seen_session = False
            run = agent.stream_opencode(
                prompt, types.SimpleNamespace(model_id=model), False,
                cwd=self.root, session=self._oc_session or None)
            try:
                async for kind, value in run:
                    if not self._live(turn):
                        break
                    if kind == "session":
                        if not seen_session:
                            seen_session = True
                            self._oc_session = str(value)
                            self._chat_event(turn, "session", id=self._oc_session)
                    elif kind == "text":
                        self._chat_event(turn, "text", text=str(value))
                    elif kind == "reasoning":
                        self._chat_event(turn, "reasoning", text=str((value or {}).get("text", "")))
                    elif kind in ("tool_start", "tool_end"):
                        v = value if isinstance(value, dict) else {}
                        self._chat_event(turn, kind, name=str(v.get("name") or "tool"),
                                         id=str(v.get("call_id") or ""),
                                         args=v.get("args") if kind == "tool_start" else None,
                                         result=_clip(v.get("result")) if kind == "tool_end" else None,
                                         error=bool(v.get("error")))
                    elif kind == "error":
                        self._chat_event(turn, "error", error=str(value))
            finally:
                # Close the run (even on an early break) so its process tree is
                # stopped before the folder lock is released (incident 009,
                # docs/INCIDENTS.md).
                await run.aclose()

        loop = asyncio.new_event_loop()
        task = loop.create_task(pump())
        with self._lock:
            if turn == self._turn:
                self._cancel = lambda: loop.call_soon_threadsafe(task.cancel)
        try:
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            self._chat_event(turn, "error", error="stopped", stopped=True)
        except Exception as exc:  # noqa: BLE001
            self._chat_event(turn, "error", error=f"{type(exc).__name__}: {exc}")
        finally:
            loop.close()
            with self._lock:
                if turn == self._turn:
                    self._cancel = None
        self._chat_event(turn, "done")

    # -- terminal mode ---------------------------------------------
    @contextlib.contextmanager
    def _claimed(self):
        """Claim this turn for a surface (the terminal keeps its own mode)."""
        face = str(getattr(self, "surface_face", "") or "")
        if not face:
            yield
            return
        from freeda_app.shared import surface

        with surface.claim(face, read=self.surface_read, write=self.surface_write):
            yield

    def _terminal_model(self):
        """A tool-enabled Freeda client for terminal mode.

        ``persist=False`` keeps terminal asks out of the shared desktop
        transcript; the per-tab ``_history`` carries the conversation.
        """
        if self._terminal_client is None:
            from freeda_app.runtime import local_qwen_client

            self._terminal_client = local_qwen_client.LocalLMClient(persist=False)
        return self._terminal_client

    def _run_terminal(self, turn: int, text: str, ctx: dict, _backend: str) -> None:
        try:
            from freeda_app.runtime import local_qwen_client  # noqa: F401 - fail here with a clear message
        except Exception as exc:  # noqa: BLE001
            self._chat_event(turn, "error", error=f"Freeda's models are unavailable: {exc}")
            self._chat_event(turn, "done")
            return
        block = self._context_block(ctx, inline_file=False)
        user = f"{text}\n\n{block}" if block else text
        history = self._history.setdefault("terminal", [])
        system = self.system_prompt.format(name=os.path.basename(self.root), root=self.root)
        messages = [{"role": "system", "content": system}, *history[-HISTORY_MESSAGES:],
                    {"role": "user", "content": user}]
        modes = set(getattr(self, "chat_modes", None) or {"terminal"})

        def on_event(kind: str, payload: dict) -> None:
            if self._live(turn):
                self._chat_event(turn, kind, **dict(payload or {}))

        try:
            client = self._terminal_model()
            with self._lock:
                if turn == self._turn:
                    self._cancel = client.abort
            with self._claimed():
                result = client.chat(messages, modes=modes, on_event=on_event)
            try:
                reply = str(result["choices"][0]["message"].get("content") or "").strip()
            except (KeyError, IndexError, TypeError):
                reply = ""
            if not reply:
                raise RuntimeError("The model returned an empty reply")
            history += [{"role": "user", "content": user},
                        {"role": "assistant", "content": reply}]
            del history[:-HISTORY_MESSAGES]
        except Exception as exc:  # noqa: BLE001
            if self._live(turn):
                self._chat_event(turn, "error", error=f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                if turn == self._turn:
                    self._cancel = None
            self._chat_event(turn, "done")

    def _run_freeda(self, turn: int, text: str, ctx: dict, brain: str) -> None:
        try:
            from freeda_app.runtime import brains
            import openai
        except Exception as exc:  # noqa: BLE001
            self._chat_event(turn, "error", error=f"Freeda's models are unavailable: {exc}")
            self._chat_event(turn, "done")
            return
        block = self._context_block(ctx, inline_file=True)
        user = f"{text}\n\n{block}" if block else text
        history = self._history.setdefault(brain, [])
        system = self.system_prompt.format(name=os.path.basename(self.root), root=self.root)
        messages = [{"role": "system", "content": system}, *history[-HISTORY_MESSAGES:],
                    {"role": "user", "content": user}]
        tried: list[str] = []
        cand = brains.current(brain)
        reply = ""
        attempted = False
        usage: Any = None
        used_cand = None
        while cand is not None and len(tried) < 4 and self._live(turn):
            tried.append(cand.id)
            if cand.provider == "opencode" or not cand.base_url:
                cand = brains.next_available(brain, tried)
                continue
            attempted = True
            self._chat_event(turn, "start", backend=brain, model=cand.model,
                             provider=cand.provider)
            stream = None
            try:
                client = openai.OpenAI(base_url=cand.base_url, api_key=cand.api_key or "none",
                                       timeout=120, max_retries=0)
                try:
                    stream = client.chat.completions.create(
                        model=cand.model, messages=messages, stream=True,
                        stream_options={"include_usage": True})
                except openai.BadRequestError:
                    # Some OpenAI-compatible servers reject stream_options.
                    stream = client.chat.completions.create(model=cand.model,
                                                            messages=messages, stream=True)
                with self._lock:
                    if turn == self._turn:
                        self._cancel = stream.close
                thinking = False
                for chunk in stream:
                    if not self._live(turn):
                        break
                    if getattr(chunk, "usage", None):
                        usage = chunk.usage
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    why = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                    if why:
                        self._chat_event(turn, "reasoning", text=str(why))
                    piece = delta.content or ""
                    while piece:
                        tag = "</think>" if thinking else "<think>"
                        head, found, piece = piece.partition(tag)
                        if head:
                            if thinking:
                                self._chat_event(turn, "reasoning", text=head)
                            else:
                                reply += head
                                self._chat_event(turn, "text", text=head)
                        if found:
                            thinking = not thinking
                brains.report_success(brain, cand)
                used_cand = cand
                break
            except Exception as exc:  # noqa: BLE001
                if not self._live(turn):
                    break
                if reply:
                    self._chat_event(turn, "error", error=f"{type(exc).__name__}: {exc}")
                    break
                category = brains.classify_error(exc)
                if brains.should_rotate(category):
                    brains.report_failure(brain, cand, category, str(exc))
                nxt = brains.next_available(brain, tried)
                self._chat_event(turn, "notice" if nxt else "error",
                                 error=f"{cand.provider}/{cand.model}: {_clip(str(exc), 240)}")
                cand = nxt
            finally:
                with self._lock:
                    if turn == self._turn:
                        self._cancel = None
        if not self._live(turn) and not reply:
            self._chat_event(turn, "error", error="stopped", stopped=True)
        if reply and used_cand is not None:
            self._record_usage(used_cand, usage, messages, reply)
        if reply:
            history += [{"role": "user", "content": user},
                        {"role": "assistant", "content": reply}]
            del history[:-HISTORY_MESSAGES]
        elif not attempted and self._live(turn):
            self._chat_event(turn, "error",
                             error=f"No API model is configured for Freeda's {brain} brain.")
        self._chat_event(turn, "done")

    def _record_usage(self, cand: Any, usage: Any, messages: list, reply: str) -> None:
        try:
            from freeda_app.runtime import context_utils
            from freeda_app.runtime import usage_metrics

            tokens = usage_metrics.normalize_usage(usage)
            used = sum(tokens.values()) - tokens.get("rsn", 0) if tokens else 0
            if not used:
                used = context_utils.estimate_tokens(
                    "\n".join(str(m.get("content") or "") for m in messages) + reply)
            context = context_utils.context_info(cand.provider, cand.model, used)
            usage_metrics.record_turn(
                source=self.usage_source, session=self.usage_session,
                provider=cand.provider, model=cand.model, usage=usage, context=context,
                prompt_text="\n".join(str(m.get("content") or "") for m in messages),
                answer=reply, title=f"{self.usage_source.title()} · {os.path.basename(self.root)}")
        except Exception as exc:  # noqa: BLE001 - metrics never break chat
            print(f"[ide] could not record usage: {type(exc).__name__}: {exc}", flush=True)

    # -- small UI preferences -----------------------------------------------------
    # localStorage is unavailable in pywebview's html window (origin is null), so the
    # view state is saved beside the other Freeda state instead of in the browser.
    _UI_PATH = os.path.join(os.path.expanduser("~"), ".freeda", "ide_ui.json")
    _ui_lock = threading.Lock()

    def ui_get(self) -> dict:
        """The saved view preferences (which panels are open)."""
        try:
            with open(self._UI_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def ui_set(self, key: str, value: Any) -> dict:
        """Remember one view preference. Returns ``{"ok": bool}`` and never raises."""
        key = str(key or "").strip()[:40]
        if not key:
            return {"ok": False, "error": "empty key"}
        with self._ui_lock:
            data = self.ui_get()
            data[key] = value
            try:
                os.makedirs(os.path.dirname(self._UI_PATH), exist_ok=True)
                tmp = self._UI_PATH + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh)
                os.replace(tmp, self._UI_PATH)
            except OSError as exc:
                return {"ok": False, "error": str(exc)[:120]}
        return {"ok": True}

    # -- window ------------------------------------------------------------------
    def minimize(self) -> None:
        if self.win:
            self.win.minimize()

    def close(self) -> None:
        def teardown() -> None:
            self.close_terminals()
            self.chat_stop()
            win = self.win
            if win:
                win.destroy()

        # A pywebview ``js_api`` call runs on a worker thread and returns through the
        # main run loop; destroying the window first stops that loop before the call
        # can return and the process hangs with the window gone (the large orb's old
        # bug). Let the call return, then tear down.
        threading.Timer(0.3, teardown).start()


def _clip(value: Any, limit: int = 1200) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


_PAGE_TEMPLATE = (assets_dir() / "ide.html").read_text(encoding="utf-8")

PAGE = (_PAGE_TEMPLATE
        .replace("/*GITKIT_CSS*/", (gitkit.GRAPH_CSS + gitkit.PANEL_CSS) if gitkit else "")
        .replace("/*GITKIT_JS*/", (gitkit.GRAPH_JS + gitkit.PANEL_JS) if gitkit else ""))


def main() -> None:
    api = Api()
    window = webview.create_window(
        "Freeda Code",
        html=PAGE,
        width=1360,
        height=860,
        min_size=(940, 580),
        frameless=True,
        easy_drag=False,
        transparent=True,
        resizable=True,
        js_api=api,
    )
    api.win = window
    try:
        window.events.closed += lambda *args: (api.close_terminals(), api.chat_stop())
    except Exception:
        pass
    try:
        webview.start(debug=False)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
