"""Video and movie/series accessors for the shared media store.

Thin kind-specialised wrappers over the generic queue/playlist helpers in
:mod:`freeda_app.integrations.media_store`; re-exported there so consumers keep
using ``media_store.video_queue()`` and friends unchanged.
"""
from __future__ import annotations

from typing import Any, Dict, List

from freeda_app.integrations.media_store import (
    _library,
    _playlist,
    _playlist_add,
    _playlist_create,
    _playlist_delete,
    _playlist_remove,
    _queue,
    _queue_add,
    _queue_clear,
    _queue_remove,
    _queue_set,
    _toggle_like,
)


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

