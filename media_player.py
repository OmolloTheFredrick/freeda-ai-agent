"""Freeda media widgets: a Music Player and a Video Player (yt-dlp + pywebview).

Two frameless glass windows that match the rest of the Freeda desktop:

  * Music Player  - queue ("Now Playing"), search / paste a link or playlist, shuffle, repeat,
                    volume, like, media keys (Media Session API), self-healing expired streams.
  * Video Player  - paste a link or search, quality + speed menu, captions (CC), Up Next list,
                    autoplay-next, loop, and a MAX mode: the window grows to ~92% of the screen
                    and the playlist/info chrome collapses (press the expand button, double-click
                    the video, or press M; Esc leaves). Press F for native full screen.

MINI MODE: the pill button in each header (or the dock chip next to the launcher orb, or
"shrink the player") collapses a player into a slim draggable bar like the mockups. The music
bar has prev / play / next / close and a glowing synth-wave that moves while music plays;
the video bar plays LIVE in its thumbnail (click = play/pause, double-click = expand) with
play / close. Click the artwork (or the dock chip) to expand again; the
bar remembers where you dragged it. Playback is never interrupted by switching modes.

Videos load paused (poster + big play button) after a search or link; they start when you
press play. Up Next, autoplay-next and voice "watch ..." start immediately.

Only one thing plays at a time: starting video pauses music and vice versa, and both duck
their volume while Freeda is speaking (media_player.duck(True/False)).

Wiring into freeda.py / assistant.py is at the bottom of this docstring.

    pip install -U yt-dlp pywebview

Standalone test:
    python media_player.py            # both windows
    python media_player.py music
    python media_player.py video https://www.youtube.com/watch?v=...

Keyboard (window focused)
    Space play/pause   Left/Right seek 5s   Up/Down volume   N/P next/previous (music)
    Video also: M max mode   F native full screen   C captions   Esc leave max / close menus
    Cmd/Ctrl+L focus the link/search box

Environment
    FREEDA_YT_CLIENTS=android      yt-dlp YouTube player_client list (comma separated)
    FREEDA_MEDIA_STATE=<path>      where the queue/preferences are saved
                                   (default ~/.pyclaw/freeda_media.json)

Integration
-----------
freeda.py
    import media_player
    ...
    # in main(), after the other windows are created:
    def media_dock_anchor():                       # (right edge, top) of the little player chips
        x, y, w, h = mini_geometry(False)          # launcher window, collapsed (131px globe)
        if mini_orb.panel_open:                    # the reasoning panel grows left: float above it
            px, py, pw, ph = mini_geometry(True)
            return px + pw - 14, py - 44 - 6
        return x + 16, y + 37                      # tucked against the left of the globe

    media_player.configure(screen_area=get_screen_area, stop_event=stop_event,
                           window_kwargs=kwargs, dock_anchor=media_dock_anchor)
    mini_orb.on_layout = media_player.relayout_dock   # needs the 2-line hook in mini_orb.py below

mini_orb.py (so the chips move when the reasoning panel opens or closes)
    on_layout: Optional[Callable[[], None]] = None            # next to on_ask = None
    # in refresh_panel(), right after `_panel_generation += 1`:
    #     if on_layout:
    #         threading.Thread(target=on_layout, daemon=True).start()
    # in _close_all():
    media_player.close_all()

assistant.py
    import media_player
    # in Assistant.ask(), replace the model call inside the try: block with
    media_reply = media_player.handle_command(text)          # "play ...", "watch ...", "pause"
    if media_reply is not None:
        reply, result = media_reply, {"provider": "media", "tools_used": []}
    else:
        result = self.client.chat(messages, route=route, on_event=lambda k, p: self._on_event(k, p, turn))
        reply = (result["choices"][0]["message"].get("content") or "").strip()
    if not reply:
        raise RuntimeError("The model returned an empty reply")
    # and duck the music while Freeda talks:
    #   in _speak():            media_player.duck(True)   before engine.say(...)
    #   in the finally: of it:  media_player.duck(False)
    # OrbApi (big orb JS bridge) can expose buttons:
    #   def open_music(self): media_player.open_music()
    #   def open_video(self): media_player.open_video()
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import webview
import yt_dlp

STATE_PATH = Path(os.environ.get("FREEDA_MEDIA_STATE") or (Path.home() / ".pyclaw" / "freeda_media.json"))
URL_TTL = 50 * 60            # resolved stream URLs expire after a few hours; refresh well before
SEARCH_N = 8
MUSIC_SIZE = (420, 650)
VIDEO_SIZE = (700, 690)
WINDOW_GAP = 14
MAX_FRACTION = 0.92
MINI_SIZE = {"music": (620, 112), "video": (620, 108)}
MINI_GAP = 10
DOCK_BTN, DOCK_GAP, DOCK_PAD = 36, 6, 4


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clean_err(exc: BaseException) -> str:
    text = _ANSI.sub("", str(exc)).strip()
    text = re.sub(r"^(ERROR:\s*)+", "", text)
    return text.splitlines()[0][:300] if text else type(exc).__name__


def _is_url(text: str) -> bool:
    return bool(re.match(r"^https?://", (text or "").strip(), re.I))


def _is_playlist(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    query = urllib.parse.parse_qs(parsed.query)
    return ("list" in query and "v" not in query) or parsed.path.rstrip("/").endswith("/playlist")


def _entry(info: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a (flat or full) yt-dlp entry into what the pages need."""
    vid = info.get("id") or ""
    url = info.get("webpage_url") or info.get("original_url") or info.get("url") or ""
    if (not url or not _is_url(url)) and vid:
        url = f"https://www.youtube.com/watch?v={vid}"
    thumb = info.get("thumbnail") or ""
    if not thumb:
        thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
        thumb = thumbs[-1]["url"] if thumbs else ""
    if not thumb and vid and len(vid) == 11 and "youtu" in url:
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    artist = (info.get("artist") or ", ".join(info.get("artists") or []) or info.get("channel")
              or info.get("uploader") or "")
    return {
        "id": vid,
        "url": url,
        "title": info.get("track") or info.get("title") or "Untitled",
        "artist": artist,
        "album": info.get("album") or "",
        "duration": info.get("duration") or 0,
        "thumb": thumb,
    }


# ---------------------------------------------------------------------------
# yt-dlp resolver (cached, retries with a plain config if the tuned one fails)
# ---------------------------------------------------------------------------
class Resolver:
    AUDIO_FMT = "bestaudio[ext=m4a]/bestaudio/best"   # AAC plays everywhere in WebKit
    VIDEO_FMT = "b"                                   # best single file with audio AND video

    def __init__(self) -> None:
        self._cache: Dict[Any, tuple] = {}
        self._lock = threading.Lock()
        self._slots = threading.Semaphore(3)

    # -- cache
    def _get(self, key: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < URL_TTL:
                return hit[1]
            self._cache.pop(key, None)
        return None

    def _put(self, key: Any, value: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._cache[key] = (time.monotonic(), value)
            if len(self._cache) > 200:
                oldest = sorted(self._cache, key=lambda k: self._cache[k][0])[:50]
                for k in oldest:
                    self._cache.pop(k, None)
        return value

    # -- yt-dlp
    @staticmethod
    def _opts(fmt: Optional[str], variant: int, flat: bool) -> Dict[str, Any]:
        opts: Dict[str, Any] = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": not flat, "socket_timeout": 30, "retries": 2,
        }
        if flat:
            opts["extract_flat"] = "in_playlist"
        elif fmt:
            opts["format"] = fmt
        if variant == 0:       # the configuration that already works for you
            clients = [c.strip() for c in os.environ.get("FREEDA_YT_CLIENTS", "android").split(",") if c.strip()]
            opts["remote_components"] = ["ejs:github"]
            opts["extractor_args"] = {"youtube": {"player_client": clients}}
        return opts

    def _extract(self, target: str, fmt: Optional[str] = None, flat: bool = False) -> Dict[str, Any]:
        last: Optional[BaseException] = None
        with self._slots:
            for variant in (0, 1):
                try:
                    with yt_dlp.YoutubeDL(self._opts(fmt, variant, flat)) as ydl:
                        info = ydl.extract_info(target, download=False)
                    if info:
                        return info
                except Exception as exc:  # noqa: BLE001
                    last = exc
        raise RuntimeError(_clean_err(last) if last else "No information was returned.")

    def _single(self, url: str, fmt: str) -> Dict[str, Any]:
        info = self._extract(url, fmt)
        if info.get("_type") in ("playlist", "multi_video"):
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise RuntimeError("That link is an empty playlist.")
            first = entries[0]
            if first.get("formats"):
                return first
            info = self._extract(first.get("webpage_url") or first.get("url") or url, fmt)
        return info

    # -- listing
    def search(self, query: str, n: int = SEARCH_N) -> List[Dict[str, Any]]:
        info = self._extract(f"ytsearch{n}:{query}", flat=True)
        return [_entry(e) for e in (info.get("entries") or []) if e and (e.get("id") or e.get("url"))]

    def expand(self, url: str) -> List[Dict[str, Any]]:
        """A link -> queue entries (a playlist gives many, a video gives one)."""
        info = self._extract(url, flat=True)
        if info.get("_type") in ("playlist", "multi_video"):
            return [_entry(e) for e in (info.get("entries") or []) if e][:200]
        return [_entry(info)]

    def related(self, title: str, channel: str, exclude: str) -> List[Dict[str, Any]]:
        results = self.search(f"{title[:80]} {channel}".strip(), SEARCH_N + 2)
        return [r for r in results if r["url"] != exclude][:SEARCH_N]

    # -- resolving to playable streams
    def resolve_audio(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        key = ("a", url)
        if not fresh:
            hit = self._get(key)
            if hit:
                return hit
        info = self._single(url, self.AUDIO_FMT)
        stream = info.get("url")
        if not stream:
            cands = [f for f in (info.get("formats") or []) if f.get("url") and f.get("acodec") not in (None, "none")]
            cands.sort(key=lambda f: (f.get("ext") == "m4a", f.get("abr") or 0), reverse=True)
            stream = cands[0]["url"] if cands else ""
        if not stream:
            raise RuntimeError("No playable audio stream was found. Try updating yt-dlp.")
        meta = _entry(info)
        meta["album"] = meta["album"] or info.get("channel") or info.get("uploader") or ""
        meta["url"] = stream           # the playable URL; the page keeps its own page-url
        return self._put(key, meta)

    def resolve_video(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        key = ("v", url)
        if not fresh:
            hit = self._get(key)
            if hit:
                return hit
        info = self._single(url, self.VIDEO_FMT)
        formats = info.get("formats") or []
        muxed = [f for f in formats if f.get("url") and f.get("vcodec") not in (None, "none")
                 and f.get("acodec") not in (None, "none") and f.get("ext") != "mhtml"]
        stream = info.get("url")
        selected: Dict[str, Any] = info
        if not stream and muxed:
            muxed.sort(key=lambda f: (f.get("ext") == "mp4", str(f.get("vcodec", "")).startswith("avc1"),
                                      f.get("height") or 0, f.get("tbr") or 0), reverse=True)
            selected = muxed[0]
            stream = selected["url"]
        if not stream:
            raise RuntimeError("No direct stream with both audio and video was found. Try updating yt-dlp.")

        by_height: Dict[int, Dict[str, Any]] = {}
        for f in muxed:
            h = int(f.get("height") or 0)
            if h and (h not in by_height or (f.get("tbr") or 0) > (by_height[h].get("tbr") or 0)):
                by_height[h] = f
        qualities = [{"id": str(f["format_id"]), "height": h, "label": f"{h}p", "url": f["url"]}
                     for h, f in sorted(by_height.items(), reverse=True)]

        meta = _entry(info)
        out = {
            "pageUrl": meta["url"] if _is_url(meta["url"]) else url,
            "url": stream,
            "title": meta["title"],
            "channel": info.get("channel") or info.get("uploader") or meta["artist"],
            "thumb": meta["thumb"],
            "duration": meta["duration"],
            "likes": info.get("like_count"),
            "views": info.get("view_count"),
            "resolution": selected.get("resolution") or (f"{selected.get('height')}p" if selected.get("height") else ""),
            "qualities": qualities,
            "caption": self._caption_url(info),
        }
        return self._put(key, out)

    @staticmethod
    def _caption_url(info: Dict[str, Any]) -> str:
        for key in ("subtitles", "automatic_captions"):
            tracks = info.get(key) or {}
            langs = [l for l in tracks if l.lower().startswith("en")]
            if not langs and key == "subtitles":
                langs = list(tracks)[:1]
            for lang in langs:
                for fmt in tracks[lang]:
                    if fmt.get("ext") == "vtt" and fmt.get("url"):
                        return fmt["url"]
        return ""


# ---------------------------------------------------------------------------
# Shared page pieces
# ---------------------------------------------------------------------------
BASE_CSS = r"""
:root{--card:rgba(255,255,255,.045);--line:rgba(90,140,230,.22);--line-hi:rgba(120,180,255,.5);
--text:#eaf1ff;--dim:#8ea0c4;--accent:#8ab4ff;--glow:#8b6bff;--bad:#f87171}
*{box-sizing:border-box}
html,body{margin:0;padding:0;width:100%;height:100%;background:transparent;color:var(--text);
font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;font-size:12.5px;
overflow:hidden;user-select:none;-webkit-user-select:none}
#wrap{height:100vh;display:flex;flex-direction:column;position:relative;
background:radial-gradient(120% 90% at 20% 0%,rgba(16,26,54,.92) 0%,rgba(7,11,24,.94) 60%);
border-radius:18px;border:1px solid rgba(80,130,220,.36);
box-shadow:0 0 24px rgba(30,90,200,.22),inset 0 0 0 1px rgba(255,255,255,.02);
-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);overflow:hidden}
.pywebview-drag-region *{pointer-events:none}
#head{display:flex;align-items:center;gap:10px;padding:12px 14px 10px 14px;flex:none}
.drag{display:flex;align-items:center;gap:10px;cursor:grab}
.grow{flex:1;align-self:stretch;min-height:28px}
.hicon{width:30px;height:30px;border-radius:9px;background:rgba(138,180,255,.1);border:1px solid var(--line-hi);
display:grid;place-items:center;color:var(--accent)}
.hicon svg{width:17px;height:17px}
.ttl{font-size:13.5px;letter-spacing:.02em}
.btns{display:flex;gap:8px}
.cbtn{width:26px;height:26px;border-radius:50%;border:1px solid var(--line-hi);background:rgba(8,16,36,.6);
color:var(--text);cursor:pointer;display:grid;place-items:center;padding:0;transition:background .15s}
.cbtn svg{width:13px;height:13px}
.cbtn:hover{background:rgba(138,180,255,.22)}
.cbtn.on{background:rgba(138,180,255,.25);border-color:var(--accent)}
svg{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ibtn{background:none;border:none;color:var(--text);cursor:pointer;padding:6px;display:grid;place-items:center;
opacity:.8;transition:opacity .15s,color .15s}
.ibtn svg{width:20px;height:20px}
.ibtn:hover{opacity:1}
.ibtn.on{color:var(--accent);opacity:1}
.ibtn.heart.on svg{fill:currentColor}
input[type=range]{-webkit-appearance:none;appearance:none;height:4px;border-radius:2px;outline:none;cursor:pointer;
margin:0;width:100%;background:linear-gradient(to right,var(--accent) var(--p,0%),rgba(255,255,255,.18) var(--p,0%))}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:11px;height:11px;border-radius:50%;
background:#fff;box-shadow:0 0 6px rgba(138,180,255,.9);border:none}
.bar{display:flex;gap:10px;padding:2px 14px 10px 14px;flex:none}
.bar[hidden]{display:none}
.bar input[type=text]{flex:1;min-width:0;background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:9px;
padding:9px 12px;color:var(--text);font-family:inherit;font-size:12.5px;outline:none;
user-select:text;-webkit-user-select:text}
.bar input[type=text]::placeholder{color:var(--dim)}
.bar input[type=text]:focus{border-color:var(--line-hi)}
.bar button{background:rgba(138,180,255,.12);color:var(--text);border:1px solid var(--line-hi);border-radius:9px;
padding:0 14px;font-family:inherit;font-size:12px;cursor:pointer}
.bar button:hover:not(:disabled){background:rgba(138,180,255,.24)}
.bar button:disabled{opacity:.5;cursor:default}
.menu{position:absolute;z-index:30;min-width:170px;background:rgba(10,16,36,.96);border:1px solid var(--line-hi);
border-radius:10px;padding:5px;box-shadow:0 8px 28px rgba(0,0,0,.5)}
.menu[hidden]{display:none}
.menu div{padding:7px 10px;border-radius:6px;cursor:pointer;font-size:12px;white-space:nowrap}
.menu div:hover{background:rgba(138,180,255,.16)}
.menu .sep{height:1px;padding:0;margin:4px 2px;background:var(--line);cursor:default}
.menu .sep:hover{background:var(--line)}
#toast{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);z-index:40;max-width:86%;
background:rgba(10,16,36,.96);border:1px solid var(--line-hi);border-radius:999px;padding:7px 14px;font-size:11.5px;
opacity:0;pointer-events:none;transition:opacity .2s;text-align:center}
#toast.on{opacity:1}
::-webkit-scrollbar{width:5px}
::-webkit-scrollbar-thumb{background:#2a3146;border-radius:3px}
.dim{color:var(--dim)}

/* ---- mini mode (the page switches between #wrap and #mini) ---- */
#mini{display:none;position:absolute;inset:6px;align-items:center;gap:14px;padding:0 16px 0 14px;border-radius:30px;
background:linear-gradient(90deg,rgba(9,20,46,.84),rgba(14,30,70,.8));border:1px solid rgba(100,170,255,.55);
box-shadow:0 0 22px rgba(50,120,255,.32),inset 0 0 26px rgba(60,130,255,.08);
-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px)}
body.mini #mini{display:flex}
body.mini #wrap{visibility:hidden;position:absolute;inset:0;height:auto;pointer-events:none}
.mart{width:72px;height:72px;border-radius:14px;object-fit:cover;flex:none;cursor:pointer;border:1px solid var(--line-hi);
background:linear-gradient(135deg,#3b2a7a,#143a7a)}
.mart.wide{width:128px;height:72px}
.mmid{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.mdrag{cursor:grab;display:block}
.mtt{font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mar{font-size:11.5px;color:var(--dim);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:14px}
.mrow{display:flex;align-items:center;gap:12px;font-size:11.5px;color:#cfe0ff;font-variant-numeric:tabular-nums;min-height:24px}
.mrow.between{justify-content:space-between;min-height:14px}
.mrow .mtm{flex:none}
.mctl{display:flex;align-items:center;gap:8px;flex:none}
.mctl .ibtn svg{width:19px;height:19px}
.mpp{width:50px;height:50px;border-radius:50%;border:2px solid #7d6bff;color:var(--text);cursor:pointer;padding:0;
background:rgba(40,36,110,.38);box-shadow:0 0 14px rgba(125,107,255,.55),inset 0 0 10px rgba(125,107,255,.25);
display:grid;place-items:center}
.mpp svg{width:22px;height:22px}
.mx{width:34px;height:34px;border-radius:50%;border:1px solid var(--line-hi);background:rgba(8,16,36,.6);color:var(--text);
cursor:pointer;padding:0;display:grid;place-items:center;margin-left:4px}
.mx svg{width:15px;height:15px}
.mx:hover{background:rgba(248,113,113,.35)}
#wave{flex:1;min-width:0;height:24px;display:block}
.mmid input[type=range]{height:4px}
"""

BASE_JS = r"""
const $ = (id) => document.getElementById(id);
const P_ = (d, extra) => '<svg viewBox="0 0 24 24"' + (extra || '') + '>' + d + '</svg>';
const ICONS = {
  play: P_('<polygon points="7,4 20,12 7,20" fill="currentColor"/>'),
  pause: P_('<rect x="6" y="4" width="4.5" height="16" rx="1" fill="currentColor"/><rect x="13.5" y="4" width="4.5" height="16" rx="1" fill="currentColor"/>'),
  next: P_('<polygon points="5,4 16,12 5,20" fill="currentColor"/><line x1="19" y1="4" x2="19" y2="20"/>'),
  prev: P_('<polygon points="19,4 8,12 19,20" fill="currentColor"/><line x1="5" y1="4" x2="5" y2="20"/>'),
  shuffle: P_('<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>'),
  repeat: P_('<path d="M17 2l4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/>'),
  repeat1: P_('<path d="M17 2l4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/><text x="12" y="15.2" font-size="8" fill="currentColor" stroke="none" text-anchor="middle">1</text>'),
  heart: P_('<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21l7.8-7.6 1-1a5.5 5.5 0 0 0 0-7.8z"/>'),
  dots: P_('<circle cx="12" cy="5" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/>'),
  vol: P_('<polygon points="3,9 7,9 12,5 12,19 7,15 3,15"/><path d="M16 8.5a5 5 0 0 1 0 7M19 5.5a9 9 0 0 1 0 13"/>'),
  mute: P_('<polygon points="3,9 7,9 12,5 12,19 7,15 3,15"/><path d="M16 9l6 6M22 9l-6 6"/>'),
  plus: P_('<path d="M12 5v14M5 12h14"/>'),
  min: P_('<path d="M5 12h14"/>'),
  close: P_('<path d="M6 6l12 12M18 6 6 18"/>'),
  music: P_('<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>'),
  video: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><polygon points="10,9 16,12 10,15" fill="currentColor"/>'),
  cc: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10.5 10a2 2 0 1 0 0 4M17 10a2 2 0 1 0 0 4"/>'),
  sliders: P_('<path d="M4 6h8M18 6h2M4 12h2M12 12h8M4 18h10M20 18h0"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>'),
  expand: P_('<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'),
  shrink: P_('<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>'),
  like: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>'),
  dislike: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>', ' style="transform:rotate(180deg)"'),
  share: P_('<path d="M14 4l7 7-7 7v-4c-6 0-9 2-11 6 1-7 4-11 11-12z"/>'),
  pip: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><rect x="12" y="11" width="6" height="5" rx="1.2" fill="currentColor"/>'),
  chev: P_('<path d="M6 15l6-6 6 6"/>'),
  search: P_('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
};
function setIcon(el, name) { if (typeof el === 'string') el = $(el); if (el) el.innerHTML = ICONS[name] || ''; }
function bindIcons() { document.querySelectorAll('[data-i]').forEach(e => { e.innerHTML = ICONS[e.dataset.i] || ''; }); }
function fmt(s, pad) {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  const two = (n) => String(n).padStart(2, '0');
  if (h) return h + ':' + two(m) + ':' + two(r);
  return (pad ? two(m) : String(m)) + ':' + two(r);
}
function esc(s) { return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
function fillRange(el, p, b) { el.style.setProperty('--p', p + '%'); if (b !== undefined) el.style.setProperty('--b', b + '%'); }
let toastT;
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), 2200); }
function typing(ev) { const t = ev.target; return t && (t.tagName === 'INPUT' && t.type === 'text'); }
function api() { return window.pywebview && window.pywebview.api; }
"""


# ---------------------------------------------------------------------------
# Music page
# ---------------------------------------------------------------------------
MUSIC_CSS = r"""
#card{margin:0 14px;padding:12px;display:flex;gap:14px;border:1px solid var(--line);border-radius:14px;background:var(--card);flex:none}
#art{width:104px;height:104px;border-radius:10px;object-fit:cover;flex:none;border:1px solid var(--line);
background:linear-gradient(135deg,#3b2a7a,#143a7a)}
#meta{flex:1;min-width:0;display:flex;flex-direction:column}
.r1{display:flex;align-items:flex-start;gap:2px}
#tt{flex:1;min-width:0;font-size:15px;line-height:1.25;padding-top:3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#ar{margin-top:2px;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#al{margin-top:3px;font-size:12px;color:var(--accent);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-height:15px}
#st{font-size:10.5px;color:var(--dim);min-height:13px;margin-top:2px}
#st.err{color:#fca5a5}
#seekrow{margin-top:auto}
#times{margin-top:7px;font-size:12px;color:#cfe0ff;font-variant-numeric:tabular-nums}
#ctrls{display:flex;justify-content:center;align-items:center;gap:26px;padding:14px 0 6px;flex:none}
#pp{width:60px;height:60px;border-radius:50%;border:2px solid #7d6bff;color:var(--text);cursor:pointer;
background:rgba(40,36,110,.38);box-shadow:0 0 16px rgba(125,107,255,.55),inset 0 0 12px rgba(125,107,255,.25);
display:grid;place-items:center;padding:0;transition:transform .12s}
#pp:active{transform:scale(.95)}
#pp svg{width:26px;height:26px}
#volrow{display:flex;align-items:center;gap:12px;padding:4px 18px 10px;flex:none}
#vpct{width:34px;text-align:right;font-size:12px;color:var(--dim);font-variant-numeric:tabular-nums}
#lhead{display:flex;justify-content:space-between;align-items:center;padding:11px 18px 8px;border-top:1px solid var(--line);
font-size:14px;flex:none}
#lhead .r{display:flex;align-items:center;gap:6px;color:var(--dim);font-size:12px;cursor:pointer}
#lhead .r svg{width:15px;height:15px;transition:transform .2s}
#lhead.closed .r svg{transform:rotate(180deg)}
#list{flex:1;overflow-y:auto;padding:0 10px 12px;min-height:0}
#list[hidden]{display:none}
.trk{display:grid;grid-template-columns:28px 1fr auto 20px;gap:8px;align-items:center;padding:9px 8px;
border-bottom:1px solid rgba(90,140,230,.12);cursor:pointer;border-radius:8px}
.trk:hover{background:rgba(138,180,255,.07)}
.trk.act{background:rgba(70,110,230,.24);border:1px solid var(--line-hi)}
.trk .ix{text-align:center;color:var(--dim);font-size:12px}
.trk .tm{min-width:0}
.trk .t1{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.trk .t2{font-size:11px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px}
.trk .d{font-size:12px;color:#cfe0ff;font-variant-numeric:tabular-nums}
.trk .rm{background:none;border:none;color:var(--dim);cursor:pointer;font-size:11px;opacity:0;padding:0}
.trk:hover .rm{opacity:1}
.trk .rm:hover{color:var(--bad)}
.trk .add{background:none;border:1px solid var(--line);border-radius:6px;color:var(--accent);cursor:pointer;
width:20px;height:20px;padding:0;font-size:14px;line-height:1}
.eq{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
.eq i{display:block;width:3px;background:#8ab4ff;border-radius:1px;height:4px}
.eq.on i{animation:eq 0.9s ease-in-out infinite}
.eq.on i:nth-child(2){animation-delay:.2s}.eq.on i:nth-child(3){animation-delay:.4s}
@keyframes eq{0%,100%{height:3px}50%{height:14px}}
.empty{text-align:center;color:var(--dim);padding:34px 20px;line-height:1.6}
#seek{height:4px}
"""

MUSIC_BODY = r"""
<div id="wrap">
  <div id="head">
    <div class="drag pywebview-drag-region"><div class="hicon" data-i="music"></div><span class="ttl">Music Player</span></div>
    <div class="grow pywebview-drag-region"></div>
    <div class="btns">
      <button class="cbtn" id="addbtn" title="Search or add (Cmd+L)" data-i="plus"></button>
      <button class="cbtn" id="minimode" title="Mini player" data-i="pip"></button>
      <button class="cbtn" id="minbtn" title="Minimise" data-i="min"></button>
      <button class="cbtn" id="closebtn" title="Close" data-i="close"></button>
    </div>
  </div>
  <form class="bar" id="addbar" hidden>
    <input type="text" id="q" placeholder="Search songs, or paste a YouTube link or playlist…" autocomplete="off">
    <button id="go" type="submit">Go</button>
  </form>
  <div id="card">
    <img id="art" alt="">
    <div id="meta">
      <div class="r1"><div id="tt">Nothing playing</div>
        <button class="ibtn heart" id="heart" title="Like" data-i="heart"></button>
        <button class="ibtn" id="dots" title="More" data-i="dots"></button></div>
      <div id="ar" class="dim">Search or paste a link to start</div>
      <div id="al"></div>
      <div id="st"></div>
      <div id="seekrow"><input type="range" id="seek" min="0" max="1000" value="0" step="1">
        <div id="times"><span id="cur">0:00</span> / <span id="dur">0:00</span></div></div>
    </div>
  </div>
  <div id="ctrls">
    <button class="ibtn" id="shuf" title="Shuffle (S)" data-i="shuffle"></button>
    <button class="ibtn" id="prev" title="Previous (P)" data-i="prev"></button>
    <button id="pp" title="Play / pause (Space)"></button>
    <button class="ibtn" id="nxt" title="Next (N)" data-i="next"></button>
    <button class="ibtn" id="rep" title="Repeat (R)" data-i="repeat"></button>
  </div>
  <div id="volrow"><button class="ibtn" id="mutebtn" title="Mute (Up/Down adjusts)"></button>
    <input type="range" id="vol" min="0" max="100" value="80"><span id="vpct">80%</span></div>
  <div id="lhead"><span id="ltitle">Now Playing</span>
    <span class="r" id="lright"><span id="lcount">0 tracks</span><span data-i="chev"></span></span></div>
  <div id="list"></div>
  <div class="menu" id="menu" hidden></div>
  <div id="toast"></div>
  <audio id="a" preload="auto"></audio>
</div>
<div id="mini">
  <img class="mart" id="mart" title="Expand" alt="">
  <div class="mmid">
    <div class="mdrag pywebview-drag-region"><div class="mtt" id="mtt">Nothing playing</div><div class="mar" id="mar"></div></div>
    <input type="range" id="mseek" min="0" max="1000" value="0" step="1">
    <div class="mrow"><span class="mtm"><span id="mcur">0:00</span> / <span id="mdur">0:00</span></span><canvas id="wave"></canvas></div>
  </div>
  <div class="mctl">
    <button class="ibtn" id="mprev" title="Previous" data-i="prev"></button>
    <button class="mpp" id="mpp" title="Play / pause"></button>
    <button class="ibtn" id="mnext" title="Next" data-i="next"></button>
    <button class="mx" id="mx" title="Close" data-i="close"></button>
  </div>
</div>
"""

MUSIC_JS = r"""
const a = $('a');
let S = {queue: [], index: -1, volume: 0.8, shuffle: false, repeat: 'off', liked: [], muted: false};
let results = [], mode = 'queue', duck = 1, token = 0, fails = 0, hist = [], seeking = false;
let retried = null, pendingSeek = 0, listOpen = true, syncT, inited = false, resultsFor = '';

const cur = () => S.queue[S.index] || null;
const playing = () => !!a.src && !a.paused && !a.ended;

// ---- synth-wave (simulated on purpose: the stream is cross-origin, so tapping it with Web Audio would mute it)
let isMini = false;
const wv = {lvl: [], phase: 0, last: 0, on: false, bpm: 110, seed: 1};
function seedTrack(t) {
  let h = 2166136261; const str = (t && (t.url || t.title)) || '';
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  h = h >>> 0; wv.seed = (h % 1000) / 10; wv.bpm = 86 + (h % 46);
}
function waveKick() { if (!isMini || wv.on) return; wv.on = true; wv.last = performance.now(); requestAnimationFrame(waveFrame); }
function waveFrame(now) {
  const c = $('wave');
  if (!c || !isMini || !c.clientWidth) { wv.on = false; return; }
  const dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const dt = Math.min(0.05, (now - wv.last) / 1000); wv.last = now;
  const active = playing();
  const vol = S.muted ? 0.12 : 0.45 + 0.55 * Math.min(1, S.volume);
  wv.phase += dt * wv.bpm / 60;
  const beat = Math.pow(1 - (wv.phase % 1), 3), off = Math.pow(1 - ((wv.phase * 2 + 0.5) % 1), 4);
  const t = now / 1000, step = 4, n = Math.max(8, Math.floor(W / step)), mid = (n - 1) / 2;
  if (wv.lvl.length !== n) wv.lvl = new Array(n).fill(0);
  const ctx = c.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  const g = ctx.createLinearGradient(0, 0, W, 0);
  g.addColorStop(0, '#5b9dff'); g.addColorStop(0.5, '#b57bff'); g.addColorStop(1, '#5b9dff');
  ctx.strokeStyle = g; ctx.lineCap = 'round'; ctx.lineWidth = 2; ctx.shadowColor = 'rgba(150,110,255,.95)'; ctx.shadowBlur = 8;
  const x0 = (W - n * step) / 2 + step / 2; let peak = 0;
  for (let i = 0; i < n; i++) {
    const u = Math.abs(i - mid) / mid, env = Math.exp(-2.2 * Math.pow(u, 1.5));
    const a1 = 0.5 + 0.5 * Math.sin(t * (2.3 + i * 0.31) + i * 1.7 + wv.seed);
    const a2 = 0.5 + 0.5 * Math.sin(t * (4.1 + i * 0.17) + i * 0.9 + wv.seed * 2);
    const energy = 0.5 * a1 * a2 + 0.3 * beat * (1 - 0.6 * u) + 0.2 * off * (0.4 + 0.6 * u);
    const target = active ? vol * env * (0.16 + 0.84 * Math.min(1, energy * 1.6)) : 0;
    wv.lvl[i] += (target - wv.lvl[i]) * (target > wv.lvl[i] ? 0.45 : 0.14);
    peak = Math.max(peak, wv.lvl[i]);
    const hh = 2 + wv.lvl[i] * (H - 4), x = x0 + i * step;
    ctx.globalAlpha = 0.35 + 0.65 * Math.min(1, wv.lvl[i] * 2.2);
    ctx.beginPath(); ctx.moveTo(x, H / 2 - hh / 2); ctx.lineTo(x, H / 2 + hh / 2); ctx.stroke();
  }
  ctx.globalAlpha = 1;
  if (active || peak > 0.02) requestAnimationFrame(waveFrame); else wv.on = false;   // settles, then stops drawing
}

function setTimes(c, d) { $('cur').textContent = fmt(c); $('dur').textContent = fmt(d); $('mcur').textContent = fmt(c); $('mdur').textContent = fmt(d); }
const seeks = [$('seek'), $('mseek')];
function syncSeek(val, p) { for (const el of seeks) { el.value = val; fillRange(el, p); } }

function setStatus(msg, err) { const s = $('st'); s.textContent = msg || ''; s.className = err ? 'err' : ''; }

function showTrack(t) {
  $('tt').textContent = t ? (t.title || 'Untitled') : 'Nothing playing';
  $('ar').textContent = t ? (t.artist || '') : 'Search or paste a link to start';
  $('al').textContent = t ? (t.album || '') : '';
  const art = $('art');
  if (t && t.thumb) { art.src = t.thumb; art.style.visibility = 'visible'; }
  else { art.removeAttribute('src'); art.style.visibility = t ? 'visible' : 'hidden'; }
  setTimes(0, t && t.duration || 0); syncSeek(0, 0);
  $('mtt').textContent = t ? (t.title || 'Untitled') : 'Nothing playing';
  $('mar').textContent = t ? (t.artist || '') : 'Open the full player to add music';
  const ma = $('mart'); if (t && t.thumb) { ma.src = t.thumb; ma.style.visibility = 'visible'; } else { ma.removeAttribute('src'); ma.style.visibility = t ? 'visible' : 'hidden'; }
  seedTrack(t);
  setHeart();
}
$('art').addEventListener('error', () => { $('art').style.visibility = 'hidden'; });
$('mart').addEventListener('error', () => { $('mart').style.visibility = 'hidden'; });

function setHeart() { const t = cur(); $('heart').classList.toggle('on', !!t && S.liked.includes(t.url)); }

function renderTransport() {
  setIcon('pp', playing() ? 'pause' : 'play'); setIcon('mpp', playing() ? 'pause' : 'play'); waveKick();
  $('shuf').classList.toggle('on', S.shuffle);
  $('rep').classList.toggle('on', S.repeat !== 'off');
  setIcon('rep', S.repeat === 'one' ? 'repeat1' : 'repeat');
  const eq = document.querySelector('.trk.act .eq'); if (eq) eq.classList.toggle('on', playing());
}

function row(t, i, isResult) {
  const act = !isResult && i === S.index;
  const ix = act ? '<span class="eq' + (playing() ? ' on' : '') + '"><i></i><i></i><i></i></span>' : (isResult ? '' : (i + 1));
  const tail = isResult ? '<button class="add" data-add="' + i + '" title="Add to queue">+</button>'
                        : '<button class="rm" data-rm="' + i + '" title="Remove">✕</button>';
  return '<div class="trk' + (act ? ' act' : '') + '" data-i="' + i + '"><div class="ix">' + ix + '</div>' +
    '<div class="tm"><div class="t1">' + esc(t.title) + '</div><div class="t2">' + esc(t.artist) + '</div></div>' +
    '<div class="d">' + (t.duration ? fmt(t.duration) : '') + '</div>' + tail + '</div>';
}

function render() {
  const list = $('list'), head = $('lhead');
  list.hidden = !listOpen; head.classList.toggle('closed', !listOpen);
  if (mode === 'results') {
    $('ltitle').textContent = 'Results for “' + resultsFor + '”';
    $('lcount').textContent = 'Back to queue';
    list.innerHTML = results.length ? results.map((t, i) => row(t, i, true)).join('') : '<div class="empty">No results.</div>';
  } else {
    $('ltitle').textContent = 'Now Playing';
    $('lcount').textContent = S.queue.length + (S.queue.length === 1 ? ' track' : ' tracks');
    list.innerHTML = S.queue.length ? S.queue.map((t, i) => row(t, i, false)).join('')
      : '<div class="empty">Your queue is empty.<br>Press + to search or paste a link.</div>';
    const act = list.querySelector('.trk.act'); if (act && act.scrollIntoView) act.scrollIntoView({block: 'nearest'});
  }
  renderTransport();
}

function applyVolume() {
  a.volume = Math.max(0, Math.min(1, S.volume * duck));
  a.muted = !!S.muted;
  const p = Math.round(S.volume * 100);
  $('vol').value = p; fillRange($('vol'), S.muted ? 0 : p);
  $('vpct').textContent = String(p).padStart(2, '0') + '%';
  setIcon('mutebtn', (S.muted || p === 0) ? 'mute' : 'vol');
}

function sync() {
  clearTimeout(syncT);
  syncT = setTimeout(() => {
    const slim = S.queue.map(t => ({id: t.id, url: t.url, title: t.title, artist: t.artist, album: t.album, duration: t.duration, thumb: t.thumb}));
    try { api().sync({queue: slim, index: S.index, volume: S.volume, shuffle: S.shuffle, repeat: S.repeat}); } catch (e) {}
  }, 400);
}

async function playIndex(i, o) {
  o = o || {};
  if (i < 0 || i >= S.queue.length) return;
  const t = ++token, tr = S.queue[i];
  if (S.index !== i && S.index >= 0 && !o.fromHistory) { hist.push(S.index); if (hist.length > 50) hist.shift(); }
  S.index = i; pendingSeek = o.at || 0;
  showTrack(tr); render(); setStatus('Loading…');
  try {
    const r = await api().resolve(tr.url, !!o.fresh);
    if (t !== token) return;
    if (r.error) throw new Error(r.error);
    Object.assign(tr, {title: r.title || tr.title, artist: r.artist || tr.artist, album: r.album || tr.album,
                       duration: r.duration || tr.duration, thumb: r.thumb || tr.thumb});
    showTrack(tr); render();
    a.src = r.url; a.load(); applyVolume();
    await a.play();
    fails = 0; setStatus('');
    mediaMeta(tr);
  } catch (e) {
    if (t !== token) return;
    if (e && e.name === 'AbortError') return;
    if (e && e.name === 'NotAllowedError') { setStatus('Press play to start'); renderTransport(); return; }
    fails++; setStatus('⚠ ' + (e.message || e), true);
    if (fails <= 3 && S.index < S.queue.length - 1) setTimeout(() => { if (t === token) next(true); }, 1400);
  }
  sync();
}

function pickNext(auto) {
  const n = S.queue.length; if (!n) return -1;
  if (S.shuffle && n > 1) { let j; do { j = Math.floor(Math.random() * n); } while (j === S.index); return j; }
  const j = S.index + 1;
  if (j < n) return j;
  return S.repeat === 'all' ? 0 : -1;
}
function next(auto) { const j = pickNext(auto); if (j >= 0) playIndex(j); else if (!auto) toast('End of queue'); }
function prev() {
  if (a.currentTime > 3 || (!hist.length && S.index <= 0)) { a.currentTime = 0; return; }
  let j = hist.length ? hist.pop() : S.index - 1;
  if (j < 0 || j >= S.queue.length) j = Math.max(0, S.index - 1);
  playIndex(j, {fromHistory: true});
}
function toggle() {
  if (!a.src) { if (S.queue.length) playIndex(S.index >= 0 ? S.index : 0); return; }
  if (a.paused) a.play().catch(() => {}); else a.pause();
}

function removeAt(i) {
  const wasCur = i === S.index;
  S.queue.splice(i, 1);
  if (i < S.index) S.index--;
  if (wasCur) {
    token++; a.pause(); a.removeAttribute('src'); a.load();
    if (S.queue.length) { S.index = Math.min(i, S.queue.length - 1); playIndex(S.index, {fromHistory: true}); }
    else { S.index = -1; showTrack(null); }
  }
  render(); sync();
}
function clearQueue() { token++; a.pause(); a.removeAttribute('src'); a.load(); S.queue = []; S.index = -1; hist = []; showTrack(null); render(); sync(); }

function addEntries(entries, playFirst) {
  const start = S.queue.length; let firstIdx = -1;
  entries.forEach(e => {
    const dup = S.queue.findIndex(q => q.url === e.url);
    if (dup >= 0) { if (firstIdx < 0) firstIdx = dup; return; }
    S.queue.push(e); if (firstIdx < 0) firstIdx = S.queue.length - 1;
  });
  render(); sync();
  if (playFirst && firstIdx >= 0) playIndex(firstIdx);
  return firstIdx;
}
window.enqueue = (entries, play) => { mode = 'queue'; addEntries(entries || [], !!play); };

// ---- add / search
$('addbar').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const q = $('q').value.trim(); if (!q) return;
  const go = $('go'); go.disabled = true; go.textContent = '…';
  try {
    if (/^https?:\/\//i.test(q)) {
      const r = await api().add(q); if (r.error) throw new Error(r.error);
      mode = 'queue'; addEntries(r.entries, true); $('q').value = '';
      if (r.entries.length > 1) toast('Added ' + r.entries.length + ' tracks');
    } else {
      const r = await api().search(q); if (r.error) throw new Error(r.error);
      results = r.entries; resultsFor = q; mode = 'results'; listOpen = true; render();
    }
  } catch (e) { toast('⚠ ' + (e.message || e)); }
  go.disabled = false; go.textContent = 'Go';
});
function showAddBar(show) {
  const bar = $('addbar'); bar.hidden = show === undefined ? !bar.hidden : !show;
  $('addbtn').classList.toggle('on', !bar.hidden);
  if (!bar.hidden) $('q').focus();
}

// ---- list interactions
$('list').addEventListener('click', (ev) => {
  const rm = ev.target.closest('[data-rm]'), ad = ev.target.closest('[data-add]'), tr = ev.target.closest('.trk');
  if (rm) { removeAt(+rm.dataset.rm); return; }
  if (ad) { addEntries([results[+ad.dataset.add]], false); toast('Added to queue'); return; }
  if (!tr) return;
  const i = +tr.dataset.i;
  if (mode === 'results') addEntries([results[i]], true);
  else if (i === S.index && a.src) toggle(); else playIndex(i);
});
$('lright').addEventListener('click', () => {
  if (mode === 'results') { mode = 'queue'; render(); return; }
  listOpen = !listOpen; render();
});

// ---- transport
$('pp').addEventListener('click', toggle);
$('nxt').addEventListener('click', () => next(false));
$('prev').addEventListener('click', prev);
$('shuf').addEventListener('click', () => { S.shuffle = !S.shuffle; renderTransport(); sync(); });
$('rep').addEventListener('click', () => { S.repeat = {off: 'all', all: 'one', one: 'off'}[S.repeat]; renderTransport(); sync(); toast('Repeat: ' + S.repeat); });
$('heart').addEventListener('click', async () => {
  const t = cur(); if (!t) return;
  const on = await api().like(t.url);
  S.liked = on ? S.liked.concat([t.url]) : S.liked.filter(u => u !== t.url); setHeart();
});
$('vol').addEventListener('input', (e) => { S.volume = e.target.value / 100; S.muted = false; applyVolume(); sync(); });
$('mutebtn').addEventListener('click', () => { S.muted = !S.muted; applyVolume(); });
$('addbtn').addEventListener('click', () => showAddBar());
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());

function bindSeek(el) {
  el.addEventListener('input', () => {
    seeking = true; const d = a.duration || 0;
    syncSeek(el.value, el.value / 10); $('cur').textContent = fmt(d * el.value / 1000); $('mcur').textContent = $('cur').textContent;
  });
  el.addEventListener('change', () => { if (a.duration) a.currentTime = a.duration * el.value / 1000; seeking = false; });
}
seeks.forEach(bindSeek);

// ---- audio events
a.addEventListener('timeupdate', () => {
  if (seeking) return;
  const d = a.duration || 0, p = d ? a.currentTime / d * 100 : 0;
  syncSeek(p * 10, p); $('cur').textContent = fmt(a.currentTime); $('mcur').textContent = $('cur').textContent;
});
a.addEventListener('loadedmetadata', () => {
  $('dur').textContent = fmt(a.duration); $('mdur').textContent = $('dur').textContent;
  const t = cur(); if (t && isFinite(a.duration)) t.duration = a.duration;
  if (pendingSeek) { a.currentTime = pendingSeek; pendingSeek = 0; }
});
a.addEventListener('play', () => { renderTransport(); try { api().notify_playing(true); } catch (e) {} });
a.addEventListener('playing', () => { retried = null; renderTransport(); setStatus(''); });
a.addEventListener('pause', () => { renderTransport(); try { api().notify_playing(false); } catch (e) {} });
a.addEventListener('ended', () => {
  if (S.repeat === 'one') { a.currentTime = 0; a.play().catch(() => {}); return; }
  const j = pickNext(true); if (j >= 0) playIndex(j); else renderTransport();
});
a.addEventListener('error', () => {
  const t = cur(); if (!t || !a.getAttribute('src')) return;
  if (retried !== t.url) { retried = t.url; setStatus('Refreshing stream…'); playIndex(S.index, {fresh: true, at: a.currentTime, fromHistory: true}); }
  else setStatus('⚠ Could not play this track', true);
});

// ---- menu
$('dots').addEventListener('click', (ev) => {
  ev.stopPropagation();
  const m = $('menu'); const t = cur();
  m.innerHTML = (t ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div><div data-m="remove">Remove from queue</div><div class="sep"></div>' : '') +
    '<div data-m="clear">Clear queue</div>';
  m.style.right = '16px'; m.style.top = '112px'; m.hidden = !m.hidden;
});
$('menu').addEventListener('click', async (ev) => {
  const k = ev.target.dataset.m; $('menu').hidden = true; const t = cur();
  if (k === 'open' && t) api().open_external(t.url);
  else if (k === 'copy' && t) { await api().copy(t.url); toast('Link copied'); }
  else if (k === 'remove') removeAt(S.index);
  else if (k === 'clear') clearQueue();
});
document.addEventListener('click', (e) => { if (!e.target.closest('#menu,#dots')) $('menu').hidden = true; });

// ---- keyboard
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); showAddBar(true); return; }
  if (e.key === 'Escape') { $('menu').hidden = true; if (mode === 'results') { mode = 'queue'; render(); } return; }
  if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); toggle(); }
  else if (k === 'ArrowRight') { if (a.duration) a.currentTime = Math.min(a.duration, a.currentTime + 5); }
  else if (k === 'ArrowLeft') a.currentTime = Math.max(0, a.currentTime - 5);
  else if (k === 'ArrowUp') { e.preventDefault(); S.volume = Math.min(1, S.volume + .05); S.muted = false; applyVolume(); sync(); }
  else if (k === 'ArrowDown') { e.preventDefault(); S.volume = Math.max(0, S.volume - .05); applyVolume(); sync(); }
  else if (k === 'n' || k === 'N') next(false);
  else if (k === 'p' || k === 'P') prev();
  else if (k === 's' || k === 'S') $('shuf').click();
  else if (k === 'r' || k === 'R') $('rep').click();
});

// ---- remote hooks (called from Python) and OS media keys
window.remoteControl = (cmd) => {
  if (cmd === 'pause') a.pause();
  else if (cmd === 'play') toggle_play_only();
  else if (cmd === 'toggle') toggle();
  else if (cmd === 'next') next(false);
  else if (cmd === 'prev') prev();
};
function toggle_play_only() { if (!a.src) toggle(); else a.play().catch(() => {}); }
window.pauseExternal = () => a.pause();
window.setDuck = (on) => { duck = on ? 0.25 : 1; applyVolume(); };

function mediaMeta(t) {
  try {
    if (!('mediaSession' in navigator)) return;
    navigator.mediaSession.metadata = new MediaMetadata({title: t.title || '', artist: t.artist || '', album: t.album || '',
      artwork: t.thumb ? [{src: t.thumb}] : []});
    const ms = navigator.mediaSession;
    ms.setActionHandler('play', () => a.play());
    ms.setActionHandler('pause', () => a.pause());
    ms.setActionHandler('nexttrack', () => next(false));
    ms.setActionHandler('previoustrack', () => prev());
    ms.setActionHandler('seekto', (d) => { if (d.seekTime != null) a.currentTime = d.seekTime; });
  } catch (e) {}
}

// ---- mini mode
async function setMini(on) {
  on = !!on; if (on === isMini) return;
  if (on) {
    isMini = true; document.body.classList.add('mini'); $('menu').hidden = true;
    try { await api().set_mini(true); } catch (e) {}
    waveKick();
  } else {
    try { await api().set_mini(false); } catch (e) {}
    isMini = false; document.body.classList.remove('mini'); render();
  }
}
window.setMini = setMini; window.toggleMini = () => setMini(!isMini);
$('minimode').addEventListener('click', () => setMini(true));
$('mart').addEventListener('click', () => setMini(false));
$('mpp').addEventListener('click', toggle);
$('mprev').addEventListener('click', prev);
$('mnext').addEventListener('click', () => next(false));
$('mx').addEventListener('click', () => api().close());
$('mini').addEventListener('wheel', (e) => {
  e.preventDefault(); S.volume = Math.max(0, Math.min(1, S.volume + (e.deltaY < 0 ? 0.03 : -0.03))); S.muted = false; applyVolume(); sync();
}, {passive: false});

async function init() {
  if (inited) return; inited = true;
  bindIcons();
  const b = await api().boot();
  if (b.mini) { isMini = true; document.body.classList.add('mini'); }
  Object.assign(S, b.state);
  S.muted = false;
  applyVolume();
  if (S.index >= S.queue.length) S.index = S.queue.length - 1;
  showTrack(cur()); render();
  if (!S.queue.length && !isMini) showAddBar(true);
  if (b.autoplay && cur()) playIndex(S.index);
}
window.addEventListener('pywebviewready', init);
if (window.pywebview && window.pywebview.api) init();
setIcon('pp', 'play'); setIcon('mpp', 'play'); setIcon('mutebtn', 'vol');
"""

# ---------------------------------------------------------------------------
# Video page
# ---------------------------------------------------------------------------
VIDEO_CSS = r"""
#stage{position:relative;margin:0 14px;border:1px solid var(--line-hi);border-radius:14px;overflow:hidden;background:#000;
aspect-ratio:16/9;flex:none;box-shadow:0 0 18px rgba(60,110,255,.18)}
#v{width:100%;height:100%;object-fit:contain;background:#000;display:block}
#empty{position:absolute;inset:0;display:grid;place-items:center;text-align:center;color:var(--dim);line-height:1.7;
background:radial-gradient(90% 90% at 50% 40%,rgba(30,40,90,.5),rgba(0,0,0,.9));padding:20px}
#empty[hidden],#busy[hidden],#bigplay[hidden]{display:none}
#busy{position:absolute;inset:0;display:grid;place-items:center;background:rgba(0,0,0,.45);color:#dbe8ff;font-size:12.5px}
#busy span:before{content:"";display:inline-block;width:12px;height:12px;margin-right:9px;vertical-align:-2px;
border:2px solid rgba(255,255,255,.25);border-top-color:#fff;border-radius:50%;animation:sp .8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
#bigplay{position:absolute;left:50%;top:50%;width:76px;height:76px;margin:-38px 0 0 -38px;border-radius:50%;cursor:pointer;
border:2px solid rgba(190,200,255,.9);background:rgba(60,50,150,.35);color:#fff;display:grid;place-items:center;padding:0;
box-shadow:0 0 22px rgba(130,110,255,.55);transition:transform .15s,opacity .2s}
#bigplay:hover{transform:scale(1.06)}
#bigplay svg{width:32px;height:32px}
#ctl{position:absolute;left:0;right:0;bottom:0;display:flex;align-items:center;gap:10px;padding:26px 14px 10px;
background:linear-gradient(to top,rgba(0,0,0,.78),rgba(0,0,0,0));transition:opacity .25s}
#ctl span{font-size:12px;font-variant-numeric:tabular-nums;color:#e8f0ff}
#seek{flex:1;height:4px;background:linear-gradient(to right,var(--accent) var(--p,0%),rgba(255,255,255,.4) var(--p,0%) var(--b,0%),rgba(255,255,255,.16) var(--b,0%))}
#ctl .ibtn{padding:4px;color:#fff}
#ctl .ibtn svg{width:19px;height:19px}
#stage.idle #ctl,#stage.idle #bigplay.pl{opacity:0}
#stage.idle{cursor:none}
#bigplay.pl{opacity:0;pointer-events:none}
#pop{position:absolute;right:12px;bottom:52px;z-index:5;background:rgba(10,16,36,.96);border:1px solid var(--line-hi);
border-radius:12px;padding:10px 12px;min-width:210px;box-shadow:0 8px 28px rgba(0,0,0,.55)}
#pop[hidden]{display:none}
#pop h4{margin:0 0 6px;font-size:10.5px;font-weight:400;color:var(--dim);letter-spacing:.04em}
#pop .chips{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:10px}
#pop .chips:last-child{margin-bottom:0}
.chip{border:1px solid var(--line);border-radius:999px;padding:3px 10px;cursor:pointer;font-size:11.5px;color:var(--dim)}
.chip:hover{color:var(--text);border-color:var(--line-hi)}
.chip.on{color:var(--text);background:rgba(138,180,255,.16);border-color:var(--accent)}
#info{display:flex;align-items:center;gap:12px;padding:12px 18px;flex:none}
#av{width:42px;height:42px;border-radius:50%;object-fit:cover;flex:none;border:1px solid var(--line-hi);
background:radial-gradient(circle at 35% 35%,#7d6bff,#142a6a)}
#im{flex:1;min-width:0}
#vt{font-size:14.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#vc{font-size:11.5px;color:var(--accent);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#acts{display:flex;align-items:center;gap:2px;flex:none}
#acts .ibtn{display:flex;align-items:center;gap:5px;font-family:inherit;font-size:12px;color:#cfe0ff}
#acts .ibtn svg{width:19px;height:19px}
#upnext{flex:1;min-height:0;display:flex;flex-direction:column;border-top:1px solid var(--line)}
#uh{padding:11px 18px 6px;font-size:14px;flex:none}
#ul{flex:1;overflow-y:auto;padding:0 12px 12px;min-height:0}
.up{display:grid;grid-template-columns:118px 1fr;gap:12px;padding:7px 6px;border-radius:9px;cursor:pointer;align-items:center}
.up:hover{background:rgba(138,180,255,.08)}
.up .th{position:relative;width:118px;aspect-ratio:16/9;border-radius:7px;overflow:hidden;background:#0a1230;border:1px solid var(--line)}
.up .th img{width:100%;height:100%;object-fit:cover;display:block}
.up .th b{position:absolute;right:4px;bottom:4px;font-weight:400;font-size:10px;background:rgba(0,0,0,.75);border-radius:4px;padding:1px 4px}
.up .u1{font-size:12.5px;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.up .u2{font-size:11px;color:var(--dim);margin-top:3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.none{color:var(--dim);padding:22px;text-align:center}

/* MINI: the real <video> floats over the thumbnail slot (inline left/top/width/height set by placeMiniVideo) */
body.mini #v.minivid{visibility:visible;position:fixed;z-index:6;pointer-events:auto;object-fit:cover;overflow:hidden;
border-radius:12px;border:1px solid var(--line-hi);cursor:pointer;background:#000}

/* MAX mode: big player, no playlist, slim info row */
body.max #upnext{display:none}
body.max #stage{flex:1;aspect-ratio:auto;min-height:0;margin:0 14px 0}
body.max #info{padding:8px 18px}
body.max #av,body.max #acts .lbl{display:none}
body.max #vt{font-size:13.5px}
"""

VIDEO_BODY = r"""
<div id="wrap">
  <div id="head">
    <div class="drag pywebview-drag-region"><div class="hicon" data-i="video"></div><span class="ttl">Video Player</span></div>
    <div class="grow pywebview-drag-region"></div>
    <div class="btns">
      <button class="cbtn" id="addbtn" title="Open link or search (Cmd+L)" data-i="search"></button>
      <button class="cbtn" id="minimode" title="Mini player" data-i="pip"></button>
      <button class="cbtn" id="minbtn" title="Minimise" data-i="min"></button>
      <button class="cbtn" id="closebtn" title="Close" data-i="close"></button>
    </div>
  </div>
  <form class="bar" id="bar">
    <input type="text" id="url" placeholder="Paste a YouTube link, playlist, or type to search…" autocomplete="off">
    <button id="go" type="submit">Play</button>
  </form>
  <div id="stage">
    <video id="v" playsinline preload="metadata"></video>
    <div id="empty"><div>Paste a link above or search to start watching.<br><span class="dim">Videos load paused; press play to start. M for max mode, F for full screen.</span></div></div>
    <div id="busy" hidden><span id="busytxt">Loading…</span></div>
    <button id="bigplay" hidden></button>
    <div id="pop" hidden></div>
    <div id="ctl">
      <span id="cur">00:00</span>
      <input type="range" id="seek" min="0" max="1000" value="0" step="1">
      <span id="dur">00:00</span>
      <button class="ibtn" id="ccb" title="Captions (C)" data-i="cc"></button>
      <button class="ibtn" id="gear" title="Speed and quality" data-i="sliders"></button>
      <button class="ibtn" id="maxb" title="Max mode (M)"></button>
    </div>
  </div>
  <div id="info">
    <img id="av" alt="">
    <div id="im"><div id="vt">Ready to play</div><div id="vc"></div></div>
    <div id="acts">
      <button class="ibtn" id="like" title="Like"><span data-i="like"></span><span class="lbl" id="lc"></span></button>
      <button class="ibtn" id="dis" title="Dislike" data-i="dislike"></button>
      <button class="ibtn" id="shr" title="Copy link" data-i="share"></button>
      <button class="ibtn" id="more" title="More" data-i="dots"></button>
    </div>
  </div>
  <div id="upnext"><div id="uh">Up Next</div><div id="ul"></div></div>
  <div class="menu" id="menu" hidden></div>
  <div id="toast"></div>
</div>
<div id="mini">
  <img class="mart wide" id="mart" title="Expand" alt="">
  <div class="mmid">
    <div class="mdrag pywebview-drag-region"><div class="mtt" id="mtt">Ready to play</div><div class="mar" id="mar"></div></div>
    <input type="range" id="mseek" min="0" max="1000" value="0" step="1">
    <div class="mrow between"><span id="mcur">00:00</span><span id="mdur">00:00</span></div>
  </div>
  <div class="mctl">
    <button class="mpp" id="mpp" title="Play / pause"></button>
    <button class="mx" id="mx" title="Close" data-i="close"></button>
  </div>
</div>
"""

VIDEO_JS = r"""
const v = $('v'), stage = $('stage'), seek = $('seek');
let cur = null, ups = [], P = {volume: .8, autoplay: true, loop: false, rate: 1, liked: []};
let req = 0, qSel = 'auto', capLoaded = false, capOn = false, maxed = false, retried = null;
let duck = 1, idleT, seeking = false, pendingSeek = 0, disliked = false, inited = false, saveT;
let isMini = false;
const mseek = $('mseek');
function syncSeek(val, p, b) { for (const el of [seek, mseek]) { el.value = val; fillRange(el, p, b); } }
function setTimes(c, d) { $('cur').textContent = c; $('dur').textContent = d; $('mcur').textContent = c; $('mdur').textContent = d; }
function updateMini() {
  $('mtt').textContent = cur ? (cur.title || 'Video') : 'Ready to play';
  $('mar').textContent = cur ? (cur.channel || '') : 'Open the full player to load a video';
  const m = $('mart'); if (cur && cur.thumb) { m.src = cur.thumb; m.style.visibility = 'visible'; } else { m.removeAttribute('src'); m.style.visibility = cur ? 'visible' : 'hidden'; }
}
$('mart').addEventListener('error', () => { $('mart').style.visibility = 'hidden'; });

function savePrefs() { clearTimeout(saveT); saveT = setTimeout(() => { try { api().save_prefs(P); } catch (e) {} }, 400); }
function applyVolume() { v.volume = Math.max(0, Math.min(1, P.volume * duck)); }
function busy(msg) { const b = $('busy'); b.hidden = !msg; if (msg) $('busytxt').textContent = msg; }
function showError(msg) { $('empty').hidden = false; $('empty').firstElementChild.innerHTML = '⚠ ' + esc(msg); busy(''); }
function fmtN(n) { if (n == null) return ''; if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'; if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K'; return String(n); }

// ---- loading
async function loadVideo(text, o) {
  o = o || {}; const keep = !!o.keep;     // o.play: start immediately; otherwise it waits for the play button
  text = (text || '').trim(); if (!text) return;
  const t = ++req; busy('Extracting a playable stream…');
  $('url').value = text;
  try {
    const r = await api().load(text);
    if (t !== req) return;
    if (r.error) throw new Error(r.error);
    if (!keep || r.upnext) ups = r.upnext || [];
    renderUp(); startVideo(r.video, {play: !!o.play});
    if (!r.upnext && (!keep || !ups.length)) related(r.video, t);
  } catch (e) { if (t === req) showError(e.message || String(e)); }
}
window.loadVideo = loadVideo;

function startVideo(d, o) {
  o = o || {}; cur = d; retried = null; qSel = 'auto'; clearCaps(); disliked = false;
  $('empty').hidden = true;
  $('vt').textContent = d.title || 'Video';
  $('vc').textContent = [d.channel, d.resolution].filter(Boolean).join(' · ');
  const av = $('av'); if (d.thumb) av.src = d.thumb; else av.removeAttribute('src');
  setLikes(); 
  v.poster = d.thumb || ''; v.src = d.url; pendingSeek = o.at || 0; v.playbackRate = P.rate; v.loop = P.loop; applyVolume(); v.load();
  if (o.play) { const p = v.play(); if (p && p.catch) p.catch(() => { busy(''); renderPlay(); }); }
  else { busy(''); toast('Ready. Press play to start.'); }
  renderPlay(); updateMini();
  document.title = d.title || 'Video Player';
}
async function related(d, t) {
  try { const r = await api().related(d.pageUrl, d.title, d.channel);
    if (t === req && r && r.entries) { ups = r.entries; renderUp(); } } catch (e) {}
}
function renderUp() {
  const ul = $('ul');
  ul.innerHTML = ups.length ? ups.map((u, i) =>
    '<div class="up" data-i="' + i + '"><div class="th"><img src="' + esc(u.thumb) + '" alt="" onerror="this.style.display=\'none\'">' +
    (u.duration ? '<b>' + fmt(u.duration) + '</b>' : '') + '</div><div><div class="u1">' + esc(u.title) +
    '</div><div class="u2">' + esc(u.artist) + '</div></div></div>').join('')
    : '<div class="none">Nothing queued. Related videos appear here.</div>';
}
$('ul').addEventListener('click', (ev) => {
  const el = ev.target.closest('.up'); if (!el) return;
  const e = ups.splice(+el.dataset.i, 1)[0]; renderUp(); loadVideo(e.url, {keep: true, play: true});
});

// ---- like / share / menu
function setLikes() {
  const liked = !!cur && P.liked.includes(cur.pageUrl);
  $('like').classList.toggle('on', liked); $('dis').classList.toggle('on', disliked);
  const base = cur && cur.likes != null ? cur.likes : null;
  $('lc').textContent = base != null ? fmtN(base + (liked ? 1 : 0)) : (liked ? '1' : '');
  $('like').querySelector('svg').style.fill = liked ? 'currentColor' : 'none';
}
$('like').addEventListener('click', () => {
  if (!cur) return; const i = P.liked.indexOf(cur.pageUrl);
  if (i >= 0) P.liked.splice(i, 1); else { P.liked.push(cur.pageUrl); disliked = false; }
  setLikes(); savePrefs();
});
$('dis').addEventListener('click', () => { if (!cur) return; disliked = !disliked; if (disliked) { const i = P.liked.indexOf(cur.pageUrl); if (i >= 0) P.liked.splice(i, 1); } setLikes(); });
$('shr').addEventListener('click', async () => { if (!cur) return; await api().copy(cur.pageUrl); toast('Link copied'); });
$('more').addEventListener('click', (ev) => {
  ev.stopPropagation(); const m = $('menu');
  m.innerHTML = (cur ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div><div class="sep"></div>' : '') +
    '<div data-m="loop">' + (P.loop ? '✓ ' : '') + 'Loop video</div>' +
    '<div data-m="auto">' + (P.autoplay ? '✓ ' : '') + 'Autoplay next</div>' +
    '<div data-m="max">' + (maxed ? 'Leave max mode' : 'Max mode') + '</div>' +
    '<div data-m="fs">Native full screen</div>';
  m.style.right = '16px'; m.style.top = (stage.getBoundingClientRect().bottom + 46) + 'px';
  if (maxed) { m.style.top = 'auto'; m.style.bottom = '60px'; } else { m.style.bottom = 'auto'; }
  m.hidden = !m.hidden;
});
$('menu').addEventListener('click', async (ev) => {
  const k = ev.target.dataset.m; $('menu').hidden = true;
  if (k === 'open' && cur) api().open_external(cur.pageUrl);
  else if (k === 'copy' && cur) { await api().copy(cur.pageUrl); toast('Link copied'); }
  else if (k === 'loop') { P.loop = !P.loop; v.loop = P.loop; savePrefs(); toast('Loop ' + (P.loop ? 'on' : 'off')); }
  else if (k === 'auto') { P.autoplay = !P.autoplay; savePrefs(); toast('Autoplay ' + (P.autoplay ? 'on' : 'off')); }
  else if (k === 'max') setMax(!maxed);
  else if (k === 'fs') api().toggle_fullscreen();
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('#menu,#more')) $('menu').hidden = true;
  if (!e.target.closest('#pop,#gear')) $('pop').hidden = true;
});

// ---- captions
function clearCaps() { capLoaded = false; capOn = false; v.querySelectorAll('track').forEach(t => t.remove()); $('ccb').classList.remove('on'); }
async function toggleCaps() {
  if (!cur) return;
  if (!cur.caption) { toast('No captions available'); return; }
  if (!capLoaded) {
    try {
      const r = await api().captions(cur.caption); if (r.error || !r.text) throw new Error(r.error || 'empty');
      const tr = document.createElement('track'); tr.kind = 'subtitles'; tr.label = 'English'; tr.srclang = 'en';
      tr.src = URL.createObjectURL(new Blob([r.text], {type: 'text/vtt'})); tr.default = true; v.appendChild(tr);
      capLoaded = true; capOn = false;
    } catch (e) { toast('Could not load captions'); return; }
  }
  capOn = !capOn;
  for (const t of v.textTracks) t.mode = capOn ? 'showing' : 'hidden';
  $('ccb').classList.toggle('on', capOn);
}
$('ccb').addEventListener('click', toggleCaps);

// ---- speed / quality popup
$('gear').addEventListener('click', (ev) => {
  ev.stopPropagation(); const pop = $('pop');
  if (!pop.hidden) { pop.hidden = true; return; }
  renderPop();
});
function renderPop() {
  const pop = $('pop');
  const speeds = [0.5, 0.75, 1, 1.25, 1.5, 2];
  let h = '<h4>Speed</h4><div class="chips">' + speeds.map(s => '<span class="chip' + (P.rate === s ? ' on' : '') + '" data-rate="' + s + '">' + s + '×</span>').join('') + '</div>';
  if (cur && cur.qualities && cur.qualities.length) {
    h += '<h4>Quality</h4><div class="chips"><span class="chip' + (qSel === 'auto' ? ' on' : '') + '" data-q="auto">Best</span>' +
      cur.qualities.map(q => '<span class="chip' + (String(qSel) === String(q.id) ? ' on' : '') + '" data-q="' + esc(q.id) + '">' + esc(q.label) + '</span>').join('') + '</div>';
  }
  pop.innerHTML = h; pop.hidden = false;
}
$('pop').addEventListener('click', (ev) => {
  const r = ev.target.dataset.rate, q = ev.target.dataset.q;
  if (r) { P.rate = parseFloat(r); v.playbackRate = P.rate; savePrefs(); renderPop(); }
  else if (q) { setQuality(q); $('pop').hidden = true; }
});
function setQuality(id) {
  if (!cur) return;
  const at = v.currentTime, was = !v.paused; let url = cur.url;
  if (id !== 'auto') { const q = cur.qualities.find(x => String(x.id) === String(id)); if (q) url = q.url; }
  qSel = id; v.src = url; pendingSeek = at; v.load(); if (was) v.play().catch(() => {});
}

// ---- playback / controls
function renderPlay() {
  const paused = v.paused || v.ended;
  const bp = $('bigplay'); bp.hidden = !cur; bp.classList.toggle('pl', !paused);
  setIcon(bp, paused ? 'play' : 'pause'); setIcon('mpp', paused ? 'play' : 'pause');
}
function togglePlay() { if (!cur) return; if (v.paused) v.play().catch(() => {}); else v.pause(); }
$('bigplay').addEventListener('click', togglePlay);
v.addEventListener('click', togglePlay);
v.addEventListener('dblclick', () => (isMini ? setMini(false) : setMax(!maxed)));
v.addEventListener('play', () => { renderPlay(); wake(); try { api().notify_playing(true); } catch (e) {} });
v.addEventListener('playing', () => { busy(''); retried = null; renderPlay(); });
v.addEventListener('pause', () => { renderPlay(); wake(); try { api().notify_playing(false); } catch (e) {} });
v.addEventListener('waiting', () => { if (cur) busy('Buffering…'); });
v.addEventListener('canplay', () => busy(''));
v.addEventListener('loadedmetadata', () => { busy(''); if (pendingSeek) { v.currentTime = pendingSeek; pendingSeek = 0; } upd(); });
v.addEventListener('ended', () => {
  renderPlay();
  if (!P.loop && P.autoplay && ups.length) { const n = ups.shift(); renderUp(); loadVideo(n.url, {keep: true, play: true}); }
});
v.addEventListener('error', async () => {
  if (!cur || !v.getAttribute('src')) return;
  if (retried !== cur.pageUrl) {
    retried = cur.pageUrl; const at = v.currentTime; busy('Refreshing stream…');
    try { const r = await api().refresh(cur.pageUrl); if (r.error) throw new Error(r.error); startVideo(r.video, {at, play: at > 0.5}); retried = cur.pageUrl; }
    catch (e) { showError(e.message || String(e)); }
  } else showError('The stream could not be played. The format may be unsupported or the link may have expired.');
});
function upd() {
  if (seeking) return;
  const d = v.duration || 0, p = d ? v.currentTime / d * 100 : 0;
  let b = 0; try { if (d && v.buffered.length) b = v.buffered.end(v.buffered.length - 1) / d * 100; } catch (e) {}
  syncSeek(p * 10, p, b);
  setTimes(fmt(v.currentTime, true), isFinite(d) ? fmt(d, true) : '00:00');
}
v.addEventListener('timeupdate', upd); v.addEventListener('progress', upd);
function bindSeek(el) {
  el.addEventListener('input', () => { seeking = true; syncSeek(el.value, el.value / 10); const c = fmt((v.duration || 0) * el.value / 1000, true); $('cur').textContent = c; $('mcur').textContent = c; });
  el.addEventListener('change', () => { if (v.duration) v.currentTime = v.duration * el.value / 1000; seeking = false; });
}
bindSeek(seek); bindSeek(mseek);

function wake() {
  stage.classList.remove('idle'); clearTimeout(idleT);
  if (!v.paused && cur) idleT = setTimeout(() => stage.classList.add('idle'), 2600);
}
stage.addEventListener('mousemove', wake);

// ---- max mode
async function setMax(on) {
  if (isMini && on) return;
  maxed = !!on; document.body.classList.toggle('max', maxed);
  setIcon('maxb', maxed ? 'shrink' : 'expand'); $('maxb').title = maxed ? 'Leave max mode (M)' : 'Max mode (M)';
  try { await api().set_max(maxed); } catch (e) {}
}
$('maxb').addEventListener('click', () => setMax(!maxed));

// ---- mini mode
// The <video> element itself is positioned over the mini thumbnail (never re-parented, so playback is not interrupted).
function placeMiniVideo() {
  if (!isMini) return;
  const r = $('mart').getBoundingClientRect();
  if (r.width < 10) return;
  Object.assign(v.style, {left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px'});
}
function miniVisuals(on) {
  if (on) {
    v.classList.add('minivid'); v.title = 'Click: play / pause. Double-click: expand';
    placeMiniVideo(); requestAnimationFrame(placeMiniVideo); setTimeout(placeMiniVideo, 120); setTimeout(placeMiniVideo, 400);
  } else {
    v.classList.remove('minivid'); v.removeAttribute('title');
    ['left', 'top', 'width', 'height'].forEach(k => { v.style[k] = ''; });
  }
}
window.addEventListener('resize', placeMiniVideo);
async function setMini(on) {
  on = !!on; if (on === isMini) return;
  if (on) {
    if (maxed) await setMax(false);
    isMini = true; document.body.classList.add('mini'); $('menu').hidden = true; $('pop').hidden = true;
    try { await api().set_mini(true); } catch (e) {}
    miniVisuals(true);
  } else {
    miniVisuals(false);
    try { await api().set_mini(false); } catch (e) {}
    isMini = false; document.body.classList.remove('mini');
  }
}
window.setMini = setMini; window.toggleMini = () => setMini(!isMini);
$('minimode').addEventListener('click', () => setMini(true));
$('mart').addEventListener('click', () => setMini(false));
$('mpp').addEventListener('click', togglePlay);
$('mx').addEventListener('click', () => api().close());

// ---- chrome
$('bar').addEventListener('submit', (ev) => { ev.preventDefault(); const t = $('url').value.trim(); if (t) loadVideo(t); });
function showBar(show) { const b = $('bar'); b.hidden = show === undefined ? !b.hidden : !show; if (!b.hidden) { $('url').focus(); $('url').select(); } }
$('addbtn').addEventListener('click', () => showBar());
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); showBar(true); return; }
  if (e.key === 'Escape') { $('menu').hidden = true; $('pop').hidden = true; if (maxed) setMax(false); return; }
  if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); togglePlay(); }
  else if (k === 'ArrowRight') { if (v.duration) v.currentTime = Math.min(v.duration, v.currentTime + 5); wake(); }
  else if (k === 'ArrowLeft') { v.currentTime = Math.max(0, v.currentTime - 5); wake(); }
  else if (k === 'ArrowUp') { e.preventDefault(); P.volume = Math.min(1, P.volume + .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'ArrowDown') { e.preventDefault(); P.volume = Math.max(0, P.volume - .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'm' || k === 'M') { if (isMini) setMini(false); else setMax(!maxed); }
  else if (k === 'f' || k === 'F') api().toggle_fullscreen();
  else if (k === 'c' || k === 'C') toggleCaps();
});

window.remoteControl = (cmd) => {
  if (cmd === 'pause') v.pause();
  else if (cmd === 'play') { if (cur) v.play().catch(() => {}); }
  else if (cmd === 'toggle') togglePlay();
  else if (cmd === 'next') { if (ups.length) { const n = ups.shift(); renderUp(); loadVideo(n.url, {keep: true, play: true}); } }
  else if (cmd === 'prev') { v.currentTime = 0; }
};
window.pauseExternal = () => v.pause();
window.setDuck = (on) => { duck = on ? 0.25 : 1; applyVolume(); };

async function init() {
  if (inited) return; inited = true;
  bindIcons(); setIcon('maxb', 'expand'); setIcon('bigplay', 'play'); setIcon('mpp', 'play');
  const b = await api().boot();
  Object.assign(P, b.prefs); applyVolume(); v.playbackRate = P.rate; v.loop = P.loop;
  renderUp(); updateMini();
  if (b.mini) { isMini = true; document.body.classList.add('mini'); miniVisuals(true); }
  if (b.pending) loadVideo(b.pending, {play: true}); else if (!isMini) $('url').focus();
}
window.addEventListener('pywebviewready', init);
if (window.pywebview && window.pywebview.api) init();
"""


DOCK_CSS = r"""
html,body{background:transparent}
#d{display:flex;gap:6px;padding:4px;height:100vh;align-items:center}
.chip{width:36px;height:36px;border-radius:50%;cursor:pointer;color:#dbe8ff;padding:0;
border:1px solid rgba(120,180,255,.5);
background:linear-gradient(180deg,rgba(14,24,64,.88),rgba(7,12,38,.92));
box-shadow:0 0 12px rgba(60,130,255,.28),inset 0 0 12px rgba(60,130,255,.1);
-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
display:grid;place-items:center;transition:transform .15s,border-color .3s,box-shadow .3s}
.chip svg{width:17px;height:17px}
.chip:hover{transform:scale(1.08);border-color:rgba(170,210,255,.85)}
.chip.mini{border-color:rgba(176,148,255,.75);box-shadow:0 0 14px rgba(150,110,255,.5),inset 0 0 12px rgba(150,110,255,.14)}
.chip.pl{animation:pulse 1.8s ease-in-out infinite}
@keyframes pulse{50%{box-shadow:0 0 20px rgba(175,135,255,.85),inset 0 0 12px rgba(150,110,255,.2)}}
"""
DOCK_BODY = '<div id="d"></div>'
DOCK_JS = r"""
let info = __INFO__;
function draw() {
  $('d').innerHTML = Object.keys(info).map(k => '<button class="chip' + (info[k].mini ? ' mini' : '') + (info[k].playing ? ' pl' : '') +
    '" data-k="' + k + '" title="' + (k === 'music' ? 'Music' : 'Video') + ' player: click to ' + (info[k].mini ? 'expand' : 'shrink') + '">' + ICONS[k] + '</button>').join('');
}
function setInfo(i) { info = i; draw(); }
$('d').addEventListener('click', (e) => { const b = e.target.closest('.chip'); if (b && window.pywebview) pywebview.api.toggle(b.dataset.k); });
draw();
"""


def _page(title: str, css: str, body: str, js: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{BASE_CSS}{css}</style></head><body>{body}<script>{BASE_JS}{js}</script></body></html>")


MUSIC_PAGE = _page("Freeda Music", MUSIC_CSS, MUSIC_BODY, MUSIC_JS)
VIDEO_PAGE = _page("Freeda Video", VIDEO_CSS, VIDEO_BODY, VIDEO_JS)
DOCK_PAGE = _page("Freeda Dock", DOCK_CSS, DOCK_BODY, DOCK_JS)


# ---------------------------------------------------------------------------
# Hub: windows, persisted state, cross-player coordination, voice commands
# ---------------------------------------------------------------------------
_DEFAULT_STATE: Dict[str, Any] = {
    "queue": [], "index": -1, "volume": 0.8, "shuffle": False, "repeat": "off", "liked": [],
    "mini": {"music": False, "video": False}, "mini_pos": {},
    "video": {"volume": 0.8, "autoplay": True, "loop": False, "rate": 1, "liked": []},
}


class MediaHub:
    def __init__(self) -> None:
        self.res = Resolver()
        self.music: Optional[webview.Window] = None
        self.video: Optional[webview.Window] = None
        self.dock: Optional[webview.Window] = None
        self.dock_anchor: Optional[Callable[[], tuple]] = None
        self._geo: Dict[str, Optional[tuple]] = {"music": None, "video": None}   # full-size rect while mini/max
        self._playing: Dict[str, bool] = {}
        self.stop_event: Optional[threading.Event] = None
        self.screen: Optional[Callable[[], Dict[str, int]]] = None
        self.window_kwargs: Dict[str, Any] = {"transparent": True}
        self._lock = threading.RLock()
        self._active = "music"
        self._autoplay_music = False
        self._pending_video = ""
        self.state = self._load()

    # -- persistence
    def _load(self) -> Dict[str, Any]:
        state = json.loads(json.dumps(_DEFAULT_STATE))
        try:
            data = json.loads(STATE_PATH.read_text())
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in state and isinstance(state[k], dict) and isinstance(v, dict):
                        state[k].update(v)
                    elif k in state:
                        state[k] = v
        except (OSError, ValueError):
            pass
        return state

    def _save(self) -> None:
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state))
            tmp.replace(STATE_PATH)
        except OSError:
            pass

    # -- geometry
    def _area(self) -> Dict[str, int]:
        if self.screen:
            try:
                return self.screen()
            except Exception:  # noqa: BLE001
                pass
        try:
            s = webview.screens[0]
            return {"ux": 0, "uy": 38, "uw": int(s.width), "uh": int(s.height) - 110}
        except Exception:  # noqa: BLE001
            return {"ux": 0, "uy": 38, "uw": 1512, "uh": 870}

    def _default_geometry(self, kind: str) -> tuple:
        a = self._area()
        mw, mh = MUSIC_SIZE
        vw, vh = VIDEO_SIZE
        mh, vh = min(mh, a["uh"] - 20), min(vh, a["uh"] - 20)
        total = mw + WINDOW_GAP + vw
        x0 = a["ux"] + max(10, (a["uw"] - total) // 2)
        if kind == "music":
            return x0, a["uy"] + max(10, (a["uh"] - mh) // 2), mw, mh
        return x0 + mw + WINDOW_GAP, a["uy"] + max(10, (a["uh"] - vh) // 2), vw, vh

    # -- windows
    def configure(self, *, screen_area: Optional[Callable[[], Dict[str, int]]] = None,
                  stop_event: Optional[threading.Event] = None,
                  window_kwargs: Optional[Dict[str, Any]] = None,
                  dock_anchor: Optional[Callable[[], tuple]] = None) -> None:
        self.dock_anchor = dock_anchor
        self.screen = screen_area
        self.stop_event = stop_event
        if window_kwargs:
            self.window_kwargs = dict(window_kwargs)

    @staticmethod
    def _js(win: Optional[webview.Window], code: str) -> None:
        if win is None:
            return
        try:
            win.evaluate_js(code)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _raise(win: webview.Window, role: str) -> None:
        """Match the launcher's native window levels: players above the widgets, dock above the globe."""
        try:
            import mini_orb
            level = mini_orb.LEVEL_ORB + 1 if role == "dock" else mini_orb.LEVEL_FRONT
            ns = mini_orb._ns_window(win)
            if ns is None:
                return

            def work() -> None:
                ns.setCollectionBehavior_(mini_orb._BEHAVIOR)
                ns.setLevel_(level)
                ns.orderFrontRegardless()

            mini_orb._on_main(work)
        except Exception:  # noqa: BLE001  (not on macOS, or mini_orb unavailable: pywebview's on_top is enough)
            pass

    def relayout_dock(self) -> None:
        self._refresh_dock()

    def _mini_geometry(self, kind: str) -> tuple:
        a = self._area()
        w, h = MINI_SIZE[kind]
        w = min(w, a["uw"] - 20)
        pos = self.state.get("mini_pos", {}).get(kind)
        if pos:
            x, y = int(pos[0]), int(pos[1])
        else:
            x = a["ux"] + (a["uw"] - w) // 2
            y = a["uy"] + int(a["uh"] * 0.10)
            if kind == "video" and self.state["mini"].get("music"):
                y += MINI_SIZE["music"][1] + MINI_GAP
        x = max(a["ux"], min(x, a["ux"] + a["uw"] - w))
        y = max(a["uy"], min(y, a["uy"] + a["uh"] - h))
        return x, y, w, h

    def _remember_pos(self, kind: str, win: webview.Window) -> None:
        if not self.state["mini"].get(kind):
            return
        try:
            self.state["mini_pos"][kind] = [int(win.x), int(win.y)]
            self._save()
        except Exception:  # noqa: BLE001
            pass

    def _open(self, kind: str) -> webview.Window:
        with self._lock:
            existing = self.music if kind == "music" else self.video
            if existing is not None:
                try:
                    existing.restore()
                    existing.show()
                except Exception:  # noqa: BLE001
                    pass
                return existing
            is_music = kind == "music"
            mini = bool(self.state["mini"].get(kind))
            if mini:
                self._geo[kind] = self._default_geometry(kind)
                x, y, w, h = self._mini_geometry(kind)
            else:
                x, y, w, h = self._default_geometry(kind)
            page = MUSIC_PAGE if is_music else VIDEO_PAGE
            if mini:
                page = page.replace("<body>", '<body class="mini">', 1)
            win = webview.create_window(
                "Freeda Music" if is_music else "Freeda Video",
                html=page,
                js_api=MusicApi() if is_music else VideoApi(),
                x=x, y=y, width=w, height=h,
                min_size=(300, 90),            # small enough for the mini bar; the page enforces sane layouts
                frameless=True, easy_drag=False, resizable=True, on_top=True,
                **self.window_kwargs,
            )
            win.events.closed += lambda: self._on_closed(kind, win)
            win.events.loaded += lambda: self._raise(win, "player")
            if is_music:
                self.music = win
            else:
                self.video = win
        self._refresh_dock()
        return win

    def _on_closed(self, kind: str, win: webview.Window) -> None:
        with self._lock:
            if kind == "music" and self.music is win:
                self.music = None
            elif kind == "video" and self.video is win:
                self.video = None
            else:
                return
            self._geo[kind] = None
            self._playing[kind] = False
            self.state["mini"][kind] = False      # reopen as the full player next time
            self._save()
        threading.Thread(target=self._refresh_dock, daemon=True).start()

    # -- dock: one round chip per open player, left of the launcher orb
    def _dock_geometry(self, n: int) -> tuple:
        w = n * DOCK_BTN + (n - 1) * DOCK_GAP + 2 * DOCK_PAD
        h = DOCK_BTN + 2 * DOCK_PAD
        a = self._area()
        right, y = a["ux"] + a["uw"] - 115, a["uy"] + a["uh"] - 94      # just left of the bottom-right globe
        if self.dock_anchor:
            try:
                right, y = self.dock_anchor()
            except Exception:  # noqa: BLE001
                pass
        return int(right - w), int(y), w, h

    def _refresh_dock(self) -> None:
        with self._lock:
            kinds = [k for k, w in (("music", self.music), ("video", self.video)) if w is not None]
            info = {k: {"mini": bool(self.state["mini"].get(k)), "playing": bool(self._playing.get(k))} for k in kinds}
            if not kinds:
                dock, self.dock = self.dock, None
                if dock is not None:
                    try:
                        dock.destroy()
                    except Exception:  # noqa: BLE001
                        pass
                return
            x, y, w, h = self._dock_geometry(len(kinds))
            if self.dock is None:
                win = webview.create_window(
                    "Freeda Media Dock", html=DOCK_PAGE.replace("__INFO__", json.dumps(info)), js_api=DockApi(),
                    x=x, y=y, width=w, height=h, min_size=(40, 40),
                    frameless=True, easy_drag=False, resizable=False, on_top=True, **self.window_kwargs,
                )
                win.events.closed += lambda: setattr(self, "dock", None) if self.dock is win else None
                win.events.loaded += lambda: self._raise(win, "dock")
                self.dock = win
            else:
                self._js(self.dock, f"setInfo({json.dumps(info)})")
                try:
                    self.dock.resize(w, h)
                    self.dock.move(x, y)
                except Exception:  # noqa: BLE001
                    pass

    # -- mini mode
    def set_mini(self, kind: str, on: bool) -> bool:
        win = self.music if kind == "music" else self.video
        if win is None:
            return False
        try:
            if on:
                if self._geo[kind] is None:
                    self._geo[kind] = (win.x, win.y, win.width, win.height)
                self.state["mini"][kind] = True
                x, y, w, h = self._mini_geometry(kind)
            else:
                self._remember_pos(kind, win)
                self.state["mini"][kind] = False
                x, y, w, h = self._geo[kind] or self._default_geometry(kind)
                self._geo[kind] = None
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            return False
        self._save()
        self._refresh_dock()
        return True

    def toggle_mini(self, kind: str) -> None:
        self._js(self.music if kind == "music" else self.video, "toggleMini()")

    def open_music(self) -> None:
        self._open("music")

    def open_video(self) -> None:
        self._open("video")

    def close_window(self, kind: str) -> None:
        win = self.music if kind == "music" else self.video
        if win is not None:
            self._remember_pos(kind, win)
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass

    def close_all(self) -> None:
        for kind in ("music", "video"):
            self.close_window(kind)
        dock, self.dock = self.dock, None
        if dock is not None:
            try:
                dock.destroy()
            except Exception:  # noqa: BLE001
                pass

    # -- max mode (video)
    def set_max(self, on: bool) -> bool:
        win = self.video
        if win is None:
            return False
        try:
            if on:
                if self._geo["video"] is None:
                    self._geo["video"] = (win.x, win.y, win.width, win.height)
                a = self._area()
                w, h = int(a["uw"] * MAX_FRACTION), int(a["uh"] * MAX_FRACTION)
                win.resize(w, h)
                win.move(a["ux"] + (a["uw"] - w) // 2, a["uy"] + (a["uh"] - h) // 2)
            else:
                x, y, w, h = self._geo["video"] or self._default_geometry("video")
                win.resize(w, h)
                win.move(x, y)
                self._geo["video"] = None
        except Exception:  # noqa: BLE001
            return False
        return True

    # -- coordination
    def notify_playing(self, kind: str, on: bool = True) -> None:
        self._playing[kind] = on
        if on:
            self._active = kind
            other = self.video if kind == "music" else self.music
            self._playing["video" if kind == "music" else "music"] = False
            self._js(other, "pauseExternal()")
        self._refresh_dock()

    def duck(self, on: bool) -> None:
        flag = "true" if on else "false"
        for win in (self.music, self.video):
            self._js(win, f"setDuck({flag})")

    def control(self, cmd: str) -> bool:
        wins = {"music": self.music, "video": self.video}
        if cmd == "pause":
            targets = [w for w in wins.values() if w is not None]
        else:
            active = wins.get(self._active) or self.music or self.video
            targets = [active] if active is not None else []
        for win in targets:
            self._js(win, f"remoteControl({json.dumps(cmd)})")
        return bool(targets)

    # -- high level actions (voice / buttons)
    def play_music(self, query: str) -> str:
        q = (query or "").strip()
        try:
            entries = self.res.expand(q) if _is_url(q) else self.res.search(q, 1)
        except Exception as exc:  # noqa: BLE001
            return f"I couldn't search for that: {_clean_err(exc)}"
        if not entries:
            return f"I couldn't find “{q}”."
        with self._lock:
            if self.music is not None:
                self._js(self.music, f"enqueue({json.dumps(entries)}, true)")
            else:
                queue = self.state["queue"]
                self.state["index"] = len(queue)
                queue.extend(entries)
                self._autoplay_music = True
                self._save()
                self.open_music()
        self._active = "music"
        extra = f" and {len(entries) - 1} more" if len(entries) > 1 else ""
        return f"Playing {entries[0]['title']}{extra}."

    def play_video(self, text: str) -> str:
        text = (text or "").strip()
        with self._lock:
            if self.video is not None:
                self._js(self.video, f"loadVideo({json.dumps(text)}, {{play: true}})")
            else:
                self._pending_video = text
                self.open_video()
        self._active = "video"
        return f"Opening a video for {text}." if not _is_url(text) else "Opening that video."

    # -- voice / text commands
    def handle_command(self, text: str) -> Optional[str]:
        """Return a short reply if the text was a media command, else None."""
        t = re.sub(r"^(?:hey |ok |okay )?freeda[,:]?\s*", "", (text or "").strip(), flags=re.I)
        low = t.lower().rstrip(".!? ")
        if not low:
            return None
        if re.fullmatch(r"(?:please )?pause(?: the)?(?: music| video| playback| song)?", low) or \
                re.fullmatch(r"(?:please )?stop(?: the)? (?:music|video|playback|song)", low):
            return "Paused." if self.control("pause") else "Nothing is playing."
        if re.fullmatch(r"(?:please )?(?:resume|unpause)(?: the)?(?: music| video| playback| song)?", low):
            return "Resuming." if self.control("play") else "Nothing to resume. Try “play <song>”."
        if re.fullmatch(r"(?:please )?(?:next|skip)(?: the)?(?: song| track| video)", low):
            return "Skipping." if self.control("next") else "Nothing is playing."
        if re.fullmatch(r"(?:please )?(?:previous|go back)(?: song| track)", low):
            return "Going back." if self.control("prev") else "Nothing is playing."
        m = re.fullmatch(r"(?:please )?(open|show|launch)(?: the)? (music|video|media)(?: player)?", low)
        if m:
            if m.group(2) in ("music", "media"):
                self.open_music()
            if m.group(2) in ("video", "media"):
                self.open_video()
            return f"Opened the {m.group(2)} player."
        m = re.fullmatch(r"(?:please )?(close|hide)(?: the)? (music|video|media)(?: player)?", low)
        if m:
            if m.group(2) in ("music", "media"):
                self.close_window("music")
            if m.group(2) in ("video", "media"):
                self.close_window("video")
            return f"Closed the {m.group(2)} player."
        m = re.fullmatch(r"(?:please )?(shrink|minimi[sz]e|collapse|expand|enlarge)(?: the)?(?: (music|video))? player", low)
        if m:
            kind = m.group(2) or self._active
            win = self.music if kind == "music" else self.video
            if win is None:
                return f"The {kind} player isn't open."
            on = m.group(1) in ("shrink", "minimize", "minimise", "collapse")
            self._js(win, f"setMini({'true' if on else 'false'})")
            return f"{'Shrunk' if on else 'Expanded'} the {kind} player."
        m = re.match(r"^(?:please )?(play|watch|queue)\s+(?:(music|songs?|videos?|the video|a video)\s+)?(.+?)[.!?\s]*$", t, re.I)
        if m:
            verb, kind, query = m.group(1).lower(), (m.group(2) or "").lower(), m.group(3).strip()
            # "play music" with no specific query: just open the player.
            if query.lower() in ("music", "some music", "songs", "a song") and not kind:
                self.open_music()
                self.control("play")
                return "Opened the music player."
            query = re.sub(r"\s+(?:on|from|in) youtube$", "", query, flags=re.I)
            # "watch ..." is always video; "play video(s) ..." is video;
            # "play music/song ..." is music; a bare "play <query>" defaults to music
            # because that is what users mean 90% of the time.
            is_video = verb == "watch" or kind.startswith("video") or kind in ("the video", "a video")
            if is_video:
                return self.play_video(query)
            return self.play_music(query)
        return None


HUB = MediaHub()
configure = HUB.configure
open_music = HUB.open_music
open_video = HUB.open_video
close_all = HUB.close_all
duck = HUB.duck
relayout_dock = HUB.relayout_dock
handle_command = HUB.handle_command
play_music = HUB.play_music
play_video = HUB.play_video


# ---------------------------------------------------------------------------
# JS bridges (stateless on purpose: pywebview introspects public attributes)
# ---------------------------------------------------------------------------
def _copy_text(text: str) -> bool:
    for cmd in (["pbcopy"], ["clip"], ["xclip", "-selection", "clipboard"]):
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=3)
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False


class _CommonApi:
    _kind = ""

    def _win(self) -> Optional[webview.Window]:
        return HUB.music if self._kind == "music" else HUB.video

    def minimize(self) -> None:
        win = self._win()
        if win is not None:
            try:
                win.minimize()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        HUB.close_window(self._kind)

    def notify_playing(self, on: bool = True) -> None:
        HUB.notify_playing(self._kind, bool(on))

    def set_mini(self, on: bool) -> bool:
        return HUB.set_mini(self._kind, bool(on))

    def copy(self, text: str) -> bool:
        return _copy_text(str(text or ""))

    def open_external(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)


class DockApi:
    def toggle(self, kind: str) -> None:
        if kind in ("music", "video"):
            HUB.toggle_mini(kind)


class MusicApi(_CommonApi):
    _kind = "music"

    def boot(self) -> Dict[str, Any]:
        s = HUB.state
        autoplay, HUB._autoplay_music = HUB._autoplay_music, False
        return {"autoplay": autoplay, "mini": bool(HUB.state["mini"].get("music")), "state": {k: s[k] for k in ("queue", "index", "volume", "shuffle", "repeat", "liked")}}

    def sync(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        with HUB._lock:
            for k in ("queue", "index", "volume", "shuffle", "repeat"):
                if k in data:
                    HUB.state[k] = data[k]
            HUB._save()

    def resolve(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        try:
            return HUB.res.resolve_audio(url, bool(fresh))
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def search(self, query: str) -> Dict[str, Any]:
        try:
            return {"entries": HUB.res.search((query or "").strip(), SEARCH_N)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def add(self, url: str) -> Dict[str, Any]:
        try:
            entries = HUB.res.expand((url or "").strip())
            return {"entries": entries} if entries else {"error": "Nothing playable was found at that link."}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def like(self, url: str) -> bool:
        with HUB._lock:
            liked: List[str] = HUB.state["liked"]
            if url in liked:
                liked.remove(url)
                on = False
            else:
                liked.append(url)
                on = True
            HUB._save()
        return on


class VideoApi(_CommonApi):
    _kind = "video"

    def boot(self) -> Dict[str, Any]:
        pending, HUB._pending_video = HUB._pending_video, ""
        return {"prefs": HUB.state["video"], "pending": pending, "mini": bool(HUB.state["mini"].get("video"))}

    def save_prefs(self, prefs: Dict[str, Any]) -> None:
        if not isinstance(prefs, dict):
            return
        with HUB._lock:
            for k in ("volume", "autoplay", "loop", "rate", "liked"):
                if k in prefs:
                    HUB.state["video"][k] = prefs[k]
            HUB._save()

    def load(self, text: str) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"error": "Enter a video link or a search."}
        upnext: Optional[List[Dict[str, Any]]] = None
        try:
            if not _is_url(text):
                results = HUB.res.search(text, SEARCH_N)
                if not results:
                    return {"error": f"No results for “{text}”."}
                target, upnext = results[0]["url"], results[1:]
            elif _is_playlist(text):
                entries = HUB.res.expand(text)
                if not entries:
                    return {"error": "That playlist is empty."}
                target, upnext = entries[0]["url"], entries[1:]
            else:
                target = text
            return {"video": HUB.res.resolve_video(target), "upnext": upnext}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def refresh(self, page_url: str) -> Dict[str, Any]:
        """Re-resolve after a stream URL expired."""
        try:
            return {"video": HUB.res.resolve_video(page_url, fresh=True)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def related(self, page_url: str, title: str, channel: str) -> Dict[str, Any]:
        try:
            return {"entries": HUB.res.related(title or "", channel or "", page_url or "")}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc), "entries": []}

    def captions(self, url: str) -> Dict[str, Any]:
        if not (isinstance(url, str) and url.startswith("https://")):
            return {"error": "bad url"}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return {"text": resp.read(3_000_000).decode("utf-8", "replace")}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def set_max(self, on: bool) -> bool:
        return HUB.set_max(bool(on))

    def toggle_fullscreen(self) -> None:
        win = HUB.video
        if win is not None:
            try:
                win.toggle_fullscreen()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Standalone
# ---------------------------------------------------------------------------
def main(argv: List[str]) -> None:
    which = argv[1].lower() if len(argv) > 1 else "both"
    if which in ("music", "both"):
        HUB.open_music()
    if which in ("video", "both"):
        if len(argv) > 2:
            HUB._pending_video = " ".join(argv[2:])
        HUB.open_video()
    if which not in ("music", "video", "both"):
        print(__doc__)
        return
    webview.start(debug=False)


if __name__ == "__main__":
    main(sys.argv)