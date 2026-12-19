"""Movie stream providers used by ``freeda movie`` and the video player.

Standard library only, so the CLI's pipx environment (no yt-dlp) can use it
too. Two providers are supported:

* **VidBolt** — resolves a TMDB id to an HLS master. Newer titles are served
  through a CDN that is blocked in some regions, so callers should probe the
  result before relying on it.
* **Vidy** — resolves a TMDB id to an HLS master through ``wecollege.net``.
  Its ``stream_urls`` payload is encrypted with a small custom cipher; this
  module ports the decryptor so the stream can be resolved without a browser.

Both return ``{"url", "server", "quality", "kind", "sources"}`` where ``url`` is
an HLS master suitable for yt-dlp/the player.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.server
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")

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
# Vidy's API rejects requests that do not look like they came from its own pages.
VIDY_HEADERS = {"Referer": "https://www.vidy.st/", "Origin": "https://www.vidy.st"}
# VidBolt's /api/resolve and its stream CDN (img.rousav.tech) both answer 403
# Forbidden unless a same-site Referer is present, so they must look like a call
# from one of VidBolt's own embed pages. The players re-send this Referer on
# every playlist and segment request.
VIDBOLT_REFERER = "https://vidbolt.xyz/"
VIDBOLT_HEADERS = {"Accept": "application/json", "Referer": VIDBOLT_REFERER}

_M32 = 0xFFFFFFFF
# The payload starts with this 4-byte magic once decrypted.
_MAGIC = b"mvm1"


def http_get(url: str, timeout: float = 20.0, attempts: int = 3,
             headers: dict | None = None) -> bytes:
    """Fetch ``url`` with a browser UA, retrying transient CDN failures."""
    merged = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
    merged.update(headers or {})
    last: BaseException | None = None
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers=merged)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            # A 4xx is a verdict, not a blip: retrying a 403/429 only burns the
            # provider's rate limit and delays the error, so fail straight away.
            if 400 <= exc.code < 500:
                break
            if attempt + 1 < attempts:
                time.sleep(0.4 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt + 1 < attempts:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(str(last) if last else "The provider did not respond.")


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
    data = json.loads(http_get(url, attempts=attempts, headers=VIDBOLT_HEADERS))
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
    data = json.loads(http_get(template.format(id=urllib.parse.quote(str(tmdb_id))),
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
    seed = json.loads(http_get(VIDY_SEED.format(urllib.parse.quote(str(tmdb_id))),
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
    payload = http_get(url, headers=VIDY_HEADERS).decode()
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
        candidate = _select_playable(vidbolt_resolve(tmdb_id))
        if candidate:
            return candidate
        errors.append("VidBolt's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    try:
        candidate = _select_playable(vidy_resolve(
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
        candidate = _select_playable(vidy_resolve(
            tmdb_id, title=title, year=year, imdb_id=imdb_id,
            media_type="tv", season=season, episode=episode))
        if candidate:
            return candidate
        errors.append("Vidy's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    try:
        candidate = _select_playable(vidbolt_resolve_tv(tmdb_id, season, episode))
        if candidate:
            return candidate
        errors.append("VidBolt's stream was not reachable")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    raise RuntimeError("; ".join(errors) or "No playable stream was found.")


def _first_segment_fetchable(playlist: str, timeout: float,
                             headers: dict | None) -> bool:
    """True when ``playlist``'s first media segment answers 2xx."""
    text = http_get(playlist, timeout=timeout, attempts=1,
                    headers=headers).decode("utf-8", "replace")
    segment = ""
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            segment = urllib.parse.urljoin(playlist, line)
            break
    if not segment:
        return False
    req_headers = {"User-Agent": BROWSER_UA, "Accept": "*/*",
                   "Range": "bytes=0-1023"}
    req_headers.update(headers or {})
    req = urllib.request.Request(segment, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return 200 <= resp.status < 300


def probe_hls(url: str, timeout: float = 12.0, referer: str = "") -> bool:
    """True when ``url`` is a master whose first segment is actually fetchable.

    A blocked CDN (e.g. VidBolt's ``vercetti.org``) still serves the master and
    the variant playlists, so the segment request is what proves playability.
    ``referer`` is sent with every request; some CDNs (VidBolt, Vidy) reject
    requests that do not carry their site's referer.

    Some masters (VidBolt) hide a ``tiles`` sprite preview behind the top band,
    even mislabelling it with a 1080p ``RESOLUTION``; it is not playable video
    and can 403 or hang, so every real band is tried before it.
    """
    headers = {"Referer": referer} if referer else None
    try:
        body = http_get(url, timeout=timeout, attempts=1, headers=headers)
        lines = [ln.strip() for ln in body.decode("utf-8", "replace").splitlines()
                 if ln.strip()]
        variants = [urllib.parse.urljoin(url, lines[i + 1])
                    for i, line in enumerate(lines)
                    if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines)]
        if not variants:
            variants = [url]
        # A ``tiles`` sprite preview is never real video; only fall back to it
        # when the master lists nothing else.
        variants = [v for v in variants if "tiles" not in v] or variants
        # A working variant playlist and its first segment arrive in ~1s, so a
        # hung one is rejected quickly instead of burning the full timeout.
        step = min(timeout, 6.0)
        for variant in variants:
            try:
                if _first_segment_fetchable(variant, step, headers):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False
    except Exception:  # noqa: BLE001
        return False


def _select_playable(candidate: dict, timeout: float = 12.0) -> dict | None:
    """Return ``candidate`` pointed at its first stream that actually plays.

    A provider can hand back a master that hangs while the per-quality playlists
    it lists still load (Vidy does this for some titles) — or the reverse. Try
    the master first, then every listed source, and keep whichever serves
    segments. ``None`` when none of them do.
    """
    referer = candidate.get("referer", "")
    urls: list[str] = []
    for url in ([candidate.get("url")]
                + [s.get("url") for s in (candidate.get("sources") or [])]):
        if url and url not in urls:
            urls.append(url)
    for url in urls:
        if probe_hls(url, timeout=timeout, referer=referer):
            return candidate if url == candidate.get("url") else {**candidate, "url": url}
    return None


# ---------------------------------------------------------------------------
# Local playlist relay (for CDNs that need a referer or a per-segment key)
# ---------------------------------------------------------------------------
# Suffixes a relay token URL may carry; the handler strips the matching one
# before decoding. Playlists keep ``.m3u8`` so players parse them as HLS.
_RELAY_SUFFIXES = (".m3u8", ".m4s", ".mp4", ".ts", ".aac", ".vtt", ".key", ".bin")

# A tiny player page for the relay's watch route (``/w/<token>``). Firefox and
# Chrome have no native HLS, so hls.js plays the playlist for them; Safari has
# native HLS and is left to it. ``__SRC__`` becomes the relayed ``/p/`` URL.
_WATCH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Freeda player</title>
<style>html,body{margin:0;height:100%;background:#000}video{width:100%;height:100%}</style>
</head>
<body>
<video id="v" controls autoplay playsinline></video>
<script src="https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js"></script>
<script>
var src = "__SRC__";
var v = document.getElementById("v");
if (v.canPlayType("application/vnd.apple.mpegurl")) {
  v.src = src;
} else if (window.Hls && Hls.isSupported()) {
  var hls = new Hls();
  hls.loadSource(src);
  hls.attachMedia(v);
}
</script>
</body>
</html>
"""


def _relay_suffix(url: str) -> str:
    """The extension to expose for ``url`` through the relay.

    The path is checked first. Some providers hide the playlist behind a wrapper
    whose path has no extension (a ``dash-hls`` bridge puts the real ``.m3u8``
    in its ``?url=`` query), so the whole URL is checked too: players pick their
    extractor from the URI, and a bridged HLS playlist must still end ``.m3u8``.
    """
    low = url.lower()
    path = urllib.parse.urlsplit(low).path
    for ext in _RELAY_SUFFIXES:
        if path.endswith(ext):
            return ext
    for ext in _RELAY_SUFFIXES:
        if ext in low:
            return ext
    return ".bin"


class PlaylistRelay:
    """Serve HLS playlists from localhost, rewriting their child URLs.

    The player's ``<video>`` element loads native HLS, and it cannot add headers
    or carry a query onto the URLs inside a playlist. Two CDNs need that:

    * Vidy rejects playlist requests without a ``vidy.st`` referer.
    * The rousav CDN requires its ``api_key`` on every segment, but the master's
      variant playlists list the segments without it.

    So masters and variants are fetched here and rewritten: playlist children
    are routed back through the relay, and (when ``carry`` is set) segment and
    init URLs get the master's query appended. Media itself is still fetched
    straight from the CDN.
    """

    def __init__(self) -> None:
        self._server: http.server.ThreadingHTTPServer | None = None
        self._port = 0
        self._lock = threading.Lock()
        self._bind = "127.0.0.1"
        self._public = "127.0.0.1"
        # Resolved on first bind (see ``_fixed``) so importing this module reads
        # no Freeda state.
        self._fixed_port: int | None = None
        self._secret: bytes | None = None  # resolved lazily, and persisted

    def _fixed(self) -> int:
        """The port to bind: a pin (env/file) or 0 for ephemeral."""
        if self._fixed_port is None:
            from freeda_app.runtime import relay_config
            self._fixed_port = relay_config.pinned_port()
        return self._fixed_port

    def _key(self) -> bytes:
        """The HMAC key for relay tokens, stable across restarts."""
        if self._secret is None:
            from freeda_app.runtime import relay_config
            self._secret = relay_config.token_secret()
        return self._secret

    def expose(self, public_host: str) -> None:
        """Serve on every interface and hand out ``public_host`` URLs.

        ``public_host`` is either a bare address (a LAN IP: the port is added)
        or a full external base URL (``https://host`` for a tunnel or tailnet
        front: used verbatim, port included only if the caller put one in).

        Tokens are HMAC-signed, so only playlists this process issued can be
        fetched; the relay is not an open proxy.
        """
        with self._lock:
            if self._server is not None and self._bind != "0.0.0.0":
                self._server.shutdown()
                self._server.server_close()
                self._server = None
                self._port = 0
            self._bind = "0.0.0.0"
        self._public = public_host

    def _external_base(self, port: int) -> str:
        """The scheme://host[:port] a client should use to reach the relay.

        A bare host (the LAN default) gets the relay's own port; a full URL
        (``FREEDA_RELAY_BASE_URL``) is used as given, so a tunnel or tailnet
        front that terminates TLS on 443 can drop the port entirely.
        """
        public = (self._public or "").strip().rstrip("/")
        if not public:
            return f"http://127.0.0.1:{port}"
        if "://" in public:
            return public
        return f"http://{public}:{port}"

    def _sign(self, body: str) -> str:
        mac = hmac.new(self._key(), body.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(mac[:12]).decode().rstrip("=")

    def _token(self, url: str, referer: str, carry: str) -> str:
        raw = json.dumps({"u": url, "r": referer, "c": carry}).encode()
        body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        return f"{body}.{self._sign(body)}"

    def _decode(self, token: str) -> tuple[str, str, str]:
        token, _, sig = token.partition(".")
        if not hmac.compare_digest(sig, self._sign(token)):
            raise ValueError("bad token")
        token += "=" * ((4 - len(token) % 4) % 4)
        data = json.loads(base64.urlsafe_b64decode(token))
        return (str(data.get("u") or ""), str(data.get("r") or ""),
                str(data.get("c") or ""))

    @staticmethod
    def _strip_suffix(last: str) -> str:
        """The bare token in a relay URL's last path segment."""
        for ext in _RELAY_SUFFIXES:
            if last.endswith(ext):
                return last[:-len(ext)]
        return last

    @staticmethod
    def _drop_preview_variants(text: str) -> str:
        """Remove sprite/trick-play renditions (e.g. VidBolt's ``tiles.m3u8``).

        A provider master lists its preview track as the highest-bandwidth
        rendition, so a player left to choose shows a grid of thumbnails. Drop
        those ``#EXT-X-STREAM-INF`` blocks before the master is rewritten.
        """
        lines = text.splitlines()
        out: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.strip().startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
                uri = lines[i + 1].strip()
                if uri and not uri.startswith("#") and "tiles" in uri.lower():
                    i += 2
                    continue
            out.append(line)
            i += 1
        return "\n".join(out)

    @staticmethod
    def _with_query(target: str, carry: str) -> str:
        """Append ``carry`` to ``target`` unless it already carries the key."""
        if not carry or "api_key=" in target:
            return target
        parts = urllib.parse.urlsplit(target)
        if not parts.scheme:
            return target
        joiner = "&" if parts.query else ""
        return urllib.parse.urlunsplit(parts._replace(
            query=f"{parts.query}{joiner}{carry}"))

    def _rewrite(self, playlist_url: str, text: str, referer: str,
                 carry: str) -> str:
        text = self._drop_preview_variants(text)

        def relay(target: str) -> str:
            target = urllib.parse.urljoin(playlist_url, target)
            if ".m3u8" in target.lower():
                # A child playlist keeps the carry so its own segments inherit it.
                return self.url_for(target, referer, carry)
            # Segments, init maps and keys are proxied too: the CDN checks the
            # referer on every byte, and the browser cannot add one itself.
            return self.url_for(self._with_query(target, carry), referer)

        out: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                out.append(line)
                continue
            if stripped.startswith("#"):
                # URI="..." attributes (renditions, alternative audio, init map).
                out.append(re.sub(r'(URI=)"([^"]+)"',
                                  lambda m: f'{m.group(1)}"{relay(m.group(2))}"', line))
                continue
            out.append(relay(stripped))
        return "\n".join(out) + "\n"

    def start(self) -> int:
        with self._lock:
            if self._server is not None:
                return self._port
            relay = self

            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args: object) -> None:  # silence stderr
                    return

                def do_GET(self) -> None:  # noqa: N802
                    path = urllib.parse.urlsplit(self.path).path
                    last = path.rsplit("/", 1)[-1]
                    token = relay._strip_suffix(last)
                    if path.startswith("/w/"):
                        # A browser player page for an already-relayed playlist.
                        try:
                            relay._decode(token)
                        except Exception:  # noqa: BLE001
                            self.send_error(404, "unknown stream")
                            return
                        body = _WATCH_HTML.replace("__SRC__", "/p/" + last).encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    try:
                        upstream, referer, carry = relay._decode(token)
                        is_playlist = ".m3u8" in upstream.lower()
                        headers = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
                        if referer:
                            headers["Referer"] = referer
                        # Media segments are fetched by the browser with a Range;
                        # forward it so the CDN still answers 206.
                        wanted = self.headers.get("Range")
                        if wanted and not is_playlist:
                            headers["Range"] = wanted
                        req = urllib.request.Request(upstream, headers=headers)
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            body = resp.read()
                            status = resp.status
                            ctype = resp.headers.get("Content-Type")
                            crange = resp.headers.get("Content-Range")
                        if is_playlist:
                            payload = relay._rewrite(
                                upstream, body.decode("utf-8", "replace"),
                                referer, carry).encode()
                            self.send_response(200)
                            self.send_header("Content-Type",
                                             "application/vnd.apple.mpegurl")
                        else:
                            # Stream the bytes unchanged, but now with the referer
                            # the CDN insists on.
                            payload = body
                            self.send_response(status)
                            self.send_header("Content-Type",
                                             ctype or "application/octet-stream")
                            if crange:
                                self.send_header("Content-Range", crange)
                            self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Content-Length", str(len(payload)))
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        self.wfile.write(payload)
                    except urllib.error.HTTPError as exc:
                        self.send_error(exc.code, "upstream rejected the stream")
                    except Exception:  # noqa: BLE001
                        self.send_error(502, "stream unavailable")

            relay._server = http.server.ThreadingHTTPServer(
                (relay._bind, relay._fixed()), Handler)
            relay._port = relay._server.server_address[1]
            threading.Thread(target=relay._server.serve_forever, daemon=True).start()
            return relay._port

    def url_for(self, playlist_url: str, referer: str = "", carry: str = "",
                suffix: str | None = None) -> str:
        """A relay URL that serves ``playlist_url`` with headers/query."""
        port = self.start()
        token = self._token(playlist_url, referer, carry)
        return (f"{self._external_base(port)}/p/{token}"
                f"{suffix or _relay_suffix(playlist_url)}")

    def page_for(self, playlist_url: str) -> str:
        """A browser watch page for a URL this relay already serves.

        ``playlist_url`` is a ``/p/<token>`` URL (e.g. the relayed provider
        master); the page plays it through hls.js so Firefox and Chrome, which
        have no native HLS, can watch it with sound too.
        """
        parts = urllib.parse.urlsplit(playlist_url)
        last = parts.path.rsplit("/", 1)[-1]
        port = self._port or self.start()
        return f"{self._external_base(port)}/w/{self._strip_suffix(last)}"

    def rebase(self, url: str) -> str:
        """Point a relay ``/p/`` or ``/w/`` URL at the current public base.

        The advertised host can change under a cached payload (a quick-tunnel
        restart), yet the token is host-independent. So a cached relay URL is
        swapped onto the base in force now instead of the dead one it was minted
        with. Non-relay URLs pass through untouched.
        """
        path = urllib.parse.urlsplit(url or "").path
        if not (path.startswith("/p/") or path.startswith("/w/")):
            return url
        return f"{self._external_base(self._port or self.start())}{path}"

    def close(self) -> None:
        with self._lock:
            if self._server is not None:
                self._server.shutdown()
                self._server.server_close()
                self._server = None
                self._port = 0


RELAY = PlaylistRelay()


def local_playlist(url: str, referer: str = "", carry: str = "") -> str:
    """Route a playlist through the local relay when it needs rewriting."""
    if not referer and not carry:
        return url
    return RELAY.url_for(url, referer, carry)


# ---------------------------------------------------------------------------
# Reelix catalogue (movie search + ready-to-open player targets)
# ---------------------------------------------------------------------------
REELIX_SEARCH = "https://reelix.ac/api/search?q={}"
REELIX_WATCH = "https://reelix.ac/watch/movie/{}"
REELIX_WATCH_TV = "https://reelix.ac/watch/tv/{}"
VIDBOLT_EMBED = "https://vidbolt.xyz/embed/movie/{}"
VIDBOLT_EMBED_TV = "https://vidbolt.xyz/embed/tv/{id}/{season}/{episode}"
# Every catalogue kind the player understands. Reelix tags each hit "movie" or
# "tv"; a search returns both, because many titles people ask for are series
# (and the movie namesake may not have a stream at all).
KINDS = ("movie", "tv")

# ``superman 2025`` / ``superman (2025)`` — a title followed by a release year.
_TRAILING_YEAR = re.compile(
    r"^(?P<title>.+?)\s*[\(\[]?(?P<year>(?:19|20)\d{2})[\)\]]?\s*$")
_REELIX_MOVIE = re.compile(
    r"^https?://(?:www\.)?reelix\.ac/watch/movie/([A-Za-z0-9._-]+)", re.I)
_REELIX_TV = re.compile(
    r"^https?://(?:www\.)?reelix\.ac/watch/tv/([A-Za-z0-9._-]+)", re.I)
_VIDBOLT_MOVIE = re.compile(
    r"^https?://(?:www\.)?vidbolt\.xyz/(?:embed/)?movie/(\d+)", re.I)
_VIDBOLT_TV = re.compile(
    r"^https?://(?:www\.)?vidbolt\.xyz/(?:embed/)?tv/(\d+)(?:/(\d+))?(?:/(\d+))?", re.I)
_VIDY_MOVIE = re.compile(
    r"^https?://(?:www\.)?vidy\.st/movie/(\d+)", re.I)
_VIDY_TV = re.compile(
    r"^https?://(?:www\.)?vidy\.st/tv/(\d+)(?:/(\d+))?(?:/(\d+))?", re.I)


def search_titles(query: str, limit: int = 12, kinds: tuple = KINDS) -> list[dict]:
    """Search Reelix's TMDB-backed catalogue for movies and/or series.

    A trailing release year (``superman 2025``) is not understood by Reelix's
    search, so when the literal query finds nothing the year is dropped and the
    title is searched alone; exact-year matches are then ordered first. Every
    result carries ``type`` (``"movie"``/``"tv"``) and a ``target`` URL the
    player can open directly.
    """
    query = (query or "").strip()
    if not query:
        return []
    titles = _reelix_search(query, limit, kinds)
    if not titles:
        match = _TRAILING_YEAR.match(query)
        if match and match.group("title").strip():
            year = match.group("year")
            titles = _reelix_search(match.group("title").strip(), limit, kinds)
            if year and titles:
                titles.sort(key=lambda m: 0 if m.get("year") == year else 1)
    for item in titles:
        item["target"] = movie_target(item)
    return titles


def search_movies(query: str, limit: int = 12) -> list[dict]:
    """Catalogue search restricted to films (kept for callers that want movies)."""
    return search_titles(query, limit, kinds=("movie",))


def _reelix_search(query: str, limit: int, kinds: tuple = KINDS) -> list[dict]:
    """Raw Reelix search for one query string, keeping the requested kinds."""
    url = REELIX_SEARCH.format(urllib.parse.quote(query))
    data = json.loads(http_get(url, headers={"Accept": "application/json"}))
    titles: list[dict] = []
    seen: set[str] = set()
    for item in data.get("titles") or []:
        kind = str(item.get("type") or "").lower()
        if kind not in kinds:
            continue
        slug = str(item.get("slug") or "").strip()
        tmdb_id = item.get("id")
        if not slug or tmdb_id in (None, ""):
            continue
        key = f"{kind}:{tmdb_id}"
        if key in seen:
            continue
        seen.add(key)
        titles.append({
            "id": str(tmdb_id),
            "type": kind,
            "slug": slug,
            "title": item.get("title") or slug,
            "year": str(item.get("year") or ""),
            "rating": item.get("rating"),
            "poster": item.get("poster") or item.get("backdrop") or "",
            "backdrop": item.get("backdrop") or item.get("poster") or "",
            "watch": (REELIX_WATCH_TV if kind == "tv" else REELIX_WATCH).format(slug),
        })
        if len(titles) >= limit:
            break
    return titles


def movie_target(movie: dict) -> str:
    """The provider URL a player opens for a catalogue result.

    The VidBolt embed URL carries the TMDB id, and the title/poster ride along as
    query params so the player does not depend on the movie site's page. Series
    open on the first episode; ``type`` selects the movie or tv embed.
    """
    tmdb_id = str(movie.get("id") or "").strip()
    if not tmdb_id.isdigit():
        return str(movie.get("watch") or movie.get("target") or "")
    label = str(movie.get("title") or "")
    if movie.get("year"):
        label = f"{label} ({movie['year']})"
    params = {"title": label}
    poster = movie.get("backdrop") or movie.get("poster") or ""
    if poster:
        params["poster"] = poster
    if str(movie.get("type") or "movie").lower() == "tv":
        embed = VIDBOLT_EMBED_TV.format(id=tmdb_id, season=1, episode=1)
    else:
        embed = VIDBOLT_EMBED.format(tmdb_id)
    return embed + "?" + urllib.parse.urlencode(params)


def provider_ref(url: str) -> dict | None:
    """Parse a Reelix/VidBolt/Vidy URL into ``{type, id, season, episode}``.

    ``None`` for a URL that is not a provider page. A Reelix page is scraped for
    its VidBolt/Vidy embed; a direct embed URL is read as-is.
    """
    tv = _VIDBOLT_TV.match(url) or _VIDY_TV.match(url)
    if tv:
        return {"type": "tv", "id": tv.group(1),
                "season": int(tv.group(2) or 1), "episode": int(tv.group(3) or 1)}
    movie = _VIDBOLT_MOVIE.match(url) or _VIDY_MOVIE.match(url)
    if movie:
        return {"type": "movie", "id": movie.group(1), "season": 1, "episode": 1}
    if _REELIX_MOVIE.match(url) or _REELIX_TV.match(url):
        try:
            page = http_get(url).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return None
        embed_tv = re.search(r"vidbolt\.xyz/(?:embed/)?tv/(\d+)(?:/(\d+))?(?:/(\d+))?", page, re.I)
        if embed_tv:
            return {"type": "tv", "id": embed_tv.group(1),
                    "season": int(embed_tv.group(2) or 1),
                    "episode": int(embed_tv.group(3) or 1)}
        embed = (re.search(r"vidbolt\.xyz/(?:embed/)?movie/(\d+)", page, re.I)
                 or re.search(r"vidy\.st/movie/(\d+)", page, re.I))
        if embed:
            return {"type": "movie", "id": embed.group(1), "season": 1, "episode": 1}
    return None


def tmdb_id_from_url(url: str) -> str:
    """Best-effort TMDB id for a Reelix/VidBolt/Vidy movie or tv URL."""
    ref = provider_ref(url)
    return ref["id"] if ref else ""