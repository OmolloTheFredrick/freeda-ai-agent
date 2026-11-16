"""Media for the phone: the Mac resolves a stream, the phone plays it.

Every function returns plain JSON for the bridge's ``media.*`` methods. Resolution
(yt-dlp, provider APIs) is blocking, so the bridge calls these from a thread.
"""
from __future__ import annotations

import importlib.util
import json
import socket
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RADIO_TABLE = ROOT / "freeda-tv" / "radio_local.py"
SEARCH_N = 8
LIBRARY = Path.home() / ".freeda" / "music_library.json"
LIKED = "Liked"
_lib_lock = threading.Lock()


def _lan_ip() -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))  # picks a route; sends nothing
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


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
    import media_player  # heavy import (webview, yt-dlp): keep it lazy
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
        import movie_providers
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
        import movie_providers
        movie_providers.RELAY.expose(_lan_ip())
    res = _hub().res
    page = _first_hit(target)
    if kind == "music":
        data = res.resolve_tv_audio(page)
        return {"kind": "music", "url": data["url"], "hls": bool(data.get("hls")),
                "audio": "", "title": data.get("title") or target,
                "subtitle": data.get("artist") or data.get("album") or "",
                "thumb": data.get("thumb") or ""}
    if kind in ("video", "movie"):
        data = res.resolve_tv_video(page)
        return {"kind": kind, "url": data["url"], "hls": bool(data.get("hls")),
                "audio": data.get("audio") or "",
                "title": data.get("title") or target,
                "subtitle": data.get("channel") or data.get("resolution") or "",
                "thumb": data.get("thumb") or ""}
    raise RuntimeError(f"Unknown media kind {kind!r}.")


def _load_library() -> dict:
    try:
        data = json.loads(LIBRARY.read_text())
        lists = data.get("playlists")
        if isinstance(lists, dict):
            return {"playlists": {str(k): [t for t in v if isinstance(t, dict) and t.get("target")]
                                  for k, v in lists.items() if isinstance(v, list)}}
    except (OSError, ValueError):
        pass
    return {"playlists": {}}


def _save_library(lib: dict) -> None:
    LIBRARY.parent.mkdir(parents=True, exist_ok=True)
    tmp = LIBRARY.with_suffix(".tmp")
    tmp.write_text(json.dumps(lib, indent=1))
    tmp.replace(LIBRARY)


def library() -> dict:
    """Playlist names with counts; "Liked" is always listed first."""
    with _lib_lock:
        lists = _load_library()["playlists"]
    names = [LIKED] + sorted(n for n in lists if n != LIKED)
    return {"playlists": [{"name": n, "count": len(lists.get(n, []))} for n in names]}


def playlist(name: str) -> dict:
    with _lib_lock:
        lists = _load_library()["playlists"]
    return {"name": name, "items": lists.get(name, [])}


def playlist_add(name: str, item: dict) -> dict:
    name = (name or "").strip()
    target = str((item or {}).get("target") or "").strip()
    if not name or not target:
        raise RuntimeError("A playlist name and a track are required.")
    track = {"title": str(item.get("title") or "Untitled"), "subtitle": str(item.get("subtitle") or ""),
             "thumb": str(item.get("thumb") or ""), "target": target}
    with _lib_lock:
        lib = _load_library()
        tracks = lib["playlists"].setdefault(name, [])
        if not any(t["target"] == target for t in tracks):
            tracks.append(track)
        _save_library(lib)
    return playlist(name)


def playlist_remove(name: str, target: str) -> dict:
    with _lib_lock:
        lib = _load_library()
        if name in lib["playlists"]:
            lib["playlists"][name] = [t for t in lib["playlists"][name] if t["target"] != target]
            _save_library(lib)
    return playlist(name)


def playlist_delete(name: str) -> dict:
    if name == LIKED:
        raise RuntimeError("The Liked playlist can't be deleted.")
    with _lib_lock:
        lib = _load_library()
        lib["playlists"].pop(name, None)
        _save_library(lib)
    return library()
