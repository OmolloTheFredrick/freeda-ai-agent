"""Freeda media widgets: a Video Player, the media dock, and the shared media hub.

The music player now lives in ``music_player.py``; this module keeps the hub it
uses (state, yt-dlp resolver, JS bridge), the video window, and the dock.

Two frameless glass windows that match the rest of the Freeda desktop:

  * Music Player  - queue ("Now Playing"), search / paste a link or playlist, shuffle, repeat,
                    volume, like, media keys (Media Session API), self-healing expired streams.
  * Video Player  - paste a link or search, a quality menu listing every available resolution,
                    speed controls, captions (CC), Up Next list,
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
    python music_player.py            # music player (full window)
    python music_player.py mini       # music compact bar (also: freeda music)
    python media_player.py            # both windows + dock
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

import html
import json
import os
import re
import subprocess
import sys
import threading
from freeda_app.paths import assets_dir, repo_root
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import webview

from freeda_app.runtime import inplace_restart
from freeda_app.shared import macos_app
from freeda_app.integrations import media_store
from freeda_app.integrations.media_core import _page, destroy_soon
from freeda_app.surfaces.music_player import MUSIC_PAGE

from freeda_app.surfaces import movie_providers
from freeda_app.runtime import provider_urls

# Dock identity (macOS): re-exec into a real "Freeda Media.app" so the hub's
# tile is named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Media",
    bundle_id="ai.freeda.media",
    icons=("media-icon.png", "freeda-avatar.png"),
    script=__file__,
)

STATE_PATH = media_store.PATH
URL_TTL = 50 * 60            # resolved stream URLs expire after a few hours; refresh well before
SEARCH_N = 8
# Some HLS CDNs (e.g. the rousav "tiles" provider) reject the default
# ``Python-urllib`` user agent, so playlist probes identify as a browser.
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
# Streaming-provider pages the resolver can turn into a playable HLS stream.
# `freeda movie` opens one of these URLs, so the title and poster come from the
# provider (or the link's query, when the CLI supplies them) instead of yt-dlp's
# generic playlist name. The shapes live in ``provider_urls`` so the media store
# can classify entries the same way.
REELIX_MOVIE_RE = provider_urls.REELIX_MOVIE_RE
REELIX_TV_RE = provider_urls.REELIX_TV_RE
VIDBOLT_MOVIE_RE = provider_urls.VIDBOLT_MOVIE_RE
VIDBOLT_TV_RE = provider_urls.VIDBOLT_TV_RE
VIDY_MOVIE_RE = provider_urls.VIDY_MOVIE_RE
VIDY_TV_RE = provider_urls.VIDY_TV_RE


def _is_provider_url(url: str) -> bool:
    """True when ``url`` looks like a streaming-provider page (regex only)."""
    return provider_urls.is_provider_url(url)


def _media_kind(kind: str) -> str:
    """Normalise a media kind; videos and movies keep separate media stores."""
    k = str(kind or "video").lower()
    if k not in media_store.KINDS:
        raise ValueError(f"Unknown media kind {kind!r}.")
    return k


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


# ---------------------------------------------------------------------------
# Video page
# ---------------------------------------------------------------------------
VIDEO_CSS = (assets_dir() / "media_player.css").read_text(encoding="utf-8")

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
    <audio id="va" preload="metadata"></audio>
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
      <button class="ibtn" id="fsb" title="Full screen (F)"></button>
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
  <div id="upnext"><div id="uh">Up Next <button id="qclear" type="button" title="Clear shared video queue">Clear</button></div><div id="ul"></div></div>
  <div id="movies" hidden>
    <div id="mhead">
      <span class="mttl">Movies &amp; Shows</span>
      <span class="mhint" id="mstatus">Search a movie or show</span>
      <button id="mclose" type="button" title="Close search (Esc)" data-i="close"></button>
    </div>
    <form id="mbar">
      <input type="text" id="mq" placeholder="Search movies or shows… (a title, or a title and year)" autocomplete="off">
      <button id="mgo" type="submit">Search</button>
    </form>
    <div id="mgrid"></div>
  </div>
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

VIDEO_JS = (assets_dir() / "media_player.js").read_text(encoding="utf-8")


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


VIDEO_PAGE = _page("Freeda Video", VIDEO_CSS, VIDEO_BODY, VIDEO_JS)
DOCK_PAGE = _page("Freeda Dock", DOCK_CSS, DOCK_BODY, DOCK_JS)


# ---------------------------------------------------------------------------
# Hub: windows, persisted state, cross-player coordination, voice commands
# ---------------------------------------------------------------------------
_DEFAULT_STATE: Dict[str, Any] = {
    "queue": [], "index": -1, "volume": 0.8, "shuffle": False, "repeat": "off", "liked": [],
    "mini": {"music": False, "video": False}, "mini_pos": {},
    "video": {"volume": 0.8, "autoplay": True, "loop": False, "rate": 1, "liked": []},
    "playlists": {}, "tracks": {}, "devices": {},
}




from freeda_app.surfaces.media_hub import MediaHub as _MediaHubImpl
HUB = _MediaHubImpl()
configure = HUB.configure
open_music = HUB.open_music
open_video = HUB.open_video
present = HUB.present
close_all = HUB.close_all
duck = HUB.duck
relayout_dock = HUB.relayout_dock
handle_command = HUB.handle_command
play_music = HUB.play_music
play_video = HUB.play_video


# ---------------------------------------------------------------------------
# JS bridges (stateless on purpose: pywebview introspects public attributes)
# ---------------------------------------------------------------------------
def _toggle_native_fullscreen(win: webview.Window, on: bool) -> None:
    """Toggle macOS native fullscreen, keeping the window fullscreen-capable.

    pywebview's Window.toggle_fullscreen() flips its is_fullscreen flag *before*
    the deferred Cocoa call, and the call then chooses the collection behavior
    from that flipped flag. Half the requests therefore set
    NSWindowCollectionBehaviorManaged (which makes macOS ignore the fullscreen
    request). Drive the NSWindow directly instead.

    The desktop app also gives player windows NSWindowCollectionBehaviorFullScreenAuxiliary
    so they float over other apps' fullscreen spaces; that flag *prevents* a window
    from starting its own fullscreen, so drop it while fullscreen is active and put
    the original behavior back on exit.
    """
    ns = getattr(win, "native", None)
    if ns is not None and hasattr(ns, "toggleFullScreen_"):
        try:
            from PyObjCTools import AppHelper

            def work() -> None:
                try:
                    beh = int(ns.collectionBehavior())
                    if on:
                        win._fs_prev_behavior = beh
                        beh = (beh | (1 << 7)) & ~((1 << 8) | (1 << 9))   # add Primary, drop Auxiliary/None
                        ns.setCollectionBehavior_(beh)
                    ns.toggleFullScreen_(None)
                except Exception:  # noqa: BLE001
                    pass

            AppHelper.callAfter(work)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        win.toggle_fullscreen()          # non-macOS fallback
    except Exception:  # noqa: BLE001
        pass


def _copy_text(text: str) -> bool:
    for cmd in (["pbcopy"], ["clip"], ["xclip", "-selection", "clipboard"]):
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=3)
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False




# ---------------------------------------------------------------------------
# Standalone
# ---------------------------------------------------------------------------
def window_rect(win: Optional[webview.Window]):
    """A live window's ``(x, y, width, height)``, or None.

    Used by the standalone shells to tell ``inplace_restart`` where the player
    is, so an in-place restart reopens it in the same place.
    """
    if win is None:
        return None
    try:
        return (win.x, win.y, win.width, win.height)
    except Exception:  # noqa: BLE001 - a missing native window just means "no rect"
        return None


def main(argv: List[str]) -> None:
    which = argv[1].lower() if len(argv) > 1 else "both"
    if which not in ("music", "video", "both"):
        print(__doc__)
        return

    # Dock identity before the hub reads the screens (which starts AppKit):
    # adopt() may re-exec into a real "Freeda Media.app".
    IDENTITY.adopt(argv[1:])
    IDENTITY.prepare()

    if which in ("music", "both"):
        HUB.open_music()
    if which in ("video", "both"):
        if len(argv) > 2:
            HUB._pending_video = " ".join(argv[2:])
        HUB.open_video()
    webview.start(debug=False)


if __name__ == "__main__":
    main(sys.argv)

# Re-exported lazily (PEP 562): the leaves reach constants and helpers back in
# this module, so top-level imports here would circularly break a direct leaf
# import.
_LEAF_NAMES = {'_CommonApi': 'freeda_app.surfaces.media_apis', 'DockApi': 'freeda_app.surfaces.media_apis', 'MusicApi': 'freeda_app.surfaces.media_apis', 'VideoApi': 'freeda_app.surfaces.media_apis', 'MediaHub': 'freeda_app.surfaces.media_hub', 'Resolver': 'freeda_app.surfaces.media_resolver'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    mod = sys.modules.get(__name__)
    if mod is not None:
        return mod
    g = _facade.__globals__

    class _Shim:
        def __getattr__(self, name):
            if name in g:
                return g[name]
            return g["__getattr__"](name)

    return _Shim()
