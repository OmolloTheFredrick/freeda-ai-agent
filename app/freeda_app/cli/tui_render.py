"""Rendering engine for the Freeda TUI.

Extracted from ``freeda_tui`` — the palette, fragment measuring and wrapping,
code highlighting, the markdown/table renderers, shimmer and the chat-block
classes. Pure prompt_toolkit rendering; nothing here reads TUI state.
"""
from __future__ import annotations

import json
import math
import os
import time

from prompt_toolkit.utils import get_cwidth
import re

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
    def render(self, w: int, tui): raise NotImplementedError  # tui: FreedaTUI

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



