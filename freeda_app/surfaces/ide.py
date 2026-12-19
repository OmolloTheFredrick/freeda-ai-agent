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


_PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Freeda Code</title>
<style>
:root{--h:214;--text:#eaf1ff;--dim:#8ea0c4;--faint:#55658a;--acc:#8ab4ff;--ah:hsl(var(--h),100%,78%);--line:rgba(90,140,230,.2);--hi:rgba(120,180,255,.5);--card:rgba(255,255,255,.04);--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:transparent;color:var(--text);font:12.5px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;overflow:hidden;-webkit-user-select:none;user-select:none}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
::-webkit-scrollbar{width:5px;height:5px}::-webkit-scrollbar-thumb{background:#2a3146;border-radius:3px}
#win{position:absolute;inset:0;display:grid;grid-template-rows:40px minmax(0,1fr) 24px;border-radius:18px;overflow:hidden;background:radial-gradient(120% 90% at 15% 0%,rgba(16,28,60,.8),rgba(6,10,22,.82) 62%);border:1px solid rgba(80,130,220,.3);box-shadow:0 0 30px rgba(30,90,200,.2),inset 0 0 0 1px rgba(255,255,255,.02);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
header{display:flex;align-items:center;border-bottom:1px solid var(--line);padding:0 8px 0 10px;gap:2px}
#tabs{display:flex;gap:2px;min-width:0;overflow:hidden}
.tab{display:flex;align-items:center;gap:7px;padding:5px 12px;border-radius:9px;color:var(--dim);font-size:12px;white-space:nowrap}
.tab:hover{color:var(--text)}.tab.on{color:var(--text);background:rgba(138,180,255,.1);box-shadow:inset 0 0 0 1px rgba(138,180,255,.3)}
.tab .d{width:6px;height:6px;border-radius:50%;background:var(--ah);display:none}.tab.dirty .d{display:block}
.tab .x{color:var(--faint);font-size:10px;visibility:hidden}.tab:hover .x{visibility:visible}.tab .x:hover{color:var(--text)}
#drag{flex:1;align-self:stretch;min-width:30px}
.hb{padding:4px 12px;border-radius:999px;color:var(--dim);font-size:11.5px;border:1px solid transparent}
.hb:hover{color:var(--text);border-color:var(--line)}.hb.on{color:var(--text);border-color:rgba(138,180,255,.35);background:rgba(138,180,255,.1)}
#run{color:var(--acc);border-color:rgba(138,180,255,.35)}#run:hover{background:rgba(138,180,255,.16)}
#cl{width:24px;height:24px;border-radius:50%;color:var(--faint);font-size:11px;margin-left:4px}#cl:hover{color:#fff;background:rgba(248,113,113,.35)}
#body{display:grid;grid-template-columns:var(--sw,236px) var(--gw,296px) minmax(0,1fr) var(--pw,310px);min-height:0}
/* Pin each panel to its own track. Hiding the git panel (display:none when the
   repo has none, or when the ⎇ pill closes it) must not let the editor and the
   Freeda panel auto-place one column left: they would land in the 0px and 1fr
   tracks, so the editor vanished and the Freeda panel ignored its own pill. */
#side{grid-column:1}#gp{grid-column:2}#ed{grid-column:3}#fp{grid-column:4}
body.nos #body{--sw:0px}body.nog #body{--gw:0px}body.nop #body{--pw:0px}
#side,#fp,#gp{min-width:0;overflow:hidden;display:flex;flex-direction:column}
#side{border-right:1px solid var(--line)}#fp{border-left:1px solid var(--line)}
body.nos #side,body.nog #gp,body.nop #fp{border:0}
#stabs{display:flex;gap:4px;padding:10px 10px 6px}
#stabs button{padding:3px 11px;border-radius:999px;color:var(--dim);font-size:11px;border:1px solid transparent}
#stabs button.on{color:var(--text);background:rgba(138,180,255,.1);border-color:rgba(138,180,255,.3)}
#slist{flex:1;overflow:auto;padding:2px 8px 10px;font-size:12px}
.dir{margin:10px 6px 3px;font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--faint)}
.it{display:flex;align-items:center;gap:8px;padding:4px 9px;border-radius:8px;color:var(--dim);cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.it:hover{color:var(--text);background:rgba(138,180,255,.07)}.it.on{color:var(--text);background:rgba(138,180,255,.12)}
.it small{margin-left:auto;color:var(--faint);font-family:var(--mono);font-size:10px}
.it .g{color:var(--acc);font-family:var(--mono);font-size:10px;width:12px}
#ed{display:flex;flex-direction:column;min-width:0;min-height:0}
#code{flex:1;display:flex;min-height:0;font:12.5px/1.65 var(--mono)}
#ln{width:46px;padding:12px 10px 12px 0;text-align:right;color:var(--faint);overflow:hidden;white-space:pre;border-right:1px solid rgba(90,140,230,.08)}
#ec{flex:1;position:relative;min-width:0}
#hl,#ta{position:absolute;inset:0;margin:0;padding:12px 16px;border:0;font:inherit;white-space:pre;tab-size:4;overflow:auto;background:transparent;width:100%;height:100%}
#hl{pointer-events:none;color:#cfdcff}#hl::-webkit-scrollbar{display:none}
#ta{color:transparent;caret-color:var(--ah);outline:0;resize:none;-webkit-user-select:text;user-select:text}
#ta::selection{background:rgba(138,180,255,.28)}
#hl i{font-style:normal}.k{color:#7aa2ff}.s{color:#9fd3ff}.n{color:#c3b8ff}.f{color:#fff}.c{color:#52638a;font-style:italic}
#term{height:var(--th,240px);border-top:1px solid var(--line);display:flex;flex-direction:column;background:rgba(0,0,0,.2);position:relative;flex:none}
body.not #term{display:none}body.tmax #code{display:none}body.tmax #term{flex:1;height:auto}
#tgrip{position:absolute;top:-4px;left:0;right:0;height:8px;cursor:ns-resize;z-index:3}
#term .th{display:flex;align-items:center;gap:2px;padding:3px 8px 3px 8px;min-height:30px}
#ptabs{display:flex;gap:4px}
#ptabs button{padding:5px 9px 4px;font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);border-bottom:1px solid transparent}
#ptabs button:hover{color:var(--text)}#ptabs button.on{color:var(--text);border-bottom-color:var(--acc)}
#term .sp{flex:1}
.tb{min-width:24px;height:24px;padding:0 5px;border-radius:7px;color:var(--dim);font-size:12px;line-height:24px}
.tb:hover{color:var(--text);background:rgba(138,180,255,.1)}
#tbody{flex:1;min-height:0;position:relative}
#tout{position:absolute;inset:0;overflow:auto;padding:4px 14px 8px;font:11.5px/1.55 var(--mono);color:#c9cfdf;white-space:pre-wrap;-webkit-user-select:text;user-select:text}
#tview{position:absolute;inset:0;display:flex}
body[data-panel=out] #tview,body[data-panel=out] #tacts{display:none}body[data-panel=term] #tout{display:none}
#tstack{flex:1;display:flex;min-width:0}
.tpane{flex:1;min-width:0;position:relative;padding:4px 0 2px 10px;border-left:1px solid var(--line);-webkit-user-select:text;user-select:text}
.tpane:first-child{border-left:0}.tpane.on{box-shadow:inset 0 1px 0 rgba(138,180,255,.35)}
.tpane .xterm{height:100%}.tpane .xterm-viewport{background:transparent!important}
.tpane .xterm-viewport::-webkit-scrollbar{width:6px}
#tempty{margin:auto;color:var(--faint);font-size:11.5px;text-align:center;line-height:1.9}
#tempty button{color:var(--acc)}
#tlist{width:156px;flex:none;border-left:1px solid var(--line);overflow:auto;padding:5px;display:none}
body.multi #tlist{display:block}
.ti{display:flex;align-items:center;gap:6px;padding:3px 6px 3px 8px;border-radius:7px;color:var(--dim);font-size:11.5px;cursor:pointer;white-space:nowrap}
.ti:hover{color:var(--text);background:rgba(138,180,255,.07)}.ti.on{color:var(--text);background:rgba(138,180,255,.13)}
.ti .gl{color:var(--faint);font-family:var(--mono);width:10px}.ti .nm{overflow:hidden;text-overflow:ellipsis}
.ti .k{margin-left:auto;color:var(--faint);visibility:hidden;font-size:10px;padding:0 3px}.ti:hover .k{visibility:visible}.ti .k:hover{color:#fca5a5}
.ti.dead .nm{text-decoration:line-through;opacity:.6}
.tfb{position:absolute;inset:4px 8px 2px 10px;display:flex;flex-direction:column}
.tfb pre{flex:1;margin:0;overflow:auto;font:11.5px/1.5 var(--mono);color:#d5def5;white-space:pre-wrap}
.tfb input{background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:7px;color:var(--text);font:11.5px var(--mono);padding:4px 8px;outline:0}
#tout .ok{color:var(--ah)}#tout .er{color:#fca5a5}
/* file tree */
#side,#gp{position:relative}
#sh{display:flex;align-items:center;padding-right:8px}#sh #stabs{flex:1;min-width:0}
#stools{display:flex;gap:1px}
#sfw{padding:0 10px 6px}
#sfil{width:100%;background:rgba(0,0,0,.22);border:1px solid var(--line);border-radius:8px;color:var(--text);font:11.5px var(--mono);padding:4px 9px;outline:0;-webkit-user-select:text;user-select:text}
#sfil:focus{border-color:var(--hi)}#sfil::placeholder{color:var(--faint)}
#snw{display:none;padding:0 10px 6px}#snf{width:100%;background:rgba(138,180,255,.07);border:1px solid rgba(138,180,255,.35);border-radius:8px;color:var(--text);font:11.5px var(--mono);padding:4px 9px;outline:0;-webkit-user-select:text;user-select:text}
#side[data-s=sym] #sfw,#side[data-s=sym] #snw,#side[data-s=sym] #stools{display:none}
#slist{outline:0;padding:2px 6px 10px}
.tr{display:flex;align-items:center;height:22px;padding:0 6px 0 6px;border-radius:6px;color:var(--dim);cursor:pointer;white-space:nowrap;min-width:0}
.tr:hover{color:var(--text);background:rgba(138,180,255,.07)}.tr.on{color:var(--text);background:rgba(138,180,255,.13)}
#slist:focus .tr.cur{box-shadow:inset 0 0 0 1px rgba(138,180,255,.4)}
.tr .gd{font:11px var(--mono);color:rgba(110,130,180,.55);white-space:pre;flex:none}
.tr .ch{font:11px var(--mono);width:2ch;flex:none;color:var(--faint);text-align:left}
.tr.d{color:#b9c8e8}.tr.d:hover{color:var(--text)}
.tr .nm{overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1;font-size:12px}
.tr .ct{font:10px var(--mono);color:var(--faint);margin-left:6px}
.tr .gs,.tr .gdot{margin-left:6px}
.tr .od{width:6px;height:6px;border-radius:50%;background:var(--ah);margin-left:6px;flex:none}
/* edge grips */
.grip{position:absolute;top:0;bottom:0;right:0;width:6px;cursor:ew-resize;z-index:3}.grip:hover{background:rgba(138,180,255,.18)}
/* git panel */
#gp{background:rgba(4,9,22,.22);border-right:1px solid var(--line)}
body.nog #gp,body.nogit #gp,body.nogit #tg{display:none}
#gh{display:flex;align-items:center;gap:6px;padding:10px 8px 4px 14px;min-height:42px}
#gbr{flex:1;min-width:0;display:flex;align-items:baseline;gap:8px;font-size:13px;color:var(--text);white-space:nowrap;overflow:hidden}
#gbr b{font-weight:500;overflow:hidden;text-overflow:ellipsis}#gbr .ab{font:11px var(--mono);color:var(--dim)}#gbr .up{color:#86efac}#gbr .dn{color:#fcd34d}
#gtabs{display:flex;gap:2px;padding:2px 8px 7px;border-bottom:1px solid var(--line)}
#gtabs button{padding:3px 9px;border-radius:999px;color:var(--dim);font-size:11.5px;border:1px solid transparent;white-space:nowrap}
#gtabs button:hover{color:var(--text)}#gtabs button.on{color:var(--text);background:rgba(138,180,255,.1);border-color:rgba(138,180,255,.3)}
#gtabs i{font:10px var(--mono);font-style:normal;color:var(--acc);margin-left:5px}
#gai{flex:none}
#gbody{flex:1;overflow:auto;min-height:0;padding:4px 4px 12px}
#gcommit{border-top:1px solid var(--line);padding:8px 10px 10px;display:none}
body[data-g=changes] #gcommit{display:block}
#gmsg{width:100%;resize:none;background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:9px;color:var(--text);font:12px/1.5 var(--mono);padding:7px 9px;outline:0;-webkit-user-select:text;user-select:text;display:block}
#gmsg:focus{border-color:var(--hi)}#gmsg::placeholder{color:var(--faint)}
#gnb{flex:1;min-width:0;background:rgba(0,0,0,.22);border:1px solid var(--line);border-radius:999px;color:var(--text);font:11.5px var(--mono);padding:4px 11px;outline:0;-webkit-user-select:text;user-select:text}#gnb:focus{border-color:var(--hi)}
#gnote{position:absolute;left:10px;right:10px;bottom:10px;padding:6px 10px;border-radius:9px;background:rgba(10,16,38,.96);border:1px solid var(--line);font-size:11.5px;color:var(--text);opacity:0;pointer-events:none;transition:opacity .2s;z-index:4}
#gnote.bad{color:#fca5a5;border-color:rgba(248,113,113,.4)}
#gfetch.spin{animation:gspin .9s linear infinite}@keyframes gspin{to{transform:rotate(360deg)}}
.da{color:#86efac}.dd{color:#fca5a5}.dh{color:#c4b5fd}.dm{color:var(--faint)}
.fbr{color:var(--acc);font-family:var(--mono);font-size:10.5px}
/*GITKIT_CSS*/
/* Freeda panel */
#fh{display:flex;align-items:center;gap:10px;padding:10px 12px 8px 14px}
#fh canvas{width:52px;height:52px;flex:none}
#fh .fhm{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}
#fh b{display:block;font-weight:500;font-size:13px}#fh #fs{color:var(--dim);font-size:10.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#be{max-width:100%;-webkit-appearance:none;appearance:none;background:rgba(138,180,255,.07) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='5'%3E%3Cpath d='M0 0l4 5 4-5z' fill='%238ea0c4'/%3E%3C/svg%3E") no-repeat right 8px center;border:1px solid var(--line);border-radius:8px;color:var(--text);font:inherit;font-size:11px;padding:3px 22px 3px 8px;outline:0;cursor:pointer}
#be:hover{border-color:var(--hi)}#be option{background:#0b1430;color:var(--text)}
#fh .fha{display:flex;flex-direction:column;gap:2px}
#cstop{display:none;color:#fca5a5}body.cbusy #cstop{display:block}
#ctx{margin:0 14px 8px;display:flex;gap:6px;flex-wrap:wrap}
#ctx span{font-size:10.5px;padding:2px 9px;border-radius:999px;border:1px solid var(--line);color:var(--dim)}
#ctx span.a{color:var(--acc);border-color:rgba(138,180,255,.35)}
#msgs{flex:1;overflow:auto;padding:4px 14px;display:flex;flex-direction:column;gap:10px;-webkit-user-select:text;user-select:text}
.m{line-height:1.55}.m.u{align-self:flex-end;max-width:90%;padding:7px 12px;border-radius:12px 12px 3px 12px;background:rgba(138,180,255,.1);border:1px solid rgba(138,180,255,.28)}
.m code{font-family:var(--mono);font-size:11px;background:rgba(0,0,0,.35);border:1px solid var(--line);border-radius:5px;padding:0 5px;color:#9fd3ff}
.m.a{display:flex;flex-direction:column;gap:6px;min-width:0}
.m .h{display:block;font-weight:600;margin-top:4px}.m a{color:var(--acc)}
.m .uctx{margin-top:4px;font-size:10.5px;color:var(--dim)}
.cb{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:rgba(0,0,0,.28);margin:4px 0}
.cbh{display:flex;align-items:center;gap:2px;padding:3px 4px 3px 10px;border-bottom:1px solid var(--line);font-size:10px;color:var(--faint);text-transform:lowercase}
.cbh span{flex:1}.cbh button{padding:2px 7px;border-radius:6px;color:var(--dim);font-size:10.5px}.cbh button:hover{color:var(--text);background:rgba(138,180,255,.12)}
.cb pre{margin:0;padding:8px 10px;font:11px/1.5 var(--mono);color:#cfdcff;white-space:pre;overflow:auto;max-height:320px}
.cb pre i{font-style:normal}
.rs{font-size:11px;color:var(--faint);border-left:2px solid rgba(196,181,253,.35);padding:2px 0 2px 8px}
.rs summary{cursor:pointer;color:var(--dim);list-style:none}.rs summary::-webkit-details-marker{display:none}
.rs div{white-space:pre-wrap;max-height:160px;overflow:auto;margin-top:3px}
.tc{display:flex;align-items:center;gap:7px;font:11px/1.4 var(--mono);color:var(--dim);padding:4px 9px;border:1px solid var(--line);border-radius:8px;background:rgba(255,255,255,.02);cursor:pointer;min-width:0}
.tc .st{width:7px;height:7px;border-radius:50%;flex:none;background:var(--ah);animation:pulse 1s infinite alternate}
.tc.ok .st{animation:none;background:#86efac}.tc.er .st{animation:none;background:#f87171}
.tc .ar{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--faint)}
.tco{display:none;margin:0;font:10.5px/1.45 var(--mono);color:#b6c3e0;white-space:pre-wrap;max-height:180px;overflow:auto;padding:6px 9px;border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;background:rgba(0,0,0,.25)}
.tc.open+.tco{display:block}.tc.open{border-radius:8px 8px 0 0}
.note{font-size:11px;color:#fcd34d}.err{font-size:11.5px;color:#fca5a5}.stopped{font-size:11px;color:var(--faint)}
.dots::after{content:'';display:inline-block;width:14px;animation:dots 1.2s steps(4) infinite}
@keyframes dots{0%{content:''}25%{content:'.'}50%{content:'..'}75%{content:'...'}}
@keyframes pulse{from{opacity:.35}to{opacity:1}}
.patch{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--card)}
.patch pre{margin:0;padding:8px 10px;font:11px/1.5 var(--mono);color:#b9d1ff;white-space:pre-wrap;max-height:130px;overflow:auto}
.patch pre::first-line{color:var(--dim)}
.patch button{display:block;width:100%;padding:6px;border-top:1px solid var(--line);color:var(--acc);font-size:11.5px}.patch button:hover{background:rgba(138,180,255,.12)}
#chips{display:flex;gap:6px;flex-wrap:wrap;padding:8px 14px 0}
.q{padding:3px 11px;border-radius:999px;border:1px solid var(--line);font-size:11px;color:var(--text);background:rgba(138,180,255,.05)}.q:hover{border-color:var(--hi);background:rgba(138,180,255,.14)}
#dock{display:flex;align-items:center;gap:8px;margin:10px 12px 12px;height:42px;padding:0 6px 0 13px;border-radius:15px;background:linear-gradient(180deg,rgba(14,24,64,.7),rgba(7,12,38,.75));border:1px solid hsla(var(--h),100%,68%,.4);box-shadow:0 0 20px hsla(var(--h),100%,60%,.18);transition:all .5s}
#q{flex:1;min-width:0;background:none;border:0;outline:0;color:var(--text);font:inherit;font-size:12.5px;-webkit-user-select:text;user-select:text}#q::placeholder{color:var(--dim)}
#go{width:28px;height:28px;border-radius:50%;border:1px solid hsla(var(--h),100%,72%,.5);background:hsla(var(--h),90%,55%,.22)}#go:hover{background:hsla(var(--h),90%,60%,.4)}
footer{display:flex;align-items:center;gap:16px;padding:0 14px;border-top:1px solid var(--line);font-size:10.5px;color:var(--dim);font-variant-numeric:tabular-nums}
footer .sp{flex:1}footer i{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ah);box-shadow:0 0 8px var(--ah);margin-right:6px}
#cp{position:fixed;inset:0;display:none;align-items:flex-start;justify-content:center;padding-top:90px;background:rgba(3,6,14,.35)}
#cpb{width:460px;border-radius:16px;overflow:hidden;background:rgba(10,16,38,.92);border:1px solid var(--hi);box-shadow:0 0 40px rgba(60,120,255,.25);-webkit-backdrop-filter:blur(20px);backdrop-filter:blur(20px)}
#cpi{width:100%;padding:13px 16px;background:none;border:0;border-bottom:1px solid var(--line);outline:0;color:var(--text);font:inherit;font-size:13.5px;-webkit-user-select:text;user-select:text}
#cpl{max-height:300px;overflow:auto;padding:6px}#cpl div{padding:7px 12px;border-radius:9px;color:var(--dim);display:flex;justify-content:space-between;cursor:pointer}#cpl div.on{background:rgba(138,180,255,.16);color:var(--text)}#cpl small{color:var(--faint)}
</style></head>
<body>
<div id="win">
  <header>
    <div id="tabs"></div><div id="drag" class="pywebview-drag-region"></div>
    <button class="hb" id="run">▶ Run</button><button class="hb on" id="tg" title="Git panel (⌘G)">⎇ git</button><button class="hb on" id="tf">Freeda</button><button id="cl" title="Close">✕</button>
  </header>
  <div id="body">
    <aside id="side" data-s="files">
      <div id="sh"><div id="stabs"><button class="on" data-s="files">Files</button><button data-s="sym">Symbols</button></div>
        <div id="stools"><button class="tb" id="snew" title="New file">＋</button><button class="tb" id="scoll" title="Collapse all folders">⊟</button><button class="tb" id="sexp" title="Expand all folders">⊞</button></div></div>
      <div id="snw"><input id="snf" placeholder="path/to/new_file.py, then Enter" spellcheck="false" autocomplete="off"></div>
      <div id="sfw"><input id="sfil" placeholder="Filter files…" spellcheck="false" autocomplete="off"></div>
      <div id="slist" tabindex="0"></div><div class="grip" id="sgrip"></div>
    </aside>
    <aside id="gp">
      <div id="gh"><div id="gbr"><b>Git</b></div><button class="tb" id="gfetch" title="Fetch all remotes">⇣</button><button class="tb" id="grefresh" title="Refresh">↻</button></div>
      <div id="gtabs"><button data-g="changes" class="on">Changes</button><button data-g="graph">Graph</button><button data-g="branches">Branches</button><button data-g="trees">Worktrees</button></div>
      <div id="gai"></div><div id="gbody"></div>
      <div id="gcommit"><textarea id="gmsg" rows="3" placeholder="Commit message (⌘↵ to commit)" spellcheck="false"></textarea>
        <div class="gca"><button class="gb ai" id="gai1" title="Write a message from the changes">✦ Write message</button><button class="gb ai" id="gai2" title="Review the changes before you commit">✦ Review</button></div><button class="gb pri wide" id="gcom">Commit</button></div>
      <div id="gnote"></div><div class="grip" id="ggrip"></div>
    </aside>
    <main id="ed">
      <div id="code"><div id="ln"></div><div id="ec"><pre id="hl"></pre><textarea id="ta" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea></div></div>
      <section id="term"><div id="tgrip"></div>
        <div class="th"><div id="ptabs"><button data-p="term" class="on">Terminal</button><button data-p="out">Output</button></div><span class="sp"></span>
          <span id="tacts"><button class="tb" id="tnew" title="New terminal (Ctrl+`)">＋</button><button class="tb" id="tsplit" title="Split terminal">⫿</button><button class="tb" id="tkill" title="Kill terminal">⌫</button></span>
          <button class="tb" id="tclr" title="Clear">⊘</button><button class="tb" id="tmaxb" title="Maximise panel">⤢</button><button class="tb" id="thide" title="Hide panel (⌘J)">✕</button></div>
        <div id="tbody"><div id="tout"></div><div id="tview"><div id="tstack"></div><div id="tlist"></div></div></div>
      </section>
    </main>
    <aside id="fp">
      <div id="fh"><canvas id="oc" width="120" height="120"></canvas>
        <div class="fhm"><select id="be" title="Who answers in this chat"><option value="opencode">OpenCode</option></select><span id="fs">ready</span></div>
        <div class="fha"><button class="tb" id="cnew" title="New chat">＋</button><button class="tb" id="cstop" title="Stop">■</button></div></div>
      <div id="ctx"></div>
      <div id="msgs"></div>
      <div id="chips"><button class="q">Explain this</button><button class="q">Find bugs</button><button class="q">Add docstrings</button><button class="q">Write tests</button></div>
      <div id="dock"><input id="q" placeholder="Ask about this code, or tell it what to change…" autocomplete="off" spellcheck="false"><button id="go">➜</button></div>
    </aside>
  </div>
  <footer><span id="sf">–</span><span id="fbr" class="fbr"></span><span class="sp"></span><span id="sp">Ln 1, Col 1</span><span id="sl">Python</span><span>Spaces: 4</span><span id="fm"><i></i>–</span></footer>
</div>
<div id="cp"><div id="cpb"><input id="cpi" placeholder="Open a file or run a command…"><div id="cpl"></div></div></div>

<script>
const $=id=>document.getElementById(id),clamp=(v,a,b)=>v<a?a:v>b?b:v,TAU=Math.PI*2;
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
// Embedded in the workspace: the parent exposes FreedaIDEHost (null in its mock mode).
const EMBED=(()=>{try{return window.parent!==window}catch(e){return true}})();
const HOST=(()=>{try{return EMBED&&window.parent.FreedaIDEHost||null}catch(e){return null}})();
const api=()=>HOST||(window.pywebview&&window.pywebview.api?window.pywebview.api:null);
const LANG={py:'python',md:'markdown',yaml:'yaml',yml:'yaml',js:'js',mjs:'js',cjs:'js',ts:'js',tsx:'js',jsx:'js',go:'js',rs:'js',java:'js',c:'js',h:'js',cpp:'js',swift:'js',kt:'js',json:'json',sh:'hash',bash:'hash',zsh:'hash',toml:'hash',ini:'hash',cfg:'hash',conf:'hash',rb:'hash',diff:'diff',patch:'diff'};
const LNAME={py:'Python',md:'Markdown',yaml:'YAML',yml:'YAML',js:'JavaScript',mjs:'JavaScript',ts:'TypeScript',tsx:'TSX',jsx:'JSX',go:'Go',rs:'Rust',java:'Java',c:'C',h:'C',cpp:'C++',swift:'Swift',kt:'Kotlin',json:'JSON',sh:'Shell',bash:'Shell',zsh:'Shell',toml:'TOML',ini:'INI',cfg:'Config',css:'CSS',html:'HTML',sql:'SQL',txt:'Text'};
const langOf=p=>LANG[p.split('.').pop()]||'text';
const langName=(p,f)=>f&&f.virtual?'Diff':LNAME[p.split('.').pop()]||'Text';
const tabTitle=p=>files[p]&&files[p].title?files[p].title:p.split('/').pop();
/*GITKIT_JS*/
let files={},tabs=[],cur='',list=[],root='project',stab='files',started=false;

/* ---------- highlighting (blue-tone, no dependencies) ---------- */
const KW=/^(def|class|import|from|return|if|elif|else|for|while|in|not|and|or|is|try|except|finally|with|as|async|await|lambda|yield|pass|raise|break|continue|global|None|True|False|self)$/;
const KWJ=/^(function|const|let|var|return|if|else|for|while|do|switch|case|break|continue|new|delete|typeof|instanceof|in|of|import|export|from|default|class|extends|super|this|async|await|yield|try|catch|finally|throw|null|undefined|true|false|interface|type|enum|public|private|protected|static|readonly|func|package|struct|impl|fn|pub|mut|use|mod|trait|match|go|defer|chan|range|void)$/;
const KWS=/^(if|then|else|elif|fi|for|while|do|done|case|esac|function|in|echo|export|local|return|exit|source|set|unset)$/;
const RE={python:/(#[^\n]*)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_]\w*)\b/g,
 yaml:/(#[^\n]*)|("(?:\\.|[^"\\])*"|'[^'\n]*')|\b(\d+(?:\.\d+)?)\b|(\b[\w-]+(?=:))/g,
 markdown:/(^#{1,6} [^\n]*)|(\*\*[^*\n]+\*\*|`[^`\n]+`)|(?!)()|(?!)()/gm,
 js:/(\/\/[^\n]*|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_$][\w$]*)\b/g,
 hash:/(#[^\n]*)|("(?:\\.|[^"\\\n])*"|'[^'\n]*')|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_][\w-]*)\b/g,
 json:/()("(?:\\.|[^"\\\n])*")|\b(-?\d+(?:\.\d+)?)\b|\b(true|false|null)\b/g};
function hl(code,lang){
 if(lang==='diff')return code.split('\n').map(l=>{const c=l.startsWith('@@')?'dh':/^(diff |index |new file|deleted file|---|\+\+\+)/.test(l)?'dm':l[0]==='+'?'da':l[0]==='-'?'dd':'';return c?'<i class="'+c+'">'+esc(l)+'</i>':esc(l)}).join('\n')+'\n';
 const re=RE[lang];if(!re)return esc(code)+'\n';re.lastIndex=0;
 let out='',last=0,m,prev='';
 while((m=re.exec(code))){out+=esc(code.slice(last,m.index));let c='';
  if(m[1])c=lang==='markdown'?'k':'c';else if(m[2])c=(lang==='json'&&code[re.lastIndex]===':')?'f':'s';else if(m[3])c='n';
  else if(m[4]){const w=m[4];
   if(lang==='python')c=KW.test(w)?'k':(code[re.lastIndex]==='('||prev==='def'||prev==='class')?'f':'';
   else if(lang==='yaml')c='f';
   else if(lang==='js')c=KWJ.test(w)?'k':(code[re.lastIndex]==='('||prev==='function')?'f':'';
   else if(lang==='hash')c=KWS.test(w)?'k':'';
   else if(lang==='json')c='k';
   prev=w}
  out+=c?'<i class="'+c+'">'+esc(m[0])+'</i>':esc(m[0]);last=re.lastIndex}
 return out+esc(code.slice(last))+'\n'}

/* ---------- editor ---------- */
const ta=$('ta'),hlEl=$('hl'),ln=$('ln');
function paint(){const f=files[cur];if(!f)return;hlEl.innerHTML=hl(ta.value,f.lang);
 const n=ta.value.split('\n').length;let s='';for(let i=1;i<=n;i++)s+=i+'\n';ln.textContent=s;pos();syms()}
function pos(){const v=ta.value.slice(0,ta.selectionStart).split('\n');$('sp').textContent='Ln '+v.length+', Col '+(v[v.length-1].length+1);ctx()}
ta.addEventListener('scroll',()=>{hlEl.scrollTop=ta.scrollTop;hlEl.scrollLeft=ta.scrollLeft;ln.scrollTop=ta.scrollTop});
ta.addEventListener('input',()=>{const f=files[cur];f.text=ta.value;f.dirty=true;paint();renderTabs()});
['keyup','click','select'].forEach(e=>ta.addEventListener(e,pos));
ta.addEventListener('keydown',e=>{if(e.key==='Tab'){e.preventDefault();const s=ta.selectionStart;ta.setRangeText('    ',s,ta.selectionEnd,'end');ta.dispatchEvent(new Event('input'))}});

function open(p){if(!files[p]){const a=api();
  if(a)return a.read(p).then(r=>{files[p]={text:r.text||('# '+(r.error||'unreadable')),lang:langOf(p),dirty:false};open(p)});
  return}
 if(!tabs.includes(p))tabs.push(p);cur=p;const f=files[p];ta.value=f.text;ta.readOnly=!!f.virtual;$('sl').textContent=langName(p,f);
 $('sf').textContent=root+' / '+(f.virtual?(f.title||p):p);ta.scrollTop=0;paint();renderTabs();if(!f.virtual)revealFile(p);renderSide();ta.focus()}
function closeTab(p){if(files[p]&&files[p].virtual)delete files[p];tabs=tabs.filter(t=>t!==p);if(cur===p){cur='';if(tabs.length)open(tabs[tabs.length-1]);else{ta.value='';hlEl.innerHTML='';ln.textContent='';renderTabs()}}else renderTabs()}
function renderTabs(){$('tabs').innerHTML=tabs.map(p=>'<button class="tab'+(p===cur?' on':'')+(files[p]&&files[p].dirty?' dirty':'')+'" data-p="'+esc(p)+'"><i class="d"></i>'+esc(tabTitle(p))+'<span class="x" data-x="'+esc(p)+'">✕</span></button>').join('');
 $('tabs').querySelectorAll('.tab').forEach(b=>b.onclick=e=>{if(e.target.dataset.x)closeTab(e.target.dataset.x);else open(b.dataset.p)})}
function save(){const f=files[cur];if(!f||f.virtual)return;const a=api();
 const ok=()=>{f.dirty=false;renderTabs();gSoon();log('Saved '+cur,'ok')};a?a.write(cur,f.text).then(r=>r.error?log(r.error,'er'):ok()):ok()}

/* ---------- sidebar: folding file tree + symbols ---------- */
let openDirs=new Set(),tfil='',curRow='',gmap={},gdirs=new Set(),rowsFlat=[],openLoaded=false,truncated=false;
const baseName=p=>p.slice(p.lastIndexOf('/')+1);
function loadOpen(){const raw=lsGet('ide.open.'+rootPath);openLoaded=raw!=null;try{openDirs=new Set(raw?JSON.parse(raw):[])}catch(e){openDirs=new Set()}}
function saveOpen(){lsSet('ide.open.'+rootPath,JSON.stringify([...openDirs]))}
function buildTree(paths){const root={n:'',p:'',d:new Map(),f:[],c:0};
 for(const p of paths){const parts=p.split('/');let n=root;n.c++;
  for(let i=0;i<parts.length-1;i++){const k=parts[i];let ch=n.d.get(k);if(!ch){ch={n:k,p:(n.p?n.p+'/':'')+k,d:new Map(),f:[],c:0};n.d.set(k,ch)}n=ch;n.c++}
  n.f.push(parts[parts.length-1])}
 return root}
const byName=(a,b)=>a.localeCompare(b,undefined,{numeric:true,sensitivity:'base'});
function flat(n,depth,anc,out,force){const kids=[];
 [...n.d.values()].sort((a,b)=>byName(a.n,b.n)).forEach(d=>{let m=d,name=d.n;while(!m.f.length&&m.d.size===1){m=[...m.d.values()][0];name+='/'+m.n}kids.push({t:'d',name,m})});
 n.f.slice().sort(byName).forEach(f=>kids.push({t:'f',name:f,p:(n.p?n.p+'/':'')+f}));
 kids.forEach((k,i)=>{const last=i===kids.length-1;
  if(k.t==='d'){const open=force||openDirs.has(k.m.p)||(!openLoaded&&depth===0);
   out.push({t:'d',p:k.m.p,name:k.name,depth,anc:anc.slice(),last,open,c:k.m.c});if(open)flat(k.m,depth+1,anc.concat(last),out,force)}
  else out.push({t:'f',p:k.p,name:k.name,depth,anc:anc.slice(),last})})}
function rowHTML(r){const guide=r.depth?r.anc.slice(1).map(a=>a?'  ':'│ ').join('')+(r.last?'└─':'├─'):'';
 const key=r.t+':'+r.p,on=r.t==='f'&&r.p===cur;
 let tail='';
 if(r.t==='f'){const f=files[r.p];if(f&&f.dirty)tail+='<i class="od" title="Unsaved"></i>';const g=gmap[r.p];if(g)tail+='<span class="gs '+g+'" title="'+(g==='U'?'Untracked':g==='M'?'Modified':g==='A'?'Added':g==='D'?'Deleted':g==='R'?'Renamed':'Changed')+'">'+g+'</span>'}
 else{if(!r.open)tail+='<span class="ct">'+r.c+'</span>';if(gdirs.has(r.p))tail+='<i class="gdot" title="Contains changes"></i>'}
 return'<div class="tr '+r.t+(on?' on':'')+(key===curRow?' cur':'')+'" data-k="'+esc(key)+'" data-t="'+r.t+'" data-p="'+esc(r.p)+'" title="'+esc(r.p)+'" style="padding-left:6px">'
  +(guide?'<span class="gd">'+guide+'</span>':'')+'<span class="ch">'+(r.t==='d'?(r.open?'▾':'▸'):'')+'</span><span class="nm">'+esc(r.name)+'</span>'+tail+'</div>'}
function renderTree(){const box=$('slist'),top=box.scrollTop,q=tfil.trim().toLowerCase();
 const paths=q?list.filter(p=>p.toLowerCase().includes(q)):list,out=[];flat(buildTree(paths),0,[],out,!!q);rowsFlat=out;
 box.innerHTML=(out.map(rowHTML).join('')||'<div class="gempty">'+(q?'No file matches “'+esc(tfil)+'”':'This folder has no files yet.')+'</div>')
  +(truncated&&!q?'<div class="gempty">Showing the first 5,000 files. Use the filter to find the rest.</div>':'');
 box.scrollTop=top}
function seedOpen(){if(openLoaded)return;rowsFlat.filter(r=>r.t==='d'&&r.depth===0).forEach(r=>openDirs.add(r.p));openLoaded=true}
function toggleDir(p){seedOpen();if(openDirs.has(p))openDirs.delete(p);else openDirs.add(p);saveOpen();renderTree()}
function allDirs(){const s=new Set();list.forEach(p=>{const parts=p.split('/');for(let i=1;i<parts.length;i++)s.add(parts.slice(0,i).join('/'))});return s}
function revealFile(p){const parts=p.split('/');if(parts.length<2){curRow='f:'+p;return}seedOpen();for(let i=1;i<parts.length;i++)openDirs.add(parts.slice(0,i).join('/'));saveOpen();curRow='f:'+p}
function scrollRow(){const el=$('slist').querySelector('.tr.cur,.tr.on');if(el)el.scrollIntoView({block:'nearest'})}
function renderSide(){$('side').dataset.s=stab;if(stab==='files'){renderTree();scrollRow()}else syms()}
$('slist').addEventListener('click',e=>{const r=e.target.closest('.tr');if(!r)return;curRow=r.dataset.k;if(r.dataset.t==='d')toggleDir(r.dataset.p);else open(r.dataset.p)});
$('slist').addEventListener('keydown',e=>{if(stab!=='files')return;const i=rowsFlat.findIndex(r=>r.t+':'+r.p===curRow),r=rowsFlat[i];
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();const n=clamp((i<0?0:i)+(e.key==='ArrowDown'?1:-1),0,rowsFlat.length-1);if(rowsFlat[n]){curRow=rowsFlat[n].t+':'+rowsFlat[n].p;renderTree();scrollRow()}}
 else if(e.key==='ArrowRight'&&r&&r.t==='d'&&!r.open){e.preventDefault();toggleDir(r.p)}
 else if(e.key==='ArrowLeft'&&r){e.preventDefault();if(r.t==='d'&&r.open)toggleDir(r.p);else for(let j=i-1;j>=0;j--)if(rowsFlat[j].t==='d'&&rowsFlat[j].depth<r.depth){curRow='d:'+rowsFlat[j].p;renderTree();scrollRow();break}}
 else if(e.key==='Enter'&&r){e.preventDefault();r.t==='d'?toggleDir(r.p):open(r.p)}});
$('sfil').addEventListener('input',()=>{tfil=$('sfil').value;renderTree()});
$('sfil').addEventListener('keydown',e=>{if(e.key==='Escape'){$('sfil').value='';tfil='';renderTree();$('slist').focus()}else if(e.key==='Enter'||e.key==='ArrowDown'){const r=rowsFlat.find(x=>x.t==='f');if(r){e.preventDefault();open(r.p)}}});
$('scoll').onclick=()=>{openDirs.clear();openLoaded=true;saveOpen();renderTree()};
$('sexp').onclick=()=>{allDirs().forEach(d=>openDirs.add(d));openLoaded=true;saveOpen();renderTree()};
$('snew').onclick=()=>{const w=$('snw');w.style.display=w.style.display==='block'?'none':'block';if(w.style.display==='block'){const inp=$('snf');inp.value=cur&&!files[cur].virtual&&cur.includes('/')?cur.slice(0,cur.lastIndexOf('/')+1):'';inp.focus();inp.setSelectionRange(inp.value.length,inp.value.length)}};
$('snf').addEventListener('keydown',async e=>{if(e.key==='Escape'){$('snw').style.display='none';return}if(e.key!=='Enter')return;const rel=$('snf').value.trim();if(!rel)return;const a=api();
 if(!a||!a.new_file){gnote('Creating files needs the Freeda backend',1);return}const r=await a.new_file(rel);if(r&&r.error){gnote(r.error,1);return}
 $('snw').style.display='none';await reloadList();files[rel]={text:'',lang:langOf(rel),dirty:false};open(rel)});
async function reloadList(){const a=api();if(!a)return;const r=await a.list_files();if(r&&r.files){list=r.files;truncated=!!r.truncated;renderSide()}}
function syms(){if(stab!=='sym')return;const f=files[cur];if(!f){$('slist').innerHTML='';return}
 const re=f.lang==='python'?/^(\s*)(class|def|async def)\s+(\w+)/gm:f.lang==='yaml'?/^()()([\w-]+):/gm:f.lang==='js'?/^(\s*)(?:export\s+(?:default\s+)?)?(?:async\s+)?(class|function|func|fn|interface|struct|type|enum)\s+(\w+)/gm:f.lang==='markdown'?/^()(#{1,6}) (.+)$/gm:null;
 const out=[];if(re){let m;while((m=re.exec(f.text))){const line=f.text.slice(0,m.index).split('\n').length;out.push({n:m[3],k:m[2]==='class'?'◆':'·',i:m[1].length,l:line})}}
 $('slist').innerHTML=out.map(s=>'<div class="it" style="padding-left:'+(9+s.i*3)+'px" data-l="'+s.l+'"><span class="g">'+s.k+'</span>'+esc(s.n)+'<small>'+s.l+'</small></div>').join('')||'<div class="gempty">No symbols in this file</div>';
 $('slist').querySelectorAll('.it').forEach(i=>i.onclick=()=>goLine(+i.dataset.l))}
function goLine(l){const lines=ta.value.split('\n');let o=0;for(let i=0;i<l-1;i++)o+=lines[i].length+1;ta.focus();ta.setSelectionRange(o,o);ta.scrollTop=Math.max(0,(l-4)*20.6);pos()}
document.querySelectorAll('#stabs button').forEach(b=>b.onclick=()=>{stab=b.dataset.s;document.querySelectorAll('#stabs button').forEach(x=>x.classList.toggle('on',x===b));renderSide()});

/* ---------- panel: output + terminals ---------- */
function log(t,c){$('tout').insertAdjacentHTML('beforeend','<div class="'+(c||'')+'">'+esc(t)+'</div>');$('tout').scrollTop=1e9}
function show(cls,on){document.body.classList.toggle(cls,!on);if(on)setTimeout(fitAll,30)}
function setPanel(p){document.body.dataset.panel=p;document.querySelectorAll('#ptabs button').forEach(b=>b.classList.toggle('on',b.dataset.p===p));
 show('not',true);if(p==='term'){if(!Object.keys(T).length&&api())newTerm(false);else setTimeout(()=>{fitAll();at&&at.xt&&at.xt.focus()},30)}}
function run(){const f=files[cur];if(!f||f.virtual)return;setPanel('out');log('› '+cur,'ok');const a=api();
 if(!a){setTimeout(()=>log('Process finished with exit code 0 (demo)','ok'),500);return}
 const go=()=>a.run(cur).then(r=>{if(r.out)log(r.out,r.code?'er':'');log('exit '+r.code,r.code?'er':'ok')});
 f.dirty?a.write(cur,f.text).then(()=>{f.dirty=false;renderTabs();go()}):go()}
$('run').onclick=run;
document.querySelectorAll('#ptabs button').forEach(b=>b.onclick=()=>setPanel(b.dataset.p));

/* xterm.js is fetched on first use; without it a line-mode fallback still drives the shell. */
const XT='https://cdn.jsdelivr.net/npm/@xterm/';let xtP=null;
function loadXterm(){if(xtP)return xtP;xtP=new Promise(res=>{const l=document.createElement('link');l.rel='stylesheet';l.href=XT+'xterm@5.5.0/css/xterm.css';document.head.appendChild(l);
 const add=src=>new Promise((ok,no)=>{const e=document.createElement('script');e.src=src;e.onload=ok;e.onerror=no;document.head.appendChild(e)});
 add(XT+'xterm@5.5.0/lib/xterm.js').then(()=>add(XT+'addon-fit@0.10.0/lib/addon-fit.js')).then(()=>res(!!(window.Terminal&&window.FitAddon))).catch(()=>res(false));
 setTimeout(()=>res(!!(window.Terminal&&window.FitAddon)),10000)});return xtP}
const TTHEME={background:'rgba(0,0,0,0)',foreground:'#d5def5',cursor:'#9fd3ff',cursorAccent:'#0a1124',selectionBackground:'rgba(138,180,255,.32)',
 black:'#1b2133',red:'#f87171',green:'#86efac',yellow:'#fcd34d',blue:'#8ab4ff',magenta:'#c4b5fd',cyan:'#67e8f9',white:'#e2e8f0',
 brightBlack:'#55658a',brightRed:'#fca5a5',brightGreen:'#bbf7d0',brightYellow:'#fde68a',brightBlue:'#b5ceff',brightMagenta:'#ddd6fe',brightCyan:'#a5f3fc',brightWhite:'#ffffff'};
const ANSI=/\x1b\[[0-9;?]*[ -\/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[=>]|\r(?!\n)/g;
let T={},SID={},TB={},groups=[],at=null,tseq=0;
function tWrite(t,d){if(t.xt)t.xt.write(d);else if(t.pre){t.pre.textContent+=d.replace(ANSI,'');if(t.pre.textContent.length>200000)t.pre.textContent=t.pre.textContent.slice(-150000);t.pre.scrollTop=1e9}}
function tSend(t,d){const a=api();if(a&&t.sid&&!t.dead)a.term_write(t.sid,d)}
async function newTerm(split){const a=api();document.body.dataset.panel='term';show('not',true);
 document.querySelectorAll('#ptabs button').forEach(b=>b.classList.toggle('on',b.dataset.p==='term'));
 if(!a){$('tstack').innerHTML='<div id="tempty">Terminals need the Freeda backend.</div>';return}
 const t={k:++tseq,title:'zsh',sid:'',dead:false,cols:0,rows:0};const pane=document.createElement('div');pane.className='tpane';t.pane=pane;
 const g=split&&at?groups.find(x=>x.includes(at)):null;if(g)g.splice(g.indexOf(at)+1,0,t);else groups.push([t]);
 T[t.k]=t;at=t;renderTerms();
 const ok=await loadXterm();
 if(ok){t.xt=new Terminal({fontFamily:'"SF Mono",Menlo,Monaco,monospace',fontSize:12,lineHeight:1.18,cursorBlink:true,allowTransparency:true,
   theme:TTHEME,scrollback:8000,macOptionIsMeta:true,allowProposedApi:true});t.fit=new FitAddon.FitAddon();t.xt.loadAddon(t.fit);t.xt.open(pane);
  t.xt.onData(d=>tSend(t,d));t.xt.onTitleChange(x=>{t.title=(x||'zsh').slice(0,40);renderTerms()});
  t.xt.textarea&&t.xt.textarea.addEventListener('focus',()=>{if(at!==t){at=t;renderTerms()}});
  try{t.fit.fit()}catch(e){}}
 else{pane.innerHTML='<div class="tfb"><pre></pre><input placeholder="xterm.js could not load (offline?) — type a command and press Enter" spellcheck="false"></div>';
  t.pre=pane.querySelector('pre');const inp=pane.querySelector('input');
  inp.addEventListener('keydown',e=>{if(e.key==='Enter'){tSend(t,inp.value+'\r');inp.value=''}else if(e.ctrlKey&&e.key.length===1){e.preventDefault();tSend(t,String.fromCharCode(e.key.toUpperCase().charCodeAt(0)-64))}})}
 const cols=t.xt?t.xt.cols:100,rows=t.xt?t.xt.rows:30;t.cols=cols;t.rows=rows;
 const r=await a.term_create(cols,rows);
 if(!r||!r.ok){tWrite(t,'\x1b[31mCould not start a shell: '+((r&&r.error)||'unknown error')+'\x1b[0m\r\n');t.dead=true;renderTerms();return}
 t.sid=r.id;t.title=r.title||'zsh';SID[r.id]=t;(TB[r.id]||[]).forEach(d=>tWrite(t,d));delete TB[r.id];
 renderTerms();if(t.xt)t.xt.focus();else pane.querySelector('input').focus()}
function renderTerms(){const st=$('tstack'),all=Object.values(T);const g=groups.find(x=>x.includes(at))||groups[0]||[];
 const em=$('tempty');if(em)em.remove();
 all.forEach(t=>{t.pane.style.display=g.includes(t)?'':'none';t.pane.classList.toggle('on',t===at&&g.length>1)});g.forEach(t=>st.appendChild(t.pane));
 if(!all.length)st.insertAdjacentHTML('beforeend','<div id="tempty">No terminals open.<br><button id="tfirst">＋ New terminal</button> &nbsp;·&nbsp; Ctrl+`</div>');
 const f=$('tfirst');if(f)f.onclick=()=>newTerm(false);
 document.body.classList.toggle('multi',all.length>1);
 $('tlist').innerHTML=groups.map(gr=>gr.map((t,i)=>'<div class="ti'+(t===at?' on':'')+(t.dead?' dead':'')+'" data-k="'+t.k+'"><span class="gl">'+(gr.length<2?'›':i===0?'┌':i===gr.length-1?'└':'├')+'</span><span class="nm">'+esc(t.title)+' '+t.k+'</span><span class="k" data-kill="'+t.k+'" title="Kill">✕</span></div>').join('')).join('');
 $('tlist').querySelectorAll('.ti').forEach(e=>e.onclick=ev=>{const t=T[e.dataset.k];if(!t)return;if(ev.target.dataset.kill){killTerm(t);return}at=t;renderTerms();t.xt?t.xt.focus():0});
 requestAnimationFrame(fitAll)}
function killTerm(t){if(!t)return;const a=api();if(a&&t.sid&&!t.dead)a.term_kill(t.sid);
 if(t.xt)t.xt.dispose();t.pane.remove();delete T[t.k];if(t.sid)delete SID[t.sid];
 groups=groups.map(g=>g.filter(x=>x!==t)).filter(g=>g.length);
 if(at===t){const all=Object.values(T);at=all[all.length-1]||null}renderTerms();if(at&&at.xt)at.xt.focus()}
function killAllTerms(){Object.values(T).forEach(killTerm)}
let fitTimer=0;
function fitAll(){if(document.body.classList.contains('not'))return;Object.values(T).forEach(t=>{if(!t.fit||t.pane.style.display==='none'||!t.pane.offsetWidth)return;
 try{t.fit.fit()}catch(e){return}if(t.sid&&!t.dead&&(t.xt.cols!==t.cols||t.xt.rows!==t.rows)){t.cols=t.xt.cols;t.rows=t.xt.rows;const a=api();a&&a.term_resize(t.sid,t.cols,t.rows)}})}
new ResizeObserver(()=>{clearTimeout(fitTimer);fitTimer=setTimeout(fitAll,40)}).observe($('tbody'));
$('tnew').onclick=()=>newTerm(false);$('tsplit').onclick=()=>newTerm(true);$('tkill').onclick=()=>killTerm(at);
$('tclr').onclick=()=>{if(document.body.dataset.panel==='out')$('tout').innerHTML='';else if(at&&at.xt)at.xt.clear();else if(at&&at.pre)at.pre.textContent=''};
$('tmaxb').onclick=()=>{document.body.classList.toggle('tmax');setTimeout(fitAll,30)};$('thide').onclick=()=>show('not',false);
$('tgrip').onmousedown=e=>{e.preventDefault();const y0=e.clientY,h0=$('term').offsetHeight,max=$('ed').offsetHeight-80;
 const mv=ev=>{$('term').style.setProperty('--th',clamp(h0+y0-ev.clientY,90,max)+'px')};const up=()=>{removeEventListener('mousemove',mv);removeEventListener('mouseup',up);fitAll()};
 addEventListener('mousemove',mv);addEventListener('mouseup',up)};
document.body.dataset.panel='term';

/* Python -> page events (terminal output, chat stream) */
window.ideEvent=(kind,p)=>{p=p||{};
 if(kind==='term_data'){const t=SID[p.id];if(t)tWrite(t,p.data||'');else(TB[p.id]=TB[p.id]||[]).push(p.data||'')}
 else if(kind==='term_exit'){const t=SID[p.id];if(!t)return;if(p.code===0){killTerm(t);return}t.dead=true;
  tWrite(t,'\r\n\x1b[2m[process exited'+(p.code==null?'':' with code '+p.code)+']\x1b[0m\r\n');renderTerms()}
 else if(kind==='chat')chatEvent(p)};

/* ---------- Freeda panel: chat with OpenCode or Freeda's own models ---------- */
const __ls={};function lsGet(k){try{const v=localStorage.getItem(k);return v==null?(k in __ls?__ls[k]:null):v}catch(e){return k in __ls?__ls[k]:null}}
function lsSet(k,v){__ls[k]=String(v);try{localStorage.setItem(k,v)}catch(e){}}
let fstate='idle',backends=[],backend=lsGet('ide.backend')||'opencode',ocSession='',turnId=0,turn=null,cbusy=false;
const BE=()=>backends.find(b=>b.id===backend)||{id:backend,label:backend,model:''};
function ctx(){const sel=ta.value.slice(ta.selectionStart,ta.selectionEnd),b=BE();
 $('ctx').innerHTML='<span class="a">'+esc(cur?cur.split('/').pop():'no file')+'</span>'+(sel?'<span class="a">selection · '+sel.split('\n').length+' lines</span>':'<span>'+(backend==='opencode'?'file path':'whole file')+'</span>')+
  '<span title="'+esc(b.model||'')+'">'+esc((b.model||'').split('/').pop()||b.label)+'</span>'+(backend==='opencode'&&ocSession?'<span title="'+esc(ocSession)+'">session …'+esc(ocSession.slice(-6))+'</span>':'')}
function msg(html,cls){const d=document.createElement('div');d.className='m '+(cls||'');d.innerHTML=html;$('msgs').appendChild(d);$('msgs').scrollTop=1e9;return d}
const inl=s=>esc(s).replace(/`([^`\n]+)`/g,'<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>').replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g,'$1<em>$2</em>').replace(/\[([^\]\n]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2" target="_blank">$1</a>');
const CODES=[];
function md(src){let out='',last=0,m;const re=/```([\w+#.-]*)[^\n]*\n([\s\S]*?)(?:```|$)/g;
 const text=t=>t.split('\n').map(l=>{let h=l.match(/^#{1,6}\s+(.*)/);if(h)return'<span class="h">'+inl(h[1])+'</span>';
  h=l.match(/^(\s*)[-*+]\s+(.*)/);if(h)return h[1].replace(/ /g,'&nbsp;')+'• '+inl(h[2]);return inl(l)}).join('<br>').replace(/(<br>){3,}/g,'<br><br>');
 while((m=re.exec(src))){out+=text(src.slice(last,m.index).replace(/^\n+|\n+$/g,''));const lang=(m[1]||'').toLowerCase(),code=m[2].replace(/\n$/,'');
  const L={py:'python',python:'python',yaml:'yaml',yml:'yaml',md:'markdown',markdown:'markdown'}[lang];CODES.push(code);
  out+='<div class="cb"><div class="cbh"><span>'+esc(lang||'code')+'</span><button data-cb="copy" data-i="'+(CODES.length-1)+'">Copy</button><button data-cb="ins" data-i="'+(CODES.length-1)+'">Insert</button><button data-cb="rep" data-i="'+(CODES.length-1)+'" title="Replace the selection (or insert at the cursor)">Apply</button></div><pre>'+(L?hl(code,L):esc(code))+'</pre></div>';last=re.lastIndex}
 return out+text(src.slice(last).replace(/^\n+/,''))}
$('msgs').addEventListener('click',e=>{const b=e.target.closest('button[data-cb]');if(b){const code=CODES[+b.dataset.i];if(code==null)return;
  if(b.dataset.cb==='copy'){copyText(code);b.textContent='Copied ✓'}
  else if(!cur){b.textContent='Open a file first'}
  else{const s0=ta.selectionStart,s1=b.dataset.cb==='rep'?ta.selectionEnd:ta.selectionStart;ta.focus();ta.setRangeText(code,s0,s1,'end');ta.dispatchEvent(new Event('input'));b.textContent=b.dataset.cb==='rep'?'Applied ✓':'Inserted ✓'}
  setTimeout(()=>b.textContent={copy:'Copy',ins:'Insert',rep:'Apply'}[b.dataset.cb],1600);return}
 const tc=e.target.closest('.tc');if(tc)tc.classList.toggle('open')});
function copyText(t){if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).catch(()=>fallbackCopy(t));else fallbackCopy(t)}
function fallbackCopy(t){const x=document.createElement('textarea');x.value=t;document.body.appendChild(x);x.select();try{document.execCommand('copy')}catch(e){}x.remove()}
function setF(s,t){fstate=s;$('fs').textContent=t}
function setBusy(on){cbusy=on;document.body.classList.toggle('cbusy',on)}
function nearBottom(){const m=$('msgs');return m.scrollHeight-m.scrollTop-m.clientHeight<80}
function stick(was){if(was)$('msgs').scrollTop=1e9}
function newTurn(){const el=msg('','a');turn={el,seg:null,text:'',rs:null,tools:{},raf:0,dots:null};turn.dots=document.createElement('div');turn.dots.className='stopped dots';turn.dots.textContent='thinking';el.appendChild(turn.dots);return turn}
function seg(){if(!turn.seg){turn.seg=document.createElement('div');turn.text='';turn.el.insertBefore(turn.seg,turn.dots)}return turn.seg}
function paintSeg(){if(!turn||!turn.seg)return;const was=nearBottom();turn.seg.innerHTML=md(turn.text);turn.raf=0;stick(was)}
function addNode(n){const was=nearBottom();turn.el.insertBefore(n,turn.dots);turn.seg=null;stick(was)}
function chatEvent(p){if(p.turn<turnId)return;turnId=p.turn;if(!turn)newTurn();const t=turn,was=nearBottom();
 if(p.type==='start'){setF('thinking',(p.model||BE().label)+' · thinking…')}
 else if(p.type==='text'){seg();t.text+=p.text||'';if(!t.raf)t.raf=requestAnimationFrame(paintSeg);setF('speaking','Writing…');t.dots.textContent=''}
 else if(p.type==='reasoning'){if(!t.rs||t.seg){t.rs=document.createElement('details');t.rs.className='rs';t.rs.innerHTML='<summary>Thinking…</summary><div></div>';addNode(t.rs)}
  const d=t.rs.querySelector('div');d.textContent+=p.text||'';d.scrollTop=1e9}
 else if(p.type==='tool_start'){const n=document.createElement('div');n.className='tc';const arg=p.args?(typeof p.args==='string'?p.args:(p.args.filePath||p.args.path||p.args.command||p.args.pattern||p.args.url||JSON.stringify(p.args))):'';
  n.innerHTML='<i class="st"></i><b>'+esc(p.name||'tool')+'</b><span class="ar">'+esc(String(arg).replace(/^\/.*?\/([^/]+\/[^/]+)$/,'…/$1'))+'</span>';const o=document.createElement('pre');o.className='tco';
  addNode(n);t.el.insertBefore(o,t.dots);t.tools[p.id||p.name]={n,o};t.rs=null;t.dots.textContent='working'}
 else if(p.type==='tool_end'){const x=t.tools[p.id||p.name];if(x){x.n.classList.add(p.error?'er':'ok');x.o.textContent=p.result||'(no output)'}if(/^(edit|write|patch|multiedit)/i.test(p.name||'')){reloadOpen();reloadList();gSoon()}}
 else if(p.type==='session'){ocSession=p.id||'';ctx()}
 else if(p.type==='notice'){const n=document.createElement('div');n.className='note';n.textContent='↻ '+(p.error||'')+' — trying the next model';addNode(n)}
 else if(p.type==='error'){const n=document.createElement('div');n.className=p.stopped?'stopped':'err';n.textContent=p.stopped?'Stopped.':'⚠ '+(p.error||'error');addNode(n)}
 else if(p.type==='done'){if(t.raf){cancelAnimationFrame(t.raf);paintSeg()}t.dots.remove();if(!t.el.textContent.trim()&&!t.el.querySelector('.cb'))t.el.innerHTML='<span class="stopped">(no reply)</span>';
  turn=null;setBusy(false);gSoon();setF('speaking','Done');setTimeout(()=>{if(!cbusy)setF('idle',BE().label+' · ready')},1200)}
 stick(was)}
function reloadOpen(){const a=api();if(!a)return;Object.keys(files).forEach(p=>{if(files[p].dirty||files[p].virtual)return;a.read(p).then(r=>{if(r&&r.text!=null&&r.text!==files[p].text){files[p].text=r.text;if(p===cur){const s0=ta.selectionStart;ta.value=r.text;ta.setSelectionRange(s0,s0);paint()}}})})}
function demo(text,c){const f=files[c.file]||{text:''},sy=[...f.text.matchAll(/^\s*(?:class|def)\s+(\w+)/gm)].map(m=>m[1]);const t=text.toLowerCase();
 if(/test/.test(t)){const cls=sy[0]||'module';return'Here’s a starting test for `'+cls+'`:\n\n```python\ndef test_'+cls.toLowerCase()+'_smoke():\n    assert True  # TODO: assert real behaviour\n```'}
 if(/doc/.test(t))return'`'+(sy[1]||'your functions')+'` has no docstring. I’d describe inputs, return value and side effects in one line each.';
 if(/bug|fix/.test(t))return'No syntax problems found in **'+c.file+'**. One thing to check: unused names and missing return values in `'+(sy[sy.length-1]||'the last function')+'`.';
 return'**'+c.file+'** is '+f.text.split('\n').length+' lines and defines '+(sy.length?sy.slice(0,5).map(s=>'`'+s+'`').join(', '):'no classes or functions')+'. (Demo mode — open the IDE from Freeda to talk to a real model.)'}
async function ask(text){text=text.trim();if(!text)return;const s0=ta.selectionStart,sel=ta.value.slice(s0,ta.selectionEnd);
 const c={file:(files[cur]&&files[cur].virtual)?'':cur,selection:sel,lang:files[cur]?files[cur].lang:'',line:sel?ta.value.slice(0,s0).split('\n').length:0};
 msg(esc(text)+(sel?'<div class="uctx">↳ '+sel.split('\n').length+' selected lines of '+esc(cur.split('/').pop())+'</div>':''),'u');$('q').value='';
 const a=api();if(turn){turn.dots.remove();turn=null}
 if(!a){setF('thinking','Reasoning…');setTimeout(()=>{msg('<div>'+md(demo(text,c))+'</div>','a');setF('idle','Demo · ready')},700);return}
 newTurn();setBusy(true);setF('thinking','Sending to '+BE().label+'…');
 let r;try{r=await a.chat(text,c,backend)}catch(e){r={ok:false,error:String(e)}}
 if(!r||!r.ok){chatEvent({turn:turnId,type:'error',error:(r&&r.error)||'could not start'});chatEvent({turn:turnId,type:'done'});return}
 if(r.turn>turnId)turnId=r.turn}
$('go').onclick=()=>ask($('q').value);$('q').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing)ask($('q').value)});
document.querySelectorAll('.q').forEach(b=>b.onclick=()=>ask(b.textContent));
$('cstop').onclick=()=>{const a=api();if(a)a.chat_stop()};
$('cnew').onclick=()=>{const a=api();if(a)a.chat_new();ocSession='';turn=null;setBusy(false);$('msgs').innerHTML='';greet();ctx()};
$('be').onchange=()=>{backend=$('be').value;lsSet('ide.backend',backend);footModel();ctx();setF('idle',BE().label+' · ready')};
function footModel(){const b=BE();$('fm').innerHTML='<i></i>'+esc(b.label+(b.model?' · '+String(b.model).split('/').pop():''))}
function loadBackends(sess){const a=api();if(!a){backends=[{id:'opencode',label:'Demo',model:'offline'}];backend='opencode';fillBackends();return}
 a.chat_backends().then(r=>{backends=(r&&r.backends)||[];const oc=backends.find(b=>b.id==='opencode');if(oc&&oc.session)ocSession=oc.session;
  if(sess){backend='opencode'}if(!backends.find(b=>b.id===backend))backend=(r&&r.default)||'opencode';fillBackends()}).catch(()=>fillBackends())}
function fillBackends(){$('be').innerHTML=backends.map(b=>'<option value="'+esc(b.id)+'">'+esc(b.label)+(b.model?' — '+esc(String(b.model).split('/').pop()):'')+'</option>').join('');
 $('be').value=backend;footModel();ctx();if(!cbusy)setF('idle',BE().label+' · ready')}
function greet(){msg('<div>'+md(ocSession&&backend==='opencode'?'Continuing OpenCode session `…'+ocSession.slice(-6)+'` in this project. Ask a question or tell it what to change.':
 'Hi — pick **OpenCode** (works on the project itself: reads, edits, runs) or one of **Freeda’s models** (answers with the open file as context). Select code to focus the question. ⌘K jumps anywhere, Ctrl+` opens a terminal.')+'</div>','a')}

/* small Freeda orb: same state hues as the launcher */
const HUE={idle:214,thinking:268,speaking:200};let hue=214,rot=0;
const oc=$('oc').getContext('2d'),PT=[];for(let i=0;i<110;i++){const y=1-2*i/109,r=Math.sqrt(1-y*y),t=i*2.39996;PT.push([Math.cos(t)*r,y,Math.sin(t)*r])}
function orb(t){const s=60,R=24;oc.setTransform(2,0,0,2,0,0);oc.clearRect(0,0,s,s);hue+=(HUE[fstate]-hue)*.05;rot+=fstate==='thinking'?.03:.008;const h=hue.toFixed(0);
 document.documentElement.style.setProperty('--h',h);
 let g=oc.createRadialGradient(s/2,s/2,0,s/2,s/2,R);g.addColorStop(0,'rgba(4,10,28,.7)');g.addColorStop(.85,'hsla('+h+',100%,42%,.3)');g.addColorStop(1,'hsla('+h+',100%,58%,.5)');oc.fillStyle=g;oc.beginPath();oc.arc(s/2,s/2,R,0,TAU);oc.fill();
 oc.globalCompositeOperation='lighter';const c=Math.cos(rot),n=Math.sin(rot);
 PT.forEach(p=>{const x=p[0]*c+p[2]*n,z=-p[0]*n+p[2]*c;oc.fillStyle='hsla('+h+',95%,72%,'+(.15+.85*(z+1)/2)+')';oc.beginPath();oc.arc(s/2+x*R,s/2+p[1]*R,.8,0,TAU);oc.fill()});
 oc.lineWidth=1.4;oc.strokeStyle='hsla('+h+',100%,72%,.9)';oc.beginPath();oc.arc(s/2,s/2,R,0,TAU);oc.stroke();
 oc.save();oc.translate(s/2,s/2);oc.rotate(rot*.6+.5);oc.scale(1,.3);oc.lineWidth=.9;oc.strokeStyle='hsla('+h+',100%,76%,.5)';oc.beginPath();oc.arc(0,0,R*1.22,.3,TAU-.5);oc.stroke();oc.restore();
 oc.globalCompositeOperation='source-over';requestAnimationFrame(orb)}
requestAnimationFrame(orb);

/* ---------- palette + shortcuts ---------- */
const CMD=[['Run file','run'],['Save','save'],['New terminal','term'],['Split terminal','split'],['Kill terminal','kill'],['Toggle files','B'],['Toggle git panel','G'],['New file','newfile'],['Git: refresh','gitref'],['Git: fetch','gitfetch'],['Git: write commit message','gitmsg'],['Toggle panel','J'],['Toggle Freeda panel','L'],['New chat','chat'],['Close IDE','close']];
let pi=0,pm=[];
function palette(){const q=$('cpi').value.toLowerCase();pm=[...list.filter(p=>p.toLowerCase().includes(q)).map(p=>({t:p,s:'file',f:()=>open(p)})),
 ...CMD.filter(c=>c[0].toLowerCase().includes(q)).map(c=>({t:c[0],s:c[1],f:()=>act(c[1])}))].slice(0,40);pi=clamp(pi,0,Math.max(0,pm.length-1));
 $('cpl').innerHTML=pm.map((x,i)=>'<div class="'+(i===pi?'on':'')+'" data-i="'+i+'">'+esc(x.t)+'<small>'+esc(x.s)+'</small></div>').join('');
 $('cpl').querySelectorAll('div').forEach(d=>d.onclick=()=>{closePal();pm[d.dataset.i].f()})}
function openPal(){$('cp').style.display='flex';$('cpi').value='';pi=0;palette();$('cpi').focus()}
function closePal(){$('cp').style.display='none';ta.focus()}
function setFreeda(on,save){document.body.classList.toggle('nop',!on);$('tf').classList.toggle('on',on);if(save){const a=api();if(a&&a.ui_set)a.ui_set('freeda',on?'1':'0')}setTimeout(fitAll,40)}
function toggleFreeda(){setFreeda(document.body.classList.contains('nop'),true)}
function act(k){if(k==='run')run();else if(k==='save')save();else if(k==='term')newTerm(false);else if(k==='split')newTerm(true);else if(k==='kill')killTerm(at);else if(k==='chat')$('cnew').click();else if(k==='close')closeIDE();
 else if(k==='B'){document.body.classList.toggle('nos')}else if(k==='G'){toggleGit()}else if(k==='newfile'){document.body.classList.remove('nos');$('snew').click()}else if(k==='gitref'){gRefresh()}else if(k==='gitfetch'){$('gfetch').click()}else if(k==='gitmsg'){if(HASGIT){document.body.classList.remove('nog');gTab('changes');aiMessage()}}else if(k==='J'){const hid=document.body.classList.contains('not');if(hid)setPanel(document.body.dataset.panel||'term');else show('not',false)}else if(k==='L'){toggleFreeda()}setTimeout(fitAll,40)}
$('cpi').addEventListener('input',()=>{pi=0;palette()});
$('cpi').addEventListener('keydown',e=>{if(e.key==='ArrowDown'){pi=(pi+1)%pm.length;palette();e.preventDefault()}else if(e.key==='ArrowUp'){pi=(pi-1+pm.length)%pm.length;palette();e.preventDefault()}
 else if(e.key==='Enter'&&pm[pi]){closePal();pm[pi].f()}else if(e.key==='Escape')closePal()});
$('cp').onclick=e=>{if(e.target===$('cp'))closePal()};
document.addEventListener('keydown',e=>{if(e.ctrlKey&&(e.key==='`'||e.code==='Backquote')){e.preventDefault();e.shiftKey||!Object.keys(T).length?newTerm(false):setPanel('term');return}
 if(e.key==='Escape'&&EMBED&&$('cp').style.display!=='flex'&&!e.target.closest('.xterm,.tfb')){closeIDE();return}
 if(e.target.closest&&e.target.closest('.xterm,.tfb')&&!e.metaKey)return;
 if(!(e.metaKey||e.ctrlKey))return;const k=e.key.toLowerCase();
 if(k==='k'){e.preventDefault();openPal()}else if(k==='s'){e.preventDefault();save()}else if(k==='r'){e.preventDefault();run()}
 else if(['b','j','l','g'].includes(k)){e.preventDefault();act(k.toUpperCase())}});
$('tf').onclick=()=>act('L');
function closeIDE(){if(EMBED){try{window.parent.closeIDE()}catch(e){}return}const a=api();if(a)a.close()}
$('cl').onclick=closeIDE;

/* ---------- git panel ---------- */
const HASGIT=typeof GKON!=='undefined';
const G={st:null,log:null,br:null,wt:null,tab:lsGet('ide.gtab')||'changes',limit:120,sel:'',detail:null,ai:null,busy:0,t:0,err:'',aibusy:''};
async function gcall(n,...a){const x=api();if(!x||!x[n])return{ok:false,error:'Git needs the Freeda backend'};try{return await x[n](...a)}catch(e){return{ok:false,error:String(e&&e.message||e)}}}
let gtimer=0;
function gnote(t,bad){const e=$('gnote');if(!e)return;e.textContent=bad?gkNice(t):t;e.className=bad?'bad':'';e.style.opacity=1;clearTimeout(gtimer);gtimer=setTimeout(()=>{e.style.opacity=0},bad?6000:2600)}
function gSoon(){if(!HASGIT)return;clearTimeout(G.t);G.t=setTimeout(()=>gRefresh(),350)}
function gReset(){G.st=G.log=G.br=G.wt=null;G.sel='';G.detail=null;G.ai=null;gmap={};gdirs=new Set();if(HASGIT){$('gmsg').value='';renderGit()}}
function applyStatus(){gmap={};gdirs=new Set();const st=G.st;
 if(st&&st.repo){st.files.forEach(f=>{const l=gkLetter(f);gmap[f.path]=l;const parts=f.path.split('/');for(let i=1;i<parts.length;i++)gdirs.add(parts.slice(0,i).join('/'))})}
 const ab=st&&st.repo?(st.ahead?' ↑'+st.ahead:'')+(st.behind?' ↓'+st.behind:''):'';
 $('tg').textContent=st&&st.repo?'⎇ '+(st.detached?(st.oid||'').slice(0,7):st.branch):'⎇ git';
 $('fbr').textContent=st&&st.repo?'⎇ '+(st.detached?'detached':st.branch)+ab+(st.changed?' · '+st.changed+' change'+(st.changed>1?'s':''):''):'';
 if(stab==='files')renderTree()}
async function gRefresh(){if(!HASGIT||G.busy)return;G.busy=1;
 try{const st=await gcall('git_status');G.st=st&&st.ok?st:null;G.err=st&&!st.ok?(st.error||''):'';applyStatus();
  if(G.st&&G.st.repo){if(G.tab==='graph')await gLoadLog();else if(G.tab==='branches')await gLoadBr();else if(G.tab==='trees')await gLoadWt()}}
 finally{G.busy=0}renderGit()}
async function gLoadLog(){const r=await gcall('git_log',G.limit,'');G.log=r.ok?r.commits:[];if(!r.ok)gnote(r.error||'Could not read history',1)}
async function gLoadBr(){const r=await gcall('git_branches');G.br=r.ok?r:{local:[],remote:[]}}
async function gLoadWt(){const r=await gcall('git_worktrees');G.wt=r.ok?r:{worktrees:[]}}
function gTab(t){G.tab=t;lsSet('ide.gtab',t);document.body.dataset.g=t;document.querySelectorAll('#gtabs button').forEach(b=>b.classList.toggle('on',b.dataset.g===t));gRefresh()}
const gDir=p=>p.includes('/')?p.slice(0,p.lastIndexOf('/')+1):'';
function fileRow(f,staged){const l=staged?(f.x&&f.x!=='.'?f.x:'M'):(f.conflict?'X':f.untracked?'U':f.y);
 return'<div class="gf" data-a="diff" data-p="'+gkE(f.path)+'" data-staged="'+(staged?1:0)+'" title="'+gkE(f.path)+'"><span class="gs '+l+'">'+l+'</span><span class="gn">'+gkE(baseName(f.path))+'</span><span class="gp">'+gkE(gDir(f.path))+'</span>'
  +'<span class="ga"><button data-a="'+(staged?'unstage':'stage')+'" data-p="'+gkE(f.path)+'" title="'+(staged?'Unstage':'Stage')+'">'+(staged?'−':'+')+'</button></span></div>'}
function renderChanges(){const st=G.st,staged=st.files.filter(f=>f.x&&f.x!=='.'&&f.x!=='?'),open_=st.files.filter(f=>f.untracked||(f.y&&f.y!=='.'));
 let h='';
 if(!st.files.length)h+='<div class="gempty">Everything is committed. Edit a file and it shows up here.</div>';
 if(staged.length)h+='<div class="gsec"><b>Staged</b><span>'+staged.length+'</span><span class="sp"></span><button data-a="unstage-all">Unstage all</button></div>'+staged.map(f=>fileRow(f,true)).join('');
 if(open_.length)h+='<div class="gsec"><b>Changes</b><span>'+open_.length+'</span><span class="sp"></span><button data-a="stage-all">Stage all</button></div>'+open_.map(f=>fileRow(f,false)).join('');
 const b=$('gcom');b.textContent=st.staged?'Commit '+st.staged+' staged':st.changed?'Stage all & commit':'Commit';b.disabled=!st.changed;
 $('gai2').disabled=!st.changed;$('gai1').disabled=!st.changed;
 return h}
function renderGraph(){let h='';
 if(G.detail){const d=G.detail;h+='<div class="gcd"><div class="gch"><b>'+d.short+'</b><span>'+gkE(d.author)+' · '+gkRel(d.ts)+' ago</span><button class="tb" data-a="close-detail" title="Close">✕</button></div><div class="gcm">'+gkE(d.message)+'</div>'
  +d.files.slice(0,60).map(f=>'<div class="gf" data-a="cdiff" data-p="'+gkE(f.path)+'" data-sha="'+d.sha+'"><span class="gs '+f.status+'">'+f.status+'</span><span class="gn">'+gkE(baseName(f.path))+'</span><span class="gp">'+gkE(gDir(f.path))+'</span>'+(f.add==null?'':'<span class="fs"><span class="a">+'+f.add+'</span><span class="d">−'+f.del+'</span></span>')+'</div>').join('')
  +'<div class="gca"><button class="gb ai" data-a="explain" data-sha="'+d.sha+'"'+(G.aibusy==='explain'?' disabled':'')+'>✦ Explain this commit</button></div></div>'}
 const c=G.log||[];
 h+=c.length?gkGraphHTML(c,gkE,{author:false,maxRefs:1,sha:false})+(c.length>=G.limit?'<div class="gca" style="padding:8px 10px"><button class="gb" data-a="more">Show more history</button></div>':''):'<div class="gempty">No commits yet. Stage your files and make the first one in the Changes tab.</div>';
 return h}
function renderBranches(){const b=G.br||{local:[],remote:[]};
 return'<div class="gca" style="padding:6px 8px 0"><input id="gnb" placeholder="New branch from here…" spellcheck="false" autocomplete="off"><button class="gb ai" data-a="prdesc"'+(G.aibusy==='prdesc'?' disabled':'')+' title="Describe this branch for a pull request">✦ Describe</button></div>'+gkBranchesHTML(b,{max:40})}
function renderTrees(){return'<div style="padding:6px 6px 0">'+gkWorktreesHTML(G.wt||{worktrees:[]})+'</div><div class="gempty">Click a worktree to open it here. Freeda’s own coding tasks live under <code>freeda-code/</code>.</div>'}
function renderGit(){if(!HASGIT)return;const st=G.st;document.body.dataset.g=G.tab;
 const head=$('gbr'),body=$('gbody');
 if(!st||!st.repo){head.innerHTML='<b>Git</b>';body.innerHTML='<div class="gempty">'+(G.err?gkE(G.err):'This folder is not a git repository, so there is nothing to track here yet.')+'</div>';$('gcommit').style.display='none';$('gai').innerHTML='';
  document.querySelectorAll('#gtabs i').forEach(i=>i.remove());return}
 $('gcommit').style.display='';
 head.innerHTML='<b title="'+gkE(st.upstream||'No upstream')+'">'+gkE(st.detached?'detached @ '+(st.oid||'').slice(0,7):st.branch)+'</b>'+(st.ahead||st.behind?'<span class="ab">'+(st.ahead?'<span class="up">↑'+st.ahead+'</span>':'')+(st.behind?' <span class="dn">↓'+st.behind+'</span>':'')+'</span>':'');
 const cb=document.querySelector('#gtabs [data-g=changes]');cb.innerHTML='Changes'+(st.changed?'<i>'+st.changed+'</i>':'');
 const top=body.scrollTop;
 body.innerHTML=G.tab==='changes'?renderChanges():G.tab==='graph'?renderGraph():G.tab==='branches'?renderBranches():renderTrees();body.scrollTop=top;
 if(G.tab==='graph'&&G.sel)document.querySelectorAll('#gbody .gkr').forEach(x=>x.classList.toggle('on',x.dataset.sha===G.sel));
 $('gai').innerHTML=G.ai?'<div class="aic"><div class="aih"><span>✦ '+gkE(G.ai.title)+'</span><button data-a="copy-ai">Copy</button><button data-a="close-ai">✕</button></div><div class="aib">'+gkAIHTML(G.ai.text)+'</div></div>':''}
async function openDiff(path,staged,sha){const r=await gcall('git_diff',path,!!staged,sha||'');if(!r.ok){gnote(r.error||'Could not read that diff',1);return}
 const key='git:'+(sha?sha.slice(0,7):staged?'staged':'wt')+':'+path;
 files[key]={text:(r.text||'(no differences)')+(r.truncated?'\n… (truncated)':''),lang:'diff',dirty:false,virtual:true,title:'± '+baseName(path)+(sha?' @'+sha.slice(0,7):staged?' (staged)':'')};
 if(cur===key){ta.value=files[key].text;paint()}else open(key)}
async function gAct(a,el){const p=el.dataset.p,sha=el.dataset.sha;
 if(a==='diff')return openDiff(p,el.dataset.staged==='1','');
 if(a==='cdiff')return openDiff(p,false,sha);
 if(a==='stage'||a==='unstage'){const r=await gcall(a==='stage'?'git_stage':'git_unstage',[p]);if(!r.ok)gnote(r.error,1);return gRefresh()}
 if(a==='stage-all'||a==='unstage-all'){const r=await gcall(a==='stage-all'?'git_stage':'git_unstage',null);if(!r.ok)gnote(r.error,1);return gRefresh()}
 if(a==='close-detail'){G.detail=null;G.sel='';return renderGit()}
 if(a==='close-ai'){G.ai=null;return renderGit()}
 if(a==='copy-ai'){if(G.ai){copyText(G.ai.text);gnote('Copied')}return}
 if(a==='more'){G.limit+=120;return gRefresh()}
 if(a==='explain'||a==='prdesc'){G.aibusy=a;renderGit();const r=await gcall('git_ai',a==='explain'?'explain_commit':'pr_description',a==='explain'?sha:'');G.aibusy='';
  if(!r.ok){gnote(r.error||'Freeda could not answer that',1);return renderGit()}
  G.ai={title:a==='explain'?'About '+sha.slice(0,7):'Pull request description'+(r.base?' (against '+r.base+')':''),text:r.text};return renderGit()}}
async function pickCommit(sha){G.sel=sha;const r=await gcall('git_show',sha);if(!r.ok){gnote(r.error||'Could not read that commit',1);return}G.detail=r;renderGit();
 document.querySelectorAll('#gbody .gkr').forEach(x=>x.classList.toggle('on',x.dataset.sha===sha))}
async function pickBranch(name,remote){if(!remote&&G.br&&G.br.current===name)return;const r=await gcall('git_switch',name,false);
 if(!r.ok){gnote(r.error||'Could not switch branch',1);return}gnote('Switched to '+r.branch);await gRefresh();await reloadList();reloadOpen()}
async function openRoot(path){const a=api();if(!a||!a.set_root){gnote('Opening another folder needs the Freeda backend',1);return}const r=await a.set_root(path);
 if(!r||!r.ok){gnote((r&&r.error)||'Could not open that folder',1);return}window.ideReload(r)}
$('gbody').addEventListener('click',e=>{
 const act=e.target.closest('[data-a]');if(act){e.stopPropagation();gAct(act.dataset.a,act);return}
 const gk=e.target.closest('.gkr');if(gk){pickCommit(gk.dataset.sha);return}
 const bi=e.target.closest('.gbi');if(bi){pickBranch(bi.dataset.b,bi.dataset.remote==='1');return}
 const wt=e.target.closest('.gwt');if(wt&&!wt.classList.contains('cur'))openRoot(wt.dataset.path)});
$('gbody').addEventListener('keydown',async e=>{if(e.target.id!=='gnb'||e.key!=='Enter')return;const n=e.target.value.trim();if(!n)return;
 const r=await gcall('git_switch',n,true);if(!r.ok){gnote(r.error||'Could not create that branch',1);return}gnote('Created and switched to '+r.branch);await gRefresh()});
document.querySelectorAll('#gtabs button').forEach(b=>b.onclick=()=>gTab(b.dataset.g));
$('grefresh').onclick=()=>gRefresh();
$('gfetch').onclick=async()=>{const b=$('gfetch');b.classList.add('spin');const r=await gcall('git_fetch');b.classList.remove('spin');gnote(r.ok?'Fetched all remotes':(r.error||'Fetch failed'),!r.ok);gRefresh()};
async function aiMessage(){const b=$('gai1');b.disabled=true;b.textContent='✦ Writing…';const r=await gcall('git_ai','commit_message');b.textContent='✦ Write message';b.disabled=false;
 if(!r.ok){gnote(r.error||'Freeda could not write a message',1);return}$('gmsg').value=r.text;$('gmsg').focus();if(r.fallback)gnote('The model did not answer, so this is a basic draft',1)}
async function aiReview(){const b=$('gai2');b.disabled=true;b.textContent='✦ Reviewing…';const r=await gcall('git_ai','review_changes');b.textContent='✦ Review';b.disabled=false;
 if(!r.ok){gnote(r.error||'Freeda could not review these changes',1);return}G.ai={title:'Review of '+(r.scope||'your')+' changes'+(r.truncated?' (long diff, partly reviewed)':''),text:r.text};renderGit()}
async function doCommit(){const msg=$('gmsg').value.trim(),st=G.st;if(!msg){gnote('Write a commit message first',1);$('gmsg').focus();return}
 if(st&&!st.staged){if(!st.changed){gnote('There is nothing to commit',1);return}const s=await gcall('git_stage',null);if(!s.ok){gnote(s.error,1);return}}
 const r=await gcall('git_commit',msg);if(!r.ok){gnote(r.error||'Commit failed',1);return}$('gmsg').value='';G.ai=null;gnote('Committed '+r.sha);await gRefresh();reloadOpen()}
$('gai1').onclick=aiMessage;$('gai2').onclick=aiReview;$('gcom').onclick=doCommit;
$('gmsg').addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){e.preventDefault();doCommit()}});
/* drag the panel edges */
function grip(id,varName,min,max,key,side){const g=$(id);g.onmousedown=e=>{e.preventDefault();const x0=e.clientX,w0=g.parentElement.offsetWidth;
 const mv=ev=>{const w=clamp(w0+(ev.clientX-x0),min,max);$('body').style.setProperty(varName,w+'px')};
 const up=()=>{removeEventListener('mousemove',mv);removeEventListener('mouseup',up);lsSet(key,$('body').style.getPropertyValue(varName));fitAll()};addEventListener('mousemove',mv);addEventListener('mouseup',up)}}
grip('sgrip','--sw',150,420,'ide.sw');grip('ggrip','--gw',230,520,'ide.gw');
['--sw','--gw'].forEach((v,i)=>{const s=lsGet(i?'ide.gw':'ide.sw');if(s)$('body').style.setProperty(v,s)});
if(HASGIT){if(lsGet('ide.git')==='0'||(lsGet('ide.git')==null&&innerWidth<1180))document.body.classList.add('nog');
 $('tg').classList.toggle('on',!document.body.classList.contains('nog'));
 document.querySelectorAll('#gtabs button').forEach(b=>b.classList.toggle('on',b.dataset.g===G.tab));document.body.dataset.g=G.tab;
 setInterval(()=>{if(!document.hidden&&document.hasFocus())gRefresh()},10000);addEventListener('focus',gSoon)}
else document.body.classList.add('nogit','nog');
function toggleGit(){if(!HASGIT)return;document.body.classList.toggle('nog');const on=!document.body.classList.contains('nog');lsSet('ide.git',on?'1':'0');$('tg').classList.toggle('on',on);if(on)gRefresh();setTimeout(fitAll,40)}
$('tg').onclick=toggleGit;

/* ---------- boot ---------- */
const DEMO={'freeda.py':'class FreedaAgent:\n    def __init__(self, config=None):\n        self.config = config or {}\n        self.ready = False\n\n    def process_query(self, query):\n        # Route through the active mode\n        if not self.ready:\n            return "Freeda is starting"\n        return self.run_pipeline(query)\n\n    def run_pipeline(self, query):\n        return {"answer": query.strip(), "tokens": 128}\n\n\nif __name__ == "__main__":\n    agent = FreedaAgent()\n    agent.ready = True\n    print(agent.process_query("hello"))\n',
 'config.yaml':'server:\n  host: "127.0.0.1"\n  port: 8000\nmodels:\n  default: "qwen3.5-9b"\n  fallback: "tokenharbor"\n','README.md':'# Freeda\n\nLocal desktop assistant with **chat**, **plan**, **work** and **code** modes.\n'};
function reset(){killAllTerms();gReset();files={};tabs=[];cur='';list=[];ta.value='';hlEl.innerHTML='';ln.textContent='';renderTabs();$('slist').innerHTML='';
 $('tout').innerHTML='';$('msgs').innerHTML='';turn=null;setBusy(false);ocSession=''}
function showIDEPanel(opts){opts=opts||{};const wanted=opts.panel||'';
  // A host can deep-link a panel ("Open in Git"). Only switch once the folder
  // and Git state are ready, so the panel is not reset by the first refresh.
  if(wanted==='git'&&HASGIT){document.body.classList.remove('nog');gTab('changes');setTimeout(fitAll,40)}}
function load(info,opts){opts=opts||{};const a=api();if(a&&a.ui_get)a.ui_get().then(u=>{if(u&&u.freeda==='0')setFreeda(false,false)});
  const go=(r,demoMode)=>{root=r.root;rootPath=r.path||'';list=r.files||[];truncated=!!r.truncated;loadOpen();if(demoMode)Object.keys(DEMO).forEach(k=>files[k]={text:DEMO[k],lang:langOf(k),dirty:false});
   document.title='Freeda Code — '+root;renderSide();gRefresh();const first=list.find(p=>p==='README.md')||list.find(p=>p.endsWith('.py'))||list[0];if(first)open(first);ctx();showIDEPanel(opts)};
  if(info&&info.session)ocSession=info.session;
  loadBackends(opts.session||(info&&info.session));
  if(a)a.list_files().then(r=>{go(r,false);greet();if(document.body.dataset.panel==='term'&&!document.body.classList.contains('not'))newTerm(false)});
  else{go({root:'freeda-ai',files:Object.keys(DEMO)},true);greet()}}
let rootPath='';
window.ideReload=(info,opts)=>{opts=opts||{};
  if(info&&info.path&&info.path===rootPath){if(opts.session){ocSession=opts.session;backend='opencode';fillBackends();$('msgs').innerHTML='';greet()}showIDEPanel(opts);return}
  reset();load(info,opts)};
function start(){if(started)return;started=true;let boot=null;try{boot=EMBED&&window.parent.FreedaIDEBoot}catch(e){}
 load(boot&&boot.info,boot&&boot.opts)}
if(EMBED)start();else{window.addEventListener('pywebviewready',start);setTimeout(()=>{if(!window.pywebview)start()},400)}
</script></body></html>
"""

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
