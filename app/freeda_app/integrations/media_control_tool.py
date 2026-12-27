"""Freeda's hands on the music player of whichever device asked.

From the phone the tool queues music on the phone's own player (the phone
resolves and plays the streams); from Freeda Desktop it falls back to the desktop
music player for ``play``. With ``device=tv`` a play or stop goes to the Freeda
TV app through the CLI's deep-link controls (``freeda-cli/freeda_cli_tv.py``).
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.integrations import media_store
from freeda_app.integrations import mobile_media
from freeda_app.shared import surface

SHARED = ("queue", "add", "remove", "clear", "save", "unsave", "create_playlist",
          "delete_playlist", "playlists")
PHONE_ONLY = ("pause", "resume", "next", "previous", "stop", "like", "shuffle", "repeat")
# Desktop radio player controls (open/close/tune). Ships behind FREEDA_RADIO,
# default off, so the flag-off toolset and messages are unchanged.
RADIO = ("open_radio", "close_radio")
RADIO_FLAG = "FREEDA_RADIO"
_RADIO_TRUE = {"1", "true", "yes", "on"}


def radio_enabled() -> bool:
    """True when the radio player controls are on (``FREEDA_RADIO``)."""
    return str(os.environ.get(RADIO_FLAG) or "").strip().lower() in _RADIO_TRUE

# ``device`` values that send play/stop to the Freeda TV instead of this device.
TV_DEVICES = ("tv", "television")


def _tv_module():
    """The CLI's TV controls (``freeda-cli/freeda_cli_tv.py``), imported lazily.

    A turn has the workspace root on ``sys.path`` but not ``freeda-cli`` beside
    it, so that directory is added here rather than making the tool depend on the
    CLI at import time (the same shape as ``brains._usage_probe_module``).
    """
    import importlib
    import sys
    try:
        return importlib.import_module("freeda_cli_tv")
    except Exception:  # noqa: BLE001 - fall back to the sibling directory
        pass
    from freeda_app.paths import repo_root
    cli = repo_root() / "freeda-cli"
    if (cli / "freeda_cli_tv.py").is_file() and str(cli) not in sys.path:
        sys.path.insert(0, str(cli))
    return importlib.import_module("freeda_cli_tv")


def _mmss(seconds: float) -> str:
    """A duration/position as mm:ss (or h:mm:ss past an hour)."""
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _ago(when: float) -> str:
    """A coarse "how long ago" for a timestamp ('' when unknown)."""
    if not when:
        return ""
    delta = max(0.0, time.time() - when)
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if delta >= size:
            n = int(delta // size)
            return f"{n} {word}{'s' if n != 1 else ''} ago"
    return "just now"


def _clock(when: float) -> str:
    """The local wall-clock time for a timestamp ('' when unknown).

    Just ``15:42`` for today, else ``Nov 19, 15:42`` so older plays still name
    the day.
    """
    if not when:
        return ""
    dt = datetime.fromtimestamp(when)
    return dt.strftime("%H:%M" if dt.date() == datetime.now().date() else "%b %-d, %H:%M")


def _hours_text(hours: float) -> str:
    """'4 hours' / '1 hour' / '30 minutes' for a window, for use in a sentence."""
    if hours < 1:
        mins = int(round(hours * 60)) or 1
        return f"{mins} minute{'s' if mins != 1 else ''}"
    return f"{hours:g} hour{'' if hours == 1 else 's'}"


def _stations() -> list:
    """The saved radio stations (id + label), in table order."""
    return mobile_media.radio_stations()["stations"]


def _not_saved(key: str, stations) -> str:
    """A clear "not saved" reply that lists what is, instead of a raw error."""
    saved = ", ".join(f"{s['label']} ({s['id']})" for s in stations)
    return f"There's no saved station called {key!r}. Saved stations: {saved}."


def _station_label(key: str, stations) -> str:
    return next((s["label"] for s in stations if s["id"] == key), key)


def _open_desktop_radio(station: str = "") -> str:
    """Open or raise the desktop Freeda Radio window, tuning a saved station."""
    from freeda_app.shared import apps
    opened = apps.open_app("radio")
    if not opened.get("open"):
        return f"I couldn't open the radio player ({opened.get('error') or 'unknown error'})."
    where = "raised" if opened.get("raised") else "opened"
    if not station:
        return f"Radio player {where}."
    apps.send_command("radio", {"action": "tune", "station": station})
    return f"Radio player {where} — tuning to {_station_label(station, _stations())}."


_DESCRIPTION_BASE = (
    "Control music, radio and video on the device the user is talking from, or on the Freeda TV with device=tv. "
    "action=play with kind music|radio|video and a query (song, artist, station id, "
    "or video); or playlist=<name> (e.g. 'Liked') to play a saved playlist, "
    "or genre=<value> to play the user's saved songs in a group: a genre by default (e.g. 'R&B'), "
    "or with group=mood|artist|album|label|producer|decade|year|country|language (e.g. group=decade genre='2010s'). "
    "Shared with the Freeda Desktop music player and the phone: queue (show what is queued and what each device is playing), "
    "add (append the top match for query to the queue), remove (drop the queued song matching query), "
    "clear (empty the queue), save (add the top match for query, or the song playing, to playlist), "
    "unsave (remove the song matching query from playlist), create_playlist, delete_playlist, "
    "playlists (list them). "
    "info: detailed notes on the song playing (or the top match for query): artist, album, year, "
    "label, producers, writers, story, charts and facts (cached, works on any device). "
    "genres: how the user's saved songs group (by genre, or by another group=...), or with genre=<value> the songs in it. "
    "history: what the user played recently and where each item was left off (the resume point), newest first; "
    "narrow it with hours=<N> for the last N hours (e.g. 4) and/or kind=music|video|movie to tell listening from watching. "
    "link: the playable URL for a title (kind music|radio|video|movie), ready to copy and open in a browser, "
    "with the stable page URL; nothing is played or queued. Add all=true to list several matches with their links "
    "(use when the user asks for other options). "
    "Other actions (phone only): pause, resume, next, previous, stop, like (add the "
    "current song to Liked), shuffle, repeat. "
    "tv_state: is the Freeda TV reachable, switched on, awake and in use right now? "
    "Reports the power/screen state, foreground app, what is playing (and whether the "
    "position is actually advancing, so a stalled player is visible) and how long since "
    "the last remote input. Read-only; it plays nothing."
)


class _LiveToolField:
    """A tool field computed when read, on the class or on an instance.

    ``MediaControlTool.parameters`` (class access) and
    ``MediaControlTool().parameters`` (instance access) both return the live
    value, so the radio verbs can follow ``FREEDA_RADIO`` at call time while the
    older class-level checks keep working.
    """

    def __init__(self, fn):
        self._fn = fn
        self.__doc__ = getattr(fn, "__doc__", None)

    def __get__(self, obj, owner=None):
        return self._fn(obj if obj is not None else owner())


class MediaControlTool(BaseTool):
    name = "media"
    BASE_ACTIONS = ("play", "info", "genres", "history", "link", "tv_state", *SHARED, *PHONE_ONLY)

    @_LiveToolField
    def description(self) -> str:
        if not radio_enabled():
            return _DESCRIPTION_BASE
        return _DESCRIPTION_BASE + (
            " Radio player (desktop): open_radio opens or raises the Freeda Radio window, "
            "optionally tuning a saved station named in query, and close_radio quits it. "
            "On desktop, action=play kind=radio query=<station> opens the player tuned to it. "
            "A station id that is not saved is reported with the saved list, never played."
        )

    @_LiveToolField
    def parameters(self) -> Dict[str, Any]:
        actions = list(self.BASE_ACTIONS)
        if radio_enabled():
            actions += list(RADIO)
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": actions},
                "device": {"type": "string", "enum": ["here", "tv"],
                           "description": "Where to play: 'here' (the device the user is talking from, the default) "
                                          "or 'tv' (the Freeda TV). Only play/stop use it; read actions ignore it."},
                "kind": {"type": "string", "enum": ["music", "radio", "video", "movie"],
                         "description": "What to play, or for history the kind to keep "
                                        "(video covers movies too). Default music."},
                "query": {"type": "string", "description": "Search terms, URL, or radio station id."},
                "playlist": {"type": "string", "description": "Saved playlist to play or edit (save, unsave, create_playlist, delete_playlist)."},
                "genre": {"type": "string", "description": "Group value for play/genres, e.g. 'Soul' (also covers 'Neo Soul'), "
                                                           "'Chill', '2010s', 'Nigeria', 'RCA'."},
                "group": {"type": "string", "enum": ["genre", "mood", "artist", "album", "label", "producer", "decade",
                                                     "year", "country", "language"],
                          "description": "What genre= names (default genre)."},
                "hours": {"type": "number", "description": "history: only items played in the last N hours (e.g. 4); "
                                                           "omit for the newest 20 regardless of age."},
                "all": {"type": "boolean", "description": "link: list several matches with their links instead of just the best one."},
            },
            "required": ["action"],
        }

    async def execute(self, call_id: str, args: Dict[str, Any]) -> ToolResult:
        import asyncio
        here = surface.active()
        action = str(args.get("action") or "").strip().lower()
        try:
            msg = await asyncio.to_thread(self._run, here, action, args)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"media failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(msg)

    @staticmethod
    def _run(here: surface.Surface, action: str, args: Dict[str, Any]) -> str:
        kind = str(args.get("kind") or "music").lower()
        query = str(args.get("query") or "").strip()
        playlist = str(args.get("playlist") or "").strip()
        genre = str(args.get("genre") or "").strip()
        group = str(args.get("group") or "genre").strip().lower()
        device = str(args.get("device") or "").strip().lower()
        if device in TV_DEVICES and action in ("play", "stop", "off", "close"):
            return MediaControlTool._run_tv(action, kind, query)

        if action == "tv_state":
            return MediaControlTool._tv_state_text()

        if action == "genres":
            if not genre:
                groups = mobile_media.tags()["groups"]
                if not groups:
                    return "No groups yet; song notes are still being generated in the background."
                if args.get("group"):
                    rows = groups.get(group) or []
                    return (f"{group.capitalize()} groups in the library: " + ", ".join(
                        f"{r['tag']} ({r['count']})" for r in rows[:30]) + ".") if rows else f"No {group} groups yet."
                from freeda_app.integrations import song_info
                return "The user's saved songs grouped (song counts):\n" + song_info.facet_summary(12)
            r = mobile_media.genre(genre, "", group)
            items = r["items"]
            if not items:
                return f"No saved songs in {group} {genre!r} yet."
            return f"{len(items)} saved songs in {group} {r['tag']}: " + "; ".join(
                f"{h['title']} ({', '.join(h['in'])})" for h in items[:40]) + "."

        if action == "info":
            hits = mobile_media.search("music", query)["items"][:1] if query else MediaControlTool._playing()
            if not hits:
                return f"No songs found for {query!r}." if query else "Nothing is playing; tell me which song."
            from freeda_app.integrations import song_info
            return song_info.describe(song_info.get(hits[0]))

        if action == "history":
            hours = 0.0
            raw_hours = args.get("hours")
            if raw_hours not in (None, ""):
                try:
                    hours = max(0.0, float(raw_hours))
                except (TypeError, ValueError):
                    hours = 0.0
            # For history, kind is an explicit filter only (unlike play, where it defaults to music).
            return MediaControlTool._history(hours=hours, kind=str(args.get("kind") or "").strip().lower())

        if action == "link":
            if not query:
                return "Tell me what to look up."
            try:
                result = mobile_media.link(kind, query, 8 if args.get("all") else 1)
            except RuntimeError as exc:
                return str(exc)
            return MediaControlTool._link_text(result, bool(args.get("all")))

        if action in SHARED:
            if action == "queue":
                return media_store.describe()
            if action == "playlists":
                return "Playlists: " + "; ".join(f"{p['name']} ({p['count']})" for p in media_store.library()) + "."
            if action in ("remove", "save", "unsave", "create_playlist", "delete_playlist"):
                said = MediaControlTool._edit(action, query, playlist)
                if said.startswith("!"):
                    return said[1:]
            elif action == "clear":
                media_store.clear_queue()
                said = "Cleared the shared queue."
            else:
                if not query:
                    return "Tell me what to add."
                hits = mobile_media.search("music", query)["items"][:1]
                if not hits:
                    return f"No songs found for {query!r}."
                media_store.enqueue(hits)
                from freeda_app.integrations import song_info
                song_info.nudge()
                said = f"Added {hits[0]['title']} to the shared queue (every Freeda device sees it)."
            here.emit("media", {"action": "sync"})
            return said

        if action in RADIO:
            if not radio_enabled():
                return "The radio player controls are off (set FREEDA_RADIO=1 to enable them)."
            if here.face == "phone":
                return "The Freeda Radio window is on Freeda Desktop; on the phone, play a station instead."
            if action == "open_radio":
                key = query.lower()
                if key:
                    stations = _stations()
                    if key not in {s["id"] for s in stations}:
                        return _not_saved(key, stations)
                return _open_desktop_radio(key)
            from freeda_app.shared import apps
            closed = apps.close_app("radio")
            return "Closed the radio player." if closed.get("closed") else "The radio player wasn't running."

        if here.face != "phone":
            if kind == "radio" and action == "play" and radio_enabled():
                key = query.lower()
                stations = _stations()
                if key and key not in {s["id"] for s in stations}:
                    return _not_saved(key, stations)
                return _open_desktop_radio(key)
            if action != "play" or kind == "radio" or playlist or genre:
                return f"On {here.label} I can only play music or video by search; {action} isn't available here."
            from freeda_app.surfaces import media_player
            return (media_player.play_music(query) if kind == "music" else media_player.play_video(query))

        if action == "play":
            if playlist:
                hits = mobile_media.playlist(playlist)["items"]
                if not hits:
                    return f"The playlist {playlist!r} is empty or doesn't exist."
                command = {"action": "play", "hits": hits, "source": f"playlist:{playlist}"}
                said = f"Playing your {playlist} playlist ({len(hits)} songs) on the phone."
            elif genre:
                r = mobile_media.genre(genre, "", group)
                hits = [{k: h[k] for k in ("title", "subtitle", "thumb", "target", "duration")} for h in r["items"]]
                if not hits:
                    return f"No saved songs in {group} {genre!r} yet."
                command = {"action": "play", "hits": hits, "source": f"{r['kind']}:{r['tag']}"}
                said = f"Playing your {r['tag']} songs ({len(hits)}) on the phone."
            elif not query:
                return "Tell me what to play."
            elif kind == "music":
                hits = mobile_media.search("music", query)["items"][:1]
                if not hits:
                    return f"No songs found for {query!r}."
                # Same as the desktop player: the song joins the shared queue and plays from there.
                start = media_store.enqueue(hits)
                command = {"action": "play", "hits": media_store.queue()["items"], "start": max(start, 0),
                           "source": "shared"}
                said = f"Playing {hits[0]['title']} on the phone; it's in the shared queue too."
            else:
                if kind == "radio" and radio_enabled() and query:
                    stations = _stations()
                    key = query.lower()
                    if key not in {s["id"] for s in stations}:
                        return _not_saved(key, stations)
                item = mobile_media.play(kind, query)
                command = {"action": "play", "item": item}
                said = f"Playing {item['title']} on the phone."
        elif action in PHONE_ONLY:
            command = {"action": action}
            said = f"Sent {action} to the phone's player."
        else:
            return f"Unknown action {action!r}."
        if not here.emit("media", command):
            return "The phone isn't reachable right now."
        return said

    @staticmethod
    def _tv_state_text() -> str:
        """Whether the TV is on, awake and in use (read-only; plays nothing)."""
        try:
            tv = _tv_module()
        except Exception as exc:  # noqa: BLE001
            return f"The Freeda TV controls aren't available: {type(exc).__name__}: {exc}"
        try:
            state = tv.tv_state()
            return tv.state_text(state)
        except Exception as exc:  # noqa: BLE001
            return f"Could not check the Freeda TV: {type(exc).__name__}: {exc}"

    @staticmethod
    def _run_tv(action: str, kind: str, query: str) -> str:
        """Play or stop on the Freeda TV via the CLI's deep-link controls.

        ``freeda_cli_tv`` resolves the query and wakes the TV over adb; its
        progress goes to stdout, which is captured here so the tool returns one
        clean line. Nothing plays when the TV is unreachable.
        """
        import contextlib
        import io
        try:
            tv = _tv_module()
        except Exception as exc:  # noqa: BLE001
            return f"The Freeda TV controls aren't available: {type(exc).__name__}: {exc}"
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                if action == "play":
                    if kind == "radio":
                        code = tv.play_radio(query or None)
                        label = query or "the default station"
                    elif kind == "music":
                        code = tv.play_target("music", query)
                        label = query
                    elif kind in ("video", "movie"):
                        code = tv.play_target("video", query)
                        label = query
                    else:
                        return (f"On the Freeda TV I can play music, radio or video; "
                                f"{kind!r} isn't supported.")
                    if code == 0:
                        return f"Playing {label} on the Freeda TV."
                else:  # stop / off / close
                    code = tv.stop()
                    if code == 0:
                        return "Stopped the Freeda TV player."
        except Exception as exc:  # noqa: BLE001
            return f"Could not reach the Freeda TV: {type(exc).__name__}: {exc}"
        lines = [line.strip() for line in (out.getvalue() or "").splitlines() if line.strip()]
        why = lines[-1][:200] if lines else ""
        return f"Could not reach the Freeda TV{f' ({why})' if why else ''}."

    @staticmethod
    def _edit(action: str, query: str, playlist: str) -> str:
        """Queue and playlist edits. A reply starting with "!" means nothing changed."""
        def match(items):
            q = query.lower()
            return next((h for h in items if q and q in f"{h['title']} {h['subtitle']}".lower()), None)

        if action == "create_playlist":
            if not playlist:
                return "!Tell me the playlist's name."
            if not media_store.playlist_create(playlist):
                return f"!There's already a playlist called {playlist!r} (or the name isn't allowed)."
            return f"Created the playlist {playlist!r}."
        if action == "delete_playlist":
            if playlist == media_store.LIKED:
                return "!Liked can't be deleted."
            if not any(p["name"] == playlist for p in media_store.library()):
                return f"!There's no playlist called {playlist!r}."
            media_store.playlist_delete(playlist)
            return f"Deleted the playlist {playlist!r}."
        if action == "remove":
            hit = match(media_store.queue()["items"])
            if not hit:
                return f"!Nothing in the shared queue matches {query!r}."
            media_store.queue_remove(hit["target"])
            return f"Removed {hit['title']} from the shared queue."
        if not playlist:
            return "!Which playlist?"
        if action == "unsave":
            hit = match(media_store.playlist(playlist))
            if not hit:
                return f"!Nothing in {playlist!r} matches {query!r}."
            media_store.playlist_remove(playlist, hit["target"])
            return f"Removed {hit['title']} from {playlist}."
        if query:
            hits = mobile_media.search("music", query)["items"][:1]
        else:
            hits = MediaControlTool._playing()
        if not hits:
            return f"!Nothing found for {query!r}." if query else "!Nothing is playing; tell me which song."
        media_store.playlist_add(playlist, hits[0])
        return f"Saved {hits[0]['title']} to {playlist}."

    @staticmethod
    def _history(limit: int = 20, hours: float = 0.0, kind: str = "") -> str:
        """What was played recently, newest first, with the position left off at.

        ``hours`` keeps only the last N hours (0 = no window) and ``kind`` narrows
        to one media kind, so listening and watching can be asked about alone.
        """
        since = time.time() - hours * 3600 if hours > 0 else 0.0
        rows = media_store.history(500 if since else limit, since=since, kind=kind)
        scope = (f" in the last {_hours_text(hours)}" if since else "") + (f" ({kind})" if kind else "")
        if not rows:
            return f"Nothing in the play history{scope} yet."
        return f"Recently played{scope} (newest first):\n" + "\n".join(
            "- " + MediaControlTool._history_line(r) for r in rows)

    @staticmethod
    def _history_line(r: Dict[str, Any]) -> str:
        title = str(r.get("title") or r.get("url") or "Unknown")
        who = str(r.get("artist") or "")
        bits = [f"{title} — {who}" if who else title]
        duration = float(r.get("duration") or 0)
        sec = float(r.get("sec") or 0)
        if r.get("completed"):
            bits.append(f"finished{f' ({_mmss(duration)})' if duration else ''}")
        elif duration > 0:
            bits.append(f"stopped at {_mmss(sec)} of {_mmss(duration)}")
        elif sec > 0:
            bits.append(f"stopped at {_mmss(sec)}")
        else:
            bits.append("started")
        updated = float(r.get("updated") or 0)
        when = _ago(updated)
        clock = _clock(updated)
        stamp = f"{clock} ({when})" if clock and when else (clock or when)
        if stamp:
            bits.append(stamp)
        k = str(r.get("kind") or "")
        device = str(r.get("device") or "")
        if k or device:
            bits.append(" / ".join(x for x in (k, device) if x))
        return " · ".join(bits)

    @staticmethod
    def _link_text(result: Dict[str, Any], many: bool) -> str:
        """The resolved playable link(s) as copy-and-open text.

        One block per item: the title, the ``Link:`` to paste into a browser,
        the stable ``Page:``, and a short note on expiry or a missing sound
        track. ``many`` (all=true) numbers them as options.
        """
        items = result.get("items") or []
        if not items:
            return f"No results for {result.get('query')!r}."
        blocks = [MediaControlTool._link_block(it, i, many) for i, it in enumerate(items, 1)]
        if not many:
            return blocks[0]
        head = f"{len(items)} options for {result.get('query')!r}:"
        return head + "\n\n" + "\n\n".join(blocks)

    @staticmethod
    def _link_block(item: Dict[str, Any], index: int, many: bool) -> str:
        title = str(item.get("title") or item.get("target") or "Untitled")
        who = str(item.get("subtitle") or "")
        prefix = f"{index}. " if many else ""
        head = prefix + (f"{title} — {who}" if who else title)
        if item.get("error"):
            return f"{head}\nCould not resolve a link: {item['error']}"
        playable = str(item.get("playable") or item.get("url") or "")
        lines = [head, f"Link: {playable}"]
        notes = MediaControlTool._link_notes(item)
        if notes:
            lines.append(f"({'; '.join(notes)})")
        audio = str(item.get("audio") or "")
        muxed_quality = any(q.get("muxed") for q in item.get("qualities") or [])
        # The link carries sound unless we fell back to a video-only stream.
        if audio and not muxed_quality and playable == str(item.get("url") or ""):
            lines.append(f"Audio track: {audio}")
        page = str(item.get("page") or item.get("target") or "")
        if page and page != playable and item.get("kind") != "radio":
            lines.append(f"Page: {page}")
        return "\n".join(lines)

    @staticmethod
    def _link_notes(item: Dict[str, Any]) -> list:
        """Short caveats for a resolved link: scope, sound and expiry."""
        notes: list = []
        if item.get("kind") == "radio":
            notes.append("live stream")
        if item.get("browser_page"):
            notes.append("open in any browser")
        if item.get("lan_only"):
            notes.append("only on your own network, while Freeda is running")
        if item.get("playable_hls"):
            notes.append("HLS")
        expires = float(item.get("expires") or 0)
        if expires > 0:
            notes.append(f"valid {MediaControlTool._link_validity(expires)}")
        return notes

    @staticmethod
    def _link_validity(seconds: float) -> str:
        """A tidy "~6 hours" / "~30 minutes" / "~3 days" for a link's life left.

        Seconds are rounded to the nearest half hour (a 6h link reads as "~6
        hours", not "~5.99997 hours"), then to whole days past two days.
        """
        hours = seconds / 3600
        if hours < 1:
            mins = max(1, int(round(seconds / 60)))
            return f"~{mins} minute{'s' if mins != 1 else ''}"
        if hours < 48:
            hours = round(hours * 2) / 2
            return f"~{hours:g} hour{'' if hours == 1 else 's'}"
        return f"~{round(hours / 24):g} days"

    @staticmethod
    def _playing() -> list:
        """The song most recently started on any device, as a one-hit list (or [])."""
        devices = media_store.queue()["devices"].values()
        playing = sorted((d for d in devices if d.get("playing") and d.get("url")),
                         key=lambda d: d.get("at", 0), reverse=True)
        return [{"title": playing[0]["title"], "subtitle": playing[0].get("artist", ""),
                 "target": playing[0]["url"]}] if playing else []
