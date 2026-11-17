#!/usr/bin/env python3
"""
Flexible song search with lyricsgenius
======================================
Usage:
    python lyric_search.py '{"title": "To You", "artist": "Andy Shauf"}'
    python lyric_search.py '{"title": "To You", "artist": "Andy Shauf"}' --raw
    python lyric_search.py '{"title": "To You", "artist": "Andy Shauf"}' --json

Requires:
    pip install lyricsgenius python-dotenv
"""

import os
import sys
import json
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from lyricsgenius import Genius

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
load_dotenv(Path(__file__).with_name(".env"))

TOKEN = (
    os.environ.get("GENIUS_ACCESS_TOKEN")
    or os.environ.get("GENIUS_LYRIC_SEARCH_TOKEN")
)

if not TOKEN:
    print("ERROR: No Genius access token found.")
    print("Add GENIUS_LYRIC_SEARCH_TOKEN to .env, or export:")
    print('  export GENIUS_ACCESS_TOKEN="your_token_here"')
    print("Get a free token at: https://genius.com/api-clients")
    sys.exit(1)

genius = Genius(TOKEN)
genius.remove_section_headers = True
genius.skip_non_songs = True
genius.excluded_terms = ["(Remix)", "(Live)"]
genius.verbose = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _get(obj: Any, *keys, default=None):
    for key in keys:
        if obj is None:
            return default
        if isinstance(obj, dict):
            obj = obj.get(key, default)
        else:
            obj = getattr(obj, key, default)
    return obj


def song_to_dict(song) -> dict:
    if song is None:
        return {}
    return {
        "title": getattr(song, "title", None),
        "artist": getattr(song, "artist", None),
        "album": _get(song, "album", "name") or _get(song, "album"),
        "url": getattr(song, "url", None),
        "lyrics": getattr(song, "lyrics", None),
        "id": getattr(song, "id", None),
        "full_title": getattr(song, "full_title", None),
    }


def print_song(song, show_lyrics: bool = True):
    if not song:
        print("  (no song)")
        return
    d = song_to_dict(song)
    print(f"  Title  : {d.get('title')}")
    print(f"  Artist : {d.get('artist')}")
    if d.get("album"):
        print(f"  Album  : {d.get('album')}")
    print(f"  URL    : {d.get('url')}")
    if show_lyrics and d.get("lyrics"):
        print("-" * 40)
        print(d["lyrics"])
    print()


# ---------------------------------------------------------------------------
# Flexible search
# ---------------------------------------------------------------------------
def search_song_flexible(criteria: dict, max_candidates: int = 5) -> list:
    title = (
        criteria.get("title")
        or criteria.get("song")
        or criteria.get("name")
    )
    artist = (
        criteria.get("artist")
        or criteria.get("primary_artist")
    )
    album = criteria.get("album")
    year = criteria.get("year") or criteria.get("release_year")
    max_songs = int(criteria.get("max_songs", max_candidates))

    candidates = []

    # 1. Direct title + artist
    if title and artist:
        if not criteria.get("_raw"):
            print(f"→ Searching song: \"{title}\" by {artist}")
        song = genius.search_song(title, artist)
        if song:
            candidates.append(song)

    # 2. Title only
    elif title:
        if not criteria.get("_raw"):
            print(f"→ Searching song by title only: \"{title}\"")
        song = genius.search_song(title)
        if song:
            candidates.append(song)

    # 3. Artist search + filter
    if artist and not candidates:
        if not criteria.get("_raw"):
            print(f"→ Searching artist: {artist} (max {max_songs} songs)")
        art = genius.search_artist(artist, max_songs=max_songs, sort="title")
        if art and art.songs:
            for s in art.songs:
                if title and title.lower() not in (s.title or "").lower():
                    continue
                candidates.append(s)

    # 4. Album search
    if album and artist and not candidates:
        if not criteria.get("_raw"):
            print(f"→ Searching album: \"{album}\" by {artist}")
        alb = genius.search_album(album, artist)
        if alb and getattr(alb, "tracks", None):
            for track in alb.tracks:
                song_obj = getattr(track, "song", track)
                if song_obj:
                    candidates.append(song_obj)

    # Light year filter
    if year and candidates:
        filtered = []
        for s in candidates:
            text = " ".join(filter(None, [
                getattr(s, "full_title", ""),
                str(_get(s, "album")),
                str(getattr(s, "title", "")),
            ]))
            if str(year) in text:
                filtered.append(s)
        if filtered:
            candidates = filtered

    # Deduplicate
    seen = set()
    unique = []
    for s in candidates:
        sid = getattr(s, "id", None) or id(s)
        if sid not in seen:
            seen.add(sid)
            unique.append(s)

    return unique[:max_songs]


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
def main():
    args = sys.argv[1:]

    if not args:
        print("Usage:")
        print('  python lyric_search.py \'{"title": "To You", "artist": "Andy Shauf"}\'')
        print('  python lyric_search.py \'{"title": "To You", "artist": "Andy Shauf"}\' --raw')
        sys.exit(1)

    raw_mode = "--raw" in args
    json_mode = "--json" in args
    raw_mode = raw_mode or json_mode
    args = [arg for arg in args if arg not in ("--raw", "--json")]

    if not args:
        print("ERROR: Missing JSON query")
        sys.exit(1)

    raw_json = args[0]

    try:
        criteria = json.loads(raw_json)
    except json.JSONDecodeError as e:
        print(f"ERROR: Invalid JSON → {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(criteria, dict):
        print("ERROR: JSON must be an object/dict", file=sys.stderr)
        sys.exit(1)

    # Pass a private flag so search stays quiet in --raw mode
    criteria["_raw"] = raw_mode

    results = search_song_flexible(criteria)

    if raw_mode:
        if results and getattr(results[0], "lyrics", None):
            if json_mode:
                print(json.dumps(song_to_dict(results[0]), ensure_ascii=False))
                return
            print(results[0].lyrics)
        else:
            # Still exit cleanly, but with empty output
            sys.exit(1)
        return

    # Normal (pretty) mode
    print("=" * 60)
    print("FLEXIBLE SONG SEARCH")
    print("=" * 60)
    print("Criteria:")
    # Don't show the internal flag
    display = {k: v for k, v in criteria.items() if not k.startswith("_")}
    print(json.dumps(display, indent=2))
    print()

    if not results:
        print("No matching songs found.")
    else:
        print(f"Found {len(results)} result(s):\n")
        for i, song in enumerate(results, 1):
            print(f"--- Result {i} ---")
            print_song(song, show_lyrics=True)

    print("Done.")


if __name__ == "__main__":
    main()
