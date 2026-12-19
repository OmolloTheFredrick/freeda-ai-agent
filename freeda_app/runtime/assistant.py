"""One Freeda turn: modes -> route -> reasoning log -> speech -> both orbs.

Mode logic (which mode is active, what tools it has, what the system prompt
looks like) lives in context.py. This file owns:
  * The turn lifecycle (thinking -> speaking -> idle) and TTS.
  * The activity log that the mini orb's reasoning card shows.
  * The OrbApi JS bridge and the mobile-source bypass.
"""
from __future__ import annotations
import asyncio
import functools
import json, os, re, threading as T, time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from freeda_app.surfaces import mini_orb
import markdown as md_lib
import html as html_lib

from freeda_app.runtime import prompts
from freeda_app.runtime import context as ctx
from freeda_app.shared import surface
from freeda_app.runtime.audio_client import speak as fish_speak


P = Path.home() / ".pyclaw/freeda_modes.json"
S = prompts.get("assistant.desktop")
# Which face of Freeda a prompt arrived at (``ask(source=...)``). Mini is
# intentionally fixed to chat; the other desktop faces share the Mac's mode.
_FACES = {"orb": "orb", "mini": "mini", "workspace": "workspace", "mobile": "phone"}
L = 3
I = .12
M = re.compile(r"[*`#>]+")
D = re.compile(r"^\s*(?:\d+[.)]|[-•])\s*")
MAX_PROMPT = 100_000  # pasted logs and handoffs exceed a few thousand chars


def clip_prompt(t):
    """``t`` capped at MAX_PROMPT without cutting its trailing attachment block."""
    t = (t or "").strip()
    cut = t.rfind("\n\n<attachments>\n")
    if cut >= 0 and t.endswith("</attachments>"):
        return t[:cut][:MAX_PROMPT] + t[cut:]
    return t[:MAX_PROMPT]

K = re.compile(r"^(thinking process|let me think|okay|ok|wait|hmm|alright)\W*$", re.I)


# ---------------------------------------------------------------------------
# Markdown / speech helpers
# ---------------------------------------------------------------------------
# A GFM table delimiter row: only pipes, dashes, colons and spaces.
_TABLE_DELIMITER = re.compile(r"[|\-:\s]+")
# A GFM list item: a bullet or an ordered marker, with its leading indent.
_LIST_ITEM = re.compile(r"^(\s*)(?:[*+-]|\d+[.)])\s+")
# Only a bullet or an ordered list that starts at 1 may interrupt a paragraph.
_LIST_INTERRUPT = re.compile(r"^\s*(?:[*+-]|1[.)])\s+")


def _spaced_tables(text: str) -> str:
    """Give a GFM table the blank line Python-Markdown's extension needs.

    GFM lets a table header follow a text line directly, but the ``tables``
    extension only starts a table at a block boundary, so a header row that
    follows a paragraph is swallowed into it and the surface shows the raw
    ``| a | b |`` pipes. Insert a blank line before such a header.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        prev = out[-1] if out else ""
        if (prev.strip() and "|" in line and "|" in nxt and "-" in nxt
                and _TABLE_DELIMITER.fullmatch(nxt.strip())):
            out.append("")
        out.append(line)
    return "\n".join(out)


def _list_markers(text: str) -> str:
    """Rewrite ``1) item`` to ``1. item``.

    GFM accepts both ordered markers, but Python-Markdown only recognizes the
    dot, so a ``1)`` list would otherwise render as plain prose.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        marker = re.match(r"^(\s*)(\d+)\)\s+", line)
        out.append(f"{marker.group(1)}{marker.group(2)}. " + line[marker.end():]
                   if marker else line)
    return "\n".join(out)


def _spaced_lists(text: str) -> str:
    """Give a list the blank line Python-Markdown needs to start it.

    Like tables, a list that interrupts a paragraph (``Steps:\\n1. first``) is
    only recognized at a block boundary, so the surface showed the raw
    ``- one`` / ``1. first`` markers. GFM lets a bullet, or an ordered list
    that starts at 1, interrupt a paragraph; insert the blank line it needs.
    A continuation line belongs to the open list, so it does not count as a
    paragraph for the next item.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    in_code = False
    in_list = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        if _LIST_ITEM.match(line):
            if not in_list and out and out[-1].strip() and _LIST_INTERRUPT.match(line):
                out.append("")
            in_list = True
        elif line.strip() and not line[0].isspace():
            in_list = False  # a paragraph or heading closes the list block
        out.append(line)
    return "\n".join(out)


def _nested_lists(text: str) -> str:
    """Re-indent nested list items to Python-Markdown's ``tab_length`` (4).

    GFM nests on the marker width (2 spaces for ``- ``), but Python-Markdown's
    default needs 4, so a 2-space nested item was flattened into a sibling.
    Map each item's indent to its depth in the current list block times 4.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    stack: list[int] = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            stack.clear()
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        item = _LIST_ITEM.match(line)
        if item:
            indent = len(item.group(1))
            while stack and indent < stack[-1]:
                stack.pop()
            if not stack or indent > stack[-1]:
                stack.append(indent)
            out.append(" " * ((len(stack) - 1) * 4) + line[indent:])
        else:
            if line.strip() and not line[0].isspace():
                stack.clear()  # a paragraph or heading ends the list block
            out.append(line)
    return "\n".join(out)


@functools.lru_cache(maxsize=2048)
def _to_html(text: str) -> str:
    return md_lib.markdown(
        _nested_lists(_spaced_lists(_spaced_tables(_list_markers(text)))),
        extensions=["fenced_code", "tables"])


_EMOJI = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0001F1E6-\U0001F1FF"
    "\uFE0F\u200D\u2022"
    "]+"
)


def _to_speech(text: str) -> str:
    """Turn a Markdown reply into clean prose for the TTS engines."""
    text = text or ""
    text = re.sub(r"(?s)```.*?```", " ", text)
    text = re.sub(r"(?s)~~~.*?~~~", " ", text)
    text = re.sub(r"(?m)^[ \t]*(?:```|~~~).*$", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<(?:script|style)\b.*?</(?:script|style)>", " ", text)
    text = re.sub(r"<[A-Za-z/][^>]*>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"(?m)^\s*\[[^\]]+\]:\s*\S+.*$", " ", text)
    text = re.sub(r"(?i)<(?:https?://|mailto:)[^>]+>", " ", text)
    text = re.sub(r"(?i)\b(?:https?://|ftp://|www\.)[^\s<>()]*[^\s<>().,;:!?]", " ", text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^\s*>\s?", "", text)
    text = re.sub(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*_]\s*){3,}$", " ", text)
    text = re.sub(r"(?m)^\s*\|?[\s:|-]*-{3,}[\s:|-]*\|?\s*$", " ", text)
    text = text.replace("|", " ")
    text = re.sub(r"[*_`~]+", " ", text)
    text = _EMOJI.sub(" ", text)
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" :;-")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text


def cl(t, n=96):
    t = D.sub("", t); t = M.sub("", t); t = re.sub(r"\s+", " ", t).strip(" :-")
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Activity log
# ---------------------------------------------------------------------------
class A:
    def __init__(s): s.items = []; s.tail = ""; s.lk = T.Lock()
    def rs(s):
        with s.lk: s.items, s.tail = [], ""
    def ad(s, l):
        l = cl(l)
        with s.lk:
            if l and (not s.items or s.items[-1] != l):
                s.items.append(l); del s.items[:-24]
    def rz(s, t):
        with s.lk:
            s.tail += t; p = re.split(r"(?<=[.!?])\s+|\n+", s.tail); d, s.tail = p[:-1], p[-1]
        for x in d:
            c = cl(x)
            if len(c) > 3 and not K.match(c): s.ad(c)
    def ln(s, n=L):
        with s.lk: sh = list(s.items); tl = cl(s.tail)
        if len(tl) > 3 and not K.match(tl):
            sh.append(tl if tl.endswith("…") else tl + "…")
        return sh[-n:]


# ---------------------------------------------------------------------------
# The turn driver
# ---------------------------------------------------------------------------
class B:
    def __init__(s):
        s.c = None; s.sp = S; s.ow = lambda: None; s.ca = None; s.rl = None
        s.m = s.lm(); s.l = A(); s.b = False; s.t = 0
        s.g = T.Lock(); s.pl = T.Lock(); s.lp = 0.; s.pt = None
        s.an = False; s.e = None
        s.sinks: List[Callable[[str, dict], None]] = []
        s._kokoro = None
        s._kokoro_lock = T.Lock()

    def cf(s, *, client, orb_window, system_prompt=S, close_all=None, relayout=None):
        s.c = client; s.ow = orb_window; s.sp = system_prompt
        s.ca = close_all; s.rl = relayout

    # -- mode helpers delegate to context.py --------------------------------
    def lm(s):
        try:
            d = json.loads(P.read_text())
            return {"brain": bool(d.get("brain")), "work": bool(d.get("work")),
                    "code": bool(d.get("code")),
                    "mode": ctx.current_mode()}
        except (OSError, ValueError):
            return {"brain": 0, "work": 0, "code": 0,
                    "mode": ctx.current_mode()}

    def _carried(s):
        """The single mode the orb fan picked, when it has no toggle shape.

        Base modes (chat / plan / work / code) are already implied by the
        toggles. The P5 modes (research / review / voice / guest) are not, so
        they ride in ``s.m['mode']`` and are folded back into the mode set.
        Returns ``None`` when the mode is one the toggles already cover.
        """
        mode = str(s.m.get("mode") or "").strip().lower()
        if (mode in ctx.MODE_TO_TOGGLES or mode == "terminal"
                or mode not in ctx.VISIBLE_MODES):
            return None
        return mode

    def gm(s):
        modes = ctx.active_modes_from_toggles(
            s.m.get("brain"), s.m.get("work"), s.m.get("code"))
        carried = s._carried()
        if carried:
            modes = set(modes) | {carried}
        return {**s.m, "mode": carried or ctx.winning_mode(modes),
                "modes": sorted(modes), "label": ctx.label_for_modes(modes)}

    def sm(s, b, w, c=0):
        modes = ctx.active_modes_from_toggles(b, w, c)
        # Write the dominant mode to pyclaw.json for agent.py
        dominant = ctx.winning_mode(modes)
        ctx.set_mode(dominant)
        s.m = {"brain": bool(b), "work": bool(w), "code": bool(c),
               "mode": dominant}
        try:
            P.parent.mkdir(parents=True, exist_ok=True)
            P.write_text(json.dumps(s.m))
        except OSError:
            pass
        return s.gm()

    def ssm(s, mode):
        """Set a single user-facing mode by name (the orb fan, ``switch_mode``).

        Base modes map onto the orb's (brain, work, code) toggles; a P5 mode
        (research / review / voice / guest) has no toggle shape, so the toggles
        fall back to chat and the name rides along in ``s.m['mode']`` for
        ``ask`` to fold into the turn. A surface-only name (``terminal``) or an
        unknown one is ignored, leaving the mode as it was.
        """
        mode = str(mode or "").strip().lower()
        if mode not in ctx.VISIBLE_MODES or mode == "terminal":
            return s.gm()
        b, w, c = ctx.toggles_for_mode(mode)
        s.m = {"brain": bool(b), "work": bool(w), "code": bool(c), "mode": mode}
        ctx.set_mode(mode)
        try:
            P.parent.mkdir(parents=True, exist_ok=True)
            P.write_text(json.dumps(s.m))
        except OSError:
            pass
        s.pm()
        return s.gm()

    def pm(s):
        """Push the current mode to the orb buttons and every registered sink."""
        info = s.gm()
        s.oj(f"renderModes({json.dumps(info)})")
        for fn in list(s.sinks):
            try:
                fn("mode", info)
            except Exception:
                pass
        return info

    # -- orb plumbing -------------------------------------------------------
    def oj(s, j):
        w = s.ow()
        if w is None: return
        try: w.evaluate_js(j)
        except Exception: pass

    def st(s, n): mini_orb.set_state(n); s.oj(f"remoteState({json.dumps(n)})")
    def sb(s, o): s.b = o; mini_orb.set_busy(o); s.oj(f"remoteBusy({json.dumps(o)})")

    def ps(s, f=0):
        with s.pl:
            n = time.monotonic()
            if not f and n - s.lp < I:
                if s.pt is None:
                    s.pt = T.Timer(I, lambda: s.fl()); s.pt.daemon = 1; s.pt.start()
                return
            s.lp = n
        L2 = s.l.ln(); mini_orb.set_log(L2)
        if L2 and not s.an:
            s.oj(f"setActivity({json.dumps(L2[-1])})")

    def fl(s):
        with s.pl: s.pt = None
        s.ps(1)

    def ev(s, k, p, t):
        if t != s.t: return
        if k == "route": mini_orb.set_route(p.get("label", ""))
        elif k == "brain_switch":
            lbl = p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}"
            s.l.ad(f"Switched {p.get('brain', '')} brain -> {lbl}")
            mini_orb.set_route(lbl)
        elif k == "reasoning": s.l.rz(p.get("text", ""))
        elif k == "tool_start": s.l.ad(f"Calling {p.get('name', 'a tool')}…")
        elif k == "tool_end": s.l.ad(f"{p.get('name', 'Tool')} finished")
        elif k == "text":
            if not s.an: s.an = 1; s.l.ad("Preparing a response…")
        elif k == "error": s.l.ad(f"Error: {str(p.get('error', ''))[:70]}")
        s.ps()
        for fn in list(s.sinks):
            try: fn(k, p)
            except Exception: pass

    def add_sink(s, fn):
        if fn not in s.sinks:
            s.sinks.append(fn)

    def remove_sink(s, fn):
        try: s.sinks.remove(fn)
        except ValueError: pass

    # -- the turn -----------------------------------------------------------
    def ask(s, t, source="orb", prompt_observer=None):
        t = clip_prompt(t)
        if not t:
            return {"reply": "", "error": None}
        if s.c is None:
            return {"reply": "", "error": "The model client failed to start."}
        with s.g:
            if s.b:
                return {"reply": "", "error": "Freeda is still working.", "busy": 1}
            s.b = 1; s.t += 1; t2 = s.t

        if source == "mini":
            modes = {"chat"}
        else:
            modes = ctx.active_modes_from_toggles(
                s.m.get("brain"), s.m.get("work"), s.m.get("code"))
            carried = s._carried()
            if carried:
                modes = set(modes) | {carried}
        from freeda_app.runtime import live_turn
        import freeda_core.access as access
        mode_name = ctx.winning_mode(modes)
        try:
            principal = access.resolve_principal(access.surface_for_source(source))
        except PermissionError:
            principal = access.OWNER_LOCAL
        session = live_turn.session_for(mode_name, s.c)
        turn_id = live_turn.begin(t, source, mode_name, principal=principal,
                                  session=session)

        def forward_event(kind, payload):
            if kind == "prompt_details" and callable(prompt_observer):
                try: prompt_observer(dict(payload or {}))
                except Exception: pass
                return
            live_turn.event(turn_id, kind, payload)
            # A stop requested from another surface aborts the owner's turn.
            if live_turn.stop_requested(turn_id):
                abort = getattr(s.c, "abort", None)
                if callable(abort):
                    T.Thread(target=abort, daemon=1).start()
            if source != "mobile":
                s.ev(kind, payload, t2)

        if source != "mobile":
            mini_orb.begin_prompt(source)
            s.l.rs()
            s.an = 0
            mini_orb.set_reply("")
            mini_orb.set_route(ctx.label_for_modes(modes))
            s.sb(1)
            s.st("thinking")
            s.oj(f"setActivity({json.dumps('Thinking…')})")
            s.ps(1)

        try:
            with surface.claim(_FACES.get(source, "desktop")):
                user_content = t
                try:
                    from freeda_core import recall as _recall

                    # Guest and ambient turns load no memory.
                    block = (_recall.retrieve_for_turn(t, principal.id)
                             if ctx.memory_allowed(modes) else "")
                    if block:
                        user_content = f"{t}\n\n{block}"
                except Exception:  # noqa: BLE001 - retrieval is best effort
                    user_content = t
                if callable(prompt_observer):
                    injected = ""
                    try:
                        from freeda_app.runtime import attachments as _attachments
                        visible, _files = _attachments.split(user_content)
                    except Exception:
                        visible = user_content
                    try:
                        from freeda_core import inject as _inject
                        authored = _inject.request(visible)
                    except Exception:
                        authored = t
                    at = visible.find(authored) if authored else -1
                    if at >= 0:
                        injected = (visible[:at] + visible[at + len(authored):]).strip()
                    else:
                        injected = visible if visible != authored else ""
                    try:
                        _display_text, _file_rows = _attachments.split(t)
                        _attachment_block = t[len(_display_text):].strip()
                        if _attachment_block:
                            injected = "\n\n".join(x for x in (injected, _attachment_block) if x)
                    except Exception:
                        pass
                    try:
                        prompt_observer({"system_prompt": str(s.sp or ""),
                                         "system_label": "Freeda's configured system prompt",
                                         "system_note": "The selected backend may add model, tool, or provider instructions.",
                                         "injected_prompt": injected})
                    except Exception:
                        pass
                R = s.c.chat(
                    [{"role": "system", "content": s.sp},
                     {"role": "user", "content": user_content}],
                    modes=modes,
                    on_event=forward_event,
                    principal=principal,
                )
            rp = (R["choices"][0]["message"].get("content") or "").strip()
            if not rp:
                raise RuntimeError("The model returned an empty reply")
        except Exception as x:
            msg = f"{type(x).__name__}: {x}"
            if source != "mobile": s.fe(msg, t2)
            if source == "mobile":
                with s.g: s.b = False
            live_turn.finish(turn_id, "error", error=msg)
            return {"reply": "", "error": msg}

        if source != "mobile":
            s.an = 1
            s.l.ad("Done")
            s.ps(1)
            s.st("speaking")
            html_reply = _to_html(rp)
            mini_orb.set_reply(html_reply, is_html=True)
            s.oj(f"remoteSub({json.dumps(html_reply)}, false, true)")
            T.Thread(target=s.si, args=(rp, t2), daemon=1).start()
        else:
            with s.g: s.b = False

        live_turn.finish(turn_id, "complete", reply=rp)

        return {"reply": rp, "error": None, "modes": sorted(modes),
                "provider": R.get("provider"), "tools": R.get("tools_used", []),
                "usage": R.get("usage") or {}, "_context": R.get("_context")}

    def stop(s):
        """Abort the in-flight turn if the client can cancel it."""
        c = s.c
        fn = getattr(c, "abort", None)
        if not callable(fn):
            return False
        try:
            return bool(fn())
        except Exception:
            return False

    def fe(s, m, t):
        if t != s.t: return
        s.l.ad("Something went wrong"); s.ps(1)
        mini_orb.set_reply(m, error=1)
        s.oj(f"remoteSub({json.dumps('⚠ ' + m)}, true)")
        s.st("idle"); s.sb(0)

    # -- TTS ----------------------------------------------------------------
    def _kokoro_model(s):
        if s._kokoro is not None:
            return s._kokoro
        with s._kokoro_lock:
            if s._kokoro is not None:
                return s._kokoro
            from mlx_audio.tts.utils import load_model
            local_dir = os.path.expanduser("~/models/kokoro-82m")
            if not os.path.isdir(local_dir):
                print(f"[tts] Kokoro weights not found at {local_dir}; "
                      "falling back to the Hub repo ID", flush=1)
                s._kokoro = load_model("mlx-community/Kokoro-82M-bf16")
            else:
                s._kokoro = load_model(local_dir)
            return s._kokoro

    def _speak_kokoro(s, text: str) -> bool:
        try:
            import subprocess, tempfile
            import soundfile as sf
            model = s._kokoro_model()
            voice = os.environ.get("FREEDA_KOKORO_VOICE", "af_heart")
            speed = float(os.environ.get("FREEDA_KOKORO_SPEED", "1.0"))
            lang = os.environ.get("FREEDA_KOKORO_LANG", "a")
            chunks = list(model.generate(text=text, voice=voice, speed=speed, lang_code=lang))
            if not chunks:
                print("[tts] Kokoro returned no audio", flush=1)
                return False
            audio = chunks[0].audio
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                sf.write(tmp.name, audio, 24000)
                path = tmp.name
            try:
                subprocess.run(["afplay", path], check=True)
            finally:
                try: os.unlink(path)
                except OSError: pass
            return True
        except Exception as x:
            print(f"[tts] Kokoro error: {type(x).__name__}: {x}", flush=1)
            return False

    def _speak_pyttsx(s, text: str) -> None:
        try:
            import pyttsx3
            e = pyttsx3.init()
            v = e.getProperty("voices")
            i = int(os.environ.get("FREEDA_VOICE_INDEX", "132"))
            if len(v) > i: e.setProperty("voice", v[i].id)
            e.setProperty("rate", 145)
            e.setProperty("volume", .5)
            s.e = e
            e.say(text)
            e.runAndWait()
        except Exception as x:
            print(f"[tts] pyttsx error: {type(x).__name__}: {x}", flush=1)
        finally:
            s.e = None

    def sk(s, rp):
        if os.environ.get("FREEDA_TTS", "1") == "0": return
        engine = os.environ.get("FREEDA_TTS_ENGINE", "kokoro").lower()
        print(f"[tts] engine={engine!r}", flush=1)
        if engine == "kokoro":
            if s._speak_kokoro(rp): return
            print("[tts] falling back to pyttsx3", flush=1)
            s._speak_pyttsx(rp)
        elif engine == "fish":
            try:
                fish_speak(rp, output_file="/tmp/freeda_reply.mp3", play_audio=True)
            except Exception as x:
                print(f"[tts] Fish Audio error: {type(x).__name__}: {x}", flush=1)
        else:
            s._speak_pyttsx(rp)

    def si(s, rp, t):
        speech = _to_speech(rp)
        if not speech:
            if t == s.t: s.st("idle"); s.sb(0)
            return
        a = time.monotonic()
        th = T.Thread(target=s.sk, args=(speech,), daemon=1); th.start()
        th.join(timeout=max(30., len(speech) * .25))
        if th.is_alive():
            try: s.e.stop()
            except Exception: pass
        time.sleep(max(0., min(max(len(speech) * .055, 2.5), 12.) - (time.monotonic() - a)))
        if t == s.t: s.st("idle"); s.sb(0)

    def rl(s):
        if s.rl: s.rl()

    def ca(s):
        if s.ca: s.ca()


Z = B()
configure = Z.cf
ask = Z.ask
stop = Z.stop
get_modes = Z.gm
set_modes = Z.sm
set_single_mode = Z.ssm
push_modes = Z.pm
add_sink = Z.add_sink
remove_sink = Z.remove_sink


# ---------------------------------------------------------------------------
# OrbApi + mobile bypass
# ---------------------------------------------------------------------------
DL = T.Lock()


class OrbApi:
    def ask(s, t): return Z.ask(t, source="orb")

    def transcribe_audio(s):
        import subprocess, sys
        if not DL.acquire(blocking=0): return ""
        try:
            print("[Freeda] Recording (subprocess)...", flush=1)
            from freeda_app.paths import repo_root
            worker = Path(__file__).resolve().parent.parent / "workers" / "dictate.py"
            r = subprocess.run(
                [sys.executable, str(worker)],
                capture_output=True, text=True, timeout=None,
            )
            if r.returncode != 0:
                detail = (r.stderr or "").strip()[-300:]
                print(f"[Freeda] Dictation error: {detail}", flush=1)
                return ""
            t = r.stdout.strip()
            print(f"[Freeda] Heard: {t}", flush=1)
            return t
        except Exception as x:
            print(f"[Freeda] Dictation error: {type(x).__name__}: {x}", flush=1)
            return ""
        finally:
            DL.release()

    def get_modes(s): return Z.gm()
    def set_modes(s, b, w, c=0): return Z.sm(b, w, c)
    def set_mode(s, mode): return Z.ssm(mode)
    def state_changed(s, n): mini_orb.set_state(n)
    def relayout(s): Z.rl()
    def close_all(s): Z.ca()


def set_close_callback(cb): Z.ca = cb
