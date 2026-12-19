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
# Freeda palette (slate navy + periwinkle / lavender)
# ---------------------------------------------------------------------------
BG = "#1a1b2b"
PANEL = "#232638"
PANEL_HI = "#2d3150"
CODE_BG = "#141524"
TEXT = "#e6e8f6"
MUTED = "#a3a9cf"
DIM = "#6c7194"
FAINT = "#3a3e5c"
BORDER = "#3a3e5c"
BLUE = "#8f9be8"
DEEP = "#4b55a8"
ICE = "#c9cef7"
CYAN = "#8ad7ff"
GREEN = "#7ee2b8"
RED = "#ff8fa3"
AMBER = "#f2c879"

LEVEL_COLOR = {"info": CYAN, "warn": AMBER, "error": RED, "ok": GREEN}
APP_STYLE = "" if os.environ.get("FREEDA_TRANSPARENT") == "1" else f"bg:{BG}"
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def strip_ansi(text: str) -> str:
    ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
    return ANSI_RE.sub("", text)


def _first(event, *attrs):
    for a in attrs:
        value = getattr(event, a, None)
        if value:
            return value
    return None


def _event_dict(event) -> dict:
    for attr in ("model_dump", "dict"):
        fn = getattr(event, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    return dict(getattr(event, "__dict__", {"repr": repr(event)}))


def _short(value, limit: int = 160) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


ARG_KEYS = ("path", "file_path", "filepath", "file", "url", "command", "cmd",
            "query", "pattern", "q", "key", "name", "id")


def format_args(args) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            if isinstance(parsed, dict):
                args = parsed
        except (ValueError, TypeError):
            return " ".join(args.split())
    if isinstance(args, dict):
        if not args:
            return ""
        for key in ARG_KEYS:
            if key in args and args[key] not in (None, ""):
                rest = len(args) - 1
                head = " ".join(str(args[key]).split())
                return head + (f"  +{rest}" if rest else "")
        return " ".join(f"{k}={_short(v, 30)}" for k, v in args.items())
    return " ".join(str(args).split())


# ---------------------------------------------------------------------------
# Text layout helpers
# ---------------------------------------------------------------------------
def fw(frags) -> int:
    return sum(get_cwidth(f[1]) for f in frags)


def truncate(text: str, width: int) -> str:
    if get_cwidth(text) <= width:
        return text
    out, w = "", 0
    for ch in text:
        cw = get_cwidth(ch)
        if w + cw > max(0, width - 1):
            break
        out += ch
        w += cw
    return out + "…"


_TOKEN_RE = re.compile(r"\s+|\S+")


def wrap_frags(frags, width: int):
    width = max(1, width)
    lines, cur, col = [], [], 0
    for style, text in frags:
        for tok in _TOKEN_RE.findall(text):
            w = get_cwidth(tok)
            if tok.isspace():
                if col == 0:
                    continue
                if col + w > width:
                    lines.append(cur)
                    cur, col = [], 0
                else:
                    cur.append((style, tok))
                    col += w
                continue
            if col + w > width and col > 0:
                lines.append(cur)
                cur, col = [], 0
            while w > width:
                head, hw, cut = "", 0, 0
                for i, ch in enumerate(tok):
                    cw = get_cwidth(ch)
                    if hw + cw > width:
                        break
                    head += ch
                    hw += cw
                    cut = i + 1
                if not head:
                    head, cut = tok[0], 1
                cur.append((style, head))
                lines.append(cur)
                cur, col = [], 0
                tok = tok[cut:]
                w = get_cwidth(tok)
            if tok:
                cur.append((style, tok))
                col += w
    lines.append(cur)
    return lines


def chunk_frags(frags, width: int):
    width = max(1, width)
    lines, cur, col = [], [], 0
    for style, text in frags:
        for ch in text:
            cw = get_cwidth(ch)
            if col + cw > width and col > 0:
                lines.append(cur)
                cur, col = [], 0
            if cur and cur[-1][0] == style:
                cur[-1] = (style, cur[-1][1] + ch)
            else:
                cur.append((style, ch))
            col += cw
    lines.append(cur)
    return lines


_INLINE = re.compile(
    r"(`[^`\n]+`)"
    r"|(\*\*[^*\n]+?\*\*)"
    r"|(__[^_\n]+?__)"
    r"|(?<![\w*])(\*[^*\s][^*\n]*?\*)(?![\w*])"
    r"|(?<![\w_])(_[^_\s][^_\n]*?_)(?![\w_])"
    r"|(\[[^\]\n]+\]\([^)\s]+\))"
)


def inline(text: str, base: str):
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((base, text[pos:m.start()]))
        tok = m.group(0)
        if tok.startswith("`"):
            out.append((f"fg:{CYAN} bg:{CODE_BG}", tok[1:-1]))
        elif tok.startswith("**") or tok.startswith("__"):
            out.append((f"{base} bold", tok[2:-2]))
        elif tok.startswith("["):
            label, _, url = tok[1:-1].partition("](")
            out.append((f"fg:{ICE} underline", label))
            out.append((f"fg:{DIM}", f" ({truncate(url, 40)})"))
        else:
            out.append((f"{base} italic", tok[1:-1]))
        pos = m.end()
    if pos < len(text):
        out.append((base, text[pos:]))
    return out


def strip_inline(text: str) -> str:
    return "".join(t for _, t in inline(text, ""))


def _token_style(ttype):
    from pygments.token import Comment, Keyword, Name, Number, Operator, String
    if ttype in Comment: return f"fg:{DIM} italic"
    if ttype in Keyword: return f"fg:{BLUE}"
    if ttype in String: return f"fg:{GREEN}"
    if ttype in Number: return f"fg:{AMBER}"
    if ttype in Name.Function or ttype in Name.Class or ttype in Name.Decorator: return f"fg:{CYAN}"
    if ttype in Name.Builtin: return f"fg:{ICE}"
    if ttype in Operator: return f"fg:{MUTED}"
    return f"fg:{TEXT}"


def highlight(code: str, lang: str):
    plain = [[(f"fg:{TEXT}", ln)] if ln else [] for ln in code.split("\n")]
    try:
        from pygments import lex
        from pygments.lexers import TextLexer, get_lexer_by_name
        try:
            lexer = get_lexer_by_name(lang) if lang else TextLexer()
        except Exception:
            lexer = TextLexer()
        lines = [[]]
        for ttype, val in lex(code, lexer):
            style = _token_style(ttype)
            for j, part in enumerate(val.split("\n")):
                if j > 0:
                    lines.append([])
                if part:
                    lines[-1].append((style, part))
        if len(lines) > len(plain) and not lines[-1]:
            lines.pop()
        return lines
    except Exception:
        return plain


def render_code(code: str, lang: str, width: int, indent: int):
    bw = max(10, width - indent)
    bg = f"bg:{CODE_BG}"
    lead = ("", " " * indent)

    def row(frags):
        return [lead, (bg, " ")] + frags + [(bg, " " * max(0, bw - 1 - fw(frags)))]

    out = [[lead, (f"{bg} fg:{DIM}", (" " + (lang or "code")).ljust(bw))]]
    for hl in highlight(code, lang):
        styled = [(f"{bg} {s}", t) for s, t in hl]
        for part in chunk_frags(styled, bw - 2):
            out.append(row(part))
    out.append(row([]))
    return out


TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(row: str):
    row = row.strip()
    if row.startswith("|"): row = row[1:]
    if row.endswith("|"): row = row[:-1]
    return [c.strip() for c in row.split("|")]


def render_table(rows, width: int, indent: int):
    data = [_cells(r) for r in rows if not TABLE_SEP_RE.match(r)]
    ncol = max(len(r) for r in data)
    plain = [[strip_inline(c) for c in r] + [""] * (ncol - len(r)) for r in data]
    widths = [max(get_cwidth(r[c]) for r in plain) for c in range(ncol)]
    avail = width - indent
    while sum(widths) + 3 * ncol + 1 > avail and max(widths) > 6:
        widths[widths.index(max(widths))] -= 1
    lead = ("", " " * indent)
    faint = f"fg:{FAINT}"

    def border(l, m, r):
        return [lead, (faint, l + m.join("─" * (w + 2) for w in widths) + r)]

    out = [border("┌", "┬", "┐")]
    for ri, row in enumerate(plain):
        frags = [lead, (faint, "│")]
        for c, cell in enumerate(row):
            txt = truncate(cell, widths[c])
            style = f"bold fg:{CYAN}" if ri == 0 else f"fg:{TEXT}"
            frags.append((style, " " + txt + " " * (widths[c] - get_cwidth(txt)) + " "))
            frags.append((faint, "│"))
        out.append(frags)
        if ri == 0:
            out.append(border("├", "┼", "┤"))
    out.append(border("└", "┴", "┘"))
    return out


FENCE_RE = re.compile(r"^\s*(```|~~~)\s*([\w+#.-]*)")
HEAD_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")


def render_markdown(text: str, width: int, indent: int = 2):
    avail = max(10, width - indent)
    lead = ("", " " * indent)
    out = []

    def emit(frags): out.append([lead] + frags)
    def blank():
        if out and out[-1]: out.append([])

    src = text.replace("\t", "    ").split("\n")
    i = 0
    while i < len(src):
        ln = src[i]
        fm = FENCE_RE.match(ln)
        if fm:
            fence, lang = fm.group(1), fm.group(2)
            body, i = [], i + 1
            while i < len(src) and not src[i].strip().startswith(fence):
                body.append(src[i])
                i += 1
            i += 1
            blank()
            out.extend(render_code("\n".join(body), lang, width, indent))
            out.append([])
            continue

        if ln.strip().startswith("|") and i + 1 < len(src) and TABLE_SEP_RE.match(src[i + 1]):
            rows, j = [], i
            while j < len(src) and src[j].strip().startswith("|"):
                rows.append(src[j])
                j += 1
            blank()
            out.extend(render_table(rows, width, indent))
            out.append([])
            i = j
            continue

        hm = HEAD_RE.match(ln)
        if hm:
            level = len(hm.group(1))
            blank()
            color = {1: CYAN, 2: BLUE}.get(level, TEXT)
            for wl in wrap_frags(inline(hm.group(2), f"bold fg:{color}"), avail):
                emit(wl)
            i += 1
            continue

        if HR_RE.match(ln):
            blank()
            emit([(f"fg:{FAINT}", "─" * min(avail, 60))])
            i += 1
            continue

        qm = QUOTE_RE.match(ln)
        if qm:
            for wl in wrap_frags(inline(qm.group(1), f"italic fg:{MUTED}"), avail - 2):
                emit([(f"fg:{DEEP}", "▎ ")] + wl)
            i += 1
            continue

        lm = LIST_RE.match(ln)
        if lm:
            level = len(lm.group(1)) // 2
            marker = lm.group(2)
            bullet = "•◦▪"[min(level, 2)] if marker in ("-", "*", "+") else marker
            pad = " " * (level * 2)
            hang = len(pad) + get_cwidth(bullet) + 1
            wrapped = wrap_frags(inline(lm.group(3), f"fg:{TEXT}"), avail - hang)
            for k, wl in enumerate(wrapped):
                if k == 0: emit([("", pad), (f"fg:{BLUE}", bullet + " ")] + wl)
                else: emit([("", " " * hang)] + wl)
            i += 1
            continue

        if not ln.strip():
            blank()
            i += 1
            continue

        for wl in wrap_frags(inline(ln, f"fg:{TEXT}"), avail):
            emit(wl)
        i += 1

    while out and not out[-1]: out.pop()
    return out


def shimmer(text: str, t: float, a: str = BLUE, b: str = CYAN):
    return [(f"fg:{mix(a, b, (math.sin(t * 3.0 - i * 0.45) + 1) / 2)}", ch) for i, ch in enumerate(text)]


# ---------------------------------------------------------------------------
# Transcript blocks
# ---------------------------------------------------------------------------
class Block:
    def render(self, w: int, tui: "FreedaTUI"): raise NotImplementedError

def _boxed_row(w: int, bar_color: str, frags, bg: str = PANEL):
    style = f"bg:{bg}"
    used = fw(frags)
    return ([(f"{style} fg:{bar_color}", "┃"), (style, " ")] + frags + [(style, " " * max(0, w - 2 - used))])

class UserBlock(Block):
    def __init__(self, text: str) -> None: self.text = text
    def render(self, w, tui):
        inner = max(8, w - 4)
        out = [_boxed_row(w, BLUE, [])]
        for src in self.text.split("\n"):
            for ln in wrap_frags([(f"bg:{PANEL} fg:{TEXT}", src)], inner):
                out.append(_boxed_row(w, BLUE, ln))
        out.append(_boxed_row(w, BLUE, []))
        return out

class AssistantBlock(Block):
    def __init__(self) -> None:
        self.text = ""
        self._key = None
        self._lines = []
    def render(self, w, tui):
        key = (w, len(self.text))
        if key != self._key:
            self._lines = render_markdown(strip_ansi(self.text), w, 2)
            self._key = key
        return self._lines

class ReasoningBlock(Block):
    def __init__(self) -> None:
        self.text = ""
    def render(self, w, tui):
        inner = max(8, w - 6)
        out = [[("bold fg:" + MUTED, "  Reasoning")]]
        for src in self.text.splitlines() or ([self.text] if self.text else []):
            for ln in wrap_frags([(f"fg:{MUTED}", src)], inner):
                out.append([("", "  ")] + ln)
        return out

class ToolBlock(Block):
    def __init__(self, name: str, args, call_id=None) -> None:
        self.name = name
        self.args = format_args(args)
        self.call_id = call_id
        self.status = "run"
        self.result = ""
        self.t0 = time.monotonic()
        self.t1 = None
    def finish(self, result, is_error: bool) -> None:
        self.status = "err" if is_error else "ok"
        self.t1 = time.monotonic()
        text = str(result).strip() if result is not None else ""
        self.result = text
    def render(self, w, tui):
        now = time.monotonic()
        if self.status == "run": icon = (f"fg:{BLUE}", SPINNER[int(now * 12) % len(SPINNER)])
        elif self.status == "ok": icon = (f"fg:{GREEN}", "✓")
        else: icon = (f"fg:{RED}", "✗")
        elapsed = f"{(self.t1 or now) - self.t0:.1f}s"
        fixed = 2 + 2 + get_cwidth(self.name) + 2 + len(elapsed) + 2
        args = truncate(self.args, max(0, w - fixed))
        head = [("", "  "), icon, ("", " "), (f"bold fg:{CYAN}" if self.status != "err" else f"bold fg:{RED}", self.name)]
        if args: head += [("", "  "), (f"fg:{MUTED}", args)]
        head += [("", "  "), (f"fg:{DIM}", elapsed)]
        out = [head]
        if self.status != "run" and self.result:
            lines = [l for l in self.result.splitlines() if l.strip()]
            if lines:
                preview = truncate(" ".join(lines[0].split()), max(10, w - 8))
                extra = f"  (+{len(lines) - 1} lines)" if len(lines) > 1 else ""
                color = RED if self.status == "err" else DIM
                out.append([("", "    "), (f"fg:{DIM}", "⎿ "), (f"fg:{color}", preview), (f"fg:{FAINT}", extra)])
        return out

class NoticeBlock(Block):
    def __init__(self, text: str, level: str = "info") -> None:
        self.text = text
        self.level = level
    def render(self, w, tui):
        color = LEVEL_COLOR.get(self.level, CYAN)
        out = [_boxed_row(w, color, [])]
        for src in self.text.split("\n"):
            for ln in wrap_frags([(f"bg:{PANEL} fg:{TEXT}", src)], max(8, w - 4)):
                out.append(_boxed_row(w, color, ln))
        out.append(_boxed_row(w, color, []))
        return out

class InfoBlock(Block):
    def __init__(self, title: str, rows, level: str = "info") -> None:
        self.title = title
        self.rows = rows
        self.level = level
    def render(self, w, tui):
        color = LEVEL_COLOR.get(self.level, CYAN)
        bg = f"bg:{PANEL}"
        inner = max(12, w - 4)
        lw = min(max((get_cwidth(l) for l, _ in self.rows), default=0) + 2, inner // 2)
        out = [_boxed_row(w, color, []), _boxed_row(w, color, [(f"{bg} bold fg:{TEXT}", self.title)])]
        for left, right in self.rows:
            wrapped = wrap_frags([(f"{bg} fg:{MUTED}", right)], max(6, inner - lw)) or [[]]
            for k, wl in enumerate(wrapped):
                lead = (f"{bg} bold fg:{CYAN}", left.ljust(lw)) if k == 0 else (bg, " " * lw)
                out.append(_boxed_row(w, color, [lead] + wl))
        out.append(_boxed_row(w, color, []))
        return out

class FooterBlock(Block):
    def __init__(self, model: str, seconds: float) -> None:
        self.model = model
        self.seconds = seconds
    def render(self, w, tui):
        return [[("", "  "), (f"fg:{BLUE}", "▣ "), (f"bold fg:{CYAN}", "Freeda"), (f"fg:{DIM}", f"  ·  {self.model}  ·  {self.seconds:.1f}s")]]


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
        out.append((f"bold fg:{mix(ICE, BLUE, i / 5)}", ch))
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

# ---------------------------------------------------------------------------
# Freeda Face ASCII is stored beside this module so the artwork can be edited independently.
FACE_PATH = Path(__file__).with_name("freeda_face_ascii.txt")
try:
    FREEDA_FACE = FACE_PATH.read_text(encoding="utf-8").splitlines()
except OSError:
    FREEDA_FACE = []


def _crop_face(lines):
    """Trim blank rows/columns so the artwork can be centred exactly."""
    if not lines:
        return []
    width = max(map(len, lines))
    grid = [line.ljust(width) for line in lines]
    ys = [y for y, line in enumerate(grid) if line.strip()]
    if not ys:
        return []
    xs = [x for x in range(width) if any(line[x] != " " for line in grid)]
    return [line[xs[0]:xs[-1] + 1] for line in grid[ys[0]:ys[-1] + 1]]


FREEDA_FACE = _crop_face(FREEDA_FACE)
FACE_COLOR_TOP = "#00f3ff"      # original g4vtest gradient
FACE_COLOR_BOTTOM = "#a855f7"
_FACE_COVER = {"█": (1.0, 1.0), "▀": (1.0, 0.0), "▄": (0.0, 1.0),
               "▒": (0.55, 0.55), "░": (0.25, 0.25), " ": (0.0, 0.0)}


def fitted_face_size(max_width: int, max_height: int) -> tuple[int, int]:
    if not FREEDA_FACE or max_width < 1 or max_height < 1:
        return 0, 0
    source_width = len(FREEDA_FACE[0])
    if source_width < 1:
        return 0, 0
    scale = min(max_width / source_width, max_height / len(FREEDA_FACE), 1.0)
    return max(1, int(source_width * scale)), max(1, int(len(FREEDA_FACE) * scale))


def _resample_face(width: int, height: int):
    """Area-average half-block coverage so thin strands survive a downscale."""
    src_w, src_h = len(FREEDA_FACE[0]), len(FREEDA_FACE)
    top = [[_FACE_COVER.get(ch, (0.0, 0.0))[0] for ch in line] for line in FREEDA_FACE]
    bot = [[_FACE_COVER.get(ch, (0.0, 0.0))[1] for ch in line] for line in FREEDA_FACE]
    x_ranges = [(x * src_w / width, (x + 1) * src_w / width) for x in range(width)]
    y_ranges = [(y * src_h / height, (y + 1) * src_h / height) for y in range(height)]
    rows = []
    for y0, y1 in y_ranges:
        line = []
        for x0, x1 in x_ranges:
            area = (x1 - x0) * (y1 - y0)
            t = b = 0.0
            for yy in range(int(y0), min(src_h, int(y1) + 1)):
                wy = max(0.0, min(y1, yy + 1) - max(y0, yy))
                if wy <= 0:
                    continue
                for xx in range(int(x0), min(src_w, int(x1) + 1)):
                    wx = max(0.0, min(x1, xx + 1) - max(x0, xx))
                    if wx > 0:
                        t += top[yy][xx] * wx * wy
                        b += bot[yy][xx] * wx * wy
            t, b = t / area, b / area
            if t > 0.62 and b > 0.62:
                ch = "█"
            elif t > 0.42 and b < 0.30:
                ch = "▀"
            elif b > 0.42 and t < 0.30:
                ch = "▄"
            elif (t + b) / 2 > 0.34:
                ch = "▒"
            elif (t + b) / 2 > 0.12:
                ch = "░"
            else:
                ch = " "
            line.append(ch)
        rows.append("".join(line))
    return rows


def build_face_ascii(max_width: int, max_height: int):
    width, height = fitted_face_size(max_width, max_height)
    if not width or not height:
        return []
    if width == len(FREEDA_FACE[0]) and height == len(FREEDA_FACE):
        rows = FREEDA_FACE
    else:
        rows = _resample_face(width, height)
    out = []
    for y, line in enumerate(rows):
        color = mix(FACE_COLOR_TOP, FACE_COLOR_BOTTOM, y / max(1, len(rows) - 1))
        out.append([(f"fg:{color}", line)])
    return out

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
            Window(height=1, char="─", style=f"fg:{FAINT}"),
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
            Window(ftc(lambda: [(f"fg:{DIM}", f"v{VERSION}")]), height=1, align=WindowAlign.CENTER),
            Window(height=1),
            ConditionalContainer(Window(ftc(self._cmd_rows), height=len(HOME_COMMANDS), align=WindowAlign.CENTER), filter=roomy),
            Window(height=D(weight=1)),
        ])

        self.input_ctrl = BufferControl(
            buffer=self.buffer,
            input_processors=[ConditionalProcessor(AfterInput(lambda: [(f"fg:{DIM}", self._placeholder())]), filter=Condition(lambda: not self.buffer.text))],
            focus_on_click=True,
        )
        self.input_win = Window(
            self.input_ctrl, height=D(min=1, max=8), wrap_lines=True, dont_extend_height=True,
            get_line_prefix=lambda ln, wc: ([(f"fg:{ICE} bold", "❯ ")] if ln == 0 and wc == 0 else [("", "  ")]))
        prompt = rounded(VSplit([Window(width=1), self.input_win, Window(width=1)], style=f"fg:{TEXT}"), self._border_style)

        hint_row = Window(ftc(self._hint_center), height=1, align=WindowAlign.CENTER)
        palette = ConditionalContainer(Window(ftc(self._palette), height=lambda: len(self._matches()), style=f"bg:{PANEL}", dont_extend_height=True), filter=pal_open)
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
        ], style=APP_STYLE)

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
        if self.busy: return f"fg:{mix(ICE, DEEP, (math.sin(time.monotonic() * 5) + 1) / 2)}"
        return f"fg:{ICE}"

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
            self._faces[limits] = build_face_ascii(*limits)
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
            out.append((f"bold fg:{TEXT}", name.ljust(10), handler))
            out.append((f"fg:{DIM}", desc.ljust(width - 10), handler))
            if i < len(HOME_COMMANDS) - 1: out.append(("", "\n"))
        return out

    def _hdr_left(self):
        return [("", "  "), (f"bold fg:{ICE}", "Free"), (f"bold fg:{BLUE}", "da"), (f"fg:{DIM}", f"   {short_cwd()}"), (f"fg:{FAINT}", "  ·  "), (f"fg:{DIM}", f"{len(self.tools)} tools")]

    def _hdr_right(self):
        return [(f"fg:{DIM}", f"{self.provider} "), (f"bold fg:{TEXT}", self.model_id), ("", "  ")]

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
            if d < 0.8: out.append((f"fg:{ICE}", "■"))
            elif d < 2.6: out.append((f"fg:{mix(BLUE, BG, (d - 0.8) / 1.8)}", "■"))
            else: out.append((f"fg:{FAINT}", "⬝"))
        return out

    def _hint_center(self):
        if time.monotonic() < self.flash_until: return [(f"fg:{AMBER}", self.flash_msg)]
        if self.busy: return self._scanner() + [("", "  "), (f"bold fg:{TEXT}", "esc"), (f"fg:{DIM}", " interrupt")]
        pairs = [("enter", "send"), ("ctrl+p", "commands"), ("ctrl+q", "quit")]
        if not self.follow: pairs = [("end", "latest"), ("pgup/pgdn", "scroll"), ("enter", "send")]
        out = []
        for i, (key, label) in enumerate(pairs):
            out += [(f"bold fg:{TEXT}", key), (f"fg:{DIM}", f" {label}")]
            if i < len(pairs) - 1: out.append(("", "   "))
        return out

    def _status_left(self):
        if self.busy: dot = (f"fg:{BLUE}", "● "); state = "Working"
        else: dot = (f"fg:{GREEN}", "● "); state = "Ready"
        return [(f"fg:{DIM}", f" {short_cwd()}"), ("", "   "), dot, (f"fg:{MUTED}", f"Freeda Agent: {state}"), (f"fg:{FAINT}", "  ·  "), (f"fg:{DIM}", f"{self.provider} {self.model_id}")]

    def _status_right(self):
        return [(f"fg:{MUTED}", time.strftime("%Y-%m-%d %H:%M") + " ")]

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
                row = [(f"bg:{BLUE} fg:{BG} bold", f"  {name:<10}"), (f"bg:{BLUE} fg:{BG}", f"{desc}".ljust(400))]
            else:
                row = [(f"bg:{PANEL} fg:{CYAN}", f"  {name:<10}"), (f"bg:{PANEL} fg:{DIM}", desc.ljust(400))]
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
            tight = isinstance(b, FooterBlock) or (isinstance(prev, ToolBlock) and isinstance(b, ToolBlock))
            if prev is not None and not tight: out.append([])
            out.extend(lines)
            prev = b
        if self.busy and not (isinstance(prev, ToolBlock) and prev.status == "run"):
            t = time.monotonic()
            if prev is not None and not isinstance(prev, ToolBlock): out.append([])
            elapsed = f"  {t - self.t0:.0f}s"
            out.append([("", "  "), (f"fg:{BLUE}", SPINNER[int(t * 12) % len(SPINNER)] + " ")] + shimmer((self.activity or "Thinking") + "…", t) + [(f"fg:{DIM}", elapsed)])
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
            self.blocks.append(InfoBlock("Freeda commands & keys", rows))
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
                    self.blocks.append(NoticeBlock(f"Could not archive the old session ({exc}); using an in-memory one.", "warn"))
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
            self.blocks.append(InfoBlock(f"{len(self.tools)} active tools", rows))
        elif name == "/model":
            self.blocks.append(InfoBlock("Model", [("model", self.model_id), ("provider", self.provider), ("endpoint", getattr(self.model, "base_url", "") or "(none)"), ("temperature", str(getattr(self.model, "temperature", "")))]))
        elif name == "/status":
            self.blocks.append(InfoBlock("Status", [("model", f"{self.model_id} via {self.provider}"), ("mode", agent.current_mode()), ("session", str(getattr(self.session, "session_id", "") or "in-memory")), ("tools", str(len(self.tools))), ("think", agent.THINK_MODE), ("cwd", short_cwd()), ("version", VERSION)]))
        elif name == "/think":
            if arg in ("hold", "stream"):
                agent.THINK_MODE = arg
                self.flash("Think mode on (reasoning held)" if arg == "hold" else "Fast mode (streaming, no hold)")
            elif not arg: self.toggle_think()
            else: self.blocks.append(NoticeBlock(f"Reasoning mode is '{agent.THINK_MODE}'. Use /think hold or /think stream.\nhold: wait for </think> before showing text (reasoning models).\nstream: show text immediately (thinking off).", "info"))
        elif name == "/copy":
            last = next((b for b in reversed(self.blocks) if isinstance(b, AssistantBlock) and b.text.strip()), None)
            if last is None: self.flash("Nothing to copy yet")
            else: self.flash("Copied to clipboard" if copy_to_clipboard(strip_ansi(last.text).strip()) else "No clipboard tool found (pbcopy / wl-copy / xclip)")
        else: self.blocks.append(NoticeBlock(f"Unknown command {name}. Type /help.", "warn"))
        self.follow = True
        self.app.invalidate()

    async def _tick(self) -> None:
        while self.busy:
            self.app.invalidate()
            await asyncio.sleep(0.08)

    def _finish_tool(self, event) -> None:
        running = [b for b in self.blocks if isinstance(b, ToolBlock) and b.status == "run"]
        if not running: return
        call_id = _first(event, "tool_call_id", "call_id", "id")
        name = _first(event, "name", "tool_name")
        target = None
        if call_id: target = next((b for b in running if b.call_id == call_id), None)
        if target is None and name: target = next((b for b in running if b.name == name), None)
        if target is None: target = running[-1]
        result = _first(event, "result", "output", "content")
        is_error = bool(getattr(event, "is_error", False) or getattr(event, "error", None))
        target.finish(result, is_error)

    async def run_turn(self, prompt: str) -> None:
        from freeda_app.cli import agent
        self.busy, self.t0, self.activity = True, time.monotonic(), "Thinking"
        self.blocks.append(UserBlock(prompt))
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
                cur = AssistantBlock()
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
                            opencode_reasoning = ReasoningBlock()
                            self.blocks.append(opencode_reasoning)
                        opencode_reasoning.text += str(payload.get("text", ""))
                    elif kind == "tool_start":
                        cur = None
                        opencode_reasoning = None
                        tool = ToolBlock(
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
                                         if isinstance(item, ToolBlock)
                                         and item.status == "run"
                                         and item.name == payload.get("name")), None)
                        if tool is not None:
                            tool.finish(payload.get("result"), bool(payload.get("error")))
                        self.activity = "Thinking"
                    elif kind == "session":
                        continue
                    else:
                        ok = False
                        self.blocks.append(NoticeBlock(str(payload), "error"))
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
                                with open(agent.DEBUG_LOG, "a") as fh: fh.write(f"{etype} {_short(_event_dict(event), 600)}\n")
                            except OSError: pass
                        delta = _first(event, "delta", "text")
                        name = _first(event, "name", "tool_name")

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
                            self.blocks.append(ToolBlock(name, _first(event, "args", "arguments", "input"), _first(event, "tool_call_id", "call_id", "id")))
                            produced = True
                            self.activity = f"Running {name}"
                        elif etype in agent.TOOL_END:
                            self._finish_tool(event)
                            self.activity = "Thinking"
                        elif etype in agent.ERROR_EVENTS:
                            emit(filt.end_segment())
                            cur = None
                            msg = _first(event, "error", "message") or _short(_event_dict(event))
                            self.blocks.append(NoticeBlock(str(msg), "error"))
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
                    self.blocks.append(NoticeBlock(f"That looked like a {needed} request, but the model answered without calling a tool. Reasoning can eat the token budget; try /think stream.", "warn"))
        except asyncio.CancelledError:
            interrupted = True
            self.blocks.append(NoticeBlock("Interrupted", "warn"))
        except Exception as exc:
            self.blocks.append(NoticeBlock(f"{type(exc).__name__}: {exc}", "error"))
        finally:
            self.busy = False
            ticker.cancel()
            now = time.monotonic()
            for b in self.blocks:
                if isinstance(b, ToolBlock) and b.status == "run":
                    b.status, b.t1 = "err", now
                    b.result = "interrupted" if interrupted else "no result"
            last = self.blocks[-1] if self.blocks else None
            if isinstance(last, AssistantBlock) and last.text.strip() and not interrupted: self.blocks.append(FooterBlock(self.model_id, now - self.t0))
            elif not produced and not interrupted: self.blocks.append(NoticeBlock("No response.", "warn"))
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
