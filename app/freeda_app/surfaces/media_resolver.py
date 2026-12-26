"""The yt-dlp resolver for the media surfaces.

Extracted wholesale from ``media_player`` — cached stream resolution, search,
playlist expansion and the format-selection ranking. Module constants and the
small helpers stay in the facade and resolve lazily through ``_mp()``.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from freeda_app.surfaces import movie_providers


def _mp():
    """The media_player facade, lazily — constants and helper functions live
    there and tests patch them on it."""
    import sys
    return sys.modules.get("freeda_app.surfaces.media_player") or sys.modules.get("media_player") or __import__("freeda_app.surfaces.media_player", fromlist=["x"])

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
            if hit and time.monotonic() - hit[0] < _mp().URL_TTL:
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
        raise RuntimeError(_mp()._clean_err(last) if last else "No information was returned.")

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
    # -- streaming providers (delegates: implementations live in media_resolve_http)
    @staticmethod
    def _page_title(page, suffixes=()):
        from freeda_app.surfaces.media_resolve_http import _page_title as impl
        return impl(page, suffixes)

    @staticmethod
    def _page_image(page):
        from freeda_app.surfaces.media_resolve_http import _page_image as impl
        return impl(page)

    def _http_get(self, url, timeout=15.0, attempts=3):
        from freeda_app.surfaces.media_resolve_http import _http_get as impl
        return impl(self, url, timeout, attempts)

    def _url_ok(self, url, attempts=3):
        from freeda_app.surfaces.media_resolve_http import _url_ok as impl
        return impl(self, url, attempts)

    @staticmethod
    def _carry_query(master, formats):
        from freeda_app.surfaces.media_resolve_http import _carry_query as impl
        return impl(master, formats)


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
        detail = f" ({_mp()._clean_err(last)})" if last else ""
        raise RuntimeError(f"Could not find a playable stream for that movie{detail}.")

    def _provider_source(self, url: str) -> Optional[Dict[str, Any]]:
        """Recognise a Reelix/VidBolt/Vidy movie or tv page and resolve its HLS master.

        Returns ``{"url", "title", "thumb", "page_url", "server", "quality",
        "referer"}`` or ``None`` when the URL is not a provider page.
        """
        ref = movie_providers.provider_ref(url)
        if ref is None and not _mp()._is_provider_url(url):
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
    def search(self, query: str, n: int = 0) -> List[Dict[str, Any]]:
        n = n or _mp().SEARCH_N
        info = self._extract(f"ytsearch{n}:{query}", flat=True)
        return [_mp()._entry(e) for e in (info.get("entries") or []) if e and (e.get("id") or e.get("url"))]

    def expand(self, url: str) -> List[Dict[str, Any]]:
        """A link -> queue entries (a playlist gives many, a video gives one)."""
        info = self._extract(url, flat=True)
        if info.get("_type") in ("playlist", "multi_video"):
            return [_mp()._entry(e) for e in (info.get("entries") or []) if e][:200]
        return [_mp()._entry(info)]

    def related(self, title: str, channel: str, exclude: str) -> List[Dict[str, Any]]:
        results = self.search(f"{title[:80]} {channel}".strip(), _mp().SEARCH_N + 2)
        return [r for r in results if r["url"] != exclude][:_mp().SEARCH_N]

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
        meta = _mp()._entry(info)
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
        meta = _mp()._entry(info)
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
        meta = _mp()._entry(info)
        height = int(info.get("height") or 0)
        out = {
            "pageUrl": meta["url"] if _mp()._is_url(meta["url"]) else url,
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
        if _mp()._is_provider_url(url):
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

        meta = _mp()._entry(info)
        if provider:
            meta["title"] = provider.get("title") or meta["title"]
            meta["thumb"] = provider.get("thumb") or meta["thumb"]
            # Keep the provider page so `refresh` can resolve a fresh stream.
            meta["url"] = provider.get("page_url") or meta["url"]
        out = {
            "pageUrl": meta["url"] if _mp()._is_url(meta["url"]) else url,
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
                req = urllib.request.Request(url, headers={"User-Agent": _mp().BROWSER_UA, "Accept": "*/*"})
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

