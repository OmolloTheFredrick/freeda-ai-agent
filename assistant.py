"""One Freeda turn, end to end: modes -> route -> reasoning log -> speech -> both orbs.

The big orb and the launcher orb's input both call ask() here, so a turn behaves the
same wherever it starts:

  * Brain / Work mode buttons (persisted in ~/.pyclaw/freeda_modes.json) choose the route
        neither  -> Qwen directly, no PyClaw
        Brain    -> PyClaw, local Qwen, no tools
        Work     -> PyClaw, local Qwen, tools
        both     -> PyClaw, TokenHarbor, tools
  * The model's progress (route, reasoning, tool calls) becomes a short activity log that is
    pushed to the launcher orb's panel and to the big orb's sub-title.
  * Python is the single driver of the orbs' states (thinking -> speaking -> idle) and of the
    voice, so "speaking" lasts exactly as long as the speech does and both orbs stay in sync.

Wiring (freeda.py):
    assistant.configure(client=_client, orb_window=lambda: orb_window,
                        system_prompt=SYSTEM_PROMPT, close_all=_close_all, relayout=apply_layout)
    js_api=assistant.OrbApi()              # big orb
    mini_orb.on_ask = lambda t: assistant.ask(t, source="mini")
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import mini_orb
from local_qwen_client import ROUTES

MODES_PATH = Path.home() / ".pyclaw" / "freeda_modes.json"
DEFAULT_SYSTEM = (
    "You are Freeda, a concise, friendly desktop assistant. Answer in at most two short sentences."
)
LOG_LINES = 3            # bullets shown in the launcher orb's panel
PUSH_INTERVAL = 0.12     # seconds between log pushes to the webviews


def route_name(brain: bool, work: bool) -> str:
    return {(False, False): "direct", (True, False): "brain",
            (False, True): "work", (True, True): "brain+work"}[(bool(brain), bool(work))]


# ---------------------------------------------------------------------------
# Activity log: turns raw reasoning text and tool events into a few readable bullets
# ---------------------------------------------------------------------------
_MARKUP = re.compile(r"[*`#>]+")
_LEADING = re.compile(r"^\s*(?:\d+[.)]|[-•])\s*")
_SKIP = re.compile(r"^(thinking process|let me think|okay|ok|wait|hmm|alright)\W*$", re.I)


def _clean_line(text: str, limit: int = 96) -> str:
    text = _LEADING.sub("", text)
    text = _MARKUP.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" :-")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class ActivityLog:
    def __init__(self) -> None:
        self.items: List[str] = []
        self.tail = ""
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self.items, self.tail = [], ""

    def add(self, line: str) -> None:
        line = _clean_line(line)
        with self._lock:
            if line and (not self.items or self.items[-1] != line):
                self.items.append(line)
                del self.items[:-24]

    def reasoning(self, text: str) -> None:
        with self._lock:
            self.tail += text
            parts = re.split(r"(?<=[.!?])\s+|\n+", self.tail)
            done, self.tail = parts[:-1], parts[-1]
        for sentence in done:
            cleaned = _clean_line(sentence)
            if len(cleaned) > 3 and not _SKIP.match(cleaned):
                self.add(cleaned)

    def lines(self, n: int = LOG_LINES) -> List[str]:
        with self._lock:
            shown = list(self.items)
            tail = _clean_line(self.tail)
        if len(tail) > 3 and not _SKIP.match(tail):
            shown.append(tail if tail.endswith("…") else tail + "…")
        return shown[-n:]


# ---------------------------------------------------------------------------
# Assistant
# ---------------------------------------------------------------------------
class Assistant:
    def __init__(self) -> None:
        self.client: Any = None
        self.system_prompt = DEFAULT_SYSTEM
        self._orb_window: Callable[[], Any] = lambda: None
        self._close_all: Optional[Callable[[], None]] = None
        self._relayout: Optional[Callable[[], None]] = None
        self.modes = self._load_modes()
        self.log = ActivityLog()
        self._busy = False
        self._turn = 0
        self._guard = threading.Lock()
        self._push_lock = threading.Lock()
        self._last_push = 0.0
        self._push_timer: Optional[threading.Timer] = None
        self._answering = False
        self._engine: Any = None

    # ------------------------------------------------------------------ setup
    def configure(self, *, client: Any, orb_window: Callable[[], Any], system_prompt: str = DEFAULT_SYSTEM,
                  close_all: Optional[Callable[[], None]] = None,
                  relayout: Optional[Callable[[], None]] = None) -> None:
        self.client = client
        self._orb_window = orb_window
        self.system_prompt = system_prompt
        self._close_all = close_all
        self._relayout = relayout

    # ------------------------------------------------------------------ modes
    def _load_modes(self) -> Dict[str, bool]:
        try:
            data = json.loads(MODES_PATH.read_text())
            return {"brain": bool(data.get("brain")), "work": bool(data.get("work"))}
        except (OSError, ValueError):
            return {"brain": False, "work": False}

    def get_modes(self) -> Dict[str, Any]:
        route = route_name(self.modes["brain"], self.modes["work"])
        return {**self.modes, "route": route, "label": ROUTES[route].label}

    def set_modes(self, brain: bool, work: bool) -> Dict[str, Any]:
        self.modes = {"brain": bool(brain), "work": bool(work)}
        try:
            MODES_PATH.parent.mkdir(parents=True, exist_ok=True)
            MODES_PATH.write_text(json.dumps(self.modes))
        except OSError:
            pass
        return self.get_modes()

    # ------------------------------------------------------- talking to the orbs
    def _orb_js(self, js: str) -> None:
        win = self._orb_window()
        if win is None:
            return
        try:
            win.evaluate_js(js)
        except Exception:  # noqa: BLE001  (window closing or not loaded yet)
            pass

    def _set_state(self, name: str) -> None:
        mini_orb.set_state(name)
        self._orb_js(f"remoteState({json.dumps(name)})")

    def _set_busy(self, on: bool) -> None:
        self._busy = on
        mini_orb.set_busy(on)
        self._orb_js(f"remoteBusy({json.dumps(on)})")

    def _push(self, force: bool = False) -> None:
        """Send the current log lines to the launcher orb (and the latest one to the big orb)."""
        with self._push_lock:
            now = time.monotonic()
            if not force and now - self._last_push < PUSH_INTERVAL:
                if self._push_timer is None:
                    self._push_timer = threading.Timer(PUSH_INTERVAL, lambda: self._flush())
                    self._push_timer.daemon = True
                    self._push_timer.start()
                return
            self._last_push = now
        lines = self.log.lines()
        mini_orb.set_log(lines)
        if lines and not self._answering:
            self._orb_js(f"setActivity({json.dumps(lines[-1])})")

    def _flush(self) -> None:
        with self._push_lock:
            self._push_timer = None
        self._push(force=True)

    # ----------------------------------------------------------------- events
    def _on_event(self, kind: str, payload: Dict[str, Any], turn: int) -> None:
        if turn != self._turn:
            return
        if kind == "route":
            mini_orb.set_route(payload.get("label", ""))
        elif kind == "reasoning":
            self.log.reasoning(payload.get("text", ""))
        elif kind == "tool_start":
            self.log.add(f"Calling {payload.get('name', 'a tool')}…")
        elif kind == "tool_end":
            self.log.add(f"{payload.get('name', 'Tool')} finished")
        elif kind == "text":
            if not self._answering:
                self._answering = True
                self.log.add("Preparing a response…")
        elif kind == "error":
            self.log.add(f"Error: {str(payload.get('error', ''))[:70]}")
        self._push()

    # ------------------------------------------------------------------- a turn
    def ask(self, text: str, source: str = "orb") -> Dict[str, Any]:
        text = (text or "").strip()[:2000]
        if not text:
            return {"reply": "", "error": None}
        if self.client is None:
            return {"reply": "", "error": "local_qwen_client.py not found next to freeda.py."}
        with self._guard:
            if self._busy:
                return {"reply": "", "error": "Freeda is still working on your last request.", "busy": True}
            self._busy = True
            self._turn += 1
            turn = self._turn

        mini_orb.begin_prompt(source)
        route = route_name(self.modes["brain"], self.modes["work"])
        self.log.reset()
        self._answering = False
        mini_orb.set_reply("")
        mini_orb.set_route(ROUTES[route].label)
        self._set_busy(True)
        self._set_state("thinking")
        self._orb_js(f"setActivity({json.dumps('Thinking…')})")
        self._push(force=True)

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": text},
        ]
        try:
            result = self.client.chat(messages, route=route, on_event=lambda k, p: self._on_event(k, p, turn))
            reply = (result["choices"][0]["message"].get("content") or "").strip()
            if not reply:
                raise RuntimeError("The model returned an empty reply")
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            self._finish_error(message, turn)
            return {"reply": "", "error": message}

        self._answering = True
        self.log.add("Done")
        self._push(force=True)
        self._set_state("speaking")
        mini_orb.set_reply(reply)
        self._orb_js(f"remoteSub({json.dumps(reply)}, false)")
        threading.Thread(target=self._speak_then_idle, args=(reply, turn), daemon=True).start()
        return {
            "reply": reply,
            "error": None,
            "route": route,
            "provider": result.get("provider"),
            "tools": result.get("tools_used", []),
        }

    def _finish_error(self, message: str, turn: int) -> None:
        if turn != self._turn:
            return
        self.log.add("Something went wrong")
        self._push(force=True)
        mini_orb.set_reply(message, error=True)
        self._orb_js(f"remoteSub({json.dumps('⚠ ' + message)}, true)")
        self._set_state("idle")
        self._set_busy(False)

    # ------------------------------------------------------------------- voice
    def _speak(self, reply: str) -> None:
        if os.environ.get("FREEDA_TTS", "1") == "0":
            return
        try:
            import pyttsx3
            engine = pyttsx3.init()
            voices = engine.getProperty("voices")
            index = int(os.environ.get("FREEDA_VOICE_INDEX", "132"))
            if len(voices) > index:
                engine.setProperty("voice", voices[index].id)
            engine.setProperty("rate", 145)      # words per minute
            engine.setProperty("volume", 0.5)    # 0.0 to 1.0
            self._engine = engine
            engine.say(reply)
            engine.runAndWait()
        except Exception as exc:  # noqa: BLE001
            print(f"[tts] {type(exc).__name__}: {exc}", flush=True)
        finally:
            self._engine = None

    def _speak_then_idle(self, reply: str, turn: int) -> None:
        started = time.monotonic()
        speaker = threading.Thread(target=self._speak, args=(reply,), daemon=True)
        speaker.start()
        speaker.join(timeout=max(30.0, len(reply) * 0.25))      # watchdog: never stay "busy" forever
        if speaker.is_alive():
            try:
                self._engine.stop()
            except Exception:  # noqa: BLE001
                pass
        # With the voice off or failing, still show the speaking animation long enough to read the reply.
        minimum = min(max(len(reply) * 0.055, 2.5), 12.0)
        time.sleep(max(0.0, minimum - (time.monotonic() - started)))
        if turn == self._turn:
            self._set_state("idle")
            self._set_busy(False)

    # -------------------------------------------------------------- misc hooks
    def relayout(self) -> None:
        if self._relayout:
            self._relayout()

    def close_all(self) -> None:
        if self._close_all:
            self._close_all()


ASSISTANT = Assistant()
configure = ASSISTANT.configure
ask = ASSISTANT.ask
get_modes = ASSISTANT.get_modes
set_modes = ASSISTANT.set_modes


class OrbApi:
    """JS bridge for the big orb (stateless on purpose: pywebview introspects public attributes)."""

    def ask(self, text: str) -> Dict[str, Any]:
        return ASSISTANT.ask(text, source="orb")

    def get_modes(self) -> Dict[str, Any]:
        return ASSISTANT.get_modes()

    def set_modes(self, brain: bool, work: bool) -> Dict[str, Any]:
        return ASSISTANT.set_modes(brain, work)

    def state_changed(self, name: str) -> None:
        mini_orb.set_state(name)

    def relayout(self) -> None:
        ASSISTANT.relayout()

    def close_all(self) -> None:
        ASSISTANT.close_all()


def set_close_callback(cb: Callable[[], None]) -> None:
    """Kept for orb_widget.py compatibility."""
    ASSISTANT._close_all = cb
