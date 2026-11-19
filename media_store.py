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
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

# ``.env`` writes the path with a literal "~", which Path() would treat as a folder under the cwd.
PATH = Path(os.path.expanduser(os.environ.get("FREEDA_MEDIA_STATE") or "~/.pyclaw/freeda_media.json"))
LEGACY_LIBRARY = Path.home() / ".freeda" / "music_library.json"
LIKED = "Liked"

# Keys the desktop player's in-memory copy must never overwrite from stale data.
SHARED_KEYS = ("liked", "playlists", "tracks", "devices")


def _lock_path() -> Path:
    return PATH.with_name(PATH.name + ".lock")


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
    """Yield the stored state; whatever the block leaves in it is saved."""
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
    data.setdefault("video_queue", [])
    data.setdefault("video_index", -1)
    data.setdefault("video_playlists", {})
    data.setdefault("video_liked", [])
    data.setdefault("video_tracks", {})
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


# -- video queue and playlists ---------------------------------------------
def video_queue() -> Dict[str, Any]:
    d = read()
    items = [to_hit(e) for e in d["video_queue"] if e.get("url")]
    index = d.get("video_index", -1)
    return {"items": items, "index": index if isinstance(index, int) else -1}


def video_queue_set(hits: List[Dict[str, Any]], index: int = 0) -> None:
    entries = [to_entry(h) for h in hits if h.get("target") or h.get("url")]
    with locked() as d:
        d["video_queue"] = entries
        d["video_index"] = index if 0 <= index < len(entries) else (0 if entries else -1)
        for entry in entries:
            d.setdefault("video_tracks", {})[entry["url"]] = entry


def video_queue_add(hits: List[Dict[str, Any]]) -> None:
    with locked() as d:
        urls = {e.get("url") for e in d["video_queue"]}
        for hit in hits:
            entry = to_entry(hit)
            if entry["url"]:
                d.setdefault("video_tracks", {})[entry["url"]] = entry
            if entry["url"] and entry["url"] not in urls:
                d["video_queue"].append(entry)
                urls.add(entry["url"])


def video_queue_remove(url: str) -> None:
    with locked() as d:
        items = d["video_queue"]
        at = next((i for i, e in enumerate(items) if e.get("url") == url), -1)
        if at < 0:
            return
        del items[at]
        ix = d.get("video_index", -1)
        if at < ix:
            ix -= 1
        d["video_index"] = min(ix, len(items) - 1) if items else -1


def video_queue_clear() -> None:
    with locked() as d:
        d["video_queue"], d["video_index"] = [], -1


def video_library() -> List[Dict[str, Any]]:
    d = read()
    names = [LIKED] + sorted(n for n in d["video_playlists"] if n != LIKED)
    return [{"name": n, "count": len(d["video_liked"] if n == LIKED else d["video_playlists"].get(n, []))} for n in names]


def video_playlist(name: str) -> List[Dict[str, Any]]:
    d = read()
    urls = d["video_liked"] if name == LIKED else d["video_playlists"].get(name, [])
    return [to_hit({"title": "Saved video", **next((e for e in d["video_queue"] if e.get("url") == u),
                                                        d["video_tracks"].get(u, {"url": u}))}) for u in urls]


def video_playlist_add(name: str, hit: Dict[str, Any]) -> None:
    entry = to_entry(hit)
    if not entry["url"]:
        return
    with locked() as d:
        d.setdefault("video_tracks", {})[entry["url"]] = entry
        bucket = d["video_liked"] if name == LIKED else d["video_playlists"].setdefault(name, [])
        if entry["url"] not in bucket:
            bucket.append(entry["url"])


def video_toggle_like(hit: Dict[str, Any]) -> bool:
    """Toggle a video in the shared Liked playlist and return its new state."""
    entry = to_entry(hit)
    if not entry["url"]:
        return False
    with locked() as d:
        d.setdefault("video_tracks", {})[entry["url"]] = entry
        liked = d["video_liked"]
        if entry["url"] in liked:
            liked.remove(entry["url"])
            return False
        liked.append(entry["url"])
        return True


def video_playlist_remove(name: str, url: str) -> None:
    with locked() as d:
        bucket = d["video_liked"] if name == LIKED else d["video_playlists"].get(name, [])
        if url in bucket:
            bucket.remove(url)


def video_playlist_create(name: str) -> bool:
    name = name.strip()
    if not name or name.lower() == LIKED.lower():
        return False
    with locked() as d:
        if any(n.lower() == name.lower() for n in d["video_playlists"]):
            return False
        d["video_playlists"][name] = []
        return True


def video_playlist_delete(name: str) -> None:
    if name != LIKED:
        with locked() as d:
            d["video_playlists"].pop(name, None)


def toggle_like(url: str) -> bool:
    """Heart a track by url. Returns whether it is liked afterwards."""
    with locked() as d:
        if url in d["liked"]:
            d["liked"].remove(url)
            return False
        d["liked"].append(url)
        return True
