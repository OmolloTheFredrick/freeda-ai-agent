"""`freeda movie` — the Freeda movie player: browse, search, and play movies and shows.

With no arguments it opens the movie player, a catalogue search built into the
standalone video player. With a title it searches Reelix's TMDB-backed
catalogue, resolves a playable HLS stream (VidBolt, falling back to Vidy), and
opens the movie player on that title. The catalogue includes both films and TV
series, so a query like "silicon valley" finds the series when the movie
namesake has no source. The player itself also searches, so you can browse for
the next film without leaving the window. The movie player is independent of the
`freeda video` window: it has its own run-state and neither command closes the
other, so a film and a clip can be open at the same time. ``freeda movie
restart`` reloads the open player in place (same PID; see ``inplace_restart``).
Like `freeda video`, it needs neither the inference backend nor any model.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from types import ModuleType

from freeda_cli_video import (
    KIND_MOVIE,
    _find_python,
    _find_script,
    _launch,
    _load_state,
    _player_processes,
    _stop,
    restart_running,
)

SEARCH_API = "https://reelix.ac/api/search?q={}"
RESOLVE_API = "https://vidbolt.xyz/api/resolve?type=movie&id={}"
WATCH_URL = "https://reelix.ac/watch/movie/{}"
VAULT_URL = "https://vidbolt.xyz/embed/movie/{}"
VAULT_TV_URL = "https://vidbolt.xyz/embed/tv/{id}/{season}/{episode}"
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")

_STOP_WORDS = {"off", "stop", "close", "quit"}
_RESTART_WORDS = {"restart", "reload"}
_MODE_WORDS = {"mini", "--mini", "-m"}
_RESULT_LIMIT = 10

_REELIX_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?reelix\.ac/watch/movie/([A-Za-z0-9._-]+)", re.I)
_VIDBOLT_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?vidbolt\.xyz/(?:embed/)?movie/(\d+)", re.I)
_VIDY_MOVIE_RE = re.compile(
    r"^https?://(?:www\.)?vidy\.st/movie/(\d+)", re.I)
# ``superman 2025`` / ``superman (2025)`` — a title followed by a release year.
_TRAILING_YEAR_RE = re.compile(
    r"^(?P<title>.+?)\s*[\(\[]?(?P<year>(?:19|20)\d{2})[\)\]]?\s*$")


# ---------------------------------------------------------------------------
# Provider helpers (stdlib only: the CLI's own environment has no yt-dlp)
# ---------------------------------------------------------------------------
def _get(url: str, timeout: float = 15.0, attempts: int = 3,
         headers: dict[str, str] | None = None) -> str:
    """Fetch a provider page/API, retrying transient CDN failures."""
    last: BaseException | None = None
    merged = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
    merged.update(headers or {})
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers=merged)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt + 1 < attempts:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(str(last) if last else "The provider did not respond.")


def search_titles(query: str, limit: int = _RESULT_LIMIT) -> list[dict]:
    """Return Reelix's movie and series results for ``query``.

    Delegates to the shared ``movie_providers`` module (so the CLI and the
    player share one search, including the trailing-year handling); the local
    implementation below is the fallback when that module is not installed and
    only knows films.
    """
    providers = _load_providers()
    if providers is not None:
        return providers.search_titles(query, limit)
    movies = _search_movies(query.strip(), limit)
    if movies:
        return movies
    match = _TRAILING_YEAR_RE.match(query.strip())
    if not match:
        return movies
    title = match.group("title").strip()
    year = match.group("year")
    if not title:
        return movies
    movies = _search_movies(title, limit)
    if year and movies:
        movies.sort(key=lambda m: 0 if m.get("year") == year else 1)
    return movies


def _search_movies(query: str, limit: int = _RESULT_LIMIT) -> list[dict]:
    """Raw Reelix search for one query string (movies only; fallback path)."""
    url = SEARCH_API.format(urllib.parse.quote(query))
    data = json.loads(_get(url, headers={"Accept": "application/json"}))
    movies: list[dict] = []
    seen: set[str] = set()
    for item in data.get("titles") or []:
        if str(item.get("type") or "").lower() != "movie":
            continue
        slug = str(item.get("slug") or "").strip()
        tmdb_id = item.get("id")
        if not slug or tmdb_id in (None, ""):
            continue
        key = str(tmdb_id)
        if key in seen:
            continue
        seen.add(key)
        movies.append({
            "id": key,
            "type": "movie",
            "slug": slug,
            "title": item.get("title") or slug,
            "year": str(item.get("year") or ""),
            "rating": item.get("rating"),
            "poster": item.get("poster") or item.get("backdrop") or "",
            "backdrop": item.get("backdrop") or item.get("poster") or "",
            "watch": WATCH_URL.format(slug),
        })
        if len(movies) >= limit:
            break
    return movies


def resolve_stream(tmdb_id: str, kind: str = "movie", attempts: int = 3) -> dict:
    """Resolve a movie or series episode to a playable HLS source.

    Uses the shared stdlib-only ``movie_providers`` module that sits next to the
    video player, so the CLI and the player agree on the provider order and on
    probing the stream before trusting it.
    """
    providers = _load_providers()
    if providers is not None:
        return providers.resolve_title(str(tmdb_id), kind=kind)
    # Fallback for an installation without the shared module: VidBolt movies.
    url = RESOLVE_API.format(urllib.parse.quote(str(tmdb_id)))
    data = json.loads(_get(url, attempts=attempts, headers={"Accept": "application/json"}))
    stream = data.get("stream") or {}
    sources = [s for s in (stream.get("sources") or [])
               if str(s.get("url") or "").strip()]
    hls = [s for s in sources if str(s.get("kind") or "").lower() == "hls"]
    if not hls and not sources:
        raise RuntimeError("The provider returned no playable stream.")
    source = (hls or sources)[0]
    return {
        "url": source["url"],
        "server": stream.get("server") or "",
        "quality": source.get("quality") or "",
        "kind": source.get("kind") or "",
    }


def _load_providers() -> ModuleType | None:
    """Import ``movie_providers.py`` from beside the video player script."""
    try:
        from freeda_app.surfaces import movie_providers  # already importable (e.g. running from the repo)
        return movie_providers
    except ImportError:
        pass
    script = _find_script()
    if script is None:
        return None
    module_path = Path(script).resolve().parent / "movie_providers.py"
    if not module_path.is_file():
        try:
            from freeda_cli_utils import package_file

            packaged = package_file("movie_providers.py", "surfaces")
            if packaged.is_file():
                module_path = packaged
        except Exception:
            pass
    if not module_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("movie_providers", module_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("movie_providers", module)
    spec.loader.exec_module(module)
    return module


def _tmdb_id_from_url(url: str) -> str:
    """Best-effort TMDB id for a Reelix/VidBolt/Vidy movie or tv URL."""
    providers = _load_providers()
    if providers is not None:
        return providers.tmdb_id_from_url(url)
    direct = _VIDBOLT_MOVIE_RE.match(url) or _VIDY_MOVIE_RE.match(url)
    if direct:
        return direct.group(1)
    if _REELIX_MOVIE_RE.match(url):
        page = _get(url)
        embed = (re.search(r"vidbolt\.xyz/(?:embed/)?movie/(\d+)", page, re.I)
                 or re.search(r"vidy\.st/movie/(\d+)", page, re.I))
        if embed:
            return embed.group(1)
    return ""


def _provider_type(url: str) -> str:
    """``"tv"`` when a pasted link points at a series, else ``"movie"``."""
    providers = _load_providers()
    if providers is not None:
        ref = providers.provider_ref(url)
        if ref:
            return ref.get("type") or "movie"
    return "tv" if re.search(r"/(?:embed/)?tv/|/watch/tv/", url, re.I) else "movie"


def _player_target(movie: dict) -> str:
    """The URL the player opens.

    The VidBolt embed URL already carries the TMDB id, and the title and poster
    ride along as query params, so the player resolves the stream without
    scraping the movie site (which 503s on and off). Series open episode 1.
    """
    providers = _load_providers()
    if providers is not None:
        return providers.movie_target(movie)
    tmdb_id = str(movie.get("id") or "").strip()
    if not tmdb_id.isdigit():
        return movie.get("watch") or ""
    label = movie.get("title") or ""
    if movie.get("year"):
        label = f"{label} ({movie['year']})"
    params = {"title": label}
    poster = movie.get("backdrop") or movie.get("poster") or ""
    if poster:
        params["poster"] = poster
    if str(movie.get("type") or "movie") == "tv":
        embed = VAULT_TV_URL.format(id=tmdb_id, season=1, episode=1)
    else:
        embed = VAULT_URL.format(tmdb_id)
    return embed + "?" + urllib.parse.urlencode(params)


# ---------------------------------------------------------------------------
# Presentation
# ---------------------------------------------------------------------------
def _print_results(results: list[dict]) -> None:
    print(f"  {len(results)} result{'s' if len(results) != 1 else ''}:")
    for index, movie in enumerate(results, 1):
        year = f" ({movie['year']})" if movie.get("year") else ""
        rating = movie.get("rating")
        stars = f"  ★{rating:.1f}" if isinstance(rating, (int, float)) else ""
        kind = "series" if str(movie.get("type") or "") == "tv" else "movie"
        print(f"  {index:>2}. {movie['title']}{year}{stars}  [{kind} {movie['id']}]")
    print("  Use --pick N to choose one.")


def _choose(results: list[dict], pick: int | None) -> dict | None:
    if pick is not None:
        if not 1 <= pick <= len(results):
            print(f"✗ --pick must be between 1 and {len(results)}.", file=sys.stderr)
            return None
        return results[pick - 1]
    if len(results) == 1:
        return results[0]
    if sys.stdin.isatty():
        try:
            answer = input(f"  Pick a result [1-{len(results)}] (1): ").strip()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer:
            try:
                index = int(answer)
            except ValueError:
                print("✗ That is not a number.", file=sys.stderr)
                return None
            if not 1 <= index <= len(results):
                print(f"✗ Pick a number between 1 and {len(results)}.", file=sys.stderr)
                return None
            return results[index - 1]
    return results[0]


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------
def _open_movie_player() -> int:
    """Open the interactive movie player (catalogue search + playback)."""
    script = _find_script()
    if script is None:
        print("✗ Could not find video_player.py.", file=sys.stderr)
        print("  Set FREEDA_VIDEO_SCRIPT=/path/to/video_player.py", file=sys.stderr)
        return 1
    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the video player.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview yt-dlp),",
              file=sys.stderr)
        print("  or set FREEDA_VIDEO_PYTHON=/path/to/python.", file=sys.stderr)
        return 1
    # Only the movie player is checked; the video player is a separate window
    # and opening the movie player leaves it alone.
    if _player_processes(KIND_MOVIE):
        print("→ The movie player is already open.")
        return 0
    return _launch(script, python, "full", "", extra_args=["--movies"], kind=KIND_MOVIE)


def cmd_movie(args: argparse.Namespace) -> int:
    """Open the movie player, or search for a movie and play it."""
    print("⚡ Freeda movie")
    print("─" * 40, flush=True)

    words = list(getattr(args, "query", None) or [])
    if len(words) == 1 and words[0].strip().lower() in _STOP_WORDS:
        return _stop(KIND_MOVIE)
    if len(words) == 1 and words[0].strip().lower() in _RESTART_WORDS:
        if restart_running(KIND_MOVIE):
            return 0
        print("→ The movie player is not open; opening it.")
        return _open_movie_player()

    mini = bool(getattr(args, "mini", False))
    if words and words[0].strip().lower() in _MODE_WORDS:
        mini = True
        words = words[1:]
    query = " ".join(w.strip() for w in words if w.strip()).strip()

    if not query:
        return _open_movie_player()

    movie: dict = {}
    target = query
    if re.match(r"^https?://", query, re.I):
        # A provider URL was pasted: the player resolves it directly.
        if args.list:
            print(query)
            return 0
        tmdb_id = ""
        try:
            tmdb_id = _tmdb_id_from_url(query)
        except Exception as exc:  # noqa: BLE001  -- a pasted link should still open
            print(f"⚠ Could not inspect that link ({exc}); opening it anyway.",
                  file=sys.stderr)
        movie = {"title": "Movie", "year": "", "id": tmdb_id, "watch": query,
                 "type": _provider_type(query)}
    else:
        try:
            results = search_titles(query)
        except Exception as exc:  # noqa: BLE001
            print(f"✗ Movie search failed: {exc}", file=sys.stderr)
            return 1
        if not results:
            print(f"✗ No movies or shows found for “{query}”.", file=sys.stderr)
            return 1
        if args.list:
            _print_results(results)
            return 0
        chosen = _choose(results, getattr(args, "pick", None))
        if chosen is None:
            return 1
        movie = chosen
        target = _player_target(chosen)

    label = movie.get("title") or "Movie"
    if movie.get("year"):
        label += f" ({movie['year']})"
    if str(movie.get("type") or "") == "tv":
        label += " [series]"
    print(f"→ {label}")

    # Check there is a stream before opening a window, and show what it is.
    stream: dict | None = None
    if movie.get("id"):
        try:
            stream = resolve_stream(movie["id"], kind=movie.get("type") or "movie")
        except Exception as exc:  # noqa: BLE001
            print(f"✗ {exc}", file=sys.stderr)
            print("  No source is available for this title. Try another result "
                  "with --list / --pick.", file=sys.stderr)
            return 1
        print(f"  stream: {stream['server'] or 'provider'} · {stream['quality'] or 'auto'}")
    if getattr(args, "url", False):
        if stream:
            print(stream["url"])
            return 0
        print(target)
        return 0

    script = _find_script()
    if script is None:
        print("✗ Could not find video_player.py.", file=sys.stderr)
        print("  Set FREEDA_VIDEO_SCRIPT=/path/to/video_player.py", file=sys.stderr)
        return 1

    python = _find_python(script)
    if python is None:
        print("✗ No Python with pywebview was found for the video player.", file=sys.stderr)
        print(f"  Install it in {script.parent}/.venv (pip install pywebview yt-dlp),",
              file=sys.stderr)
        print("  or set FREEDA_VIDEO_PYTHON=/path/to/python.", file=sys.stderr)
        return 1

    # Reuse the open movie window when it is already showing this title, but
    # never touch the separate video player.
    if _player_processes(KIND_MOVIE):
        current = (_load_state(KIND_MOVIE).get("target") or "").strip()
        if current == target:
            print("→ That movie is already open.")
            return 0
        print("→ Switching the movie player to this title...")
        _stop(KIND_MOVIE, silent=True)

    return _launch(script, python, "mini" if mini else "full", target,
                   extra_args=["--movies"], kind=KIND_MOVIE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda movie")
    parser.add_argument("query", nargs="*", default=[])
    parser.add_argument("--mini", "-m", action="store_true")
    parser.add_argument("--pick", type=int, default=None, metavar="N")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--url", action="store_true")
    raise SystemExit(cmd_movie(parser.parse_args()))