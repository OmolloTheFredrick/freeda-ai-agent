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
class Resolver:
    # WKWebView plays an HLS rendition in a standalone <audio> element, but
    # cannot play a DASH fMP4 track (itag 140, ``proto=https``/``audio/mp4``):
    # the element never leaves HAVE_NOTHING and stays silent (commit e349944).
    # The music player feeds a bare <audio>, so prefer HLS, then AAC, then best.
    AUDIO_FMT = "bestaudio[protocol^=m3u8]/bestaudio[ext=m4a]/bestaudio/best"
    DEFAULT_VIDEO_MAX = 720                           # safe starting height for video-only DASH
    # The best audio-only HLS rendition yt-dlp selects from an already-extracted
    # format list, letting it rank the renditions by the bandwidth the master
    # advertises. Used for the video player's paired <audio> element.
    WEBKIT_AUDIO_FMT = "bestaudio[protocol^=m3u8]"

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
    def _opts(fmt: Optional[str], variant: int, flat: bool,
              headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        opts: Dict[str, Any] = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": not flat, "socket_timeout": 30, "retries": 2,
        }
        if headers:
            opts["http_headers"] = dict(headers)
        if flat:
            opts["extract_flat"] = "in_playlist"
        elif fmt:
            opts["format"] = fmt
        if variant == 0:       # the configuration that already works for you
            clients = [c.strip() for c in os.environ.get("FREEDA_YT_CLIENTS", "android").split(",") if c.strip()]
            opts["remote_components"] = ["ejs:github"]
            opts["extractor_args"] = {"youtube": {"player_client": clients}}
        return opts

    def _extract(self, target: str, fmt: Optional[str] = None, flat: bool = False,
                 order: tuple = (0, 1),
                 headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        import yt_dlp           # deferred: importing it costs ~0.12s and startup should stay snappy
        last: Optional[BaseException] = None
        with self._slots:
            for variant in order:
                try:
                    with yt_dlp.YoutubeDL(self._opts(fmt, variant, flat, headers)) as ydl:
                        info = ydl.extract_info(target, download=False)
                    if info:
                        return info
                except Exception as exc:  # noqa: BLE001
                    last = exc
        raise RuntimeError(_clean_err(last) if last else "No information was returned.")

    def _single(self, url: str, fmt: Optional[str] = None,
                order: tuple = (0, 1),
                headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        info = self._extract(url, fmt, order=order, headers=headers)
        if info.get("_type") in ("playlist", "multi_video"):
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise RuntimeError("That link is an empty playlist.")
            first = entries[0]
            if first.get("formats"):
                return first
            info = self._extract(first.get("webpage_url") or first.get("url") or url,
                                 fmt, order=order, headers=headers)
        return info

    # -- streaming providers
    @staticmethod
    def _page_title(page: str, suffixes: tuple = ()) -> str:
        """Read a human title from a provider page: og:title, then <title>, then
        <h1>. ``suffixes`` (e.g. ``" | Reelix"``) are trimmed from the end."""
        text = ""
        meta = re.search(r"<meta[^>]+og:title[^>]*>", page, re.I)
        if meta:
            content = re.search(r"content=[\"']([^\"']*)[\"']", meta.group(0), re.I)
            if content:
                text = content.group(1)
        if not text:
            match = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
            if match:
                text = match.group(1)
        if not text:
            match = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
            if match:
                text = match.group(1)
        text = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
        for suffix in suffixes:
            if text.lower().endswith(suffix.lower()):
                text = text[: -len(suffix)].strip()
        if text.lower().startswith("watch "):
            text = text[6:].strip()
        return text

    @staticmethod
    def _page_image(page: str) -> str:
        """Read og:image (the provider's backdrop/poster) from a page."""
        meta = re.search(r"<meta[^>]+og:image[^>]*>", page, re.I)
        if not meta:
            return ""
        content = re.search(r"content=[\"']([^\"']*)[\"']", meta.group(0), re.I)
        return html.unescape(content.group(1)).strip() if content else ""

    def _http_get(self, url: str, timeout: float = 15.0, attempts: int = 3) -> str:
        """Fetch a provider page/API, retrying through transient CDN failures."""
        last: Optional[BaseException] = None
        for attempt in range(max(1, attempts)):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": BROWSER_UA, "Accept": "*/*",
                    "Accept-Language": "en-US,en;q=0.9",
                })
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read().decode("utf-8", "replace")
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt + 1 < attempts:
                    time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(_clean_err(last) if last else "The provider did not respond.")

    def _url_ok(self, url: str, attempts: int = 3) -> bool:
        """True when a stream URL answers a small ranged request.

        Provider playlists intermittently 404 for a moment while their CDN
        catches up, so probe more than once before giving up on a quality.
        """
        if not url:
            return False
        for attempt in range(max(1, attempts)):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": BROWSER_UA, "Accept": "*/*",
                    "Range": "bytes=0-1023",
                })
                with urllib.request.urlopen(req, timeout=10) as resp:
                    resp.read(1024)
                    if int(getattr(resp, "status", 200)) < 400:
                        return True
            except Exception:  # noqa: BLE001  -- a probe must never break playback
                pass
            if attempt + 1 < attempts:
                time.sleep(0.35 * (attempt + 1))
        return False

    @staticmethod
    def _carry_query(master: str, formats: List[Dict[str, Any]]) -> None:
        """Copy the master's query (the provider ``api_key``) onto every variant
        playlist. yt-dlp resolves the master's relative URIs without the query,
        and this CDN 404s a variant whose key is missing (often only on the
        first request, which makes playback look randomly broken)."""
        query = urllib.parse.urlsplit(master).query
        if not query or "api_key=" not in query:
            return
        for f in formats:
            url = f.get("url") or ""
            if not url or "api_key=" in url:
                continue
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme in ("http", "https") and parsed.path.lower().endswith(".m3u8"):
                f["url"] = urllib.parse.urlunsplit(parsed._replace(query=query))

    def _vidbolt_resolve(self, tmdb_id: str, media_type: str = "movie",
                         attempts: int = 3) -> Dict[str, Any]:
        """Ask VidBolt for a movie's HLS master, retrying transient failures."""
        query = urllib.parse.urlencode({"type": media_type, "id": str(tmdb_id)})
        api = f"https://vidbolt.xyz/api/resolve?{query}"
        last: Optional[BaseException] = None
        for attempt in range(max(1, attempts)):
            try:
                data = json.loads(self._http_get(api, timeout=15, attempts=1))
                stream = data.get("stream") or {}
                sources = [s for s in (stream.get("sources") or [])
                           if str(s.get("url") or "").strip()]
                hls = [s for s in sources if str(s.get("kind") or "").lower() == "hls"]
                source = (hls or sources)[0]
                return {
                    "url": source["url"],
                    "server": stream.get("server") or "",
                    "quality": source.get("quality") or "",
                    "kind": source.get("kind") or "",
                }
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt + 1 < attempts:
                    time.sleep(0.5 * (attempt + 1))
        detail = f" ({_clean_err(last)})" if last else ""
        raise RuntimeError(f"Could not find a playable stream for that movie{detail}.")

    def _provider_source(self, url: str) -> Optional[Dict[str, Any]]:
        """Recognise a Reelix/VidBolt/Vidy movie or tv page and resolve its HLS master.

        Returns ``{"url", "title", "thumb", "page_url", "server", "quality",
        "referer"}`` or ``None`` when the URL is not a provider page.
        """
        ref = movie_providers.provider_ref(url)
        if ref is None and not _is_provider_url(url):
            return None
        if ref is None:
            raise RuntimeError("That page has no playable provider.")

        page_url = url
        # `freeda movie` carries the title/poster on the provider URL so the
        # player does not depend on the movie site's page (which flakes).
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        title = (params.get("title") or [""])[0]
        thumb = (params.get("poster") or [""])[0]
        if not title:
            try:
                page = self._http_get(url)
            except RuntimeError:
                page = ""
            title = self._page_title(page, suffixes=(" | Reelix", " — VidBolt",
                                                     " - VidBolt", " | Vidy"))
        source = movie_providers.resolve_title(
            ref["id"], kind=ref["type"], season=ref.get("season", 1),
            episode=ref.get("episode", 1))
        source.update({"title": title, "thumb": thumb, "page_url": page_url,
                       "tmdb_id": ref["id"], "type": ref["type"]})
        return source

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
        # Default clients first, as ``resolve_video`` does: the tuned Android
        # config is caught by YouTube's SABR-only experiment often enough that
        # leading with it only wastes a whole extraction before this fallback.
        info = self._single(url, self.AUDIO_FMT, order=(1, 0))
        stream = info.get("url")
        if not stream:
            # A DASH fMP4 track (itag 140) never plays in the music <audio>
            # element, so prefer an HLS rendition, then m4a, then bitrate.
            cands = [f for f in (info.get("formats") or []) if f.get("url") and f.get("acodec") not in (None, "none")]
            cands.sort(key=lambda f: ("m3u8" in str(f.get("protocol") or ""),
                                      f.get("ext") == "m4a", f.get("abr") or 0), reverse=True)
            stream = cands[0]["url"] if cands else ""
        if not stream:
            raise RuntimeError("No playable audio stream was found. Try updating yt-dlp.")
        meta = _entry(info)
        meta["album"] = meta["album"] or info.get("channel") or info.get("uploader") or ""
        meta["url"] = stream           # the playable URL; the page keeps its own page-url
        return self._put(key, meta)

    @staticmethod
    def _looks_hls(url: str) -> bool:
        """True for an HLS manifest URL, including googlevideo's extension-less
        ``/api/manifest/hls_playlist/`` form."""
        low = (url or "").lower()
        return ".m3u8" in low or "hls_playlist" in low or "manifest/hls" in low

    # Android TV (ExoPlayer) can play both progressive and HLS audio, but the TV
    # app's audio element (expo-audio) cannot pass a content type. Prefer a
    # progressive m4a track so a normal song never depends on HLS sniffing; a
    # live stream with only HLS renditions still falls back to them.
    TV_AUDIO_FMT = (
        "bestaudio[protocol^=http][ext=m4a]/"
        "bestaudio[protocol^=http]/bestaudio/best"
    )

    def resolve_tv_audio(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        """Resolve an audio stream for the TV's music player."""
        key = ("tva", url)
        if not fresh:
            hit = self._get(key)
            if hit:
                return hit
        try:
            info = self._single(url, self.TV_AUDIO_FMT)
        except Exception:
            return self.resolve_audio(url, fresh)
        stream = info.get("url") or ""
        if not stream:
            return self.resolve_audio(url, fresh)
        meta = _entry(info)
        meta["album"] = meta["album"] or info.get("channel") or info.get("uploader") or ""
        meta["url"] = stream
        meta["hls"] = self._looks_hls(stream)
        return self._put(key, meta)

    # A single muxed rendition is much better on a TV: video and sound come from
    # one player, so pausing and seeking cannot drift. The Android client exposes
    # a muxed HLS rendering (e.g. 720p) where the default clients return separate
    # video-only and audio-only tracks.
    TV_VIDEO_FMT = "best[height<=720]/best"

    def resolve_tv_video(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        """Resolve a muxed, TV-friendly video stream.

        Falls back to :meth:`resolve_video` (which may return a video-only stream
        plus a paired ``audio`` URL) for provider pages and sets with no muxed
        rendition.
        """
        key = ("tvv", url)
        if not fresh:
            hit = self._get(key)
            if hit:
                return hit
        try:
            info = self._single(url, self.TV_VIDEO_FMT, order=(0, 1))
        except Exception:
            return self.resolve_video(url, fresh)
        stream = info.get("url") or ""
        if not (stream and self._audio_stream(info) and self._video_stream(info)):
            return self.resolve_video(url, fresh)
        meta = _entry(info)
        height = int(info.get("height") or 0)
        out = {
            "pageUrl": meta["url"] if _is_url(meta["url"]) else url,
            "url": stream,
            "audio": "",
            "title": meta["title"],
            "channel": info.get("channel") or info.get("uploader") or "",
            "thumb": meta["thumb"],
            "duration": meta.get("duration") or 0,
            "resolution": f"{height}p" if height else "",
            "qualities": [],
            "hls": self._looks_hls(stream),
        }
        return self._put(key, out)

    def resolve_video(self, url: str, fresh: bool = False) -> Dict[str, Any]:
        key = ("v", url)
        if not fresh:
            hit = self._get(key)
            if hit:
                return hit
        # A movie page (Reelix/VidBolt) is a thin wrapper around a provider HLS
        # master. Resolve that first, and keep the page's title/poster so the
        # player does not show yt-dlp's generic playlist name.
        provider: Optional[Dict[str, Any]] = None
        if _is_provider_url(url):
            pkey = ("p", url)
            if not fresh:
                provider = self._get(pkey)
            if not provider:
                provider = self._put(pkey, self._provider_source(url) or {})
        target = provider.get("url") if provider else url
        # Prefer the default clients: they expose every resolution as a separate
        # video-only track, where the Android fallback returns one muxed file.
        referer = provider.get("referer") if provider else ""
        headers = {"Referer": referer} if referer else None
        info = self._single(target, None, order=(1, 0), headers=headers)
        formats = info.get("formats") or []
        if provider:
            self._carry_query(provider.get("url") or "", formats)
        videos = [f for f in formats if f.get("url") and self._video_stream(f)
                  and f.get("ext") != "mhtml"]
        # A generic HLS master (the kind a streaming provider serves through an
        # iframe) lists its renditions without codec metadata and may hide a
        # short "tiles" preview behind the top quality; drop those before use.
        videos = self._drop_short_hls(videos)
        muxed = [f for f in videos if self._audio_stream(f)]

        # The best audio-only track. High resolutions (1080p and up) are usually
        # video-only, so each of those qualities carries this URL to play sound
        # through a paired <audio> element. A DASH fMP4 track never loads there
        # in WKWebView, so prefer an HLS rendition (yt-dlp ranks them by the
        # master's bandwidth); fall back to the local ranking when none exists.
        audio_url = ""
        audio_only = [f for f in formats if f.get("url")
                      and self._audio_stream(f) and not self._video_stream(f)]
        audio_only.sort(key=self._audio_rank, reverse=True)
        if audio_only:
            picked_audio = self._picked_audio(formats)
            audio_url = (picked_audio or audio_only[0])["url"]

        # One entry per height, holding the best rendering at that height: a
        # muxed stream when the height has one, otherwise a video-only format.
        best_by_height: Dict[int, Dict[str, Any]] = {}
        for f in videos:
            h = int(f.get("height") or 0)
            if not h:
                continue
            if h not in best_by_height or self._video_rank(f) > self._video_rank(best_by_height[h]):
                best_by_height[h] = f
        ordered = sorted(best_by_height.items(), reverse=True)
        if provider:
            # The CDN occasionally 404s one rendition for a moment. Probe every
            # quality and use only the ones that answer; if the probes all fail,
            # keep them and let the player try anyway.
            live = [(h, f) for h, f in ordered if self._url_ok(f.get("url") or "")]
            if live:
                ordered = live
                best_by_height = dict(ordered)
            if audio_url:
                ranked = [f["url"] for f in audio_only]
                audio_url = next((u for u in ranked if self._url_ok(u)), audio_url)
        qualities = []
        for h, f in ordered:
            fps = int(round(f.get("fps") or 0))
            is_muxed = self._audio_stream(f) and self._video_stream(f)
            qualities.append({
                "id": str(f["format_id"]),
                "height": h,
                "label": f"{h}p" + (str(fps) if fps >= 50 else ""),
                "url": f["url"],
                "fps": fps,
                "ext": f.get("ext") or "",
                "muxed": is_muxed,
                "audio": "" if is_muxed else audio_url,
            })

        # Start on the stream yt-dlp picked only when it is a muxed one (the
        # Android fallback, or an HLS master that carries sound). Otherwise start
        # on the best quality up to 720p, so the first frame is safe; the sound
        # then comes from the paired audio track when that quality is video-only.
        # yt-dlp's own pick is not trusted for video-only renditions: a generic
        # HLS master can call a trick-play "tiles" track its best quality.
        stream = ""
        selected: Dict[str, Any] = info
        picked = info.get("url")
        picked_fmt = next((f for f in videos if f.get("url") == picked), None)
        if picked_fmt is not None and self._audio_stream(picked_fmt):
            selected = picked_fmt
            stream = picked
        elif best_by_height:
            heights = [h for h in best_by_height if h <= self.DEFAULT_VIDEO_MAX]
            selected = best_by_height[max(heights) if heights else min(best_by_height)]
            stream = selected.get("url")
        elif muxed:
            selected = max(muxed, key=self._mux_rank)
            stream = selected.get("url")
        elif picked:
            # Nothing usable by height: fall back to whatever yt-dlp selected.
            selected = next((f for f in formats if f.get("url") == picked), info)
            stream = picked
        elif videos:
            selected = videos[0]
            stream = selected.get("url")
        if not stream:
            raise RuntimeError("No playable video stream was found. Try updating yt-dlp.")

        is_muxed = self._audio_stream(selected) and self._video_stream(selected)
        sel_id = str(selected.get("format_id") or "")
        label = next((q["label"] for q in qualities if q["id"] == sel_id), "")
        if not label:
            sel_h = int(selected.get("height") or 0)
            sel_fps = int(round(selected.get("fps") or 0))
            label = (f"{sel_h}p" + (str(sel_fps) if sel_fps >= 50 else "")) if sel_h else ""

        # Some CDNs need the master's query (the provider ``api_key``) on every
        # segment, but their variant playlists omit it; and Vidy's CDN rejects
        # playlist requests without its own referer. The ``<video>`` element can
        # do neither, so those playlists are routed through the local relay,
        # which adds the referer and rewrites the segments with the query.
        carry = ""
        if provider:
            master_query = urllib.parse.urlsplit(provider.get("url") or "").query
            if "api_key=" in master_query:
                carry = master_query
        # Players pick HLS vs progressive from this flag and from the URI, so it
        # must be read *before* the URLs are relayed: a relay token is opaque
        # base64, and a bridged playlist's own query hides the ``.m3u8``.
        hls = self._looks_hls(stream)
        master_url = ""
        if referer or carry:
            def _relay(u: str) -> str:
                return movie_providers.local_playlist(u, referer, carry) if u else u
            for q in qualities:
                q["url"] = _relay(q.get("url") or "")
            audio_url = _relay(audio_url)
            stream = _relay(stream)
            if provider and provider.get("url"):
                # The provider master carries the audio rendition beside the
                # video variants. Keep it so a browser watch page can play
                # picture and sound together instead of a silent video track.
                master_url = _relay(provider["url"])

        meta = _entry(info)
        if provider:
            meta["title"] = provider.get("title") or meta["title"]
            meta["thumb"] = provider.get("thumb") or meta["thumb"]
            # Keep the provider page so `refresh` can resolve a fresh stream.
            meta["url"] = provider.get("page_url") or meta["url"]
        out = {
            "pageUrl": meta["url"] if _is_url(meta["url"]) else url,
            "url": stream,
            "audio": "" if is_muxed else audio_url,
            "title": meta["title"],
            "channel": "" if provider else
                       (info.get("channel") or info.get("uploader") or meta["artist"]),
            "thumb": meta["thumb"],
            "duration": meta["duration"],
            "likes": info.get("like_count"),
            "views": info.get("view_count"),
            "resolution": label or selected.get("resolution") or "",
            "qualities": qualities,
            "caption": self._caption_url(info),
            "kind": "movie" if provider else "video",
            "hls": hls,
        }
        if master_url:
            # The relayed provider master (audio included), for a watch page.
            out["hlsMaster"] = master_url
        return self._put(key, out)

    @staticmethod
    def _video_stream(f: Dict[str, Any]) -> bool:
        """True for formats that carry picture, even when yt-dlp cannot name the
        codec. A generic HLS master reports its renditions with ``vcodec=None``;
        those still have a height (audio renditions never do)."""
        codec = f.get("vcodec")
        if codec not in (None, "none"):
            return True
        return codec is None and bool(f.get("height"))

    @staticmethod
    def _audio_stream(f: Dict[str, Any]) -> bool:
        """True for formats that carry sound. Generic HLS audio renditions report
        ``vcodec="none"`` with ``acodec=None``, so treat those as audio too."""
        codec = f.get("acodec")
        if codec not in (None, "none"):
            return True
        return codec is None and f.get("vcodec") == "none"

    @staticmethod
    def _audio_rank(f: Dict[str, Any]) -> tuple:
        """Sort key for audio-only tracks: English first, then AAC/m4a, then the
        higher bitrate. ``language`` is an ISO code ("eng") when the master names
        its renditions."""
        lang = str(f.get("language") or "").lower()
        name = (str(f.get("format_id") or "") + " " + str(f.get("format_note") or "")).lower()
        english = lang.startswith("en") or "english" in name
        return (english, f.get("ext") == "m4a",
                str(f.get("protocol") or "").startswith("https"), f.get("abr") or 0)

    @classmethod
    def _picked_audio(cls, formats: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """The best audio-only HLS rendition yt-dlp selects from ``formats``.

        No network is used: yt-dlp ranks the already-extracted formats, so it
        reads the bandwidth and language the HLS master advertises (its ``-20``
        original track) rather than the flat ``abr`` the tracks themselves omit.
        Returns None when there is no audio-only HLS rendition, so the caller
        can fall back to its own ranking."""
        try:
            import yt_dlp
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                selector = ydl.build_format_selector(cls.WEBKIT_AUDIO_FMT)
                for f in selector({"formats": formats, "incomplete_formats": False}):
                    if cls._audio_stream(f) and not cls._video_stream(f):
                        return f
        except Exception:  # noqa: BLE001  -- a pick must never break playback
            pass
        return None

    def _hls_duration(self, url: str) -> Optional[float]:
        """Total EXTINF seconds of a media playlist (cached). Any failure, or a
        playlist without segment durations, returns None. Provider playlists
        flake briefly, so retry before concluding a rendition is unavailable."""
        if not url:
            return None
        key = ("hlsdur", url)
        hit = self._get(key)
        if hit:
            return hit.get("duration")
        for attempt in range(3):
            text = ""
            try:
                req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    text = resp.read(400_000).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001  -- a probe must never break playback
                text = ""
            spans = [float(x) for x in re.findall(r"#EXTINF:\s*([0-9.]+)", text)]
            if spans:
                total = float(sum(spans))
                self._put(key, {"duration": total})
                return total
            if attempt + 1 < 3:
                time.sleep(0.35 * (attempt + 1))
        return None

    def _drop_short_hls(self, videos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Drop trick-play renditions of a generic HLS master.

        Providers sometimes name a scrub/storyboard track as the top quality
        (e.g. a "1080p" ``tiles.m3u8``) even though it will not play; its short
        runtime, or a marker in its name, gives it away. Only codec-less HLS
        renditions are compared, and only when there is more than one.
        """
        def is_hls(f: Dict[str, Any]) -> bool:
            return str(f.get("protocol") or "") == "m3u8_native" and f.get("vcodec") is None

        hls = [f for f in videos if is_hls(f)]
        if len(hls) < 2:
            return videos
        named = [f for f in videos if not self._is_trick_play(f.get("url") or "")]
        if named and len(named) < len(videos):
            videos = named
            hls = [f for f in videos if is_hls(f)]
        if len(hls) < 2:
            return videos
        spans = {id(f): self._hls_duration(f.get("url") or "") for f in hls}
        longest = max((d for d in spans.values() if d), default=0.0)
        if longest <= 0:
            return videos
        kept = [f for f in videos if spans.get(id(f)) is None or spans[id(f)] >= longest * 0.5]
        return kept or videos

    @staticmethod
    def _is_trick_play(url: str) -> bool:
        """True for a scrub/preview playlist named like a trick-play track."""
        path = urllib.parse.urlparse(url or "").path.lower()
        return any(marker in path for marker in
                   ("tiles", "sprite", "storyboard", "thumbs", "preview"))

    @staticmethod
    def _mux_rank(f: Dict[str, Any]) -> tuple:
        """Sort key for muxed formats: progressive, then MP4/H.264, then the
        largest picture."""
        return (str(f.get("protocol") or "").startswith("https"),
                f.get("ext") == "mp4", str(f.get("vcodec", "")).startswith("avc1"),
                f.get("height") or 0, f.get("tbr") or 0)

    @staticmethod
    def _video_rank(f: Dict[str, Any]) -> tuple:
        """Sort key for one quality: prefer a muxed stream, then HLS (WKWebView
        stalls on progressive video-only DASH URLs), then MP4/H.264, then the
        higher frame rate and bitrate."""
        return (f.get("acodec") not in (None, "none"),
                str(f.get("protocol") or "") == "m3u8_native",
                f.get("ext") == "mp4",
                str(f.get("vcodec", "")).startswith("avc1"),
                f.get("fps") or 0, f.get("tbr") or 0)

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
#uh{padding:11px 18px 6px;font-size:14px;flex:none;display:flex;align-items:center;justify-content:space-between}
#qclear{font:inherit;font-size:11px;color:var(--dim);background:transparent;border:1px solid var(--line);border-radius:7px;padding:3px 9px;cursor:pointer}
#qclear:hover{color:#dbe8ff;border-color:var(--line-hi)}
#ul{flex:1;overflow-y:auto;padding:0 12px 12px;min-height:0}
.up{display:grid;grid-template-columns:118px 1fr;gap:12px;padding:7px 6px;border-radius:9px;cursor:pointer;align-items:center}
.up:hover{background:rgba(138,180,255,.08)}
.up .th{position:relative;width:118px;aspect-ratio:16/9;border-radius:7px;overflow:hidden;background:#0a1230;border:1px solid var(--line)}
.up .th img{width:100%;height:100%;object-fit:cover;display:block}
.up .th b{position:absolute;right:4px;bottom:4px;font-weight:400;font-size:10px;background:rgba(0,0,0,.75);border-radius:4px;padding:1px 4px}
.up .u1{font-size:12.5px;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.up .u2{font-size:11px;color:var(--dim);margin-top:3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.none{color:var(--dim);padding:22px;text-align:center}

/* MINI: the real <video> floats over the thumbnail slot (inline left/top/width/height set by placeMiniVideo).
   #mini is a later sibling of #wrap with z-index auto, so lift the (otherwise invisible) wrap above it or the
   mini bar paints over the video and the static thumbnail stays on top. */
body.mini #wrap{z-index:7}
body.mini #v.minivid{visibility:visible;position:fixed;z-index:6;pointer-events:auto;object-fit:cover;overflow:hidden;
border-radius:12px;border:1px solid var(--line-hi);cursor:pointer;background:#000}

/* FULL SCREEN: native window fullscreen, stage fills the screen and chrome hides */
body.fs #head,body.fs #bar,body.fs #info,body.fs #upnext{display:none}
body.fs #wrap{background:#000;border:none;border-radius:0;box-shadow:none}
body.fs #stage{position:fixed;inset:0;margin:0;border:none;border-radius:0;aspect-ratio:auto;box-shadow:none;z-index:20}
body.fs #maxb{display:none}

/* MAX mode: big player, no playlist, slim info row */
body.max #upnext{display:none}
body.max #stage{flex:1;aspect-ratio:auto;min-height:0;margin:0 14px 0}
body.max #info{padding:8px 18px}
body.max #av,body.max #acts .lbl{display:none}
body.max #vt{font-size:13.5px}

/* MOVIES: catalogue browser shown when the player is opened for movies */
#movies{position:absolute;left:0;right:0;bottom:0;top:52px;z-index:16;display:flex;flex-direction:column;gap:12px;
padding:12px 16px 12px;background:radial-gradient(120% 90% at 20% 0%,rgba(16,26,54,.985),rgba(6,10,22,.995));
-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px)}
#movies[hidden]{display:none}
#mhead{display:flex;align-items:center;gap:12px;flex:none}
#mhead .mttl{font-size:15px;letter-spacing:.02em}
#mhead .mhint{flex:1;min-width:0;font-size:11.5px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#mclose{width:28px;height:28px;border-radius:50%;border:1px solid var(--line-hi);background:rgba(8,16,36,.6);
color:var(--text);cursor:pointer;display:grid;place-items:center;padding:0;flex:none}
#mclose svg{width:14px;height:14px}
#mclose:hover{background:rgba(138,180,255,.22)}
#mbar{display:flex;gap:10px;flex:none}
#mbar input{flex:1;min-width:0;background:rgba(0,0,0,.3);border:1px solid var(--line);border-radius:10px;
padding:10px 13px;color:var(--text);font-family:inherit;font-size:13px;outline:none;user-select:text;-webkit-user-select:text}
#mbar input::placeholder{color:var(--dim)}
#mbar input:focus{border-color:var(--line-hi)}
#mbar button{background:rgba(138,180,255,.14);color:var(--text);border:1px solid var(--line-hi);border-radius:10px;
padding:0 18px;font-family:inherit;font-size:12.5px;cursor:pointer}
#mbar button:hover{background:rgba(138,180,255,.26)}
#mgrid{flex:1;min-height:0;overflow-y:auto;display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));
gap:14px 12px;align-content:start;padding:2px 2px 8px}
.mcard{display:flex;flex-direction:column;gap:6px;background:none;border:none;color:var(--text);font-family:inherit;
text-align:left;cursor:pointer;padding:0;min-width:0}
.mcard .p{width:100%;aspect-ratio:2/3;border-radius:10px;overflow:hidden;background:linear-gradient(135deg,#1a2450,#0b1230);
border:1px solid var(--line);display:block;position:relative}
.mcard .p img{width:100%;height:100%;object-fit:cover;display:block}
.mcard .k{position:absolute;top:6px;left:6px;background:rgba(8,16,36,.82);border:1px solid var(--line-hi);
color:var(--text);font-size:9.5px;letter-spacing:.06em;padding:1px 5px;border-radius:5px}
.mcard:hover .p,.mcard:focus-visible .p{border-color:var(--accent);box-shadow:0 0 14px rgba(120,170,255,.35)}
.mcard .t{font-size:12px;line-height:1.25;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.mcard .y{font-size:10.5px;color:var(--dim);margin-top:-3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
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

VIDEO_JS = r"""
const v = $('v'), va = $('va'), stage = $('stage'), seek = $('seek');
let cur = null, ups = [], qitems = [], qindex = -1, P = {volume: .8, autoplay: true, loop: false, rate: 1, liked: []};
let req = 0, qSel = 'auto', capLoaded = false, capOn = false, maxed = false, full = false, retried = null;
let duck = 1, idleT, seeking = false, pendingSeek = 0, pendingAudio = 0, disliked = false, inited = false, saveT, progAt = 0;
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
function applyVolume() { const vol = Math.max(0, Math.min(1, P.volume * duck)); v.volume = vol; va.volume = vol; }

// ---- paired audio: a video-only quality (1080p and up) plays its sound through
// this hidden <audio>, kept in step with the <video>.
va.addEventListener('loadedmetadata', () => { if (pendingAudio) { try { va.currentTime = pendingAudio; } catch (e) {} pendingAudio = 0; } });
function loadAudio(url, at) {
  va.pause();
  if (!url) { pendingAudio = 0; va.removeAttribute('src'); try { va.load(); } catch (e) {} return; }
  pendingAudio = at || 0; va.src = url; va.playbackRate = P.rate;
  va.volume = Math.max(0, Math.min(1, P.volume * duck)); try { va.load(); } catch (e) {}
}
function playAudio() { if (va.getAttribute('src')) va.play().catch(() => {}); }
// Seeking an HLS audio track rebuffers it, so nudging it back every update makes
// the sound stutter. Both elements follow the same media clock, so leave them
// alone unless they genuinely drift far apart, and then correct only rarely.
let lastAudioFix = 0;
function syncAudio(force) {
  if (!va.getAttribute('src')) return;
  if (force) { try { va.currentTime = v.currentTime; } catch (e) {} lastAudioFix = Date.now(); return; }
  if (va.paused || v.paused) return;
  if (Math.abs(va.currentTime - v.currentTime) > 1.0 && Date.now() - lastAudioFix > 5000) {
    lastAudioFix = Date.now();
    try { va.currentTime = v.currentTime; } catch (e) {}
  }
}
// ---- play history / resume (shared store, keyed by the video's page URL)
function reportProgress(force) {
  if (!cur || !cur.pageUrl || !v.getAttribute('src')) return;
  const now = Date.now(); if (!force && now - progAt < 4000) return;
  progAt = now;
  const d = v.duration || cur.duration || 0, sec = v.currentTime || 0;
  try { api().progress(cur.pageUrl, sec, d, mediaKind, !v.paused && !v.ended, !!v.ended,
                       cur.title || '', cur.channel || '', cur.thumb || ''); } catch (e) {}
}
window.addEventListener('pagehide', () => reportProgress(true));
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
    // Pick up where this video was left off, unless a point was given.
    let at = o.at || 0;
    if (!at) {
      try {
        const p = await api().resume(r.video.pageUrl || text);
        if (t !== req) return;
        if (p && !p.completed && p.sec > 5) { at = p.sec; toast('Resuming where you left off'); }
      } catch (e) {}
    }
    if (keep && Number.isInteger(o.index) && o.index >= 0) {
      qindex = o.index; await setQueue(qitems, qindex);
    }
    renderUp(); startVideo(r.video, {play: !!o.play, at});
  } catch (e) {
    if (t === req) {
      const msg = e.message || String(e);
      if (!movieFail(msg)) showError(msg);
    }
  }
}
window.loadVideo = loadVideo;

function queueHit(item) {
  return {title:item.title || 'Untitled video', subtitle:item.channel || item.artist || '',
    thumb:item.thumb || '', target:item.pageUrl || item.target || item.url || '', duration:item.duration || 0};
}
function adoptQueue(q) {
  qitems = (q && q.items) || []; qindex = Number.isInteger(q && q.index) ? q.index : -1;
  ups = qitems.slice(qindex >= 0 ? qindex + 1 : 0); renderUp();
}
async function setQueue(items, index) {
  const q = await api().video_queue_set(items, index, mediaKind);
  adoptQueue(q); return q;
}
async function addQueue(items) {
  const q = await api().video_queue_add(items, mediaKind);
  adoptQueue(q); return q;
}
async function playQueueAt(index) {
  const hit = qitems[index]; if (!hit) return;
  await setQueue(qitems, index);
  loadVideo(hit.target, {keep:true, play:true, index});
}

// ---- movies: a catalogue browser for `freeda movie`
let movieMode = false, movieEntries = [];
/** Videos and movies keep separate shared queues, playlists and Likes. */
let mediaKind = 'video';
function setMovieStatus(msg) { const el = $('mstatus'); if (el) el.textContent = msg || ''; }
function renderMovies(entries) {
  movieEntries = entries || [];
  const grid = $('mgrid');
  if (!grid) return;
  if (!movieEntries.length) { grid.innerHTML = ''; return; }
  grid.innerHTML = movieEntries.map((m, i) => {
    const poster = m.poster || m.backdrop || '';
    const rating = (typeof m.rating === 'number') ? '  ★' + m.rating.toFixed(1) : '';
    const kind = (m.type === 'tv') ? 'Series' : 'Movie';
    return '<button class="mcard" type="button" data-i="' + i + '">' +
      '<span class="p">' + (poster ? '<img src="' + esc(poster) + '" alt="" loading="lazy" onerror="this.style.display=\'none\'">' : '') +
      (m.type === 'tv' ? '<span class="k">TV</span>' : '') + '</span>' +
      '<span class="t">' + esc(m.title || '') + '</span>' +
      '<span class="y">' + esc(m.year || '') + ' · ' + kind + rating + '</span>' +
      '</button>';
  }).join('');
  setMovieStatus(movieEntries.length + ' result' + (movieEntries.length === 1 ? '' : 's') + ' — click one to play');
}
// A failed movie/series load should not strand the user on a black window:
// reopen the catalogue with the reason so another result can be chosen.
function movieFail(msg) {
  if (!movieMode) return false;
  showMovies(true);
  setMovieStatus('⚠ ' + (msg || 'That title could not be played.') + ' — try another result');
  return true;
}
async function searchMovies(q) {
  q = (q || '').trim(); if (!q) return;
  setMovieStatus('Searching…');
  try {
    const r = await api().search_movies(q);
    if (r.error) { renderMovies([]); setMovieStatus(r.error); return; }
    const entries = r.entries || [];
    renderMovies(entries);
    if (!entries.length) setMovieStatus('No movies found for “' + q + '”.');
  } catch (e) { renderMovies([]); setMovieStatus(e && e.message ? e.message : String(e)); }
}
function showMovies(on) {
  const panel = $('movies'); if (!panel) return;
  panel.hidden = !on;
  if (on) setTimeout(() => { const q = $('mq'); q.focus(); q.select(); }, 40);
}
$('mbar').addEventListener('submit', (ev) => { ev.preventDefault(); searchMovies($('mq').value); });
$('mgrid').addEventListener('click', (ev) => {
  const card = ev.target.closest('.mcard'); if (!card) return;
  const m = movieEntries[+card.dataset.i]; if (!m) return;
  $('mq').value = m.title || '';
  showMovies(false);
  loadVideo(m.target || m.watch, { play: true });
});
$('mclose').addEventListener('click', () => showMovies(false));

function startVideo(d, o) {
  o = o || {}; cur = d; retried = null; qSel = 'auto'; clearCaps(); disliked = false;
  // A movie and a video have separate queues, playlists and Likes; follow the item.
  const k = d.kind === 'movie' ? 'movie' : 'video';
  if (k !== mediaKind) {
    mediaKind = k;
    api().video_playlist('Liked', mediaKind)
      .then((r) => { P.liked = ((r && r.items) || []).map((x) => x.target); setLikes(); })
      .catch(() => {});
  }
  $('empty').hidden = true;
  if (movieMode) showMovies(false);
  $('vt').textContent = d.title || 'Video';
  $('vc').textContent = [d.channel, d.resolution].filter(Boolean).join(' · ');
  const av = $('av'); if (d.thumb) av.src = d.thumb; else av.removeAttribute('src');
  setLikes(); 
  loadAudio(d.audio || '', o.at || 0);
  v.poster = d.thumb || ''; v.src = d.url; pendingSeek = o.at || 0; v.playbackRate = P.rate; v.loop = P.loop; va.loop = P.loop; applyVolume(); v.load();
  if (o.play) { const p = v.play(); if (p && p.catch) p.catch(() => { busy(''); renderPlay(); }); }
  else { busy(''); toast('Ready. Press play to start.'); }
  renderPlay(); updateMini();
  document.title = d.title || 'Video Player';
}
function renderUp() {
  const ul = $('ul');
  ul.innerHTML = ups.length ? ups.map((u, i) =>
    '<div class="up" data-i="' + i + '"><div class="th"><img src="' + esc(u.thumb) + '" alt="" onerror="this.style.display=\'none\'">' +
    (u.duration ? '<b>' + fmt(u.duration) + '</b>' : '') + '</div><div><div class="u1">' + esc(u.title) +
    '</div><div class="u2">' + esc(u.subtitle || u.artist || '') + '</div></div></div>').join('')
    : '<div class="none">Nothing queued. Add ' + mediaKind + 's with the ⋯ menu.</div>';
}
$('ul').addEventListener('click', (ev) => {
  const el = ev.target.closest('.up'); if (!el) return;
  playQueueAt(qindex + 1 + (+el.dataset.i));
});
$('qclear').addEventListener('click', async () => { adoptQueue(await api().video_queue_clear(mediaKind)); toast((mediaKind === 'movie' ? 'Movie' : 'Video') + ' queue cleared'); });
setInterval(async () => {
  try {
    const q = await api().video_queue(mediaKind);
    if (JSON.stringify(q.items) !== JSON.stringify(qitems) || q.index !== qindex) adoptQueue(q);
  } catch (e) {}
}, 4000);

// ---- like / share / menu
function setLikes() {
  const liked = !!cur && P.liked.includes(cur.pageUrl);
  $('like').classList.toggle('on', liked); $('dis').classList.toggle('on', disliked);
  const base = cur && cur.likes != null ? cur.likes : null;
  $('lc').textContent = base != null ? fmtN(base + (liked ? 1 : 0)) : (liked ? '1' : '');
  $('like').querySelector('svg').style.fill = liked ? 'currentColor' : 'none';
}
$('like').addEventListener('click', () => {
  if (!cur) return;
  api().video_toggle_like(queueHit(cur), mediaKind).then((on) => {
    const i = P.liked.indexOf(cur.pageUrl);
    if (on && i < 0) P.liked.push(cur.pageUrl);
    else if (!on && i >= 0) P.liked.splice(i, 1);
    if (on) disliked = false;
    setLikes();
  }).catch(() => toast('Could not update Liked videos'));
});
$('dis').addEventListener('click', () => { if (!cur) return; disliked = !disliked; if (disliked) { const i = P.liked.indexOf(cur.pageUrl); if (i >= 0) P.liked.splice(i, 1); } setLikes(); });
$('shr').addEventListener('click', async () => { if (!cur) return; await api().copy(cur.pageUrl); toast('Link copied'); });
$('more').addEventListener('click', (ev) => {
  ev.stopPropagation(); const m = $('menu');
  m.innerHTML = (cur ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div><div class="sep"></div>' : '') +
    (cur ? '<div data-m="qadd">Add to shared ' + mediaKind + ' queue</div><div data-m="padd">Add to ' + mediaKind + ' playlist…</div><div data-m="pplay">Play a ' + mediaKind + ' playlist…</div><div class="sep"></div>' : '') +
    '<div data-m="loop">' + (P.loop ? '✓ ' : '') + 'Loop video</div>' +
    '<div data-m="auto">' + (P.autoplay ? '✓ ' : '') + 'Autoplay next</div>' +
    '<div data-m="max">' + (maxed ? 'Leave max mode' : 'Max mode') + '</div>' +
    '<div data-m="fs">' + (full ? 'Leave full screen' : 'Full screen') + '</div>';
  m.style.right = '16px'; m.style.top = (stage.getBoundingClientRect().bottom + 46) + 'px';
  if (maxed || full) { m.style.top = 'auto'; m.style.bottom = '60px'; } else { m.style.bottom = 'auto'; }
  m.hidden = !m.hidden;
});
$('menu').addEventListener('click', async (ev) => {
  const k = ev.target.dataset.m; $('menu').hidden = true;
  if (k === 'open' && cur) api().open_external(cur.pageUrl);
  else if (k === 'copy' && cur) { await api().copy(cur.pageUrl); toast('Link copied'); }
  else if (k === 'qadd' && cur) { await addQueue([queueHit(cur)]); toast('Added to shared ' + mediaKind + ' queue'); }
  else if (k === 'padd' && cur) {
    const name = window.prompt(mediaKind === 'movie' ? 'Movie playlist name' : 'Video playlist name');
    if (name && name.trim()) { const r = name.trim().toLowerCase() === 'liked' ? {} : await api().video_playlist_create(name.trim(), mediaKind); if (r.error && !r.playlists) { toast(r.error); return; }
      await api().video_playlist_add(name.trim(), queueHit(cur), mediaKind); toast('Saved to ' + name.trim()); }
  }
  else if (k === 'pplay') {
    const lists = (await api().video_library(mediaKind)).playlists || [];
    const name = window.prompt('Play which ' + mediaKind + ' playlist?\n' + lists.map(x => x.name).join(', '));
    if (name && name.trim()) { const list = await api().video_playlist(name.trim(), mediaKind); const items = list.items || [];
      if (!items.length) toast('That playlist is empty'); else { await setQueue(items, 0); loadVideo(items[0].target, {keep:true, play:true, index:0}); } }
  }
  else if (k === 'loop') { P.loop = !P.loop; v.loop = P.loop; va.loop = P.loop; savePrefs(); toast('Loop ' + (P.loop ? 'on' : 'off')); }
  else if (k === 'auto') { P.autoplay = !P.autoplay; savePrefs(); toast('Autoplay ' + (P.autoplay ? 'on' : 'off')); }
  else if (k === 'max') setMax(!maxed);
  else if (k === 'fs') setFullscreen(!full);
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
    h += '<h4>Quality</h4><div class="chips"><span class="chip' + (qSel === 'auto' ? ' on' : '') + '" data-q="auto">Auto</span>' +
      cur.qualities.map(q => '<span class="chip' + (String(qSel) === String(q.id) ? ' on' : '') + '" data-q="' + esc(q.id) + '">' + esc(q.label) + '</span>').join('') + '</div>';
  }
  pop.innerHTML = h; pop.hidden = false;
}
$('pop').addEventListener('click', (ev) => {
  const r = ev.target.dataset.rate, q = ev.target.dataset.q;
  if (r) { P.rate = parseFloat(r); v.playbackRate = P.rate; va.playbackRate = P.rate; savePrefs(); renderPop(); }
  else if (q) { setQuality(q); $('pop').hidden = true; }
});
function setQuality(id) {
  if (!cur) return;
  const at = v.currentTime, was = !v.paused;
  let url = cur.url, audio = cur.audio || '';
  if (id !== 'auto') {
    const q = cur.qualities.find(x => String(x.id) === String(id));
    if (q) { url = q.url; if (!q.muxed) audio = q.audio || ''; }
  }
  qSel = id; loadAudio(audio, at); v.src = url; pendingSeek = at; v.load(); if (was) v.play().catch(() => {});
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
v.addEventListener('dblclick', () => (isMini ? setMini(false) : full ? setFullscreen(false) : setMax(!maxed)));
v.addEventListener('play', () => { renderPlay(); playAudio(); wake(); try { api().notify_playing(true); } catch (e) {} reportProgress(true); });
v.addEventListener('playing', () => {
  busy(''); retried = null; renderPlay();
  // Resume the paired audio after a buffering gap; its clock was paused with
  // the picture, so there is nothing to re-seek.
  if (va.getAttribute('src') && va.paused) va.play().catch(() => {});
});
v.addEventListener('pause', () => { va.pause(); renderPlay(); wake(); try { api().notify_playing(false); } catch (e) {} reportProgress(true); });
v.addEventListener('waiting', () => { if (cur) busy('Buffering…'); if (va.getAttribute('src') && !va.paused) va.pause(); });
v.addEventListener('canplay', () => busy(''));
v.addEventListener('loadedmetadata', () => { busy(''); if (pendingSeek) { v.currentTime = pendingSeek; pendingSeek = 0; } upd(); });
v.addEventListener('ended', () => {
  va.pause();
  reportProgress(true);
  renderPlay();
  if (!P.loop && P.autoplay && qindex + 1 < qitems.length) playQueueAt(qindex + 1);
});
v.addEventListener('error', async () => {
  if (!cur || !v.getAttribute('src')) return;
  // WebKit fires a stray `error` while it recovers an HLS stream, without
  // setting `MediaError`. Only a real media failure (v.error) is worth a
  // re-resolve; reloading on the transient event resets playback.
  if (!v.error) return;
  if (retried !== cur.pageUrl) {
    retried = cur.pageUrl; const at = v.currentTime; busy('Refreshing stream…');
    try { const r = await api().refresh(cur.pageUrl); if (r.error) throw new Error(r.error); startVideo(r.video, {at, play: at > 0.5}); retried = cur.pageUrl; }
    catch (e) { const m = e.message || String(e); if (!movieFail(m)) showError(m); }
  } else { const m = 'The stream could not be played. The format may be unsupported or the link may have expired.'; if (!movieFail(m)) showError(m); }
});
function upd() {
  if (seeking) return;
  const d = v.duration || 0, p = d ? v.currentTime / d * 100 : 0;
  let b = 0; try { if (d && v.buffered.length) b = v.buffered.end(v.buffered.length - 1) / d * 100; } catch (e) {}
  syncSeek(p * 10, p, b);
  setTimes(fmt(v.currentTime, true), isFinite(d) ? fmt(d, true) : '00:00');
  syncAudio(false);
  reportProgress(false);
}
v.addEventListener('timeupdate', upd); v.addEventListener('progress', upd);
v.addEventListener('seeked', () => reportProgress(true));
function bindSeek(el) {
  el.addEventListener('input', () => { seeking = true; syncSeek(el.value, el.value / 10); const c = fmt((v.duration || 0) * el.value / 1000, true); $('cur').textContent = c; $('mcur').textContent = c; });
  el.addEventListener('change', () => { if (v.duration) v.currentTime = v.duration * el.value / 1000; seeking = false; syncAudio(true); });
}
bindSeek(seek); bindSeek(mseek);

function wake() {
  stage.classList.remove('idle'); clearTimeout(idleT);
  if (!v.paused && cur) idleT = setTimeout(() => stage.classList.add('idle'), 2600);
}
stage.addEventListener('mousemove', wake);

// ---- max mode
async function setMax(on) {
  if (full && on) return;
  if (isMini && on) return;
  maxed = !!on; document.body.classList.toggle('max', maxed);
  setIcon('maxb', maxed ? 'shrink' : 'expand'); $('maxb').title = maxed ? 'Leave max mode (M)' : 'Max mode (M)';
  try { await api().set_max(maxed); } catch (e) {}
}
$('maxb').addEventListener('click', () => setMax(!maxed));

// ---- full screen
// The window goes native fullscreen; the page then hides its chrome and lets the
// stage fill the screen. The Python side reports native changes (Esc, the green
// window button) through syncFullscreen so the class and button stay in step.
let fsBusy = false, fsT;
function applyFull(on) {
  full = !!on; document.body.classList.toggle('fs', full);
  setIcon('fsb', full ? 'shrink' : 'full');
  $('fsb').title = full ? 'Leave full screen (F)' : 'Full screen (F)';
  if (full) wake();
}
async function setFullscreen(on) {
  on = !!on;
  if (fsBusy) return;                     // one native transition at a time
  if (on) {
    if (isMini) { await setMini(false); await new Promise(r => setTimeout(r, 250)); }
    if (maxed) await setMax(false);
  }
  fsBusy = true; clearTimeout(fsT);
  fsT = setTimeout(() => { fsBusy = false; }, 1200);
  applyFull(on);
  try { const ok = await api().set_fullscreen(on); if (ok === false) applyFull(!on); }
  catch (e) { applyFull(!on); }
}
window.syncFullscreen = (on) => {
  fsBusy = false; clearTimeout(fsT);
  applyFull(on);       // only mirror the native state; never resize mid-transition
};
$('fsb').addEventListener('click', () => setFullscreen(!full));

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
    if (full) { await setFullscreen(false); await new Promise(r => setTimeout(r, 800)); }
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
$('addbtn').addEventListener('click', () => { if (movieMode) { showMovies($('movies').hidden); } else { showBar(); } });
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); if (movieMode) { showMovies(true); $('mq').focus(); } else { showBar(true); } return; }
  if (e.key === 'Escape') { if (movieMode && !$('movies').hidden) { showMovies(false); return; } $('menu').hidden = true; $('pop').hidden = true; if (maxed) setMax(false); return; }
  if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); togglePlay(); }
  else if (k === 'ArrowRight') { if (v.duration) v.currentTime = Math.min(v.duration, v.currentTime + 5); syncAudio(true); wake(); }
  else if (k === 'ArrowLeft') { v.currentTime = Math.max(0, v.currentTime - 5); syncAudio(true); wake(); }
  else if (k === 'ArrowUp') { e.preventDefault(); P.volume = Math.min(1, P.volume + .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'ArrowDown') { e.preventDefault(); P.volume = Math.max(0, P.volume - .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'm' || k === 'M') { if (isMini) setMini(false); else if (full) setFullscreen(false); else setMax(!maxed); }
  else if (k === 'f' || k === 'F') setFullscreen(!full);
  else if (k === 'c' || k === 'C') toggleCaps();
});

window.remoteControl = (cmd) => {
  if (cmd === 'pause') v.pause();
  else if (cmd === 'play') { if (cur) v.play().catch(() => {}); }
  else if (cmd === 'toggle') togglePlay();
  else if (cmd === 'next') { if (ups.length) { const n = ups.shift(); renderUp(); loadVideo(n.url, {keep: true, play: true}); } }
  else if (cmd === 'prev') { v.currentTime = 0; syncAudio(true); }
};
window.pauseExternal = () => v.pause();
window.setDuck = (on) => { duck = on ? 0.25 : 1; applyVolume(); };

async function init() {
  if (inited) return; inited = true;
  bindIcons(); setIcon('maxb', 'expand'); setIcon('fsb', 'full'); setIcon('bigplay', 'play'); setIcon('mpp', 'play');
  const b = await api().boot();
  Object.assign(P, b.prefs); applyVolume(); v.playbackRate = P.rate; v.loop = P.loop; va.loop = P.loop;
  mediaKind = b.kind === 'movie' ? 'movie' : 'video';
  adoptQueue(b.queue || {items:[], index:-1}); updateMini();
  if (b.mini) { isMini = true; document.body.classList.add('mini'); miniVisuals(true); }
  if (b.movies) {
    movieMode = true;
    document.title = 'Freeda Movies';
    const t = document.querySelector('#head .ttl'); if (t) t.textContent = 'Movies & Shows';
    $('addbtn').title = 'Search movies & shows (Cmd+L)';
    if (b.pending) loadVideo(b.pending, {play: true}); else if (!isMini) showMovies(true);
  } else if (b.pending) loadVideo(b.pending, {play: true});
  else if (!isMini) $('url').focus();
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


class MediaHub:
    def __init__(self) -> None:
        self.res = Resolver()
        self.music: Optional[webview.Window] = None
        self.video: Optional[webview.Window] = None
        self.dock: Optional[webview.Window] = None
        self.dock_anchor: Optional[Callable[[], tuple]] = None
        self._geo: Dict[str, Optional[tuple]] = {"music": None, "video": None}   # full-size rect while mini/max
        self._fs: Dict[str, bool] = {"video": False}                             # native fullscreen state (video)
        self._playing: Dict[str, bool] = {}
        self.stop_event: Optional[threading.Event] = None
        self.screen: Optional[Callable[[], Dict[str, int]]] = None
        self.window_kwargs: Dict[str, Any] = {"transparent": True}
        self._lock = threading.RLock()
        self._active = "music"
        self._autoplay_music = False
        self._pending_video = ""
        # Set by video_player.py --movies: the window opens as the movie player
        # (a catalogue search built into the normal video page).
        self.movie_mode = False
        # Standalone players (music_player.py) want one window and nothing else:
        # no dock window and no mini_orb level juggling, both of which add
        # startup cost and import Quartz.
        self.standalone = False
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
        # Other processes (the phone, Freeda's tools) write the queue and the
        # shared library too, so only this window's own settings are saved here.
        # The queue itself goes through ``media_store`` (see ``MusicApi.sync``).
        try:
            with media_store.locked() as disk:
                for k, v in self.state.items():
                    if k not in media_store.SHARED_KEYS and k not in ("queue", "index"):
                        disk[k] = v
            self.reload_shared()
        except OSError:
            pass

    def reload_shared(self) -> None:
        """Adopt the queue, likes and playlists as the other devices left them."""
        disk = media_store.read()
        for k in (*media_store.SHARED_KEYS, "queue"):
            self.state[k] = disk.get(k, self.state.get(k))

    # -- geometry
    def _surface_name(self, kind: str) -> str:
        """The ``inplace_restart`` name for this window.

        Movie and video share ``video_player.py``, so the kind alone is not
        enough: the CLI records them separately and the window is reopened the
        same way, so honour ``movie_mode``.
        """
        if kind == "music":
            return "music"
        return "movie" if self.movie_mode else "video"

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

    def _raise(self, win: webview.Window, role: str) -> None:
        """Match the launcher's native window levels: players above the widgets, dock above the globe."""
        if self.standalone:
            return
        try:
            from freeda_app.surfaces import mini_orb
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
            surface = self._surface_name(kind)
            if mini:
                self._geo[kind] = self._default_geometry(kind)
                x, y, w, h = self._mini_geometry(kind)
                if self.standalone:
                    # Reopen where an in-place restart left the mini bar. The
                    # geometry is keyed by mode, so this file only ever holds a
                    # mini rectangle.
                    saved = inplace_restart.saved_geometry(f"{surface}-mini")
                    if saved and saved["height"] <= MINI_SIZE[kind][1]:
                        x, y, w, h = (saved["x"], saved["y"],
                                      saved["width"], saved["height"])
            else:
                x, y, w, h = self._default_geometry(kind)
                if self.standalone:
                    # Reopen where an in-place restart left the full player.
                    # The geometry is keyed by mode, and the height guard makes
                    # a stray mini-sized rect fall back to the full default, so
                    # a restart that happened while minimised can never strand
                    # the full window at the mini bar's size.
                    saved = inplace_restart.saved_geometry(f"{surface}-full")
                    if saved and saved["height"] > MINI_SIZE[kind][1]:
                        x, y, w, h = (saved["x"], saved["y"],
                                      saved["width"], saved["height"])
            page = MUSIC_PAGE if is_music else VIDEO_PAGE
            if mini:
                page = page.replace("<body>", '<body class="mini">', 1)
            win = webview.create_window(
                "Freeda Music" if is_music else "Freeda Video",
                html=page,
                js_api=MusicApi() if is_music else VideoApi(),
                x=x, y=y, width=w, height=h,
                min_size=(300, 90),            # small enough for the mini bar; the page enforces sane layouts
                # Not always-on-top: the player is a normal window the owner can
                # send behind or bring forward, exactly like the terminal window
                # (decision 0133). The standalone shells set ``standalone``, so
                # the mini_orb level juggling in ``_raise`` is skipped for them.
                frameless=True, easy_drag=False, resizable=True, on_top=False,
                **self.window_kwargs,
            )
            win.events.closed += lambda: self._on_closed(kind, win)
            win.events.loaded += lambda: self._raise(win, "player")
            if not is_music:
                # pywebview reports native fullscreen transitions (including Esc
                # and the green window button) as maximized/restored.
                win.events.maximized += lambda: self._native_fullscreen(win, True)
                win.events.restored += lambda: self._native_fullscreen(win, False)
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
            if kind in self._fs:
                self._fs[kind] = False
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
        if self.standalone:
            return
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

    def present(self, kind: str) -> bool:
        """Bring a player window that already exists to the front.

        True when there was one to raise, so callers can fall back to opening a
        player elsewhere. The window is restored and shown first, because
        ``_raise`` only lifts what is already on screen.
        """
        win = self.music if kind == "music" else self.video
        if win is None:
            return False
        try:
            win.restore()
            win.show()
        except Exception:  # noqa: BLE001
            pass
        self._raise(win, "player")
        return True

    def close_window(self, kind: str) -> None:
        win = self.music if kind == "music" else self.video
        if win is not None:
            self._remember_pos(kind, win)
            # Defer: destroying inside the JS-API call would stop the run loop
            # before pywebview delivers the call's return value, leaving its
            # non-daemon bridge thread stuck and the process unable to exit.
            destroy_soon(win)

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

    # -- full screen (video)
    def _native_fullscreen(self, win: webview.Window, on: bool) -> None:
        """Keep the page in step when fullscreen changes outside the button."""
        if win is not self.video:
            return
        if not on:
            # Restore the player's floating-over-fullscreen behavior (the launcher
            # sets FullScreenAuxiliary), which fullscreen entry had to drop. This
            # event can arrive on a worker thread, and AppKit must run on the main
            # thread, so schedule the change there.
            prev = getattr(win, "_fs_prev_behavior", None)
            ns = getattr(win, "native", None)
            win._fs_prev_behavior = None
            if prev is not None and ns is not None:
                try:
                    from PyObjCTools import AppHelper
                    AppHelper.callAfter(lambda p=prev: ns.setCollectionBehavior_(p))
                except Exception:  # noqa: BLE001
                    pass
        self._fs["video"] = bool(on)
        self._js(win, f"syncFullscreen({'true' if on else 'false'})")

    def set_fullscreen(self, on: bool) -> bool:
        win = self.video
        if win is None:
            return False
        on = bool(on)
        if self._fs["video"] == on:
            return True
        self._fs["video"] = on
        try:
            _toggle_native_fullscreen(win, on)
        except Exception:  # noqa: BLE001
            self._fs["video"] = not on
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
        # Keep the shared "what each device is playing" view in step with play/pause
        # immediately, instead of waiting for the throttled progress reports. Write
        # the entry directly: calling media_store.set_now() here would open a second
        # ``locked()`` while we already hold the lock, which deadlocks on flock().
        try:
            with media_store.locked() as disk:
                idx = disk.get("index", -1)
                if isinstance(idx, int) and 0 <= idx < len(disk["queue"]):
                    now = disk["queue"][idx]
                    disk["devices"]["desktop"] = {
                        "title": now.get("title", ""), "artist": now.get("artist", ""),
                        "url": now.get("url", ""), "playing": on, "at": time.time()}
        except Exception:  # noqa: BLE001
            pass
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
                media_store.enqueue([media_store.to_hit(e) for e in entries], play=True)
                self.reload_shared()
                self._autoplay_music = True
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

    def progress(self, url: str, sec: float = 0.0, duration: float = 0.0, kind: str = "",
                 playing: bool = True, completed: bool = False,
                 title: str = "", artist: str = "", thumb: str = "") -> Dict[str, Any]:
        """The player reports where playback is; the shared store keeps the resume point."""
        url = str(url or "")
        result = media_store.record_progress(
            url, sec, duration, str(kind or self._kind), device="desktop",
            playing=bool(playing), completed=bool(completed),
            title=str(title or ""), artist=str(artist or ""), thumb=str(thumb or ""))
        # Keep the shared "what each device is playing" view in step with play/pause,
        # so pausing here flips this device to "last played" for Freeda and the phone.
        if url:
            media_store.set_now("desktop",
                                {"target": url, "title": title, "artist": artist, "thumb": thumb},
                                bool(playing))
        return result

    def resume(self, url: str) -> Dict[str, Any]:
        """Where this item was left off, so the player can seek there on open."""
        return media_store.progress(str(url or ""))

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
        from freeda_app.integrations import song_info
        song_info.start_warmer()  # song notes for the shared queue, made in the background
        HUB.reload_shared()
        disk = media_store.read()
        s = HUB.state
        autoplay, HUB._autoplay_music = HUB._autoplay_music, False
        state = {k: s[k] for k in ("volume", "shuffle", "repeat", "liked")}
        state.update(queue=disk["queue"], index=disk.get("index", -1))
        return {"autoplay": autoplay, "mini": bool(HUB.state["mini"].get("music")), "state": state}

    def sync(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Save this window's queue unless another device changed it first.

        ``base`` is the queue the window last saw; if the stored queue has moved
        on from it, the window must adopt that one instead (see ``poll``).
        """
        if not isinstance(data, dict):
            return {}
        with HUB._lock:
            for k in ("volume", "shuffle", "repeat"):
                if k in data:
                    HUB.state[k] = data[k]
            external = False
            with media_store.locked() as disk:
                base = data.get("base")
                if "queue" in data:
                    if base is not None and media_store.fingerprint(disk["queue"]) != base:
                        external = True
                    else:
                        disk["queue"] = data["queue"]
                        disk["index"] = data.get("index", -1)
                        for k in ("shuffle", "repeat"):
                            if k in data:
                                disk[k] = data[k]
                if not external:
                    now = disk["queue"][disk["index"]] if 0 <= disk.get("index", -1) < len(disk["queue"]) else None
                    if now:
                        disk["devices"]["desktop"] = {"title": now.get("title", ""), "artist": now.get("artist", ""),
                                                      "url": now.get("url", ""),
                                                      "playing": bool(HUB._playing.get(self._kind)), "at": time.time()}
            HUB._save()
            return {"external": external}

    def poll(self, base: str) -> Dict[str, Any]:
        """The shared state if it moved past ``base`` (the queue the window holds)."""
        disk = media_store.read()
        if media_store.fingerprint(disk["queue"]) == base:
            return {"changed": False, "liked": disk["liked"]}
        return {"changed": True, "queue": disk["queue"], "index": disk.get("index", -1), "liked": disk["liked"],
                "shuffle": bool(disk.get("shuffle")), "repeat": disk.get("repeat", "off")}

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
        on = media_store.toggle_like(url)
        HUB.reload_shared()
        return on

    # -- playlists shared with every device --------------------------------
    @staticmethod
    def _entries(hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [media_store.to_entry(h) for h in hits]

    def library(self) -> Dict[str, Any]:
        return {"playlists": media_store.library()}

    def playlist(self, name: str) -> Dict[str, Any]:
        return {"name": name, "entries": self._entries(media_store.playlist(str(name or "")))}

    def playlist_add(self, name: str, entry: Dict[str, Any]) -> Dict[str, Any]:
        name = str(name or "").strip()
        if not name or not (entry or {}).get("url"):
            return {"error": "A playlist and a song are required."}
        media_store.playlist_add(name, entry)
        HUB.reload_shared()
        return self.library()

    def playlist_remove(self, name: str, url: str) -> Dict[str, Any]:
        media_store.playlist_remove(str(name or ""), str(url or ""))
        HUB.reload_shared()
        return self.playlist(name)

    def playlist_create(self, name: str) -> Dict[str, Any]:
        if not media_store.playlist_create(str(name or "")):
            return {"error": "That name is taken or not allowed."}
        return self.library()

    def playlist_delete(self, name: str) -> Dict[str, Any]:
        media_store.playlist_delete(str(name or ""))
        return self.library()

    # -- AI notes and questions -------------------------------------------
    def info(self, entry: Dict[str, Any], refresh: bool = False) -> Dict[str, Any]:
        from freeda_app.integrations import song_info
        song_info.start_warmer()
        try:
            rec = song_info.get(entry or {}, bool(refresh))
            return song_info.for_ui(rec, rec.get("url") or song_info._url(entry or {}))
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}

    def tags(self) -> Dict[str, Any]:
        """Groups from the saved song notes (genre, mood, artist, label, decade...); see ``song_info.library_tags``."""
        from freeda_app.integrations import song_info
        try:
            return song_info.library_tags()
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc), "tags": [], "songs": {}, "groups": {}, "songsBy": {}, "kinds": []}

    def genre(self, tag: str, exclude: str = "", kind: str = "genre") -> Dict[str, Any]:
        """Saved songs (queue, Liked, playlists) in a group (a genre by default); entries have ``tags`` and ``in``."""
        from freeda_app.integrations import song_info
        try:
            r = song_info.by_facet(str(kind or "genre"), str(tag or ""), str(exclude or ""))
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}
        return {"kind": r["kind"], "tag": r["tag"], "entries": [{**media_store.to_entry(e), "tags": e["tags"], "in": e["in"]}
                                             for e in r["entries"]]}

    def ask(self, question: str, entry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from freeda_app.integrations import song_info
        try:
            out = song_info.ask(str(question or ""), "music", entry)
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc)}
        if out.get("play"):
            out["play"] = media_store.to_entry(out["play"])
        return out


class VideoApi(_CommonApi):
    _kind = "video"

    @staticmethod
    def _fn(kind: str, name: str):
        """The store function for a media kind, e.g. ``_fn('movie', 'queue')``."""
        return getattr(media_store, f"{_media_kind(kind)}_{name}")

    def boot(self) -> Dict[str, Any]:
        pending, HUB._pending_video = HUB._pending_video, ""
        kind = _media_kind("movie" if HUB.movie_mode else "video")
        queue = self._fn(kind, "queue")()
        prefs = dict(HUB.state["video"])
        prefs["liked"] = [h["target"] for h in self._fn(kind, "playlist")("Liked")]
        return {"prefs": prefs, "pending": pending, "kind": kind,
                "mini": bool(HUB.state["mini"].get("video")),
                "movies": bool(HUB.movie_mode), "queue": queue}

    def video_queue(self, kind: str = "video") -> Dict[str, Any]:
        return self._fn(kind, "queue")()

    def video_queue_set(self, items: List[Dict[str, Any]], index: int = 0, kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "queue_set")(items or [], int(index or 0))
        return self._fn(kind, "queue")()

    def video_queue_add(self, items: List[Dict[str, Any]], kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "queue_add")(items or [])
        return self._fn(kind, "queue")()

    def video_queue_remove(self, target: str, kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "queue_remove")(str(target or ""))
        return self._fn(kind, "queue")()

    def video_queue_clear(self, kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "queue_clear")()
        return self._fn(kind, "queue")()

    def video_library(self, kind: str = "video") -> Dict[str, Any]:
        return {"playlists": self._fn(kind, "library")()}

    def video_playlist(self, name: str, kind: str = "video") -> Dict[str, Any]:
        return {"items": self._fn(kind, "playlist")(str(name or ""))}

    def video_playlist_add(self, name: str, item: Dict[str, Any], kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "playlist_add")(str(name or ""), item or {})
        return self.video_playlist(name, kind)

    def video_playlist_remove(self, name: str, target: str, kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "playlist_remove")(str(name or ""), str(target or ""))
        return self.video_playlist(name, kind)

    def video_playlist_create(self, name: str, kind: str = "video") -> Dict[str, Any]:
        if not self._fn(kind, "playlist_create")(str(name or "")):
            return {"error": "That playlist name is blank or already in use."}
        return self.video_library(kind)

    def video_playlist_delete(self, name: str, kind: str = "video") -> Dict[str, Any]:
        self._fn(kind, "playlist_delete")(str(name or ""))
        return self.video_library(kind)

    def save_prefs(self, prefs: Dict[str, Any]) -> None:
        if not isinstance(prefs, dict):
            return
        with HUB._lock:
            for k in ("volume", "autoplay", "loop", "rate"):
                if k in prefs:
                    HUB.state["video"][k] = prefs[k]
            HUB._save()

    def video_toggle_like(self, item: Dict[str, Any], kind: str = "video") -> bool:
        return self._fn(kind, "toggle_like")(item or {})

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

    def search_movies(self, query: str) -> Dict[str, Any]:
        """Catalogue search for the movie player's built-in search box."""
        query = (query or "").strip()
        if not query:
            return {"entries": []}
        try:
            return {"entries": movie_providers.search_titles(query, 18)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _clean_err(exc), "entries": []}

    def related(self, page_url: str, title: str, channel: str) -> Dict[str, Any]:
        # A movie is not followed by a YouTube clip: providers have no "next
        # episode" list here, so leave Up Next empty instead of queueing the
        # first search result for the title.
        if _is_provider_url(page_url or ""):
            return {"entries": []}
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

    def set_fullscreen(self, on: bool) -> bool:
        return HUB.set_fullscreen(bool(on))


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
