"""Lyrics and research enrichment for song info.

Extracted from ``song_info`` — fetching lyrics, the Exa research pass and the
per-record ensure steps that fold them into a written record. The model chain
and the store are reached back in ``song_info``; the facade re-exports these
names lazily (PEP 562) so neither import order can circularly break.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple

import os
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from freeda_app.integrations.song_info import (
    CLAIM_S,
    LYRICS_ANALYSIS_VERSION,
    LYRICS_RETRY_S,
    RESEARCH_RETRY_S,
    RESEARCH_VERSION,
    _analyze_info,
    _locked,
    _present,
    _read,
    _url,
)

def _mcporter_path() -> Optional[str]:
    """Find the same configured Exa MCP CLI used by Freeda's Exa tools."""
    found = shutil.which("mcporter")
    if found:
        return found
    for candidate in (Path("/opt/homebrew/bin/mcporter"), Path("/usr/local/bin/mcporter"),
                      Path.home() / ".local/bin/mcporter"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


_LYRIC_HOSTS = ("genius.com", "azlyrics.com", "lyrics.com", "musixmatch.com", "songlyrics.com")


def _exa_research(hit: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
    """Search Exa and fetch a few non-lyrics pages as evidence for song facts.

    Exa is optional at runtime: a missing CLI, server or network response leaves
    song-info generation working, but notes will carry no research sources.
    """
    binary = _mcporter_path()
    title = str(hit.get("title") or "").strip()
    artist = str(hit.get("artist") or hit.get("subtitle") or "").strip()
    if not binary or not title or not artist:
        return "", []
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(dict.fromkeys(
        [str(Path(binary).parent), "/opt/homebrew/bin", "/usr/local/bin", *env.get("PATH", "").split(os.pathsep)]
    ))
    query = f'"{title}" "{artist}" song original release date album credits'
    try:
        result = subprocess.run([binary, "call", "exa.web_search_exa", f"query={query}", "numResults=5"],
                                capture_output=True, text=True, timeout=25, check=False, env=env,
                                stdin=subprocess.DEVNULL)
        search = (result.stdout or "").strip()
        if result.returncode or not search:
            return "", []
    except Exception:  # noqa: BLE001 - web research must not break song info
        return "", []

    urls: List[str] = []
    for raw in re.findall(r"https?://[^\s<>\"'`]+", search):
        url = raw.rstrip(".,);]}")
        host = (urlparse(url).hostname or "").lower()
        if not host or any(host == d or host.endswith("." + d) for d in _LYRIC_HOSTS):
            continue
        if url not in urls:
            urls.append(url)
        if len(urls) >= 3:
            break

    pages: List[str] = []
    sources: List[Dict[str, str]] = [
        {"title": (urlparse(url).hostname or url).removeprefix("www."), "url": url} for url in urls
    ]
    for url in urls:
        try:
            fetched = subprocess.run([binary, "call", "exa.web_fetch_exa", f"urls={url}", "maxCharacters=4500"],
                                     capture_output=True, text=True, timeout=20, check=False, env=env,
                                     stdin=subprocess.DEVNULL)
            content = (fetched.stdout or "").strip()
            if fetched.returncode or not content:
                continue
            host = urlparse(url).hostname or url
            pages.append(f"SOURCE: {host}\nURL: {url}\n{content[:4500]}")
        except Exception:  # noqa: BLE001
            continue
    research = "Exa search results:\n" + search[:6000]
    if pages:
        research += "\n\nFetched source pages:\n" + "\n\n---\n\n".join(pages)
    return research[:16000], sources


def _fetch_lyrics(hit: Dict[str, Any], info: Dict[str, Any]) -> Tuple[str, str]:
    """Fetch Genius lyrics only when Genius identifies the requested title and artist."""
    from freeda_app.paths import repo_root
    script = Path(__file__).resolve().parent.parent / "workers" / "lyric_search.py"
    if not script.is_file():
        return "", "unavailable"
    query = {
        "title": info.get("title") or hit.get("title") or "",
        "artist": info.get("artist") or hit.get("artist") or hit.get("subtitle") or "",
        "album": info.get("album") or hit.get("album") or "",
        "year": info.get("year") or "",
    }
    if not query["title"] or not query["artist"]:
        return "", "unavailable"
    try:
        result = subprocess.run(
            [sys.executable, str(script), json.dumps(query, ensure_ascii=False), "--json"],
            cwd=str(script.parent), capture_output=True, text=True, timeout=75, check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            match = json.loads(result.stdout)
            requested_title = _match_key(query["title"], title=True)
            matched_title = _match_key(str(match.get("title") or ""), title=True)
            requested_artist = _match_key(query["artist"])
            matched_artist = _match_key(str(match.get("artist") or ""))
            if not requested_title or requested_title != matched_title:
                return "", "title_mismatch"
            if not requested_artist or requested_artist != matched_artist:
                return "", "artist_mismatch"
            lyrics = str(match.get("lyrics") or "").strip()
            if lyrics:
                return lyrics[:100_000], "found"
        return "", "unavailable"
    except Exception:  # noqa: BLE001
        return "", "unavailable"


def _match_key(value: str, title: bool = False) -> str:
    """Normalize Genius labels while keeping title and performer matching strict."""
    value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    if title:
        value = re.sub(r"\s*[\[(](?:official\s+)?(?:music\s+)?video[\])]|\s*[\[(]lyrics?[\])]|\s*[\[(]cover[\])]?", " ", value)
        value = re.sub(r"\s*[-–—]\s*(?:official\s+)?(?:music\s+)?video\b.*$", " ", value)
    return " ".join(re.findall(r"[a-z0-9]+", value))


def _ensure_lyrics(hit: Dict[str, Any], rec: Dict[str, Any]) -> Dict[str, Any]:
    """Fill older cache records and reanalyze once when lyrics become available."""
    url, now = _url(hit), time.time()
    stored = _read().get(url) or {}
    info = stored.get("info") or rec.get("info") or {}
    lyrics = str(info.get("lyrics") or "").strip()
    # Older cache entries were accepted without checking Genius' matched song.
    # Drop them before retrying, so an incorrect match cannot remain visible.
    if lyrics and not stored.get("lyrics_match"):
        with _locked() as data:
            current = data.get(url) or stored
            current_info = current.get("info")
            if isinstance(current_info, dict):
                current_info.pop("lyrics", None)
            current.pop("lyrics_match", None)
            current["lyrics_checked_at"] = 0
            current["lyrics_status"] = "unverified"
            current["lyrics_analysis_version"] = 0
            current["research_version"] = 0
            current["research_checked_at"] = 0
            data[url] = current
            stored = current
            info = current_info or {}
        lyrics = ""
    if not lyrics and now - stored.get("lyrics_checked_at", 0) >= LYRICS_RETRY_S:
        lyrics, status = _fetch_lyrics(hit, info)
        now = time.time()
        with _locked() as data:
            current = data.get(url) or stored
            current_info = current.get("info")
            if isinstance(current_info, dict):
                if lyrics and not current_info.get("lyrics"):
                    current_info["lyrics"] = lyrics
                elif not lyrics:
                    current_info.pop("lyrics", None)
            if lyrics:
                current["lyrics_match"] = {
                    "title": str(hit.get("title") or ""),
                    "artist": str(hit.get("artist") or hit.get("subtitle") or ""),
                }
            else:
                current.pop("lyrics_match", None)
            current["lyrics_status"] = "found" if lyrics else status
            current["lyrics_checked_at"] = now
            data[url] = current
            stored = current
            info = current_info
    if not lyrics:
        return {**_present(stored, url), "cached": True} if stored.get("info") else rec
    if stored.get("lyrics_analysis_version", 0) >= LYRICS_ANALYSIS_VERSION:
        return {**_present(stored, url), "cached": True}
    if now < stored.get("lyrics_analysis_retry_at", 0):
        return {**_present(stored, url), "cached": True}
    try:
        analyzed, model = _analyze_info(hit, lyrics)
    except Exception:  # noqa: BLE001
        with _locked() as data:
            current = data.get(url) or stored
            current["lyrics_analysis_retry_at"] = time.time() + LYRICS_RETRY_S
            data[url] = current
            stored = current
        return {**_present(stored, url), "cached": True}
    analyzed["lyrics"] = lyrics
    with _locked() as data:
        current = data.get(url) or stored
        current["info"] = analyzed
        current["model"] = model
        current["lyrics_analysis_version"] = LYRICS_ANALYSIS_VERSION
        current.pop("lyrics_analysis_retry_at", None)
        data[url] = current
        stored = current
    return {**_present(stored, url), "cached": True}


def _ensure_researched(hit: Dict[str, Any], rec: Dict[str, Any]) -> Dict[str, Any]:
    """Backfill Exa evidence on older cached notes and reanalyze from sources."""
    url, now = _url(hit), time.time()
    with _locked() as data:
        stored = data.get(url) or {}
        if not stored.get("info"):
            return rec
        if stored.get("research_version", 0) >= RESEARCH_VERSION:
            return {**_present(stored, url), "cached": True}
        if (now - stored.get("research_checked_at", 0) < RESEARCH_RETRY_S
                or now - stored.get("research_claimed", 0) < CLAIM_S):
            return {**_present(stored, url), "cached": True}
        stored["research_claimed"] = now
        data[url] = stored

    def release_claim() -> Dict[str, Any]:
        with _locked() as data:
            current = data.get(url) or stored
            current.pop("research_claimed", None)
            current["research_checked_at"] = time.time()
            data[url] = current
        return current

    research, sources = _exa_research(hit)
    if not research:
        current = release_claim()
        return {**_present(current, url), "cached": True}
    try:
        info, model = _analyze_info(hit, str(stored["info"].get("lyrics") or ""), research)
    except Exception:  # noqa: BLE001 - retain the old notes if source reanalysis fails
        current = release_claim()
        return {**_present(current, url), "cached": True}
    if stored["info"].get("lyrics"):
        info["lyrics"] = stored["info"]["lyrics"]
    with _locked() as data:
        current = data.get(url) or stored
        current.pop("research_claimed", None)
        current.update(info=info, model=model, research_sources=sources,
                       research_version=RESEARCH_VERSION, research_checked_at=time.time())
        data[url] = current
    return {**_present(current, url), "cached": True}

