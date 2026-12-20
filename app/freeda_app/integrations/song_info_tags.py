"""Genre tags and facet matching for song info.

Extracted from ``song_info`` — the tag canonicalisation, the album/label/country
facets pulled out of a written record, and the matchers the library queries
use. Pure metadata logic over already-written records.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import time
import unicodedata
from urllib.parse import quote, quote_plus

from freeda_app.integrations.song_info import _LIST_KEYS, _UPPER

def tag(genre: str) -> str:
    """One spelling per genre: "contemporary r&b" / "Contemporary R&B" -> "Contemporary R&B"."""
    low = re.sub(r"[\s_-]+", " ", str(genre or "").strip().lower()).strip(" .")
    if not low:
        return ""
    for k, v in _UPPER.items():
        low = re.sub(rf"(?<![\w&]){re.escape(k)}(?![\w&])", v, low)
    return " ".join(w if w[:1].isupper() else w.capitalize() for w in low.split(" "))


def tags(info: Optional[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for g in (info or {}).get("genres") or []:
        t = tag(g)
        if t and t not in out:
            out.append(t)
    return out


def tag_matches(want: str, have: List[str]) -> bool:
    """Whether a song tagged ``have`` belongs under ``want``. Broader tags include narrower ones:
    "R&B" covers "Contemporary R&B", "Soul" covers "Neo Soul"."""
    w = tag(want).lower()
    if not w:
        return False
    pat = re.compile(rf"(?<![\w&]){re.escape(w)}(?![\w&])")
    return any(pat.search(h.lower()) for h in have)


# -- groups ("facets"): genre, mood, artist, album, label, producer, decade, year, country, language ----------
FACETS = (("genre", "Genre"), ("mood", "Mood"), ("artist", "Artist"), ("album", "Album"), ("label", "Label"),
          ("producer", "Producer"), ("decade", "Decade"), ("year", "Year"), ("country", "Country"),
          ("language", "Language"))
FACET_KINDS = tuple(k for k, _ in FACETS)
# A fixed vocabulary keeps moods groupable.
MOODS = ("Upbeat", "Chill", "Romantic", "Sensual", "Melancholic", "Reflective", "Energetic", "Party", "Happy",
         "Empowering", "Nostalgic", "Spiritual", "Dark", "Dreamy", "Angry")
_MOOD_ALIAS = {"sad": "Melancholic", "heartbroken": "Melancholic", "somber": "Melancholic", "calm": "Chill",
               "relaxed": "Chill", "mellow": "Chill", "laid back": "Chill", "laid-back": "Chill", "love": "Romantic",
               "intimate": "Sensual", "sexy": "Sensual", "uplifting": "Empowering", "inspirational": "Empowering",
               "confident": "Empowering", "joyful": "Happy", "feel good": "Happy", "fun": "Party", "danceable": "Party",
               "intense": "Energetic", "introspective": "Reflective", "contemplative": "Reflective",
               "worship": "Spiritual", "ethereal": "Dreamy", "moody": "Dark", "aggressive": "Angry"}
_JUNK = {"", "unknown", "n/a", "na", "none", "null", "various", "various artists", "-", "single", "non-album single",
         "not applicable", "instrumental"}
_COUNTRY = {"usa": "United States", "us": "United States", "u.s.": "United States", "u.s.a.": "United States",
            "america": "United States", "united states of america": "United States", "uk": "United Kingdom",
            "u.k.": "United Kingdom", "britain": "United Kingdom", "great britain": "United Kingdom",
            "england": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
            "south korea": "South Korea", "korea": "South Korea", "republic of korea": "South Korea",
            "drc": "DR Congo", "democratic republic of the congo": "DR Congo", "uae": "United Arab Emirates"}


def _name(x: Any) -> str:
    v = re.sub(r"\s+", " ", str(x or "")).strip(" .,;")
    return "" if v.lower() in _JUNK else v


def _country(x: Any) -> str:
    v = _name(x)
    if "/" in v or "," in v:  # "Nigeria/UK": the first is the origin
        v = _name(re.split(r"[/,]", v)[0])
    return _COUNTRY.get(v.lower(), v[:1].upper() + v[1:] if v else "")


def _label(x: Any) -> str:
    """"Def Jam Recordings" and "Def Jam" are one label."""
    v, prev = _name(x), None
    while v != prev:
        prev, v = v, re.sub(r"(?i)[\s,]+(records|recordings|music group|inc\.?|llc|ltd\.?)$", "", v).strip(" ,.")
    return _name(v)


def _key(v: str) -> str:
    """Compare names without case or accents ("GIVĒON" is "Giveon")."""
    return "".join(c for c in unicodedata.normalize("NFKD", v) if not unicodedata.combining(c)).casefold()


def _extra(info: Dict[str, Any]) -> Dict[str, Any]:
    """The fields added after the first notes were written: country, language, moods, album details."""
    moods = info.get("moods") or []
    moods = [_MOOD_ALIAS.get(str(m).strip().lower(), tag(m)) for m in (moods if isinstance(moods, list) else [moods])]
    moods = [m for m in moods if m in MOODS]
    return {"country": _country(info.get("country")), "language": tag(_name(info.get("language"))),
            "moods": list(dict.fromkeys(moods))[:3], "album_info": _album_info(info.get("album_info"))}


ALBUM_TYPES = ("Album", "EP", "Single", "Mixtape", "Compilation", "Live", "Soundtrack")


def _album_info(a: Any) -> Dict[str, Any]:
    a = a if isinstance(a, dict) else {}
    kind = next((t for t in ALBUM_TYPES if t.lower() == str(a.get("type") or "").strip().lower()), "")
    y, n = a.get("year"), a.get("tracks")
    y = int(y) if isinstance(y, (int, float)) or (isinstance(y, str) and y.isdigit()) else None
    n = int(n) if isinstance(n, (int, float)) or (isinstance(n, str) and n.isdigit()) else None
    return {"type": kind, "year": y if y and 1880 <= y <= time.gmtime().tm_year + 1 else None,
            "tracks": n if n and 0 < n < 200 else None, "about": str(a.get("about") or "").strip()[:400]}


def _album(x: Any) -> str:
    """One album across editions: "11:11 (Deluxe)" and "11:11 - Remastered 2011" group with "11:11"."""
    v, prev = _name(x), None
    ed = r"super|deluxe|expanded|remaster(ed)?|anniversary|special|bonus|extended|complete|edition|version|reissue|\d{4}|\s"
    while v != prev:
        prev = v
        v = re.sub(rf"(?i)\s*[\(\[]((?:{ed})+)[\)\]]$", "", v)
        v = re.sub(rf"(?i)\s+-\s+((?:{ed})+)$", "", v).strip()
    return _name(v)


def _uniq(vals: Any) -> List[str]:
    out: Dict[str, str] = {}
    for v in vals:
        if v and _key(v) not in out:
            out[_key(v)] = v
    return list(out.values())


def facets(info: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Every group a song belongs to, by kind: {"genre": ["R&B"], "decade": ["2010s"], "artist": [...], ...}."""
    i = info or {}
    y = i.get("year")
    album = _album(i.get("album"))
    out = {
        "genre": tags(i),
        "mood": _extra({"moods": i.get("moods")})["moods"],
        "artist": _uniq(_name(a) for a in [i.get("artist"), *(i.get("featuring") or [])]),
        "album": [album] if album else [],
        "label": _uniq(_label(x) for x in i.get("labels") or []),
        "producer": _uniq(_name(x) for x in i.get("producers") or []),
        "decade": [f"{y // 10 * 10}s"] if y else [],
        "year": [str(y)] if y else [],
        "country": _uniq([_country(i.get("country"))]),
        "language": _uniq([tag(_name(i.get("language")))]),
    }
    return {k: v for k, v in out.items() if v}


def facet_matches(kind: str, want: str, have: List[str]) -> bool:
    """Genres and moods nest ("Soul" covers "Neo Soul"); every other group is an exact (case-blind) name."""
    if kind in ("genre", "mood"):
        return tag_matches(want, have)
    w = _key(_label(want) if kind == "label" else _country(want) if kind == "country"
             else _album(want) if kind == "album" else _name(want))
    return bool(w) and any(_key(h) == w for h in have)


# Search links are built from the notes, never written by the model, so they can't be made up.
def links(info: Dict[str, Any], url: str = "") -> List[Dict[str, str]]:
    title, artist = _name(info.get("title")), _name(info.get("artist"))
    both = f"{artist} {title}".strip()
    if not both:
        return []
    q, qp = quote(both), quote_plus(both)
    out = []
    if "youtu" in url:
        out.append(("listen", "YouTube", url))
    out += [("listen", "Spotify", f"https://open.spotify.com/search/{q}"),
            ("listen", "Apple Music", f"https://music.apple.com/us/search?term={qp}"),
            ("listen", "YouTube Music", f"https://music.youtube.com/search?q={qp}"),
            ("read", "Lyrics · Genius", f"https://genius.com/search?q={qp}"),
            ("read", "Song · Wikipedia", "https://en.wikipedia.org/wiki/Special:Search?go=Go&search="
             + quote_plus(f"{title} {artist} song"))]
    if artist:
        out.append(("read", "Artist · Wikipedia", "https://en.wikipedia.org/wiki/Special:Search?go=Go&search="
                    + quote_plus(artist)))
    out += [("read", "Credits · Discogs", f"https://www.discogs.com/search/?q={qp}&type=all"),
            ("read", "MusicBrainz", f"https://musicbrainz.org/search?query={qp}&type=recording"),
            ("read", "Last.fm", f"https://www.last.fm/search?q={qp}")]
    return [{"group": g, "label": lab, "url": u} for g, lab, u in out]


def _clean(info: Dict[str, Any], hit: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in ("title", "artist", "album", "released", "summary", "story", "artist_bio", "charts", "confidence"):
        v = info.get(k)
        out[k] = str(v).strip() if v not in (None, "null") else ""
    for k in _LIST_KEYS:
        v = info.get(k) or []
        out[k] = [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()][:8]
    out["genres"] = tags(out)
    out.update(_extra(info))
    y = info.get("year")
    out["year"] = int(y) if isinstance(y, (int, float)) or (isinstance(y, str) and y.isdigit()) else None
    if out["year"] and not 1880 <= out["year"] <= time.gmtime().tm_year + 1:
        out["year"] = None
    sim = info.get("similar") or []
    out["similar"] = [{"title": str(s.get("title", "")), "artist": str(s.get("artist", ""))}
                      for s in sim if isinstance(s, dict) and s.get("title")][:6]
    out["title"] = out["title"] or str(hit.get("title") or "")
    out["artist"] = out["artist"] or str(hit.get("artist") or hit.get("subtitle") or "")
    if out["confidence"] not in ("high", "medium", "low"):
        out["confidence"] = "medium"
    return out

