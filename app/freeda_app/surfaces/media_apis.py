"""The window API objects for the media surfaces.

Extracted wholesale from ``media_player`` — the pywebview js-api classes the
pages call into. The shared _mp().HUB singleton, helpers and constants resolve
lazily through ``_mp()`` so patching on the facade keeps working.
"""
from __future__ import annotations

import re
import threading
import time
import urllib.parse
import webbrowser

import webview

from freeda_app.integrations import media_store
from freeda_app.surfaces import movie_providers
from typing import Any, Dict, List, Optional


def _mp():
    import sys
    return sys.modules.get("freeda_app.surfaces.media_player") or sys.modules.get("media_player") or __import__("freeda_app.surfaces.media_player", fromlist=["x"])

class _CommonApi:
    _kind = ""

    def _win(self) -> Optional[webview.Window]:
        return _mp().HUB.music if self._kind == "music" else _mp().HUB.video

    def minimize(self) -> None:
        win = self._win()
        if win is not None:
            try:
                win.minimize()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        _mp().HUB.close_window(self._kind)

    def notify_playing(self, on: bool = True) -> None:
        _mp().HUB.notify_playing(self._kind, bool(on))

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
        return _mp().HUB.set_mini(self._kind, bool(on))

    def copy(self, text: str) -> bool:
        return _mp()._copy_text(str(text or ""))

    def open_external(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)


class DockApi:
    def toggle(self, kind: str) -> None:
        if kind in ("music", "video"):
            _mp().HUB.toggle_mini(kind)


class MusicApi(_CommonApi):
    _kind = "music"

    def boot(self) -> Dict[str, Any]:
        from freeda_app.integrations import song_info
        song_info.start_warmer()  # song notes for the shared queue, made in the background
        _mp().HUB.reload_shared()
        disk = media_store.read()
        s = _mp().HUB.state
        autoplay, _mp().HUB._autoplay_music = _mp().HUB._autoplay_music, False
        state = {k: s[k] for k in ("volume", "shuffle", "repeat", "liked")}
        state.update(queue=disk["queue"], index=disk.get("index", -1))
        return {"autoplay": autoplay, "mini": bool(_mp().HUB.state["mini"].get("music")), "state": state}

    def sync(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Save this window's queue unless another device changed it first.

        ``base`` is the queue the window last saw; if the stored queue has moved
        on from it, the window must adopt that one instead (see ``poll``).
        """
        if not isinstance(data, dict):
            return {}
        with _mp().HUB._lock:
            for k in ("volume", "shuffle", "repeat"):
                if k in data:
                    _mp().HUB.state[k] = data[k]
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
                                                      "playing": bool(_mp().HUB._playing.get(self._kind)), "at": time.time()}
            _mp().HUB._save()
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
            return _mp().HUB.res.resolve_audio(url, bool(fresh))
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def search(self, query: str) -> Dict[str, Any]:
        try:
            return {"entries": _mp().HUB.res.search((query or "").strip(), _mp().SEARCH_N)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def add(self, url: str) -> Dict[str, Any]:
        try:
            entries = _mp().HUB.res.expand((url or "").strip())
            return {"entries": entries} if entries else {"error": "Nothing playable was found at that link."}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def like(self, url: str) -> bool:
        on = media_store.toggle_like(url)
        _mp().HUB.reload_shared()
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
        _mp().HUB.reload_shared()
        return self.library()

    def playlist_remove(self, name: str, url: str) -> Dict[str, Any]:
        media_store.playlist_remove(str(name or ""), str(url or ""))
        _mp().HUB.reload_shared()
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
            return {"error": _mp()._clean_err(exc)}

    def tags(self) -> Dict[str, Any]:
        """Groups from the saved song notes (genre, mood, artist, label, decade...); see ``song_info.library_tags``."""
        from freeda_app.integrations import song_info
        try:
            return song_info.library_tags()
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc), "tags": [], "songs": {}, "groups": {}, "songsBy": {}, "kinds": []}

    def genre(self, tag: str, exclude: str = "", kind: str = "genre") -> Dict[str, Any]:
        """Saved songs (queue, Liked, playlists) in a group (a genre by default); entries have ``tags`` and ``in``."""
        from freeda_app.integrations import song_info
        try:
            r = song_info.by_facet(str(kind or "genre"), str(tag or ""), str(exclude or ""))
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}
        return {"kind": r["kind"], "tag": r["tag"], "entries": [{**media_store.to_entry(e), "tags": e["tags"], "in": e["in"]}
                                             for e in r["entries"]]}

    def ask(self, question: str, entry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from freeda_app.integrations import song_info
        try:
            out = song_info.ask(str(question or ""), "music", entry)
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}
        if out.get("play"):
            out["play"] = media_store.to_entry(out["play"])
        return out


class VideoApi(_CommonApi):
    _kind = "video"

    @staticmethod
    def _fn(kind: str, name: str):
        """The store function for a media kind, e.g. ``_fn('movie', 'queue')``."""
        return getattr(media_store, f"{_mp()._media_kind(kind)}_{name}")

    def boot(self) -> Dict[str, Any]:
        pending, _mp().HUB._pending_video = _mp().HUB._pending_video, ""
        kind = _mp()._media_kind("movie" if _mp().HUB.movie_mode else "video")
        queue = self._fn(kind, "queue")()
        prefs = dict(_mp().HUB.state["video"])
        prefs["liked"] = [h["target"] for h in self._fn(kind, "playlist")("Liked")]
        return {"prefs": prefs, "pending": pending, "kind": kind,
                "mini": bool(_mp().HUB.state["mini"].get("video")),
                "movies": bool(_mp().HUB.movie_mode), "queue": queue}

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
        with _mp().HUB._lock:
            for k in ("volume", "autoplay", "loop", "rate"):
                if k in prefs:
                    _mp().HUB.state["video"][k] = prefs[k]
            _mp().HUB._save()

    def video_toggle_like(self, item: Dict[str, Any], kind: str = "video") -> bool:
        return self._fn(kind, "toggle_like")(item or {})

    def load(self, text: str) -> Dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"error": "Enter a video link or a search."}
        upnext: Optional[List[Dict[str, Any]]] = None
        try:
            if not _mp()._is_url(text):
                results = _mp().HUB.res.search(text, _mp().SEARCH_N)
                if not results:
                    return {"error": f"No results for “{text}”."}
                target, upnext = results[0]["url"], results[1:]
            elif _mp()._is_playlist(text):
                entries = _mp().HUB.res.expand(text)
                if not entries:
                    return {"error": "That playlist is empty."}
                target, upnext = entries[0]["url"], entries[1:]
            else:
                target = text
            return {"video": _mp().HUB.res.resolve_video(target), "upnext": upnext}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def refresh(self, page_url: str) -> Dict[str, Any]:
        """Re-resolve after a stream URL expired."""
        try:
            return {"video": _mp().HUB.res.resolve_video(page_url, fresh=True)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def search_movies(self, query: str) -> Dict[str, Any]:
        """Catalogue search for the movie player's built-in search box."""
        query = (query or "").strip()
        if not query:
            return {"entries": []}
        try:
            return {"entries": movie_providers.search_titles(query, 18)}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc), "entries": []}

    def related(self, page_url: str, title: str, channel: str) -> Dict[str, Any]:
        # A movie is not followed by a YouTube clip: providers have no "next
        # episode" list here, so leave Up Next empty instead of queueing the
        # first search result for the title.
        if _mp()._is_provider_url(page_url or ""):
            return {"entries": []}
        try:
            return {"entries": _mp().HUB.res.related(title or "", channel or "", page_url or "")}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc), "entries": []}

    def captions(self, url: str) -> Dict[str, Any]:
        if not (isinstance(url, str) and url.startswith("https://")):
            return {"error": "bad url"}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return {"text": resp.read(3_000_000).decode("utf-8", "replace")}
        except Exception as exc:  # noqa: BLE001
            return {"error": _mp()._clean_err(exc)}

    def set_max(self, on: bool) -> bool:
        return _mp().HUB.set_max(bool(on))

    def set_fullscreen(self, on: bool) -> bool:
        return _mp().HUB.set_fullscreen(bool(on))

