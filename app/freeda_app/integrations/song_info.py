"""AI song notes and the "ask the player" feature, shared by every Freeda device.

Song info (artist, year, producers, labels, the story of the song...) is written
once by a model and cached in ``~/.pyclaw/song_info.json`` keyed by track url,
so no song is ever summarised twice. A background warmer fills in the shared
queue (then playlists) as songs are added, so info is usually ready before
anyone asks.

Models, tried in order (``FREEDA_SONGINFO_MODELS`` overrides, as
``provider:model`` comma-separated):

1. OpenRouter ``nvidia/nemotron-3-ultra-550b-a55b:free``
2. OpenRouter ``nvidia/nemotron-3.5-lightning:free``
3. Token Harbor's nemotron if it lists one, else its default model.

``ask`` answers a question about what is playing (music or radio) and may
return actions (queue/play songs, switch station) that the callers carry out.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unicodedata
import time
import urllib.error
import urllib.request
from urllib.parse import quote, quote_plus, urlparse
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from freeda_app.runtime import prompts

PATH = Path(os.path.expanduser(os.environ.get("FREEDA_SONGINFO_CACHE") or "~/.pyclaw/song_info.json"))
VERSION = 1
CLAIM_S = 180          # another process is generating this one; leave it alone
RETRY_FAILED_S = 3600  # don't hammer a song the models couldn't place
LYRICS_RETRY_S = 21600  # retry a missing/unavailable Genius lookup after six hours
LYRICS_ANALYSIS_VERSION = 1
LYRICS_CONTEXT_LIMIT = 12000
RESEARCH_VERSION = 1
RESEARCH_RETRY_S = 7 * 24 * 60 * 60
WARM_EVERY_S = 15

OPENROUTER = "https://openrouter.ai/api/v1"
TOKENHARBOR = "https://tokenharbor.ai/v1"
DEFAULT_CHAIN = [("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free"),
                 ("openrouter", "nvidia/nemotron-3.5-lightning:free"),
                 ("tokenharbor", "nemotron")]


# -- cache --------------------------------------------------------------------
def _read() -> Dict[str, Any]:
    try:
        data = json.loads(PATH.read_text())
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


@contextmanager
def _locked() -> Iterator[Dict[str, Any]]:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PATH.with_name(PATH.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = _read()
            yield data
            fd, tmp = tempfile.mkstemp(dir=str(PATH.parent), prefix=PATH.name + ".", suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump(data, fh)
            os.replace(tmp, PATH)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _url(hit: Dict[str, Any]) -> str:
    return str(hit.get("target") or hit.get("url") or "").strip()


def cached(hit: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The stored info for a track, or None (never calls a model)."""
    rec = _read().get(_url(hit))
    if not (rec and rec.get("info") and rec.get("v") == VERSION):
        return None
    return _present(rec, _url(hit))


def _present(rec: Dict[str, Any], url: str) -> Dict[str, Any]:
    """A cache record as callers see it: tidy genres (older notes), plus ``facets`` and ``links``."""
    info = {**rec["info"], "genres": _facade().tags(rec["info"])}
    return {**rec, "info": info, "facets": _facade().facets(info), "links": _facade().links(info, url)}


def status() -> Dict[str, int]:
    data = _read()
    return {"cached": sum(1 for r in data.values() if r.get("info")),
            "failed": sum(1 for r in data.values() if r.get("error") and not r.get("info"))}


# -- models -------------------------------------------------------------------
def _keys(provider: str) -> List[str]:
    try:
        from freeda_app.runtime import brains
        pcfg = brains._providers().get(provider) or {}
        keys = brains._provider_keys(provider, pcfg)
    except Exception:  # noqa: BLE001
        keys = []
    env = {"openrouter": "OPENROUTER_API_KEY", "tokenharbor": "TOKENHARBOR_API_KEY"}.get(provider)
    if env and os.environ.get(env) and os.environ[env] not in keys:
        keys.append(os.environ[env])
    return [k for k in keys if k]


_th_model: Optional[str] = None


def _tokenharbor_model(key: str) -> str:
    """Token Harbor's nemotron when it offers one; its default model otherwise."""
    global _th_model
    if _th_model is None:
        _th_model = os.environ.get("TOKENHARBOR_MODEL") or "deepseek-v4.1-flash:free"
        try:
            req = urllib.request.Request(TOKENHARBOR + "/models", headers={"Authorization": "Bearer " + key})
            ids = [m["id"] for m in json.load(urllib.request.urlopen(req, timeout=15))["data"]]
            nem = [i for i in ids if "nemotron" in i.lower()]
            if nem:
                _th_model = sorted(nem, key=lambda i: (":free" not in i, i))[0]
        except Exception:  # noqa: BLE001
            pass
    return _th_model


def _utility_chain() -> List[Tuple[str, str]]:
    """The configured ``utility`` tier's chain, limited to providers we speak.

    Background song lookups must never spend the user's chat-mode tier, so the
    default is the utility brain (an unset tier inherits ``base``). Anything
    this module cannot call (mlx, opencode) is dropped; with no usable tier we
    keep the historical fixed chain.
    """
    try:
        from freeda_app.runtime import brains
        out = [(c.provider, c.model) for c in brains.chain("utility")
               if c.provider in ("openrouter", "tokenharbor")]
        if out:
            return out
    except Exception:  # noqa: BLE001 - a missing tier is not fatal
        pass
    return DEFAULT_CHAIN


def _chain() -> List[Tuple[str, str]]:
    raw = os.environ.get("FREEDA_SONGINFO_MODELS", "").strip()
    if not raw:
        return _utility_chain()
    out = []
    for part in raw.split(","):
        prov, _, model = part.strip().partition(":")
        if prov and model:
            out.append((prov, model))
    return out or _utility_chain()


def _complete(messages: List[Dict[str, str]], max_tokens: int = 3000) -> Tuple[str, str]:
    """First model in the chain that answers. Returns (text, "provider/model")."""
    errors = []
    for provider, model in _chain():
        base = OPENROUTER if provider == "openrouter" else TOKENHARBOR
        for key in _keys(provider)[:3]:
            use = _tokenharbor_model(key) if provider == "tokenharbor" and model == "nemotron" else model
            body = {"model": use, "messages": messages, "max_tokens": max_tokens, "temperature": 0.2}
            if provider == "openrouter":
                body["reasoning"] = {"effort": "low"}
            req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Authorization": "Bearer " + key,
                                                  "Content-Type": "application/json",
                                                  "X-Title": "Freeda"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    j = json.load(r)
                text = (j.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                if text.strip():
                    return text, f"{provider}/{use}"
                errors.append(f"{use}: empty answer")
                break  # same model, other key won't help
            except urllib.error.HTTPError as e:
                errors.append(f"{use}: HTTP {e.code}")
                if e.code not in (401, 402, 403, 429):
                    break
            except Exception as e:  # noqa: BLE001
                errors.append(f"{use}: {type(e).__name__}")
                break
    raise RuntimeError("No model answered (" + "; ".join(errors[-4:]) + ")")


def _json(text: str) -> Dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("model did not return JSON")
    return json.loads(text[start:end + 1])


# -- song info ------------------------------------------------------------------
INFO_PROMPT = prompts.get("music.info")

_LIST_KEYS = ("featuring", "genres", "labels", "producers", "writers", "facts")

# -- genre tags ---------------------------------------------------------------
_UPPER = {"r&b": "R&B", "edm": "EDM", "uk": "UK", "us": "US", "lofi": "Lo-Fi", "lo fi": "Lo-Fi", "k pop": "K-Pop",
          "dj": "DJ", "idm": "IDM", "rnb": "R&B", "r and b": "R&B", "hip hop": "Hip-Hop", "hiphop": "Hip-Hop"}


def _claim(url: str) -> bool:
    """Mark ``url`` as being generated here; False if it's done or claimed elsewhere."""
    now = time.time()
    with _locked() as data:
        rec = data.get(url) or {}
        if rec.get("info") and rec.get("v") == VERSION:
            return False
        if now - rec.get("claimed", 0) < CLAIM_S:
            return False
        rec["claimed"] = now
        data[url] = rec
    return True


def _analyze_info(hit: Dict[str, Any], lyrics: str = "", research: str = "") -> Tuple[Dict[str, Any], str]:
    """Generate song notes, using retrieved lyrics as bounded analysis context."""
    lyrics_context = (lyrics or "").strip()[:LYRICS_CONTEXT_LIMIT] or "(Lyrics were not available.)"
    prompt = INFO_PROMPT.format(title=hit.get("title") or "", artist=hit.get("artist") or hit.get("subtitle") or "",
                                album=hit.get("album") or "", moods=", ".join(_facade().MOODS), lyrics=lyrics_context,
                                research=(research or "(No Exa source evidence was available.)")[:16000])
    text, model = _complete([{"role": "user", "content": prompt}])
    return _facade()._clean(_json(text), hit), model


def generate(hit: Dict[str, Any]) -> Dict[str, Any]:
    """Research the track, analyze it, then cache the notes and their sources."""
    url = _url(hit)
    research, sources = _facade()._exa_research(hit)
    lyrics, lyrics_status = _facade()._fetch_lyrics(hit, {})
    try:
        info, model = _analyze_info(hit, lyrics, research)
    except Exception as e:  # noqa: BLE001
        with _locked() as data:
            data[url] = {"error": str(e)[:300], "at": time.time()}
        raise
    if lyrics:
        info["lyrics"] = lyrics
    rec = {"v": VERSION, "info": info, "model": model, "at": time.time(),
           "lyrics_status": lyrics_status, "lyrics_checked_at": time.time(),
           "lyrics_match": ({"title": hit.get("title") or "",
                             "artist": hit.get("artist") or hit.get("subtitle") or ""} if lyrics else None),
           "lyrics_analysis_version": LYRICS_ANALYSIS_VERSION if lyrics else 0,
           "research_sources": sources, "research_version": RESEARCH_VERSION if sources else 0,
           "research_checked_at": time.time()}
    with _locked() as data:
        data[url] = rec
    return rec


def related(url: str, f: Dict[str, List[str]]) -> Dict[str, Dict[str, int]]:
    """How many *other* saved songs share each of this song's group values: {kind: {value: count}}."""
    data = _read()
    others = [_facade().facets(data[e["url"]]["info"]) for e in _wanted()
              if e["url"] != url and (data.get(e["url"]) or {}).get("info")]
    return {k: {v: sum(1 for o in others if _facade().facet_matches(k, v, o.get(k, []))) for v in vals} for k, vals in f.items()}


def for_ui(rec: Dict[str, Any], url: str) -> Dict[str, Any]:
    """What the song-info panels need: notes, groups, links and related counts."""
    return {"info": rec["info"], "model": rec.get("model", ""), "cached": rec.get("cached", False),
            "facets": rec.get("facets", {}), "links": rec.get("links", []),
            "sources": rec.get("research_sources", []),
            "related": related(url, rec.get("facets", {}))}


def get(hit: Dict[str, Any], refresh: bool = False) -> Dict[str, Any]:
    """Cached info, generating it now if needed. Returns {info, model, at, cached, facets, links}."""
    url = _url(hit)
    if not url:
        raise RuntimeError("No track given.")
    if not refresh:
        rec = cached(hit)
        if rec:
            return {**_facade()._ensure_researched(hit, _facade()._ensure_lyrics(hit, rec)), "cached": True}
        # The warmer may be on it right now: wait briefly rather than pay twice.
        rec0 = _read().get(url) or {}
        if time.time() - rec0.get("claimed", 0) < CLAIM_S:
            for _ in range(45):
                time.sleep(1)
                rec = cached(hit)
                if rec:
                    return {**_facade()._ensure_researched(hit, _facade()._ensure_lyrics(hit, rec)), "cached": True}
    with _locked() as data:
        rec = data.get(url) or {}
        rec["claimed"] = time.time()
        data[url] = rec
    return {**_present(generate(hit), url), "cached": False}


def describe(rec: Dict[str, Any]) -> str:
    """Info as readable text (for Freeda and the ask prompt)."""
    i = rec.get("info") or {}
    lines = [f"{i.get('title')} — {i.get('artist')}" + (f" (feat. {', '.join(i['featuring'])})" if i.get("featuring") else "")]
    for label, key in (("Album", "album"), ("Released", "released")):
        if i.get(key):
            lines.append(f"{label}: {i[key]}")
    a = i.get("album_info") or {}
    if i.get("album") and (a.get("type") or a.get("year") or a.get("about")):
        lines.append("Album: " + " · ".join(str(x) for x in (i["album"], a.get("type"), a.get("year"),
                                                                f"{a['tracks']} tracks" if a.get("tracks") else "") if x)
                     + (f" — {a['about']}" if a.get("about") else ""))
    for label, key in (("Country", "country"), ("Language", "language")):
        if i.get(key):
            lines.append(f"{label}: {i[key]}")
    for label, key in (("Genres", "genres"), ("Moods", "moods"), ("Label", "labels"), ("Producers", "producers"),
                       ("Writers", "writers")):
        if i.get(key):
            lines.append(f"{label}: {', '.join(i[key])}")
    for key in ("summary", "story", "artist_bio", "charts"):
        if i.get(key):
            lines.append(i[key])
    if i.get("facts"):
        lines.append("Facts: " + " ".join(f"• {f}" for f in i["facts"]))
    if i.get("confidence") == "low":
        lines.append("(Low confidence: the model wasn't sure about this track.)")
    return "\n".join(lines)


# -- background warmer ------------------------------------------------------------
_warm_lock = threading.Lock()
_warm_started = False
_wake = threading.Event()


def _wanted() -> List[Dict[str, Any]]:
    """Tracks that should have info: the shared queue first, then playlists."""
    from freeda_app.integrations import media_store
    d = media_store.read()
    seen, out = set(), []
    for e in d["queue"]:
        if e.get("url") and e["url"] not in seen:
            seen.add(e["url"]); out.append(e)
    for urls in [d["liked"], *d["playlists"].values()]:
        for u in urls:
            if u not in seen:
                seen.add(u); out.append({**d["tracks"].get(u, {}), "url": u})
    return out


def library_tags() -> Dict[str, Any]:
    """Groups across the queue, Liked and playlists, from saved notes only (no model calls).

    Returns ``groups`` {kind: [{tag, count}]} (biggest first; decades and years newest first),
    ``songsBy`` {url: {kind: [values]}}, ``kinds`` [{kind, label}], and the genre-only ``tags``/``songs``.
    """
    data = _read()
    songs_by: Dict[str, Dict[str, List[str]]] = {}
    for e in _wanted():
        rec = data.get(e["url"]) or {}
        if rec.get("info"):
            f = _facade().facets(rec["info"])
            if f:
                songs_by[e["url"]] = f
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for kind in _facade().FACET_KINDS:
        have = [f.get(kind, []) for f in songs_by.values()]
        names = _facade()._uniq(v for h in have for v in h)
        # Genres and moods: a broad tag counts every song it covers ("R&B" includes "Contemporary R&B").
        rows = [{"tag": n, "count": sum(1 for h in have if _facade().facet_matches(kind, n, h))} for n in names]
        if kind in ("decade", "year"):
            rows.sort(key=lambda r: r["tag"], reverse=True)
        else:
            rows.sort(key=lambda r: (-r["count"], r["tag"].lower()))
        if rows:
            groups[kind] = rows
    return {"groups": groups, "songsBy": songs_by,
            "kinds": [{"kind": k, "label": lab} for k, lab in _facade().FACETS if k in groups],
            "tags": groups.get("genre", []),
            "songs": {u: f["genre"] for u, f in songs_by.items() if f.get("genre")}}


def by_facet(kind: str, value: str, exclude: str = "") -> Dict[str, Any]:
    """Library songs (queue, Liked, playlists) in one group. Each entry has its genre ``tags`` and where it lives (``in``)."""
    from freeda_app.integrations import media_store
    kind = kind if kind in _facade().FACET_KINDS else "genre"
    d, data = media_store.read(), _read()
    where: Dict[str, List[str]] = {}
    for e in d["queue"]:
        where.setdefault(e.get("url", ""), []).append("Queue")
    for name, urls in [("Liked", d["liked"]), *d["playlists"].items()]:
        for u in urls:
            where.setdefault(u, []).append(name)
    out = []
    for e in _wanted():
        if e["url"] == exclude:
            continue
        info = (data.get(e["url"]) or {}).get("info")
        if info and _facade().facet_matches(kind, value, _facade().facets(info).get(kind, [])):
            out.append({**e, "tags": _facade().tags(info), "in": sorted(set(where.get(e["url"], [])), key=lambda n: n != "Queue")})
    shown = (_facade().tag(value) if kind in ("genre", "mood") else _facade()._label(value) if kind == "label"
             else _facade()._album(value) if kind == "album"
             else _facade()._country(value) if kind == "country" else _facade()._name(value))
    return {"kind": kind, "tag": shown, "entries": out}


def by_genre(genre: str, exclude: str = "") -> Dict[str, Any]:
    return by_facet("genre", genre, exclude)


def facet_summary(limit: int = 8) -> str:
    """One line per group kind, for prompts: "Genre: R&B (35), Pop (22)..."."""
    g = library_tags()["groups"]
    return "\n".join(f"{lab}: " + ", ".join(f"{r['tag']} ({r['count']})" for r in g[k][:limit])
                     for k, lab in _facade().FACETS if g.get(k))


def _missing() -> List[Dict[str, Any]]:
    data, now = _read(), time.time()
    out = []
    for e in _wanted():
        rec = data.get(e["url"]) or {}
        if rec.get("info") and rec.get("v") == VERSION:
            continue
        if rec.get("error") and now - rec.get("at", 0) < RETRY_FAILED_S:
            continue
        if now - rec.get("claimed", 0) < CLAIM_S:
            continue
        out.append(e)
    return out


UPGRADE_PROMPT = prompts.get("music.upgrade")
UPGRADE_BATCH = 12


def _upgrade_batch() -> bool:
    """Add country, language, moods and album details to notes written before those fields existed, a batch per call.
    Returns whether there was anything to do."""
    now, picked = time.time(), []
    with _locked() as data:
        for url, rec in data.items():
            info = rec.get("info")
            if (info and rec.get("v") == VERSION and "album_info" not in info
                    and now - rec.get("up_at", 0) > RETRY_FAILED_S and now - rec.get("up_claim", 0) > CLAIM_S):
                rec["up_claim"] = now
                picked.append((url, info))
                if len(picked) >= UPGRADE_BATCH:
                    break
    if not picked:
        return False
    lines = "\n".join(f"{n}. {i.get('title')} — {i.get('artist')}" + (f" ({i['year']})" if i.get("year") else "")
                      + (f" [album: {i['album']}]" if i.get("album") else "")
                      for n, (_, i) in enumerate(picked, 1))
    try:
        text, _ = _complete([{"role": "user", "content": UPGRADE_PROMPT.format(moods=", ".join(_facade().MOODS), tracks=lines)}],
                            max_tokens=3000)
        got = {int(t.get("n")): t for t in _json(text).get("tracks") or []
               if isinstance(t, dict) and str(t.get("n", "")).isdigit()}
    except Exception:  # noqa: BLE001
        got = {}
    with _locked() as data:
        for n, (url, _) in enumerate(picked, 1):
            rec = data.get(url) or {}
            if not rec.get("info"):
                continue
            rec.pop("up_claim", None)
            if n in got:
                rec["info"].update(_facade()._extra(got[n]))
                if not _facade()._name(rec["info"].get("album")) and _facade()._name(got[n].get("album")):
                    rec["info"]["album"] = _facade()._name(got[n]["album"])
            else:
                rec["up_at"] = time.time()
    if not got:
        time.sleep(30)  # every model failing: back off
    return True


def _warm_loop() -> None:
    while True:
        try:
            todo = _missing()
            for e in todo[:20]:
                if _claim(e["url"]):
                    try:
                        generate(e)
                    except Exception:  # noqa: BLE001
                        time.sleep(30)  # every model failing: back off
                    time.sleep(2)
            if todo:
                continue
            if _upgrade_batch():
                time.sleep(2)
                continue
        except Exception:  # noqa: BLE001
            pass
        _wake.wait(WARM_EVERY_S)
        _wake.clear()


def start_warmer() -> None:
    """Fill in info for queued and saved songs in the background (once per process)."""
    global _warm_started
    if os.environ.get("FREEDA_SONGINFO_WARM", "1") == "0":
        return
    with _warm_lock:
        if _warm_started:
            return
        _warm_started = True
    threading.Thread(target=_warm_loop, name="song-info-warmer", daemon=True).start()


def nudge() -> None:
    """New songs were queued: look now instead of at the next tick."""
    _wake.set()


# -- ask the player ---------------------------------------------------------------
ASK_PROMPT = prompts.get("music.ask")

MUSIC_ACTIONS = """- {"type": "play", "query": "song artist"}  play one song now (it joins the shared queue)
- {"type": "queue", "queries": ["song artist", ...]}  add up to 10 songs to the shared queue
- {"type": "save", "playlist": "name"}  save the current song to a playlist"""
RADIO_ACTIONS = """- {"type": "station", "id": "<station id from the list>"}  switch station"""


def ask(question: str, kind: str = "music", item: Optional[Dict[str, Any]] = None,
        station: str = "") -> Dict[str, Any]:
    """Answer a question about the player and carry out its music actions.

    Returns {answer, actions, done: [what happened], play: hit|None, station: id|None}.
    """
    from freeda_app.integrations import media_store
    question = (question or "").strip()
    if not question:
        raise RuntimeError("Ask something.")
    ctx: List[str] = []
    if kind == "radio":
        from freeda_app.integrations import mobile_media
        st = mobile_media.radio_stations()
        names = {s["id"]: s["label"] for s in st["stations"]}
        if station and station not in names:
            # The phone only knows the station's display name.
            low = station.strip().lower()
            station = next((i for i, n in names.items() if n.lower() == low), station)
        ctx.append(f"Now on: {names.get(station, station or 'nothing')} (id {station or '-'}).")
        ctx.append("Stations (id: name): " + "; ".join(f"{k}: {v}" for k, v in names.items()))
        allowed = RADIO_ACTIONS
    else:
        if item and _url(item):
            rec = cached(item)
            ctx.append("Now playing: " + (describe(rec) if rec else
                       f"{item.get('title')} — {item.get('artist') or item.get('subtitle') or ''}"))
        else:
            ctx.append("Nothing is playing.")
        q = media_store.queue()
        ctx.append(f"Shared queue: {len(q['items'])} songs. Next up: "
                   + "; ".join(f"{h['title']} — {h['subtitle']}" for h in q["items"][max(q['index'], 0) + 1:][:8]))
        ctx.append("Playlists: " + ", ".join(f"{p['name']} ({p['count']})" for p in media_store.library()))
        groups = facet_summary()
        if groups:
            ctx.append("The user's saved songs grouped (song counts):\n" + groups)
        allowed = MUSIC_ACTIONS
    text, model = _complete([{"role": "user", "content": ASK_PROMPT.format(
        kind=kind, context="\n".join(ctx), question=question, allowed=allowed)}], max_tokens=2500)
    try:
        out = _json(text)
    except ValueError:
        out = {"answer": text.strip(), "actions": []}
    result: Dict[str, Any] = {"answer": str(out.get("answer") or "").strip(), "actions": [],
                              "done": [], "play": None, "station": None, "model": model}
    for act in (out.get("actions") or [])[:4]:
        if not isinstance(act, dict):
            continue
        try:
            _act(act, kind, item, result)
        except Exception as e:  # noqa: BLE001
            result["done"].append(f"Couldn't {act.get('type')}: {e}")
    return result


def _act(act: Dict[str, Any], kind: str, item: Optional[Dict[str, Any]], result: Dict[str, Any]) -> None:
    from freeda_app.integrations import media_store
    from freeda_app.integrations import mobile_media
    t = act.get("type")
    if kind == "radio":
        if t == "station" and act.get("id"):
            ids = {s["id"] for s in mobile_media.radio_stations()["stations"]}
            if act["id"] in ids:
                result["station"] = act["id"]
                result["actions"].append(act)
                result["done"].append(f"Switching to {act['id']}.")
        return
    if t == "play" and act.get("query"):
        hits = mobile_media.search("music", str(act["query"]))["items"][:1]
        if hits:
            media_store.enqueue(hits)
            result["play"] = hits[0]
            result["done"].append(f"Playing {hits[0]['title']}.")
    elif t == "queue":
        added = []
        for q in (act.get("queries") or [])[:10]:
            hits = mobile_media.search("music", str(q))["items"][:1]
            if hits:
                media_store.enqueue(hits)
                added.append(hits[0]["title"])
        if added:
            result["done"].append(f"Queued {len(added)}: " + ", ".join(added) + ".")
    elif t == "save" and act.get("playlist") and item and _url(item):
        media_store.playlist_add(str(act["playlist"]), item)
        result["done"].append(f"Saved to {act['playlist']}.")
    else:
        return
    result["actions"].append(act)
    nudge()

# Re-exported lazily (PEP 562): the enrichment leaf reaches the model chain and
# the store back in this module, so top-level imports here would circularly
# break a direct leaf import.
_LEAF_NAMES = {'FACETS': 'freeda_app.integrations.song_info_tags', 'FACET_KINDS': 'freeda_app.integrations.song_info_tags', 'MOODS': 'freeda_app.integrations.song_info_tags', '_album': 'freeda_app.integrations.song_info_tags', '_album_info': 'freeda_app.integrations.song_info_tags', '_clean': 'freeda_app.integrations.song_info_tags', '_country': 'freeda_app.integrations.song_info_tags', '_extra': 'freeda_app.integrations.song_info_tags', '_key': 'freeda_app.integrations.song_info_tags', '_label': 'freeda_app.integrations.song_info_tags', '_name': 'freeda_app.integrations.song_info_tags', '_uniq': 'freeda_app.integrations.song_info_tags', 'facet_matches': 'freeda_app.integrations.song_info_tags', 'facets': 'freeda_app.integrations.song_info_tags', 'links': 'freeda_app.integrations.song_info_tags', 'tag': 'freeda_app.integrations.song_info_tags', 'tag_matches': 'freeda_app.integrations.song_info_tags', 'tags': 'freeda_app.integrations.song_info_tags', '_ensure_lyrics': 'freeda_app.integrations.song_info_enrich', '_ensure_researched': 'freeda_app.integrations.song_info_enrich', '_exa_research': 'freeda_app.integrations.song_info_enrich', '_fetch_lyrics': 'freeda_app.integrations.song_info_enrich', '_match_key': 'freeda_app.integrations.song_info_enrich', '_mcporter_path': 'freeda_app.integrations.song_info_enrich'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
