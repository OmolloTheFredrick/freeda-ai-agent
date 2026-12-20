"""Streaming-provider page shapes, shared by the store and the players.

``freeda movie`` opens one of these URLs (a Reelix/VidBolt/Vidy movie or tv
page), which the resolver turns into a playable HLS master. The shapes live
here, with no other dependencies, so :mod:`media_store` can tell a movie entry
from a YouTube video without importing the player (which pulls in yt-dlp and a
webview).
"""
from __future__ import annotations

import re

REELIX_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?reelix\.ac/watch/movie/([A-Za-z0-9._-]+)", re.I)
REELIX_TV_RE = re.compile(
    r"^https?://(?:www\.)?reelix\.ac/watch/tv/([A-Za-z0-9._-]+)", re.I)
VIDBOLT_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?vidbolt\.xyz/(?:embed/)?movie/(\d+)", re.I)
VIDBOLT_TV_RE = re.compile(
    r"^https?://(?:www\.)?vidbolt\.xyz/(?:embed/)?tv/(\d+)(?:/(\d+))?(?:/(\d+))?", re.I)
VIDY_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?vidy\.st/movie/(\d+)", re.I)
VIDY_TV_RE = re.compile(
    r"^https?://(?:www\.)?vidy\.st/tv/(\d+)(?:/(\d+))?(?:/(\d+))?", re.I)

PATTERNS = (REELIX_MOVIE_RE, REELIX_TV_RE, VIDBOLT_MOVIE_RE, VIDBOLT_TV_RE,
            VIDY_MOVIE_RE, VIDY_TV_RE)


def is_provider_url(url: str) -> bool:
    """True when ``url`` looks like a streaming-provider movie/tv page."""
    return bool(url) and any(p.match(url) for p in PATTERNS)
