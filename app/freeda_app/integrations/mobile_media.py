"""Media for the phone: the Mac resolves a stream, the phone plays it.

Every function returns plain JSON for the bridge's ``media.*`` methods. Resolution
(yt-dlp, provider APIs) is blocking, so the bridge calls these from a thread.
"""
from __future__ import annotations

import importlib.util
import ipaddress
import re
import socket
import time
import urllib.parse
from pathlib import Path

from freeda_app.integrations import media_store
from freeda_app.integrations import song_info

from freeda_app.paths import repo_root
ROOT = repo_root()
RADIO_TABLE = ROOT / "freeda-tv" / "radio_local.py"
SEARCH_N = 8


def _lan_ip() -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))  # picks a route; sends nothing
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def _relay_base() -> str:
    """Where a movie link should point: a public/tailnet front, else the LAN.

    Off the Mac's own Wi-Fi a bare LAN IP is unreachable, so
    ``FREEDA_RELAY_BASE_URL`` (or ``<home>/relay_base_url``, written by the
    tunnel supervisor) lets a tunnel or a Tailscale host stand in front of the
    relay — the URL handed out is built from it instead of the LAN IP.
    """
    from freeda_app.runtime import relay_config
    return relay_config.public_base() or _lan_ip()


def warm_movie_relay() -> str:
    """Start the movie relay at boot when a public base is configured.

    A pinned port and a persisted secret keep handed-out links valid across a
    restart, but the relay only binds on its first use — so an old link would
    502 until the next movie request. When a tunnel is configured, bring the
    relay up immediately. Returns the base it exposed, or '' when there is none.
    """
    from freeda_app.runtime import relay_config
    base = relay_config.public_base()
    if not base:
        return ""
    from freeda_app.surfaces import movie_providers
    movie_providers.RELAY.expose(base)
    movie_providers.RELAY.start()
    return movie_providers.RELAY._external_base(movie_providers.RELAY._port)


def _radio_table():
    spec = importlib.util.spec_from_file_location("freeda_radio_local", RADIO_TABLE)
    if spec is None or spec.loader is None:
        raise RuntimeError("Radio station table not found.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def radio_stations() -> dict:
    table = _radio_table()
    return {
        "default": table.DEFAULT_STATION,
        "stations": [{"id": key, "label": table.STATION_LABELS.get(key, key)}
                     for key in table.STREAMS],
    }


def _hub():
    from freeda_app.surfaces import media_player  # heavy import (webview, yt-dlp): keep it lazy
    return media_player.HUB


def _first_hit(query: str) -> str:
    if query.lower().startswith(("http://", "https://")):
        return query
    hits = _hub().res.search(query, 1)
    if not hits:
        raise RuntimeError(f"No results for {query!r}.")
    return hits[0]["url"]


def play_radio(station: str) -> dict:
    table = _radio_table()
    key = (station or table.DEFAULT_STATION).strip().lower()
    if key not in table.STREAMS:
        raise RuntimeError(f"Unknown station {key!r}.")
    return {"kind": "radio", "url": table.STREAMS[key], "hls": False, "audio": "",
            "title": table.STATION_LABELS.get(key, key), "subtitle": "Live radio",
            "thumb": ""}


def search(kind: str, query: str) -> dict:
    """Music/video hits (yt-dlp) or movie/series titles (Reelix)."""
    query = (query or "").strip()
    if not query:
        raise RuntimeError("Tell me what to search for.")
    if kind == "movie":
        from freeda_app.surfaces import movie_providers
        items = movie_providers.search_titles(query, SEARCH_N)
        return {"items": [{
            "title": f"{t['title']} ({t['year']})" if t.get("year") else t["title"],
            "subtitle": "Series" if t.get("type") == "tv" else "Movie",
            "thumb": t.get("poster") or "", "target": t.get("target") or t["watch"],
        } for t in items]}
    hits = _hub().res.search(query, SEARCH_N)
    return {"items": [{
        "title": h.get("title") or "Untitled", "subtitle": h.get("artist") or "",
        "thumb": h.get("thumb") or "", "target": h["url"],
    } for h in hits]}


def play(kind: str, target: str) -> dict:
    """Resolve a search term or URL to a stream the phone can open directly."""
    target = (target or "").strip()
    if not target:
        raise RuntimeError("Nothing to play.")
    if kind == "radio":
        return play_radio(target)
    if kind == "movie":
        from freeda_app.surfaces import movie_providers
        movie_providers.RELAY.expose(_relay_base())
    res = _hub().res
    page = _first_hit(target)
    if kind == "music":
        data = res.resolve_tv_audio(page)
        return {"kind": "music", "url": data["url"], "hls": bool(data.get("hls")),
                "audio": "", "title": data.get("title") or target,
                "subtitle": data.get("artist") or data.get("album") or "",
                "thumb": data.get("thumb") or ""}
    if kind in ("video", "movie"):
        # The phone has its own video player and can switch between separate
        # yt-dlp renditions. Resolve the full format list so quality controls
        # are available for playlist items and one-off plays alike.
        from freeda_app.surfaces import movie_providers
        data = res.resolve_video(page)

        def _fix(u: str) -> str:
            # A cached resolve can carry a relay host from an earlier tunnel URL;
            # repoint /p/ and /w/ URLs at the base in force now.
            return movie_providers.RELAY.rebase(u) if u else u

        return {"kind": kind, "url": _fix(data["url"]), "hls": bool(data.get("hls")),
                "audio": _fix(data.get("audio") or ""),
                "title": data.get("title") or target,
                "subtitle": data.get("channel") or data.get("resolution") or "",
                "thumb": data.get("thumb") or "",
                "shareUrl": data.get("pageUrl") or page,
                "hlsMaster": _fix(data.get("hlsMaster") or ""),
                "qualities": [{"id": str(q.get("id") or ""), "label": q.get("label") or "",
                               "url": _fix(q.get("url") or ""), "audio": q.get("audio") or "",
                               "muxed": bool(q.get("muxed"))}
                              for q in data.get("qualities") or [] if q.get("url")]}
    raise RuntimeError(f"Unknown media kind {kind!r}.")


def _expires_in(url: str) -> float:
    """Seconds until a resolved stream URL stops working, from its own URL.

    yt-dlp/CDN links carry an ``expire`` unix timestamp, either as a query value
    or an ``expire/<n>`` path segment; 0 means unknown (radio and most provider
    playlists never expire).
    """
    raw = ""
    try:
        parsed = urllib.parse.urlparse(url)
        raw = urllib.parse.parse_qs(parsed.query).get("expire", [""])[0]
        if not raw.isdigit():
            found = re.search(r"/expire/(\d+)", parsed.path)
            raw = found.group(1) if found else ""
        return max(0.0, float(raw) - time.time()) if raw.isdigit() else 0.0
    except (ValueError, TypeError):
        return 0.0


def _looks_hls(url: str) -> bool:
    """Whether a URL is an HLS playlist (a browser can't always play one)."""
    u = (url or "").lower()
    return ".m3u8" in u or "/manifest/" in u or "hls_playlist" in u


def _is_lan(url: str) -> bool:
    """Whether a URL points at this Mac on the LAN (the movie relay).

    Such a link only opens for a device on the same network, while Freeda runs.
    """
    host = urllib.parse.urlparse(url or "").hostname or ""
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False  # a public hostname (yt-dlp/CDN/station), never the relay
    return ip.is_private or ip.is_loopback


def _browser_link(kind: str, page: str, item: dict) -> tuple[str, bool]:
    """The URL best opened straight in a browser, and whether it is a web page.

    A provider movie is HLS whose audio sits in a separate rendition, and
    Firefox/Chrome cannot play HLS at all, so hand back the relay's watch page
    for the provider *master* (which carries the audio): it plays picture and
    sound in any browser. Otherwise, for video a video-only rendition would play
    silent, so prefer a *muxed* stream — the highest at or below 720p, else the
    highest there is — resolving the TV's single muxed stream when the list has
    none; fall back to the resolved ``url``.
    """
    master = str(item.get("hlsMaster") or "")
    if kind in ("video", "movie") and "/p/" in master:
        try:
            from freeda_app.surfaces import movie_providers
            return movie_providers.RELAY.page_for(master), True
        except Exception:  # noqa: BLE001 - fall back to the raw stream
            pass
    quals = [q for q in item.get("qualities") or [] if q.get("url")]
    muxed = [q for q in quals if q.get("muxed")]
    if muxed:
        under = [q for q in muxed if int(q.get("height") or 0) <= 720]
        return max(under or muxed, key=lambda q: int(q.get("height") or 0))["url"], False
    if kind in ("video", "movie") and page:
        try:
            data = _hub().res.resolve_tv_video(page)
            if data.get("url"):
                return data["url"], False
        except Exception:  # noqa: BLE001 - fall back to the resolved stream
            pass
    return item.get("url") or (quals[0]["url"] if quals else ""), False


def link(kind: str, query: str, limit: int = 1) -> dict:
    """Resolve a title to the playable link(s) a player would be handed.

    Read-only: nothing is queued, played or recorded. Each item carries the
    ``playable`` URL (browser-friendly: a muxed stream for video), the stable
    page ``target``, the resolved ``url``/``hls``/``audio`` and the ``qualities``
    list; ``expires`` is the seconds left on the link when the CDN says so.
    ``limit`` bounds how many search hits are resolved (for "other options").
    """
    kind = (kind or "music").strip().lower()
    query = (query or "").strip()
    if not query:
        raise RuntimeError("Tell me what to look up.")
    if kind == "radio":
        station = play_radio(query)
        station["target"] = query
        station["playable"] = station.get("url") or ""
        station["playable_hls"] = _looks_hls(station["playable"])
        station["expires"] = _expires_in(station["playable"])
        return {"kind": "radio", "query": query, "items": [station]}
    if kind not in ("music", "video", "movie"):
        raise RuntimeError(f"Unknown media kind {kind!r}.")
    hits = search(kind, query)["items"][:max(1, int(limit or 1))]
    items = []
    for h in hits:
        base = {"title": h.get("title") or "Untitled", "subtitle": h.get("subtitle") or "",
                "thumb": h.get("thumb") or "", "target": h["target"]}
        try:
            item = {**base, **play(kind, h["target"])}
        except Exception as exc:  # noqa: BLE001 - one dead hit must not sink the rest
            items.append({**base, "error": f"{type(exc).__name__}: {exc}"})
            continue
        item["target"] = h["target"]
        item["page"] = item.get("shareUrl") or h["target"]
        item["playable"], item["browser_page"] = _browser_link(kind, item["page"], item)
        item["playable_hls"] = _looks_hls(item["playable"])
        item["lan_only"] = _is_lan(item["playable"])
        item["expires"] = _expires_in(item["playable"] or item.get("url") or "")
        items.append(item)
    return {"kind": kind, "query": query, "items": items}


# The library and the queue live in ``media_store``, shared with the desktop player.
def library() -> dict:
    """Playlist names with counts; "Liked" is always listed first."""
    return {"playlists": media_store.library()}


def playlist(name: str) -> dict:
    return {"name": name, "items": media_store.playlist(name)}


def playlist_add(name: str, item: dict) -> dict:
    name = (name or "").strip()
    if not name or not str((item or {}).get("target") or "").strip():
        raise RuntimeError("A playlist name and a track are required.")
    media_store.playlist_add(name, item)
    return playlist(name)


def playlist_remove(name: str, target: str) -> dict:
    media_store.playlist_remove(name, target)
    return playlist(name)


def playlist_create(name: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise RuntimeError("Give the playlist a name.")
    if not media_store.playlist_create(name):
        raise RuntimeError(f"There's already a playlist called {name!r}.")
    return library()


def playlist_delete(name: str) -> dict:
    if name == media_store.LIKED:
        raise RuntimeError("The Liked playlist can't be deleted.")
    media_store.playlist_delete(name)
    return library()


def queue() -> dict:
    """The queue shared with the desktop player, and what each device is playing."""
    return media_store.queue()


def queue_set(items: list, index: int = 0) -> dict:
    media_store.set_queue(items or [], int(index or 0))
    return queue()


def queue_add(items: list) -> dict:
    media_store.enqueue(items or [])
    song_info.nudge()
    return queue()


def queue_remove(target: str) -> dict:
    media_store.queue_remove(str(target or ""))
    return queue()


def queue_clear() -> dict:
    media_store.clear_queue()
    return queue()


def _kind(kind: str) -> str:
    """Normalise a media kind; videos and movies keep separate media stores."""
    k = str(kind or "video").lower()
    if k not in ("video", "movie"):
        raise RuntimeError(f"Unknown media kind {kind!r}.")
    return k


def _fn(kind: str, name: str):
    """The store function for a media kind, e.g. ``_fn('movie', 'queue')``."""
    return getattr(media_store, f"{_kind(kind)}_{name}")


def video_queue(kind: str = "video") -> dict:
    return _fn(kind, "queue")()


def video_queue_set(items: list, index: int = 0, kind: str = "video") -> dict:
    _fn(kind, "queue_set")(items or [], int(index or 0))
    return video_queue(kind)


def video_queue_add(items: list, kind: str = "video") -> dict:
    _fn(kind, "queue_add")(items or [])
    return video_queue(kind)


def video_queue_remove(target: str, kind: str = "video") -> dict:
    _fn(kind, "queue_remove")(str(target or ""))
    return video_queue(kind)


def video_queue_clear(kind: str = "video") -> dict:
    _fn(kind, "queue_clear")()
    return video_queue(kind)


def video_toggle_like(item: dict, kind: str = "video") -> dict:
    return {"liked": _fn(kind, "toggle_like")(item or {})}


def toggle_like(item: dict) -> dict:
    hit = item or {}
    target = str(hit.get("target") or hit.get("url") or "")
    if not target:
        raise RuntimeError("No track given.")
    return {"liked": media_store.toggle_like(target)}


def video_library(kind: str = "video") -> dict:
    return {"playlists": _fn(kind, "library")()}


def video_playlist(name: str, kind: str = "video") -> dict:
    return {"name": name, "items": _fn(kind, "playlist")(name)}


def video_playlist_add(name: str, item: dict, kind: str = "video") -> dict:
    _fn(kind, "playlist_add")(name, item or {})
    return video_playlist(name, kind)


def video_playlist_remove(name: str, target: str, kind: str = "video") -> dict:
    _fn(kind, "playlist_remove")(name, target)
    return video_playlist(name, kind)


def video_playlist_create(name: str, kind: str = "video") -> dict:
    if not _fn(kind, "playlist_create")(name or ""):
        raise RuntimeError("Give the playlist a unique name.")
    return video_library(kind)


def video_playlist_delete(name: str, kind: str = "video") -> dict:
    _fn(kind, "playlist_delete")(name or "")
    return video_library(kind)


def info(item: dict, refresh: bool = False) -> dict:
    """AI notes on a song (cached; generated on first ask)."""
    rec = song_info.get(item or {}, bool(refresh))
    return song_info.for_ui(rec, song_info._url(item or {}))


def info_cached(items: list) -> dict:
    """Which of these tracks already have notes, without calling a model."""
    return {"ready": [str(i.get("target") or i.get("url") or "") for i in items or [] if song_info.cached(i)]}


def tags() -> dict:
    """Groups across the library (genre, mood, artist, label, decade...): see ``song_info.library_tags``."""
    return song_info.library_tags()


def genre(tag: str, exclude: str = "", kind: str = "genre") -> dict:
    """Library songs in a group (a genre by default), as phone hits with their ``tags`` and where they live (``in``)."""
    r = song_info.by_facet(kind or "genre", tag, exclude)
    return {"kind": r["kind"], "tag": r["tag"], "items": [{**media_store.to_hit(e), "tags": e["tags"], "in": e["in"]} for e in r["entries"]]}


def ask(question: str, kind: str = "music", item: dict | None = None, station: str = "") -> dict:
    return song_info.ask(question, kind if kind == "radio" else "music", item, station)


def now_playing(item: dict | None, playing: bool = True, device: str = "phone") -> dict:
    media_store.set_now(device or "phone", item, playing)
    return {"ok": True}


def report_progress(item: dict | None, sec: float = 0.0, duration: float = 0.0, kind: str = "",
                    playing: bool = True, completed: bool = False, device: str = "phone") -> dict:
    """Remember where a phone or TV left off (mirrors the desktop players' progress()).

    Keyed by the hit's page URL (``target``), never the ephemeral stream URL, so a
    later play of the same item can resume. Live radio is skipped inside the store.
    """
    hit = item or {}
    entry = media_store.to_entry(hit)
    if not entry["url"]:
        return {}
    return media_store.record_progress(
        entry["url"], sec, duration, str(kind or hit.get("kind") or ""),
        device=device or "phone", playing=playing, completed=completed,
        title=str(hit.get("title") or ""), artist=str(hit.get("artist") or hit.get("subtitle") or ""),
        thumb=str(hit.get("thumb") or ""))


def resume(target: str) -> dict:
    """Where an item was left off, so a phone or TV can seek there on open."""
    return media_store.progress(str(target or ""))
