"""The one media store every Freeda face reads and writes.

The desktop music player, the phone app and Freeda's own tools all share
``~/.pyclaw/freeda_media.json``: the play queue, shuffle/repeat, the liked
list, saved playlists and what each device is playing right now. They run in
different processes, so every change is a locked read-modify-write and files
are replaced atomically. Entries use the desktop player's shape
(``id, url, title, artist, album, duration, thumb``); the phone's search hit
shape (``title, subtitle, thumb, target``) converts with :func:`to_entry` and
:func:`to_hit`.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from freeda_app.runtime import provider_urls

# ``.env`` writes the path with a literal "~", which Path() would treat as a folder under the cwd.
PATH = Path(os.path.expanduser(os.environ.get("FREEDA_MEDIA_STATE") or "~/.pyclaw/freeda_media.json"))
LEGACY_LIBRARY = Path.home() / ".freeda" / "music_library.json"
LIKED = "Liked"

# Keys the desktop player's in-memory copy must never overwrite from stale data.
SHARED_KEYS = ("liked", "playlists", "tracks", "devices")

# -- play history (resume) ---------------------------------------------------
# One entry per item, keyed by its stable page URL. ``sec`` is where to pick up
# again, ``updated`` is when it was last played. Live radio has no meaningful
# position, so it is never recorded.
HISTORY_MAX = 500                    # most-recent items kept
HISTORY_TTL = 90 * 24 * 3600         # forget an item this long after its last play
RESUME_MIN = 10.0                    # below this many seconds, treat it as "from the start"
RESUME_TAIL = 5.0                    # within this many seconds of the end, count as finished
LIVE_KINDS = ("radio",)


def _lock_path() -> Path:
    return PATH.with_name(PATH.name + ".lock")


# Per-thread flag so a nested locked() call is reported instead of deadlocking.
_held = threading.local()


def _read_disk() -> Dict[str, Any]:
    try:
        data = json.loads(PATH.read_text())
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _write_disk(data: Dict[str, Any]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(PATH.parent), prefix=PATH.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, PATH)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextmanager
def locked() -> Iterator[Dict[str, Any]]:
    """Yield the stored state; whatever the block leaves in it is saved.

    Not re-entrant: ``flock`` locks are per open descriptor, so a nested
    ``locked()`` in the same thread would block forever. We detect that instead
    of hanging, since it is always a bug in the caller.
    """
    if getattr(_held, "active", False):
        raise RuntimeError("media_store.locked() is not re-entrant: a nested call would deadlock")
    _held.active = True
    try:
        _lock_path().parent.mkdir(parents=True, exist_ok=True)
        with open(_lock_path(), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = _read_disk()
                _migrate(data, consume=True)
                yield data
                _write_disk(data)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    finally:
        _held.active = False


def read() -> Dict[str, Any]:
    data = _read_disk()
    _migrate(data)
    return data


def _migrate(data: Dict[str, Any], consume: bool = False) -> None:
    """Fold the phone-only library file into the shared store, once."""
    data.setdefault("queue", [])
    data.setdefault("liked", [])
    data.setdefault("playlists", {})
    data.setdefault("tracks", {})
    data.setdefault("devices", {})
    data.setdefault("history", {})
    data.setdefault("video_queue", [])
    data.setdefault("video_index", -1)
    data.setdefault("video_playlists", {})
    data.setdefault("video_liked", [])
    data.setdefault("video_tracks", {})
    _split_movie_media(data)
    data.setdefault("movie_queue", [])
    data.setdefault("movie_index", -1)
    data.setdefault("movie_playlists", {})
    data.setdefault("movie_liked", [])
    if not LEGACY_LIBRARY.exists():
        return
    try:
        old = json.loads(LEGACY_LIBRARY.read_text()).get("playlists", {})
        for name, items in old.items():
            for hit in items:
                if name == LIKED:
                    _like(data, hit)
                else:
                    _add_to_playlist(data, name, hit)
        if consume:  # only once the merged state is about to be saved
            LEGACY_LIBRARY.rename(LEGACY_LIBRARY.with_suffix(".migrated"))
    except (OSError, ValueError, AttributeError):
        pass


def _split_movie_media(data: Dict[str, Any]) -> None:
    """One-time: move movie entries out of the video queue, playlists and likes.

    Movies (streaming-provider pages) and videos (YouTube and friends) used to
    share one bucket. Each kind now has its own queue, playlists and Liked list,
    so any provider-page URL stored among the videos is moved to the movie side.
    Runs once, when ``movie_queue`` first appears in the store.
    """
    if "movie_queue" in data:
        return
    old_queue = data.get("video_queue") or []
    movies = [e for e in old_queue if provider_urls.is_provider_url(str(e.get("url") or ""))]
    videos = [e for e in old_queue if not provider_urls.is_provider_url(str(e.get("url") or ""))]
    data["video_queue"], data["movie_queue"] = videos, movies
    # Keep the "now playing" entry on whichever side it landed.
    index = data.get("video_index", -1)
    current = old_queue[index] if isinstance(index, int) and 0 <= index < len(old_queue) else None
    if current is not None and provider_urls.is_provider_url(str(current.get("url") or "")):
        data["movie_index"], data["video_index"] = movies.index(current), (0 if videos else -1)
    elif current is not None:
        data["video_index"], data["movie_index"] = videos.index(current), (0 if movies else -1)
    else:
        data["video_index"], data["movie_index"] = (0 if videos else -1), (0 if movies else -1)

    movie_playlists: Dict[str, List[str]] = {}
    video_playlists: Dict[str, List[str]] = {}
    for name, urls in (data.get("video_playlists") or {}).items():
        kept = [u for u in urls if not provider_urls.is_provider_url(str(u))]
        moved = [u for u in urls if provider_urls.is_provider_url(str(u))]
        if kept:
            video_playlists[name] = kept
        if moved:
            movie_playlists[name] = moved
    data["video_playlists"], data["movie_playlists"] = video_playlists, movie_playlists

    liked = data.get("video_liked") or []
    data["video_liked"] = [u for u in liked if not provider_urls.is_provider_url(str(u))]
    data["movie_liked"] = [u for u in liked if provider_urls.is_provider_url(str(u))]


# -- shapes -----------------------------------------------------------------
def to_entry(hit: Dict[str, Any]) -> Dict[str, Any]:
    url = str(hit.get("target") or hit.get("url") or "")
    vid = hit.get("id") or (url.rsplit("v=", 1)[-1].split("&")[0] if "v=" in url else "")
    return {"id": str(vid), "url": url, "title": str(hit.get("title") or "Untitled"),
            "artist": str(hit.get("artist") or hit.get("subtitle") or ""),
            "album": str(hit.get("album") or ""), "duration": hit.get("duration") or 0,
            "thumb": str(hit.get("thumb") or "")}


def to_hit(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {"title": entry.get("title") or "Untitled", "subtitle": entry.get("artist") or entry.get("album") or "",
            "thumb": entry.get("thumb") or "", "target": entry.get("url") or "",
            "duration": entry.get("duration") or 0}


def _remember(data: Dict[str, Any], entry: Dict[str, Any]) -> None:
    data["tracks"][entry["url"]] = {k: entry[k] for k in ("id", "title", "artist", "album", "thumb")}


def _known(data: Dict[str, Any], url: str) -> Dict[str, Any]:
    """Best metadata for a url: the queue first, then remembered tracks."""
    for e in data["queue"]:
        if e.get("url") == url:
            return e
    return {**data["tracks"].get(url, {}), "url": url}


def fingerprint(entries: List[Dict[str, Any]]) -> str:
    """What the music window compares to see whether the queue changed under it."""
    return "|".join(str(e.get("url", "")) for e in entries)


# -- queue ------------------------------------------------------------------
def queue() -> Dict[str, Any]:
    d = read()
    items = [to_hit(e) for e in d["queue"] if e.get("url")]
    index = d.get("index", -1)
    return {"items": items, "index": index if isinstance(index, int) else -1,
            "shuffle": bool(d.get("shuffle")), "repeat": d.get("repeat", "off"),
            "devices": d["devices"]}


def set_queue(hits: List[Dict[str, Any]], index: int = 0) -> None:
    entries = [to_entry(h) for h in hits if h.get("target") or h.get("url")]
    with locked() as d:
        d["queue"] = entries
        d["index"] = index if 0 <= index < len(entries) else (0 if entries else -1)
        for e in entries:
            _remember(d, e)


def enqueue(hits: List[Dict[str, Any]], play: bool = False) -> int:
    """Append tracks (skipping ones already queued). Returns the first new/existing index."""
    first = -1
    with locked() as d:
        for h in hits:
            e = to_entry(h)
            if not e["url"]:
                continue
            at = next((i for i, q in enumerate(d["queue"]) if q.get("url") == e["url"]), -1)
            if at < 0:
                d["queue"].append(e)
                at = len(d["queue"]) - 1
            _remember(d, e)
            if first < 0:
                first = at
        if play and first >= 0:
            d["index"] = first
    return first


def queue_remove(url: str) -> bool:
    """Drop a track from the shared queue, keeping the position on the same song where possible."""
    with locked() as d:
        at = next((i for i, q in enumerate(d["queue"]) if q.get("url") == url), -1)
        if at < 0:
            return False
        del d["queue"][at]
        index = d.get("index", -1) if isinstance(d.get("index"), int) else -1
        if at < index:
            index -= 1
        d["index"] = min(index, len(d["queue"]) - 1) if d["queue"] else -1
        return True


def clear_queue() -> None:
    with locked() as d:
        d["queue"], d["index"] = [], -1


def set_prefs(shuffle: Optional[bool] = None, repeat: Optional[str] = None) -> None:
    with locked() as d:
        if shuffle is not None:
            d["shuffle"] = bool(shuffle)
        if repeat in ("off", "all", "one"):
            d["repeat"] = repeat


# -- what each device is playing --------------------------------------------
def set_now(device: str, hit: Optional[Dict[str, Any]], playing: bool = True) -> None:
    with locked() as d:
        if hit and (hit.get("target") or hit.get("url")):
            e = to_entry(hit)
            d["devices"][device] = {"title": e["title"], "artist": e["artist"], "url": e["url"],
                                    "playing": playing, "at": time.time()}
        else:
            d["devices"].pop(device, None)


# -- play history and resume -------------------------------------------------
def _prune_history(d: Dict[str, Any]) -> None:
    """Drop history older than the TTL and keep only the most-recent entries."""
    hist = d.get("history") or {}
    now = time.time()
    for url in [u for u, it in hist.items()
                if now - float(it.get("updated") or 0) > HISTORY_TTL]:
        hist.pop(url, None)
    if len(hist) > HISTORY_MAX:
        keep = sorted(hist.items(), key=lambda kv: float(kv[1].get("updated") or 0),
                      reverse=True)[:HISTORY_MAX]
        d["history"] = dict(keep)


def record_progress(url: str, sec: float = 0.0, duration: float = 0.0, kind: str = "",
                    device: str = "", playing: bool = True, completed: bool = False,
                    title: str = "", artist: str = "", thumb: str = "") -> Dict[str, Any]:
    """Remember where an item was left off, and when.

    Keyed by the stable page ``url`` (the ephemeral stream URL changes on every
    resolve, so it must never be the key). Near the end of a known duration, or
    on an explicit ``completed``, the item is marked finished and reset to the
    start so the next play begins at the top. Live radio is ignored.
    """
    url = str(url or "").strip()
    if not url or str(kind or "").lower() in LIVE_KINDS:
        return {}
    sec = max(0.0, float(sec or 0))
    duration = max(0.0, float(duration or 0))
    done = bool(completed) or (duration > 0 and sec >= duration - RESUME_TAIL)
    if done or sec < RESUME_MIN:
        sec = 0.0
    with locked() as d:
        item = dict(d["history"].get(url) or {})
        if title:
            item["title"] = str(title)
        if artist:
            item["artist"] = str(artist)
        if thumb:
            item["thumb"] = str(thumb)
        item.update({
            "sec": round(sec, 2), "duration": round(duration, 2),
            "kind": str(kind or item.get("kind") or ""),
            "device": str(device or item.get("device") or ""),
            "playing": bool(playing), "completed": done, "updated": time.time(),
        })
        d["history"][url] = item
        _prune_history(d)
    return progress(url)


def progress(url: str) -> Dict[str, Any]:
    """The saved position for one item (empty when it has never been played)."""
    url = str(url or "").strip()
    if not url:
        return {}
    item = (read().get("history") or {}).get(url)
    return dict(item) if item else {}


def history(limit: int = 20, since: float = 0.0, kind: str = "") -> List[Dict[str, Any]]:
    """Recently played items, newest first, with the position each was left at.

    ``since`` drops anything last played before that epoch (0 = no lower bound),
    and ``kind`` keeps one media kind (``music``/``video``/``movie``) so
    listening and watching can be asked about separately. ``kind='video'``
    matches movies too, since both are watching.
    """
    rows = sorted((read().get("history") or {}).items(),
                  key=lambda kv: float(kv[1].get("updated") or 0), reverse=True)
    kind = str(kind or "").lower()
    want = {"video", "movie"} if kind == "video" else ({kind} if kind else set())
    out: List[Dict[str, Any]] = []
    for url, item in rows:
        if since and float(item.get("updated") or 0) < since:
            continue
        if want and str(item.get("kind") or "").lower() not in want:
            continue
        duration = float(item.get("duration") or 0)
        sec = float(item.get("sec") or 0)
        out.append({**item, "url": url,
                    "percent": round(sec / duration * 100, 1) if duration > 0 else 0.0})
        if len(out) >= max(1, int(limit or 20)):
            break
    return out


def describe() -> str:
    """One readable summary of the shared queue and who is playing what."""
    q = queue()
    lines = [f"Shared queue: {len(q['items'])} songs"
             + (f", shuffle {'on' if q['shuffle'] else 'off'}, repeat {q['repeat']}." if q["items"] else ".")]
    if 0 <= q["index"] < len(q["items"]):
        h = q["items"][q["index"]]
        lines.append(f"Desktop player position: {h['title']} — {h['subtitle']}.")
    for dev, n in q["devices"].items():
        lines.append(f"{dev}: {'playing' if n.get('playing') else 'last played'} {n.get('title')} — {n.get('artist')}.")
    nxt = q["items"][max(q["index"], 0) + 1: max(q["index"], 0) + 6]
    if nxt:
        lines.append("Up next: " + "; ".join(h["title"] for h in nxt) + ".")
    return "\n".join(lines)


# -- liked and playlists ------------------------------------------------------
def _like(d: Dict[str, Any], hit: Dict[str, Any]) -> None:
    e = to_entry(hit)
    if e["url"]:
        _remember(d, e)
        if e["url"] not in d["liked"]:
            d["liked"].append(e["url"])


def _add_to_playlist(d: Dict[str, Any], name: str, hit: Dict[str, Any]) -> None:
    e = to_entry(hit)
    if not e["url"]:
        return
    _remember(d, e)
    urls = d["playlists"].setdefault(name, [])
    if e["url"] not in urls:
        urls.append(e["url"])


def library() -> List[Dict[str, Any]]:
    d = read()
    names = [LIKED] + sorted(n for n in d["playlists"] if n != LIKED)
    return [{"name": n, "count": len(d["liked"] if n == LIKED else d["playlists"].get(n, []))} for n in names]


def playlist(name: str) -> List[Dict[str, Any]]:
    d = read()
    urls = d["liked"] if name == LIKED else d["playlists"].get(name, [])
    out = []
    for u in urls:
        e = _known(d, u)
        out.append(to_hit({**e, "title": e.get("title") or "Saved track"}))
    return out


def playlist_add(name: str, hit: Dict[str, Any]) -> None:
    with locked() as d:
        if name == LIKED:
            _like(d, hit)
        else:
            _add_to_playlist(d, name, hit)


def playlist_remove(name: str, url: str) -> None:
    with locked() as d:
        urls = d["liked"] if name == LIKED else d["playlists"].get(name, [])
        if url in urls:
            urls.remove(url)


def playlist_create(name: str) -> bool:
    """Make an empty playlist. False if the name is taken or blank."""
    name = name.strip()
    if not name or name.lower() == LIKED.lower():
        return False
    with locked() as d:
        if any(n.lower() == name.lower() for n in d["playlists"]):
            return False
        d["playlists"][name] = []
        return True


def playlist_delete(name: str) -> None:
    """Delete a playlist; Liked can't be deleted, only emptied song by song."""
    if name == LIKED:
        return
    with locked() as d:
        d["playlists"].pop(name, None)


# -- video and movie media ---------------------------------------------------
# Videos (YouTube links) and movies/series (streaming-provider pages) each get
# their own queue, playlists and Liked list, so a movie no longer mixes into the
# video queue. The metadata pool (``video_tracks``) is shared: a URL's title,
# poster and duration are the same wherever it is referenced.
KINDS = ("video", "movie")
_KIND_KEYS = {
    "video": ("video_queue", "video_index", "video_playlists", "video_liked"),
    "movie": ("movie_queue", "movie_index", "movie_playlists", "movie_liked"),
}


def _keys(kind: str) -> tuple:
    try:
        return _KIND_KEYS[kind]
    except KeyError:
        raise ValueError(f"Unknown media kind {kind!r}; expected one of {KINDS}") from None


def _queue(kind: str) -> Dict[str, Any]:
    qkey, ikey, _, _ = _keys(kind)
    d = read()
    items = [to_hit(e) for e in d[qkey] if e.get("url")]
    index = d.get(ikey, -1)
    return {"items": items, "index": index if isinstance(index, int) else -1}


def _queue_set(kind: str, hits: List[Dict[str, Any]], index: int = 0) -> None:
    qkey, ikey, _, _ = _keys(kind)
    entries = [to_entry(h) for h in hits if h.get("target") or h.get("url")]
    with locked() as d:
        d[qkey] = entries
        d[ikey] = index if 0 <= index < len(entries) else (0 if entries else -1)
        for entry in entries:
            d.setdefault("video_tracks", {})[entry["url"]] = entry


def _queue_add(kind: str, hits: List[Dict[str, Any]]) -> None:
    qkey, _, _, _ = _keys(kind)
    with locked() as d:
        urls = {e.get("url") for e in d[qkey]}
        for hit in hits:
            entry = to_entry(hit)
            if entry["url"]:
                d.setdefault("video_tracks", {})[entry["url"]] = entry
            if entry["url"] and entry["url"] not in urls:
                d[qkey].append(entry)
                urls.add(entry["url"])


def _queue_remove(kind: str, url: str) -> None:
    qkey, ikey, _, _ = _keys(kind)
    with locked() as d:
        items = d[qkey]
        at = next((i for i, e in enumerate(items) if e.get("url") == url), -1)
        if at < 0:
            return
        del items[at]
        ix = d.get(ikey, -1)
        if at < ix:
            ix -= 1
        d[ikey] = min(ix, len(items) - 1) if items else -1


def _queue_clear(kind: str) -> None:
    qkey, ikey, _, _ = _keys(kind)
    with locked() as d:
        d[qkey], d[ikey] = [], -1


def _library(kind: str) -> List[Dict[str, Any]]:
    _, _, pkey, lkey = _keys(kind)
    d = read()
    names = [LIKED] + sorted(n for n in d[pkey] if n != LIKED)
    return [{"name": n, "count": len(d[lkey] if n == LIKED else d[pkey].get(n, []))} for n in names]


def _playlist(kind: str, name: str) -> List[Dict[str, Any]]:
    qkey, _, pkey, lkey = _keys(kind)
    d = read()
    urls = d[lkey] if name == LIKED else d[pkey].get(name, [])
    pool = d.get("video_tracks", {})
    out = []
    for u in urls:
        e = next((e for e in d[qkey] if e.get("url") == u), None) or pool.get(u, {"url": u})
        out.append(to_hit({"title": "Saved", **e}))
    return out


def _playlist_add(kind: str, name: str, hit: Dict[str, Any]) -> None:
    _, _, pkey, lkey = _keys(kind)
    entry = to_entry(hit)
    if not entry["url"]:
        return
    with locked() as d:
        d.setdefault("video_tracks", {})[entry["url"]] = entry
        bucket = d[lkey] if name == LIKED else d[pkey].setdefault(name, [])
        if entry["url"] not in bucket:
            bucket.append(entry["url"])


def _playlist_remove(kind: str, name: str, url: str) -> None:
    _, _, pkey, lkey = _keys(kind)
    with locked() as d:
        bucket = d[lkey] if name == LIKED else d[pkey].get(name, [])
        if url in bucket:
            bucket.remove(url)


def _playlist_create(kind: str, name: str) -> bool:
    _, _, pkey, _ = _keys(kind)
    name = name.strip()
    if not name or name.lower() == LIKED.lower():
        return False
    with locked() as d:
        if any(n.lower() == name.lower() for n in d[pkey]):
            return False
        d[pkey][name] = []
        return True


def _playlist_delete(kind: str, name: str) -> None:
    _, _, pkey, _ = _keys(kind)
    if name == LIKED:
        return
    with locked() as d:
        d[pkey].pop(name, None)


def _toggle_like(kind: str, hit: Dict[str, Any]) -> bool:
    """Toggle a video/movie in its Liked list and return its new state."""
    _, _, _, lkey = _keys(kind)
    entry = to_entry(hit)
    if not entry["url"]:
        return False
    with locked() as d:
        d.setdefault("video_tracks", {})[entry["url"]] = entry
        liked = d[lkey]
        if entry["url"] in liked:
            liked.remove(entry["url"])
            return False
        liked.append(entry["url"])
        return True


# -- video (YouTube and friends) ---------------------------------------------
def video_queue() -> Dict[str, Any]:
    return _queue("video")


def video_queue_set(hits: List[Dict[str, Any]], index: int = 0) -> None:
    _queue_set("video", hits, index)


def video_queue_add(hits: List[Dict[str, Any]]) -> None:
    _queue_add("video", hits)


def video_queue_remove(url: str) -> None:
    _queue_remove("video", url)


def video_queue_clear() -> None:
    _queue_clear("video")


def video_library() -> List[Dict[str, Any]]:
    return _library("video")


def video_playlist(name: str) -> List[Dict[str, Any]]:
    return _playlist("video", name)


def video_playlist_add(name: str, hit: Dict[str, Any]) -> None:
    _playlist_add("video", name, hit)


def video_toggle_like(hit: Dict[str, Any]) -> bool:
    return _toggle_like("video", hit)


def video_playlist_remove(name: str, url: str) -> None:
    _playlist_remove("video", name, url)


def video_playlist_create(name: str) -> bool:
    return _playlist_create("video", name)


def video_playlist_delete(name: str) -> None:
    _playlist_delete("video", name)


# -- movies and series --------------------------------------------------------
def movie_queue() -> Dict[str, Any]:
    return _queue("movie")


def movie_queue_set(hits: List[Dict[str, Any]], index: int = 0) -> None:
    _queue_set("movie", hits, index)


def movie_queue_add(hits: List[Dict[str, Any]]) -> None:
    _queue_add("movie", hits)


def movie_queue_remove(url: str) -> None:
    _queue_remove("movie", url)


def movie_queue_clear() -> None:
    _queue_clear("movie")


def movie_library() -> List[Dict[str, Any]]:
    return _library("movie")


def movie_playlist(name: str) -> List[Dict[str, Any]]:
    return _playlist("movie", name)


def movie_playlist_add(name: str, hit: Dict[str, Any]) -> None:
    _playlist_add("movie", name, hit)


def movie_toggle_like(hit: Dict[str, Any]) -> bool:
    return _toggle_like("movie", hit)


def movie_playlist_remove(name: str, url: str) -> None:
    _playlist_remove("movie", name, url)


def movie_playlist_create(name: str) -> bool:
    return _playlist_create("movie", name)


def movie_playlist_delete(name: str) -> None:
    _playlist_delete("movie", name)


def toggle_like(url: str) -> bool:
    """Heart a track by url. Returns whether it is liked afterwards."""
    with locked() as d:
        if url in d["liked"]:
            d["liked"].remove(url)
            return False
        d["liked"].append(url)
        return True
