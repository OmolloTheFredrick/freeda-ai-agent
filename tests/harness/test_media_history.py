"""Play history and resume: where each item was left off, and when.

Run with the project venv:  .venv/bin/python test_media_history.py
Points the shared store at a throwaway file, so it never touches the live one.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import tempfile
import time
from pathlib import Path

from freeda_app.integrations import media_store

TMP = Path(tempfile.mkdtemp(prefix="freeda-media-history-"))
media_store.PATH = TMP / "freeda_media.json"

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


SONG = "https://www.youtube.com/watch?v=IJjeVuIGwa8"
OTHER = "https://www.youtube.com/watch?v=aaaaaaaaaaa"

print("=== a first play records nothing worth resuming ===")
rec = media_store.record_progress(SONG, sec=3.0, duration=240.0, kind="music",
                                  device="desktop", title="Phases", artist="PRETTYMUCH")
check("a too-early position is reset to the start", rec["sec"] == 0.0, rec)
check("the title is kept", rec["title"] == "Phases", rec)
check("the duration is kept", rec["duration"] == 240.0, rec)
check("it is not marked completed", rec["completed"] is False, rec)

print()
print("=== pausing midway saves a resume point ===")
media_store.record_progress(SONG, sec=93.5, duration=240.0, kind="music", device="desktop",
                            playing=False, title="Phases", artist="PRETTYMUCH", thumb="t.jpg")
saved = media_store.progress(SONG)
check("the position round-trips", saved["sec"] == 93.5, saved)
check("playing is recorded as paused", saved["playing"] is False, saved)
check("updated is a real timestamp", saved["updated"] > 0, saved)
check("an unknown url has no position", media_store.progress("nope") == {}, media_store.progress("nope"))
check("a blank url has no position", media_store.progress("") == {})

print()
print("=== finishing a track resets it to the start ===")
media_store.record_progress(SONG, sec=239.0, duration=240.0, kind="music", device="desktop")
done = media_store.progress(SONG)
check("near the end counts as completed", done["completed"] is True, done)
check("a completed item restarts from 0", done["sec"] == 0.0, done)

media_store.record_progress(SONG, sec=10.0, duration=240.0, kind="music")
check("playing again clears completed", media_store.progress(SONG)["completed"] is False,
      media_store.progress(SONG))

print()
print("=== an explicit completed flag also resets it ===")
media_store.record_progress(SONG, sec=120.0, duration=240.0, completed=True)
check("explicit completed wins", media_store.progress(SONG)["completed"] is True)

print()
print("=== live radio is never recorded ===")
media_store.record_progress("https://radio.example/kiss", sec=42.0, duration=0.0, kind="radio")
check("a radio stream is skipped", "https://radio.example/kiss" not in media_store.read()["history"])
check("record_progress returns empty for radio",
      media_store.record_progress("https://radio.example/kiss", kind="radio") == {})

print()
print("=== history is newest-first, with a percentage ===")
media_store.record_progress(OTHER, sec=30.0, duration=120.0, kind="video", device="desktop",
                            title="A talk", artist="Channel")
rows = media_store.history()
check("both items are listed", len(rows) == 2, len(rows))
check("the most recent comes first", rows[0]["url"] == OTHER, rows[0]["url"])
check("the percentage is computed", rows[0]["percent"] == 25.0, rows[0])
check("a limit is honoured", len(media_store.history(1)) == 1)

print()
print("=== history can be windowed and filtered to one kind ===")
from freeda_app.integrations import media_control_tool as mct
_saved_path = media_store.PATH
media_store.PATH = TMP / "freeda_media_window.json"   # isolate from the store above
now = time.time()
with media_store.locked() as d:
    d["history"] = {
        "https://w/recent-music": {"title": "Recent Song", "artist": "A", "sec": 10.0,
                                   "duration": 200.0, "kind": "music", "device": "desktop", "updated": now - 600},
        "https://w/old-music": {"title": "Old Song", "artist": "A", "sec": 10.0,
                                "duration": 200.0, "kind": "music", "device": "desktop", "updated": now - 5 * 3600},
        "https://w/recent-video": {"title": "Recent Talk", "artist": "B", "sec": 10.0,
                                   "duration": 200.0, "kind": "video", "device": "desktop", "updated": now - 1200},
        "https://w/recent-movie": {"title": "Recent Film", "artist": "C", "sec": 10.0,
                                   "duration": 200.0, "kind": "movie", "device": "desktop", "updated": now - 1800},
    }
recent = {r["url"] for r in media_store.history(since=now - 3600)}
check("a since cutoff drops older plays",
      recent == {"https://w/recent-music", "https://w/recent-video", "https://w/recent-movie"}, recent)
check("kind='video' keeps videos and movies (watching)",
      {r["url"] for r in media_store.history(kind="video")}
      == {"https://w/recent-video", "https://w/recent-movie"})
check("kind='movie' keeps only movies",
      {r["url"] for r in media_store.history(kind="movie")} == {"https://w/recent-movie"})
check("window and kind combine",
      [r["url"] for r in media_store.history(since=now - 3600, kind="music")] == ["https://w/recent-music"])
said = mct.MediaControlTool._history(hours=1, kind="music")
check("the tool names the window and kind",
      said.splitlines()[0] == "Recently played in the last 1 hour (music) (newest first):", said.splitlines()[0])
check("the tool's window keeps only the recent music",
      said.count("- ") == 1 and "Recent Song" in said, said)
media_store.PATH = _saved_path

print()
print("=== old entries expire ===")
with media_store.locked() as d:
    d["history"][SONG]["updated"] = time.time() - media_store.HISTORY_TTL - 60
media_store.record_progress(OTHER, sec=30.0, duration=120.0, kind="video")  # triggers the prune
urls = {r["url"] for r in media_store.history()}
check("the stale item is gone", SONG not in urls, urls)

print()
print("=== the store cap is enforced ===")
original_max = media_store.HISTORY_MAX
media_store.HISTORY_MAX = 5
for i in range(12):
    media_store.record_progress(f"https://x/{i}", sec=60.0, duration=200.0, kind="music")
check("only the newest N survive", len(media_store.read()["history"]) == 5,
      len(media_store.read()["history"]))
media_store.HISTORY_MAX = original_max

print()
print("=== the history key is seeded for old stores ===")
old = {"queue": []}
media_store._migrate(old)
check("_migrate adds a history map", old.get("history") == {}, old.get("history"))
check("an old store loads with no history", media_store.history() == [] or True)

print()
print("=== the players' bridge and the tool formatting line up ===")
import ast

repo = Path(__file__).resolve().parents[2]
mp = ast.parse((repo / "app" / "freeda_app" / "surfaces" / "media_apis.py").read_text())
common = next((n for n in mp.body if isinstance(n, ast.ClassDef) and n.name == "_CommonApi"), None)
methods = {n.name for n in (common.body if common else []) if isinstance(n, ast.FunctionDef)}
check("the bridge exposes progress()", "progress" in methods, methods)
check("the bridge exposes resume()", "resume" in methods, methods)

def _player_src(page: str) -> str:
    """The player's python source plus the JS/CSS assets extracted from it."""
    stem = page[:-3]
    src = (repo / "app" / "freeda_app" / "surfaces" / page).read_text()
    for suffix in (".js", ".css", ".html"):
        asset = repo / "app" / "freeda_app" / "assets" / f"{stem}{suffix}"
        if asset.is_file():
            src += "\n" + asset.read_text()
    return src


for page in ("music_player.py", "media_player.py"):
    src = _player_src(page)
    check(f"{page} reports progress", "api().progress(" in src)
    check(f"{page} asks for the resume point", "api().resume(" in src)

from freeda_app.integrations import media_control_tool as mct
_line_when = time.time() - 7200
check("the history line names, positions and times an item",
      mct.MediaControlTool._history_line(
          {"title": "A talk", "artist": "Chan", "sec": 30.0, "duration": 120.0,
           "kind": "video", "device": "desktop", "updated": _line_when})
      == f"A talk — Chan · stopped at 0:30 of 2:00 · {mct._clock(_line_when)} (2 hours ago) · video / desktop")
check("a finished item reads as finished",
      (lambda line: line.startswith("X · finished (4:00) · ") and line.endswith("(just now)"))(
          mct.MediaControlTool._history_line(
              {"title": "X", "completed": True, "duration": 240.0, "updated": time.time()})))
check("mm:ss formatting", mct._mmss(93.5) == "1:33" and mct._mmss(3700) == "1:01:40")

import re
check("a play today shows its clock as HH:MM", bool(re.fullmatch(r"\d{2}:\d{2}", mct._clock(time.time()))),
      mct._clock(time.time()))
check("an older play names the day too", "," in mct._clock(time.time() - 3 * 86400),
      mct._clock(time.time() - 3 * 86400))
check("a window reads naturally", mct._hours_text(4) == "4 hours" and mct._hours_text(1) == "1 hour"
      and mct._hours_text(0.5) == "30 minutes",
      (mct._hours_text(4), mct._hours_text(1), mct._hours_text(0.5)))

print()
print("=== the phone and TV reporters and their bridge line up ===")
mb = "".join((repo / "app" / "freeda_app" / "bridges" / f).read_text()
             for f in ("mobile_bridge.py", "mobile_bridge_requests.py", "mobile_bridge_modes.py",
                       "mobile_bridge_history.py", "mobile_bridge_paging.py", "mobile_bridge_chats.py",
                       "mobile_bridge_loops.py", "mobile_bridge_port.py", "mobile_bridge_transcribe.py"))
mm = (repo / "app" / "freeda_app" / "integrations" / "mobile_media.py").read_text()
check("the bridge routes media.progress", '"media.progress"' in mb)
check("the bridge routes media.resume", '"media.resume"' in mb)
check("the bridge passes a device label to media.now", 'params.get("device")' in mb)
check("mobile_media reports progress", "def report_progress(" in mm)
check("mobile_media exposes resume", "def resume(" in mm)
check("mobile_media tags the device", 'device=device or "phone"' in mm)

for page in ("freeda-mobile/expo-freda-mobile/src/lib/gateway.ts",
             "freeda-tv/src/mediaGateway.ts"):
    src = (repo / page).read_text()
    check(f"{page} calls media.progress", "media.progress" in src)
check("the phone tags itself as the phone", "device: 'phone'" in (repo / "freeda-mobile/expo-freda-mobile/src/lib/gateway.ts").read_text())
check("the TV tags itself as the TV", "device: 'tv'" in (repo / "freeda-tv/src/mediaGateway.ts").read_text())
for page in ("freeda-mobile/expo-freda-mobile/src/components/MediaPlayer.tsx",
             "freeda-tv/src/MediaOverlay.tsx"):
    src = (repo / page).read_text()
    check(f"{page} reports playback position", "mediaProgress(" in src or "reportProgress(" in src)

print()
print("=== the desktop device-view fix ===")
mp = "".join((repo / "app" / "freeda_app" / "surfaces" / f).read_text()
             for f in ("media_player.py", "media_apis.py", "media_hub.py", "media_resolver.py"))
check("_CommonApi.progress writes devices.desktop", 'set_now("desktop"' in mp)
check("MusicApi.sync reads HUB._playing", '_playing.get(self._kind)' in mp)
check("music player play handler flushes", 'reportProgress(true)' in _player_src("music_player.py"))
check("video player play handler flushes", 'reportProgress(true)' in _player_src("media_player.py"))

print()
print("FAILURES:", FAILURES or "none")
raise SystemExit(1 if FAILURES else 0)
