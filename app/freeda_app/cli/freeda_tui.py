"""Freeda TUI: prompt_toolkit rendering, markdown parsing, and chat blocks."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from prompt_toolkit import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import (
    ConditionalContainer, HSplit, Layout, VSplit, Window, WindowAlign,
)
from prompt_toolkit.layout.controls import (
    BufferControl, FormattedTextControl, UIContent, UIControl,
)
from prompt_toolkit.layout.dimension import Dimension as D
from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
from prompt_toolkit.mouse_events import MouseEventType
from prompt_toolkit.utils import get_cwidth

VERSION = "0.5.0"

# ---------------------------------------------------------------------------
# Slash commands & UI Helpers
# ---------------------------------------------------------------------------
COMMANDS = [
    ("/help", "Show keyboard shortcuts and commands", False),
    ("/new", "Archive this session and start a fresh one", False),
    ("/clear", "Clear the screen (keeps the session)", False),
    ("/tools", "List the active tools", False),
    ("/model", "Show the active model and endpoint", False),
    ("/think", "Toggle Think mode (or /think hold|stream)", False),
    ("/copy", "Copy the last answer to the clipboard", False),
    ("/status", "Show session details", False),
    ("/exit", "Quit Freeda", False),
]
HOME_COMMANDS = [("/help", "show help"), ("/new", "new session"), ("/tools", "list tools"), ("/model", "show model"), ("/think", "reasoning mode"), ("/exit", "exit the app")]

def provider_label(model) -> str:
    from freeda_app.cli.agent import _is_opencode
    if _is_opencode(model): return "OpenCode"
    base = (getattr(model, "base_url", "") or "").lower()
    host = urlparse(base).hostname or ""
    if not host: return "custom"
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"): return "LM Studio" if ":1234" in base else "local"
    for key, label in (("openrouter", "OpenRouter"), ("tokenharbor", "TokenHarbor"), ("openai", "OpenAI"), ("anthropic", "Anthropic")):
        if key in host: return label
    return host

def copy_to_clipboard(text: str) -> bool:
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["clip"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text.encode(), check=True, timeout=3)
                return True
            except Exception: continue
    return False

def wordmark_frags():
    out = []
    for i, ch in enumerate("Freeda"):
        out.append((f"bold fg:{_facade().mix(_facade().ICE, _facade().BLUE, i / 5)}", ch))
        if i < 5: out.append(("", " "))
    return out

def short_cwd() -> str:
    cwd = os.getcwd()
    home = str(Path.home())
    return "~" + cwd[len(home):] if cwd.startswith(home) else cwd

def rounded(content, style, weight: bool = False):
    def edge(l, r):
        return VSplit([Window(width=1, char=l, style=style), Window(char="─", style=style), Window(width=1, char=r, style=style)], height=1)
    mid = VSplit([Window(width=1, char="│", style=style), content, Window(width=1, char="│", style=style)])
    kw = {"height": D(weight=1)} if weight else {}
    return HSplit([edge("╭", "╮"), mid, edge("╰", "╯")], **kw)

# The TUI
# ---------------------------------------------------------------------------
class Transcript(UIControl):
    def __init__(self, tui: "FreedaTUI") -> None:
        self.tui = tui
        self.window = None
    def is_focusable(self) -> bool: return False
    def create_content(self, width: int, height: int) -> UIContent:
        tui = self.tui
        lines = tui.render_lines(width)
        n = len(lines)
        tui.view_h, tui.n_lines = height, n
        max_top = max(0, n - height)
        if not tui.follow and tui.scroll_top >= max_top: tui.follow = True
        if not tui.blocks:
            row = 0
            if self.window is not None: self.window.vertical_scroll = 0
        elif tui.follow: row = max(0, n - 1)
        else:
            row = tui.scroll_top
            if self.window is not None: self.window.vertical_scroll = tui.scroll_top
        return UIContent(get_line=lambda i: lines[i], line_count=n, cursor_position=Point(0, row), show_cursor=False)
    def mouse_handler(self, mouse_event):
        if mouse_event.event_type == MouseEventType.SCROLL_UP: self.tui.scroll(-3); return None
        if mouse_event.event_type == MouseEventType.SCROLL_DOWN: self.tui.scroll(3); return None
        return NotImplemented

class FreedaTUI:
    def __init__(self, tools, left_out, model, session, persist: bool) -> None:
        self.tools, self.left_out = tools, left_out
        self.model, self.session, self.persist = model, session, persist
        self.blocks: list = []
        self.busy = False
        self.activity = ""
        self.t0 = 0.0
        self.task = None
        self.follow = True
        self.scroll_top = 0
        self.view_h = 20
        self.n_lines = 0
        self.pal_idx = 0
        self.flash_msg, self.flash_until = "", 0.0
        self._ctrlc = 0.0
        self.oc_used = False
        self.placeholder = "Ask Freeda anything…"
        self._faces = {}
        self.provider = provider_label(model)
        self.model_id = getattr(model, "model_id", "") or "model"
        try: history = FileHistory(str(Path.home() / ".pyclaw" / "freeda_history"))
        except Exception: history = InMemoryHistory()
        self.buffer = Buffer(multiline=True, history=history, on_text_changed=self._on_text)
        self._build()

    def _size(self):
        try:
            s = self.app.output.get_size()
            return s.columns, s.rows
        except Exception:
            t = shutil.get_terminal_size()
            return t.columns, t.lines

    def _side(self) -> int:
        cols, _ = self._size()
        return 3 if cols <= 130 else (cols - 124) // 2

    def _orb_limits(self) -> tuple[int, int]:
        cols, rows = self._size()
        if rows < 35:
            return 0, 0
        max_width, max_height = (36, 21) if rows >= 45 else (32, 18)
        max_height = min(max_height, rows - 20)
        max_width = min(max_width, cols - 12)
        return max(0, max_width), max(0, max_height)

    def _build(self) -> None:
        is_home = Condition(lambda: not self.blocks)
        in_session = ~is_home
        pal_open = Condition(lambda: bool(self._matches()))
        roomy = Condition(lambda: self._size()[1] >= 24 and self._size()[0] >= 44)

        def ftc(fn, **kw): return FormattedTextControl(fn, **kw)
        def side(): return Window(width=lambda: self._side(), char=" ")

        header = HSplit([
            VSplit([
                Window(ftc(self._hdr_left), height=1),
                Window(ftc(self._hdr_right), height=1, dont_extend_width=True, align=WindowAlign.RIGHT),
            ], height=1),
            Window(height=1, char="─", style=f"fg:{_facade().FAINT}"),
        ])

        self.transcript = Transcript(self)
        self.transcript_win = Window(self.transcript, wrap_lines=False)
        self.transcript.window = self.transcript_win
        transcript_row = VSplit([side(), self.transcript_win, side()], height=D(weight=1))

        home = HSplit([
            Window(height=D(weight=1)),
            Window(ftc(self._orb_text), align=WindowAlign.CENTER),
            Window(height=1),
            Window(ftc(wordmark_frags), height=1, align=WindowAlign.CENTER),
            Window(ftc(lambda: [(f"fg:{_facade().DIM}", f"v{VERSION}")]), height=1, align=WindowAlign.CENTER),
            Window(height=1),
            ConditionalContainer(Window(ftc(self._cmd_rows), height=len(HOME_COMMANDS), align=WindowAlign.CENTER), filter=roomy),
            Window(height=D(weight=1)),
        ])

        self.input_ctrl = BufferControl(
            buffer=self.buffer,
            input_processors=[ConditionalProcessor(AfterInput(lambda: [(f"fg:{_facade().DIM}", self._placeholder())]), filter=Condition(lambda: not self.buffer.text))],
            focus_on_click=True,
        )
        self.input_win = Window(
            self.input_ctrl, height=D(min=1, max=8), wrap_lines=True, dont_extend_height=True,
            get_line_prefix=lambda ln, wc: ([(f"fg:{_facade().ICE} bold", "❯ ")] if ln == 0 and wc == 0 else [("", "  ")]))
        prompt = rounded(VSplit([Window(width=1), self.input_win, Window(width=1)], style=f"fg:{_facade().TEXT}"), self._border_style)

        hint_row = Window(ftc(self._hint_center), height=1, align=WindowAlign.CENTER)
        palette = ConditionalContainer(Window(ftc(self._palette), height=lambda: len(self._matches()), style=f"bg:{_facade().PANEL}", dont_extend_height=True), filter=pal_open)
        center = HSplit([palette, hint_row, prompt])

        status = VSplit([
            Window(ftc(self._status_left), height=1),
            Window(ftc(self._status_right), height=1, dont_extend_width=True, align=WindowAlign.RIGHT),
        ], height=1)

        root = HSplit([
            ConditionalContainer(header, filter=in_session),
            ConditionalContainer(home, filter=is_home),
            ConditionalContainer(transcript_row, filter=in_session),
            VSplit([side(), center, side()]),
            status,
        ], style=_facade().APP_STYLE)

        self.app = Application(
            layout=Layout(root, focused_element=self.input_win),
            key_bindings=self._bindings(pal_open),
            full_screen=True,
            mouse_support=os.environ.get("FREEDA_MOUSE", "1") != "0",
        )
        self.app.ttimeoutlen = 0.05
        self.app.timeoutlen = 0.25

    def toggle_think(self) -> None:
        from freeda_app.cli import agent
        agent.THINK_MODE = "stream" if agent.THINK_MODE != "stream" else "hold"
        self.flash("Think mode on (reasoning held)" if agent.THINK_MODE == "hold" else "Fast mode (streaming, no hold)")

    def _border_style(self) -> str:
        if self.busy: return f"fg:{_facade().mix(_facade().ICE, _facade().DEEP, (math.sin(time.monotonic() * 5) + 1) / 2)}"
        return f"fg:{_facade().ICE}"

    def _chip(self, text: str):
        def handler(event):
            if event.event_type == MouseEventType.MOUSE_UP and not self.busy:
                self.buffer.text = text
                self.submit()
        return handler

    def _orb_text(self):
        limits = self._orb_limits()
        if not limits[0] or not limits[1]: return []
        if limits not in self._faces:
            self._faces[limits] = _facade().build_face_ascii(*limits)
        out = []
        for i, line in enumerate(self._faces[limits]):
            out += line
            if i < len(self._faces[limits]) - 1: out.append(("", "\n"))
        return out

    def _cmd_rows(self):
        width = 10 + max(len(d) for _, d in HOME_COMMANDS)
        out = []
        for i, (name, desc) in enumerate(HOME_COMMANDS):
            handler = self._chip(name)
            out.append((f"bold fg:{_facade().TEXT}", name.ljust(10), handler))
            out.append((f"fg:{_facade().DIM}", desc.ljust(width - 10), handler))
            if i < len(HOME_COMMANDS) - 1: out.append(("", "\n"))
        return out

    def _hdr_left(self):
        return [("", "  "), (f"bold fg:{_facade().ICE}", "Free"), (f"bold fg:{_facade().BLUE}", "da"), (f"fg:{_facade().DIM}", f"   {short_cwd()}"), (f"fg:{_facade().FAINT}", "  ·  "), (f"fg:{_facade().DIM}", f"{len(self.tools)} tools")]

    def _hdr_right(self):
        return [(f"fg:{_facade().DIM}", f"{self.provider} "), (f"bold fg:{_facade().TEXT}", self.model_id), ("", "  ")]

    def _placeholder(self) -> str:
        return "Freeda is working…" if self.busy else self.placeholder

    def _scanner(self):
        t = time.monotonic() - self.t0
        n = 10
        pos = (t * 14) % (2 * n - 2)
        head = pos if pos < n else 2 * n - 2 - pos
        out = []
        for i in range(n):
            d = abs(i - head)
            if d < 0.8: out.append((f"fg:{_facade().ICE}", "■"))
            elif d < 2.6: out.append((f"fg:{_facade().mix(_facade().BLUE, _facade().BG, (d - 0.8) / 1.8)}", "■"))
            else: out.append((f"fg:{_facade().FAINT}", "⬝"))
        return out

    def _hint_center(self):
        if time.monotonic() < self.flash_until: return [(f"fg:{_facade().AMBER}", self.flash_msg)]
        if self.busy: return self._scanner() + [("", "  "), (f"bold fg:{_facade().TEXT}", "esc"), (f"fg:{_facade().DIM}", " interrupt")]
        pairs = [("enter", "send"), ("ctrl+p", "commands"), ("ctrl+q", "quit")]
        if not self.follow: pairs = [("end", "latest"), ("pgup/pgdn", "scroll"), ("enter", "send")]
        out = []
        for i, (key, label) in enumerate(pairs):
            out += [(f"bold fg:{_facade().TEXT}", key), (f"fg:{_facade().DIM}", f" {label}")]
            if i < len(pairs) - 1: out.append(("", "   "))
        return out

    def _status_left(self):
        if self.busy: dot = (f"fg:{_facade().BLUE}", "● "); state = "Working"
        else: dot = (f"fg:{_facade().GREEN}", "● "); state = "Ready"
        return [(f"fg:{_facade().DIM}", f" {short_cwd()}"), ("", "   "), dot, (f"fg:{_facade().MUTED}", f"Freeda Agent: {state}"), (f"fg:{_facade().FAINT}", "  ·  "), (f"fg:{_facade().DIM}", f"{self.provider} {self.model_id}")]

    def _status_right(self):
        return [(f"fg:{_facade().MUTED}", time.strftime("%Y-%m-%d %H:%M") + " ")]

    def _matches(self):
        text = self.buffer.text
        if not text.startswith("/") or any(c.isspace() for c in text): return []
        low = text.lower()
        hits = [c for c in COMMANDS if c[0].startswith(low)]
        return hits[:8]

    def _palette(self):
        matches = self._matches()
        if not matches: return []
        self.pal_idx = max(0, min(self.pal_idx, len(matches) - 1))
        out = []
        for i, (name, desc, _) in enumerate(matches):
            if i == self.pal_idx:
                row = [(f"bg:{_facade().BLUE} fg:{_facade().BG} bold", f"  {name:<10}"), (f"bg:{_facade().BLUE} fg:{_facade().BG}", f"{desc}".ljust(400))]
            else:
                row = [(f"bg:{_facade().PANEL} fg:{_facade().CYAN}", f"  {name:<10}"), (f"bg:{_facade().PANEL} fg:{_facade().DIM}", desc.ljust(400))]
            out += row
            if i < len(matches) - 1: out.append(("", "\n"))
        return out

    def _on_text(self, _buf) -> None:
        self.pal_idx = 0

    def render_lines(self, width: int):
        out, prev = [], None
        for b in self.blocks:
            lines = b.render(width, self)
            if not lines: continue
            tight = isinstance(b, _facade().FooterBlock) or (isinstance(prev, _facade().ToolBlock) and isinstance(b, _facade().ToolBlock))
            if prev is not None and not tight: out.append([])
            out.extend(lines)
            prev = b
        if self.busy and not (isinstance(prev, _facade().ToolBlock) and prev.status == "run"):
            t = time.monotonic()
            if prev is not None and not isinstance(prev, _facade().ToolBlock): out.append([])
            elapsed = f"  {t - self.t0:.0f}s"
            out.append([("", "  "), (f"fg:{_facade().BLUE}", _facade().SPINNER[int(t * 12) % len(_facade().SPINNER)] + " ")] + _facade().shimmer((self.activity or "Thinking") + "…", t) + [(f"fg:{_facade().DIM}", elapsed)])
        out.append([])
        return out

    def scroll(self, delta: int) -> None:
        h, n = max(1, self.view_h), self.n_lines
        max_top = max(0, n - h)
        cur = self.transcript_win.vertical_scroll if self.follow else self.scroll_top
        top = max(0, min(max_top, cur + delta))
        self.follow = top >= max_top
        self.scroll_top = top
        self.app.invalidate()

    def flash(self, msg: str, seconds: float = 2.5) -> None:
        self.flash_msg, self.flash_until = msg, time.monotonic() + seconds
        self.app.invalidate()
        try: asyncio.get_running_loop().call_later(seconds + 0.05, self.app.invalidate)
        except RuntimeError: pass

    def _bindings(self, pal_open) -> KeyBindings:
        kb = KeyBindings()
        idle_empty = Condition(lambda: not self.buffer.text)
        scrolled_empty = Condition(lambda: not self.buffer.text and not self.follow)
        esc_active = Condition(lambda: self.busy or bool(self._matches()))

        @kb.add("enter", eager=True)
        def _(event): self.submit()

        @kb.add("c-j")
        @kb.add("escape", "enter")
        def _(event): event.current_buffer.insert_text("\n")

        @kb.add("up", filter=pal_open)
        def _(event): self.pal_idx = (self.pal_idx - 1) % len(self._matches())

        @kb.add("down", filter=pal_open)
        def _(event): self.pal_idx = (self.pal_idx + 1) % len(self._matches())

        @kb.add("tab", filter=pal_open)
        def _(event):
            name, _desc, takes_arg = self._matches()[self.pal_idx]
            self.buffer.text = name + (" " if takes_arg else "")
            self.buffer.cursor_position = len(self.buffer.text)

        @kb.add("escape", filter=esc_active)
        def _(event):
            if self._matches(): self.buffer.reset()
            elif self.busy: self.interrupt()

        @kb.add("c-c", eager=True)
        def _(event):
            if self.busy: self.interrupt()
            elif self.buffer.text: self.buffer.reset()
            elif time.monotonic() - self._ctrlc < 2.0: self.app.exit()
            else:
                self._ctrlc = time.monotonic()
                self.flash("Press ctrl+c again to exit")

        @kb.add("c-d", filter=idle_empty)
        @kb.add("c-q")
        def _(event): self.app.exit()

        @kb.add("c-l")
        def _(event): self.command("/clear")

        @kb.add("c-p", filter=idle_empty)
        def _(event): self.buffer.insert_text("/")

        @kb.add("c-t")
        def _(event): self.toggle_think()

        @kb.add("pageup")
        def _(event): self.scroll(-max(3, self.view_h - 2))

        @kb.add("pagedown")
        def _(event): self.scroll(max(3, self.view_h - 2))

        @kb.add("end", filter=scrolled_empty)
        def _(event):
            self.follow = True
            self.app.invalidate()
        return kb

    def interrupt(self) -> None:
        if self.task and not self.task.done(): self.task.cancel()

    def submit(self) -> None:
        text = self.buffer.text.strip()
        matches = self._matches()
        if matches:
            name, _desc, takes_arg = matches[min(self.pal_idx, len(matches) - 1)]
            if takes_arg:
                self.buffer.text = name + " "
                self.buffer.cursor_position = len(self.buffer.text)
                return
            text = name
        if not text: return
        if text.lower() in {"exit", "quit"}:
            self.app.exit()
            return
        if self.busy and not text.startswith("/"):
            self.flash("Freeda is still working. Press esc to interrupt.")
            return
        self.buffer.reset(append_to_history=True)
        if text.startswith("/"):
            self.command(text)
            return
        self.follow = True
        self.task = asyncio.ensure_future(self.run_turn(text))

    def command(self, text: str) -> None:
        from freeda_app.cli import agent
        name, _, arg = text.partition(" ")
        name, arg = name.lower(), arg.strip()
        if name in ("/exit", "/quit"): self.app.exit()
        elif name == "/help":
            rows = [(c, d) for c, d, _ in COMMANDS] + [
                ("enter", "send"), ("ctrl+j", "new line (also alt+enter)"),
                ("esc / ctrl+c", "interrupt the running answer"),
                ("pageup / pagedown", "scroll (mouse wheel works too)"),
                ("end", "jump to the latest message"),
                ("ctrl+l", "clear the screen"), ("ctrl+d", "quit (empty prompt)")]
            self.blocks.append(_facade().InfoBlock("Freeda commands & keys", rows))
        elif name in ("/clear", "/new"):
            if self.busy:
                self.flash("Interrupt Freeda first (esc).")
                return
            if name == "/new":
                try:
                    if agent.SESSION_FILE.exists() and agent.SESSION_FILE.stat().st_size:
                        agent.SESSION_FILE.rename(agent.SESSION_DIR / f"freeda-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
                    self.session = agent.get_session(self.persist)
                except Exception as exc:
                    self.session = agent.SessionManager.in_memory()
                    self.blocks.append(_facade().NoticeBlock(f"Could not archive the old session ({exc}); using an in-memory one.", "warn"))
                    return
                self.oc_used = False
            self.blocks.clear()
            self.follow = True
            if name == "/new": self.flash("New session started")
        elif name == "/tools":
            rows = [(t.name, agent._describe(t, 90)) for t in self.tools]
            opt_in = [n for n, why in self.left_out if not why.startswith("mode:")]
            mode_out = [n for n, why in self.left_out if why.startswith("mode:")]
            if opt_in: rows.append(("opt-in", ", ".join(opt_in) + "  (enable with FREEDA_ALLOW)"))
            if mode_out: rows.append((f"mode:{agent.current_mode()}", ", ".join(mode_out)))
            self.blocks.append(_facade().InfoBlock(f"{len(self.tools)} active tools", rows))
        elif name == "/model":
            self.blocks.append(_facade().InfoBlock("Model", [("model", self.model_id), ("provider", self.provider), ("endpoint", getattr(self.model, "base_url", "") or "(none)"), ("temperature", str(getattr(self.model, "temperature", "")))]))
        elif name == "/status":
            self.blocks.append(_facade().InfoBlock("Status", [("model", f"{self.model_id} via {self.provider}"), ("mode", agent.current_mode()), ("session", str(getattr(self.session, "session_id", "") or "in-memory")), ("tools", str(len(self.tools))), ("think", agent.THINK_MODE), ("cwd", short_cwd()), ("version", VERSION)]))
        elif name == "/think":
            if arg in ("hold", "stream"):
                agent.THINK_MODE = arg
                self.flash("Think mode on (reasoning held)" if arg == "hold" else "Fast mode (streaming, no hold)")
            elif not arg: self.toggle_think()
            else: self.blocks.append(_facade().NoticeBlock(f"Reasoning mode is '{agent.THINK_MODE}'. Use /think hold or /think stream.\nhold: wait for </think> before showing text (reasoning models).\nstream: show text immediately (thinking off).", "info"))
        elif name == "/copy":
            last = next((b for b in reversed(self.blocks) if isinstance(b, _facade().AssistantBlock) and b.text.strip()), None)
            if last is None: self.flash("Nothing to copy yet")
            else: self.flash("Copied to clipboard" if copy_to_clipboard(_facade().strip_ansi(last.text).strip()) else "No clipboard tool found (pbcopy / wl-copy / xclip)")
        else: self.blocks.append(_facade().NoticeBlock(f"Unknown command {name}. Type /help.", "warn"))
        self.follow = True
        self.app.invalidate()

    async def _tick(self) -> None:
        while self.busy:
            self.app.invalidate()
            await asyncio.sleep(0.08)

    def _finish_tool(self, event) -> None:
        running = [b for b in self.blocks if isinstance(b, _facade().ToolBlock) and b.status == "run"]
        if not running: return
        call_id = _facade()._first(event, "tool_call_id", "call_id", "id")
        name = _facade()._first(event, "name", "tool_name")
        target = None
        if call_id: target = next((b for b in running if b.call_id == call_id), None)
        if target is None and name: target = next((b for b in running if b.name == name), None)
        if target is None: target = running[-1]
        result = _facade()._first(event, "result", "output", "content")
        is_error = bool(getattr(event, "is_error", False) or getattr(event, "error", None))
        target.finish(result, is_error)

    async def run_turn(self, prompt: str) -> None:
        from freeda_app.cli import agent
        self.busy, self.t0, self.activity = True, time.monotonic(), "Thinking"
        self.blocks.append(_facade().UserBlock(prompt))
        ticker = asyncio.ensure_future(self._tick())
        cur = None
        produced = False
        interrupted = False
        opencode_tools = {}
        opencode_reasoning = None

        def emit(text: str) -> None:
            nonlocal cur, produced
            if not text: return
            if cur is None:
                cur = _facade().AssistantBlock()
                self.blocks.append(cur)
            cur.text += text
            produced = True

        try:
            if agent._is_opencode(self.model):
                cont = agent.OPENCODE_CONTINUE and self.oc_used
                ok = True
                async for kind, payload in agent.stream_opencode(prompt, self.model, cont):
                    if kind == "text":
                        self.activity = "Responding"
                        emit(payload)
                    elif kind == "reasoning":
                        self.activity = "Thinking"
                        if opencode_reasoning is None:
                            cur = None
                            opencode_reasoning = _facade().ReasoningBlock()
                            self.blocks.append(opencode_reasoning)
                        opencode_reasoning.text += str(payload.get("text", ""))
                    elif kind == "tool_start":
                        cur = None
                        opencode_reasoning = None
                        tool = _facade().ToolBlock(
                            str(payload.get("name") or "tool"),
                            payload.get("args"), payload.get("call_id"),
                        )
                        self.blocks.append(tool)
                        opencode_tools[str(payload.get("call_id") or tool.name)] = tool
                        self.activity = f"Running {tool.name}"
                        produced = True
                    elif kind == "tool_end":
                        key = str(payload.get("call_id") or payload.get("name") or "")
                        tool = opencode_tools.pop(key, None)
                        if tool is None:
                            tool = next((item for item in reversed(self.blocks)
                                         if isinstance(item, _facade().ToolBlock)
                                         and item.status == "run"
                                         and item.name == payload.get("name")), None)
                        if tool is not None:
                            tool.finish(payload.get("result"), bool(payload.get("error")))
                        self.activity = "Thinking"
                    elif kind == "session":
                        continue
                    else:
                        ok = False
                        self.blocks.append(_facade().NoticeBlock(str(payload), "error"))
                        produced = True
                if ok: self.oc_used = True
            else:
                names = {t.name for t in self.tools}
                system = agent.build_system_prompt(self.tools)
                needed = agent.expects_tool(prompt, names)
                if needed: system += agent.WEB_TOOL_HINT
                filt = agent.ReasoningFilter(hold=(agent.THINK_MODE != "stream"))
                tool_calls = 0
                agen = agent.run_agent(prompt=prompt, session=self.session, model=self.model, system_prompt=system, tools=self.tools)
                try:
                    async for event in agen:
                        etype = str(getattr(event, "type", "") or "").lower()
                        if agent.DEBUG:
                            try:
                                with open(agent.DEBUG_LOG, "a") as fh: fh.write(f"{etype} {_facade()._short(_facade()._event_dict(event), 600)}\n")
                            except OSError: pass
                        delta = _facade()._first(event, "delta", "text")
                        name = _facade()._first(event, "name", "tool_name")

                        if etype in agent.TEXT_EVENTS and delta:
                            out = filt.feed(delta)
                            if out:
                                self.activity = "Responding"
                                emit(out)
                            elif filt.hiding: self.activity = "Thinking"
                        elif etype in agent.TOOL_START and name:
                            emit(filt.end_segment())
                            cur = None
                            tool_calls += 1
                            self.blocks.append(_facade().ToolBlock(name, _facade()._first(event, "args", "arguments", "input"), _facade()._first(event, "tool_call_id", "call_id", "id")))
                            produced = True
                            self.activity = f"Running {name}"
                        elif etype in agent.TOOL_END:
                            self._finish_tool(event)
                            self.activity = "Thinking"
                        elif etype in agent.ERROR_EVENTS:
                            emit(filt.end_segment())
                            cur = None
                            msg = _facade()._first(event, "error", "message") or _facade()._short(_facade()._event_dict(event))
                            self.blocks.append(_facade().NoticeBlock(str(msg), "error"))
                            produced = True
                        elif etype in agent.DONE_EVENTS:
                            if delta and not (cur and cur.text): emit(filt.feed(delta))
                            emit(filt.end_segment())
                            cur = None
                finally:
                    aclose = getattr(agen, "aclose", None)
                    if aclose:
                        try: await aclose()
                        except BaseException: pass
                emit(filt.end_segment())
                if needed and tool_calls == 0:
                    self.blocks.append(_facade().NoticeBlock(f"That looked like a {needed} request, but the model answered without calling a tool. Reasoning can eat the token budget; try /think stream.", "warn"))
        except asyncio.CancelledError:
            interrupted = True
            self.blocks.append(_facade().NoticeBlock("Interrupted", "warn"))
        except Exception as exc:
            self.blocks.append(_facade().NoticeBlock(f"{type(exc).__name__}: {exc}", "error"))
        finally:
            self.busy = False
            ticker.cancel()
            now = time.monotonic()
            for b in self.blocks:
                if isinstance(b, _facade().ToolBlock) and b.status == "run":
                    b.status, b.t1 = "err", now
                    b.result = "interrupted" if interrupted else "no result"
            last = self.blocks[-1] if self.blocks else None
            if isinstance(last, _facade().AssistantBlock) and last.text.strip() and not interrupted: self.blocks.append(_facade().FooterBlock(self.model_id, now - self.t0))
            elif not produced and not interrupted: self.blocks.append(_facade().NoticeBlock("No response.", "warn"))
            self.follow = True
            self.app.invalidate()

    async def _clock_loop(self) -> None:
        while True:
            await asyncio.sleep(15)
            self.app.invalidate()

    async def run(self) -> None:
        try: self.app.output.set_title("Freeda")
        except Exception: pass
        stats_task = asyncio.ensure_future(self._clock_loop())
        try:
            await self.app.run_async()
        finally:
            stats_task.cancel()
            self.interrupt()

# Re-exported lazily (PEP 562): the leaves reach constants back in this module,
# so top-level imports here would circularly break a direct leaf import.
_LEAF_NAMES = {'AMBER': 'freeda_app.cli.tui_render', 'APP_STYLE': 'freeda_app.cli.tui_render', 'ARG_KEYS': 'freeda_app.cli.tui_render', 'AssistantBlock': 'freeda_app.cli.tui_render', 'BLUE': 'freeda_app.cli.tui_render', 'BORDER': 'freeda_app.cli.tui_render', 'Block': 'freeda_app.cli.tui_render', 'CODE_BG': 'freeda_app.cli.tui_render', 'CYAN': 'freeda_app.cli.tui_render', 'DEEP': 'freeda_app.cli.tui_render', 'DIM': 'freeda_app.cli.tui_render', 'FAINT': 'freeda_app.cli.tui_render', 'FENCE_RE': 'freeda_app.cli.tui_render', 'FooterBlock': 'freeda_app.cli.tui_render', 'GREEN': 'freeda_app.cli.tui_render', 'HEAD_RE': 'freeda_app.cli.tui_render', 'HR_RE': 'freeda_app.cli.tui_render', 'ICE': 'freeda_app.cli.tui_render', 'InfoBlock': 'freeda_app.cli.tui_render', 'LEVEL_COLOR': 'freeda_app.cli.tui_render', 'LIST_RE': 'freeda_app.cli.tui_render', 'MUTED': 'freeda_app.cli.tui_render', 'NoticeBlock': 'freeda_app.cli.tui_render', 'PANEL': 'freeda_app.cli.tui_render', 'PANEL_HI': 'freeda_app.cli.tui_render', 'QUOTE_RE': 'freeda_app.cli.tui_render', 'RED': 'freeda_app.cli.tui_render', 'ReasoningBlock': 'freeda_app.cli.tui_render', 'SPINNER': 'freeda_app.cli.tui_render', 'TABLE_SEP_RE': 'freeda_app.cli.tui_render', 'TEXT': 'freeda_app.cli.tui_render', 'ToolBlock': 'freeda_app.cli.tui_render', 'UserBlock': 'freeda_app.cli.tui_render', '_INLINE': 'freeda_app.cli.tui_render', '_TOKEN_RE': 'freeda_app.cli.tui_render', '_boxed_row': 'freeda_app.cli.tui_render', '_cells': 'freeda_app.cli.tui_render', '_event_dict': 'freeda_app.cli.tui_render', '_first': 'freeda_app.cli.tui_render', '_rgb': 'freeda_app.cli.tui_render', '_short': 'freeda_app.cli.tui_render', '_token_style': 'freeda_app.cli.tui_render', 'chunk_frags': 'freeda_app.cli.tui_render', 'format_args': 'freeda_app.cli.tui_render', 'fw': 'freeda_app.cli.tui_render', 'highlight': 'freeda_app.cli.tui_render', 'inline': 'freeda_app.cli.tui_render', 'mix': 'freeda_app.cli.tui_render', 'render_code': 'freeda_app.cli.tui_render', 'render_markdown': 'freeda_app.cli.tui_render', 'render_table': 'freeda_app.cli.tui_render', 'shimmer': 'freeda_app.cli.tui_render', 'strip_ansi': 'freeda_app.cli.tui_render', 'strip_inline': 'freeda_app.cli.tui_render', 'truncate': 'freeda_app.cli.tui_render', 'wrap_frags': 'freeda_app.cli.tui_render', 'FACE_COLOR_BOTTOM': 'freeda_app.cli.tui_face', 'FACE_COLOR_TOP': 'freeda_app.cli.tui_face', 'FACE_PATH': 'freeda_app.cli.tui_face', 'FREEDA_FACE': 'freeda_app.cli.tui_face', '_FACE_COVER': 'freeda_app.cli.tui_face', '_crop_face': 'freeda_app.cli.tui_face', '_resample_face': 'freeda_app.cli.tui_face', 'build_face_ascii': 'freeda_app.cli.tui_face', 'fitted_face_size': 'freeda_app.cli.tui_face'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
