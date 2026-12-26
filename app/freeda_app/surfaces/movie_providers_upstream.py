"""Upstream movie-stream resolution: the VidBolt and Vidy providers.

Extracted from ``movie_providers`` — the Vidy payload cipher (a port of the
site's webpack helper), both providers' metadata/source resolution and the
``resolve_movie``/``resolve_title`` fan-out. ``http_get`` is reached lazily
back in ``movie_providers``; that circular pair is safe because the facade
re-exports this module's names lazily (PEP 562).
"""
from __future__ import annotations

import base64
import json
import urllib.parse

VIDBOLT_RESOLVE = "https://vidbolt.xyz/api/resolve?type=movie&id={}"
VIDBOLT_RESOLVE_TV = ("https://vidbolt.xyz/api/resolve?type=tv&id={id}"
                      "&season={season}&episode={episode}")
VIDY_SEED = "https://api.wecollege.net/seed?mediaId={}"
VIDY_SOURCES = "https://api.wecollege.net/{city}/sources"
VIDY_META = ("https://db.wecollege.net/3/movie/{id}"
             "?append_to_response=external_ids&language=en")
VIDY_META_TV = ("https://db.wecollege.net/3/tv/{id}"
                "?append_to_response=external_ids&language=en")
VIDY_CITY = "miami"
VIDY_HEADERS = {"Referer": "https://www.vidy.st/", "Origin": "https://www.vidy.st"}
VIDBOLT_REFERER = "https://vidbolt.xyz/"
VIDBOLT_HEADERS = {"Accept": "application/json", "Referer": VIDBOLT_REFERER}
_M32 = 0xFFFFFFFF

_MAGIC = b"mvm1"

def _get(url: str, **kw):
    """``http_get`` from the facade, imported lazily to keep the pair acyclic
    in both import orders."""
    from freeda_app.surfaces.movie_providers import http_get
    return http_get(url, **kw)


def _playable(candidate):
    """``_select_playable`` from the facade, lazy for the same reason."""
    from freeda_app.surfaces.movie_providers import _select_playable as _sel
    return _sel(candidate)


# ---------------------------------------------------------------------------
# Vidy payload cipher (port of the site's webpack helper)
# ---------------------------------------------------------------------------
def _mix(e: int) -> int:
    e &= _M32
    e ^= e >> 16
    e = (e * 2246822507) & _M32
    e ^= e >> 13
    e = (e * 3266489909) & _M32
    e ^= e >> 16
    return e & _M32


def _rotl(e: int, t: int) -> int:
    e &= _M32
    t &= 31
    if t == 0:
        return e
    return ((e << t) | (e >> (32 - t))) & _M32


def _fnv(s: str) -> int:
    t = 2166136261
    for ch in s:
        t = ((t ^ ord(ch)) * 16777619) & _M32
    return _mix(t)


def _init_state(seed: str, key: str) -> dict:
    slots: list[int | None] = [None] * 61
    kt = int(key) if str(key).isdigit() else 0
    s = _mix(_fnv(seed) ^ _mix(kt ^ 2654435769)) & _M32
    for i in range(8):
        slot = s % 61
        s = _rotl((s + 2654435769) & _M32, 7 + (7 & i))
        slots[slot] = (s ^ _mix(s)) & _M32
        s = _mix(s + slot)
    return {"S": slots, "acc": _mix(2779096485 ^ s) & _M32}


def _next(state: dict, t: int) -> int:
    slots = state["S"]
    n = state["acc"]
    d = n % 61
    r = -1 if slots[d] is not None else 0
    i = (slots[d] or 0) & _M32
    s2 = (i ^ ((2654435769 * (t + 1)) & _M32)) & _M32
    mixed = ((n ^ s2) | (n & s2 & r)) & _M32
    mixed = (_rotl((mixed + n) & _M32, 31 & d)
             ^ _rotl(n, 31 & ((d * 7) & _M32))) & _M32
    n = _mix((mixed + 2654435769) & _M32) & _M32
    slots[d] = n
    state["acc"] = n
    return n


def _keystream(seed: str, length: int, key: str) -> bytes:
    state = _init_state(seed, key)
    out = bytearray(length)
    i = 0
    counter = 0
    while i < length:
        word = _next(state, counter)
        counter += 1
        out[i] = word & 255; i += 1
        if i < length:
            out[i] = (word >> 8) & 255; i += 1
        if i < length:
            out[i] = (word >> 16) & 255; i += 1
        if i < length:
            out[i] = (word >> 24) & 255; i += 1
    return bytes(out)


def _decrypt_payload(payload: str, seed: str, key: str) -> str:
    text = payload.replace("-", "+").replace("_", "/")
    text += "=" * ((4 - len(text) % 4) % 4)
    raw = base64.b64decode(text)
    stream = _keystream(seed, len(raw), key)
    plain = bytes(a ^ b for a, b in zip(raw, stream))
    if plain[:4] != _MAGIC:
        raise RuntimeError("The movie provider returned an unreadable stream.")
    return plain[4:].decode("utf-8")


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------
def _vidbolt_stream(url: str, attempts: int = 3) -> dict:
    """Resolve one VidBolt ``/api/resolve`` URL to a playable source."""
    data = json.loads(_get(url, attempts=attempts, headers=VIDBOLT_HEADERS))
    stream = data.get("stream") or {}
    sources = [s for s in (stream.get("sources") or [])
               if str(s.get("url") or "").strip()]
    hls = [s for s in sources if str(s.get("kind") or "").lower() == "hls"]
    if not hls and not sources:
        raise RuntimeError("VidBolt returned no playable stream.")
    source = (hls or sources)[0]
    return {
        "url": source["url"],
        "server": stream.get("server") or "vidbolt",
        "quality": source.get("quality") or "",
        "kind": source.get("kind") or "",
        "referer": VIDBOLT_REFERER,
        "sources": sources,
    }


def vidbolt_resolve(tmdb_id: str, attempts: int = 3) -> dict:
    """Resolve a TMDB movie id through VidBolt."""
    url = VIDBOLT_RESOLVE.format(urllib.parse.quote(str(tmdb_id)))
    return _vidbolt_stream(url, attempts)


def vidbolt_resolve_tv(tmdb_id: str, season: int = 1, episode: int = 1,
                       attempts: int = 3) -> dict:
    """Resolve one episode of a TMDB series through VidBolt."""
    url = VIDBOLT_RESOLVE_TV.format(id=urllib.parse.quote(str(tmdb_id)),
                                    season=int(season), episode=int(episode))
    return _vidbolt_stream(url, attempts)


def vidy_metadata(tmdb_id: str, kind: str = "movie") -> dict:
    """Title, release year and IMDb id for a TMDB movie or series."""
    template = VIDY_META_TV if str(kind).lower() == "tv" else VIDY_META
    data = json.loads(_get(template.format(id=urllib.parse.quote(str(tmdb_id))),
                               headers=VIDY_HEADERS))
    external = data.get("external_ids") or {}
    date = data.get("release_date") or data.get("first_air_date") or ""
    year = str(date)[:4]
    return {
        "title": (data.get("title") or data.get("name")
                  or data.get("original_title") or data.get("original_name") or ""),
        "year": int(year) if year.isdigit() else 0,
        "imdb_id": external.get("imdb_id") or data.get("imdb_id") or "",
    }


def vidy_sources(tmdb_id: str, title: str, year: int, imdb_id: str,
                 media_type: str = "movie", season: int = 1,
                 episode: int = 1) -> dict:
    """Resolve a TMDB id through Vidy (seed -> encrypted sources -> decrypt)."""
    seed = json.loads(_get(VIDY_SEED.format(urllib.parse.quote(str(tmdb_id))),
                               headers=VIDY_HEADERS))["seed"]
    params = {
        "title": urllib.parse.quote(urllib.parse.quote(title, safe=""), safe=""),
        "mediaType": media_type,
        "year": year or "",
        "episodeId": int(episode),
        "seasonId": int(season),
        "tmdbId": tmdb_id,
        "imdbId": imdb_id or "",
        "enc": 2,
        "seed": seed,
    }
    url = VIDY_SOURCES.format(city=VIDY_CITY) + "?" + urllib.parse.urlencode(params)
    payload = _get(url, headers=VIDY_HEADERS).decode()
    data = json.loads(_decrypt_payload(payload, seed, str(tmdb_id)))
    sources = [s for s in (data.get("sources") or [])
               if str(s.get("url") or "").strip()]
    master = data.get("playlist") or (sources[0]["url"] if sources else "")
    if not master:
        raise RuntimeError("Vidy returned no playable stream.")
    return {
        "url": master,
        "server": "vidy",
        "quality": (sources[0].get("quality") if sources else "") or "",
        "kind": "hls",
        "referer": "https://www.vidy.st/",
        "sources": sources,
        "subtitles": data.get("subtitles") or [],
        "thumbnail": data.get("thumbnail") or "",
    }


def vidy_resolve(tmdb_id: str, title: str = "", year: int = 0,
                 imdb_id: str = "", media_type: str = "movie",
                 season: int = 1, episode: int = 1) -> dict:
    """Resolve a TMDB id through Vidy, looking up missing metadata first."""
    if not title or not year or not imdb_id:
        try:
            meta = vidy_metadata(tmdb_id, kind=("tv" if media_type == "tv" else "movie"))
            title = title or meta["title"]
            year = year or meta["year"]
            imdb_id = imdb_id or meta["imdb_id"]
        except Exception:  # noqa: BLE001
            # Vidy resolves by tmdbId alone, so a throttled metadata endpoint
            # (it answers 429 often) must not take the whole provider down.
            pass
    return vidy_sources(tmdb_id, title, year, imdb_id,
                        media_type=media_type, season=season, episode=episode)


def resolve_movie(tmdb_id: str, title: str = "", year: int = 0,
                  imdb_id: str = "") -> dict:
    """Resolve a movie, preferring VidBolt and falling back to Vidy.

    VidBolt is faster when it works, but some titles are served from a CDN that
    is unreachable from certain networks, so the stream is probed before it is
    trusted. ``RuntimeError`` when neither provider yields a playable stream.
    """
    errors: list[str] = []
    try:
        candidate = _playable(vidbolt_resolve(tmdb_id))
        if candidate:
            return candidate
        errors.append("VidBolt's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    try:
        candidate = _playable(vidy_resolve(
            tmdb_id, title=title, year=year, imdb_id=imdb_id))
        if candidate:
            return candidate
        errors.append("Vidy's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    raise RuntimeError("; ".join(errors) or "No playable stream was found.")


def resolve_title(tmdb_id: str, kind: str = "movie", season: int = 1,
                  episode: int = 1, title: str = "", year: int = 0,
                  imdb_id: str = "") -> dict:
    """Resolve a movie or a series episode to a playable source.

    Movies prefer VidBolt then Vidy. Series prefer Vidy then VidBolt: VidBolt
    usually serves only HEVC renditions for TV, which WebKit buffers but never
    advances, while Vidy serves H.264. ``RuntimeError`` when neither provider
    yields a playable stream.
    """
    if str(kind).lower() != "tv":
        return resolve_movie(tmdb_id, title=title, year=year, imdb_id=imdb_id)
    errors: list[str] = []
    try:
        candidate = _playable(vidy_resolve(
            tmdb_id, title=title, year=year, imdb_id=imdb_id,
            media_type="tv", season=season, episode=episode))
        if candidate:
            return candidate
        errors.append("Vidy's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    try:
        candidate = _playable(vidbolt_resolve_tv(tmdb_id, season, episode))
        if candidate:
            return candidate
        errors.append("VidBolt's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    raise RuntimeError("; ".join(errors) or "No playable stream was found.")

