"""Standalone Freeda music player (pywebview).

A single frameless glass window: queue ("Now Playing"), search / paste a
link or playlist, shuffle, repeat, volume, like, media keys, and
self-healing expired streams. It shares its shell with the video / dock
widgets through ``media_core`` and reuses the media hub's bridge and the
yt-dlp resolver from ``media_player`` - but it opens the music window on
its own, without the dock or the mini_orb window-level juggling, so it
starts as quickly as possible.

Run it directly::

    python music_player.py          # full player
    python music_player.py mini     # compact bar

It needs neither the inference backend nor any model.
"""
from __future__ import annotations

import sys
from typing import List, Optional

from freeda_app.shared import macos_app
from freeda_app.integrations.media_core import _page
from freeda_app.paths import repo_root

# Dock identity (macOS): re-exec into a real "Freeda Music.app" so the tile is
# named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Music",
    bundle_id="ai.freeda.music",
    icons=("music-icon.png", "freeda-avatar.png"),
    script=__file__,
)


MUSIC_CSS = (repo_root() / "assets" / "music_player.css").read_text(encoding="utf-8")

MUSIC_BODY = r"""
<div id="wrap">
  <div id="head">
    <div class="drag pywebview-drag-region"><div class="hicon" data-i="music"></div><span class="ttl">Music Player</span></div>
    <div class="grow pywebview-drag-region"></div>
    <div class="btns">
      <button class="cbtn" id="askbtn" title="Ask Freeda about the music (Cmd+K)" data-i="spark"></button>
      <button class="cbtn" id="addbtn" title="Search or add (Cmd+L)" data-i="plus"></button>
      <button class="cbtn" id="minimode" title="Mini player" data-i="pip"></button>
      <button class="cbtn" id="minbtn" title="Minimise" data-i="min"></button>
      <button class="cbtn" id="closebtn" title="Close" data-i="close"></button>
    </div>
  </div>
  <form class="bar" id="addbar" hidden>
    <input type="text" id="q" placeholder="Search songs, or paste a YouTube link or playlist…" autocomplete="off">
    <button id="go" type="submit">Go</button>
  </form>
  <form class="bar" id="askbar" hidden>
    <input type="text" id="askq" placeholder="Ask about this song, or say “queue 5 more like this”…" autocomplete="off">
    <button id="askgo" type="submit">Ask</button>
  </form>
  <div id="askout" hidden></div>
  <div id="card">
    <img id="art" alt="">
    <div id="meta">
      <div class="r1"><div id="tt">Nothing playing</div>
        <button class="ibtn heart" id="heart" title="Like" data-i="heart"></button>
        <button class="ibtn" id="infob" title="Song info (I)" data-i="info"></button>
        <button class="ibtn" id="dots" title="More" data-i="dots"></button></div>
      <div id="ar" class="dim">Search or paste a link to start</div>
      <div id="al"></div>
      <div id="st"></div>
      <div id="seekrow"><input type="range" id="seek" min="0" max="1000" value="0" step="1">
        <div id="times"><span id="cur">0:00</span> / <span id="dur">0:00</span></div></div>
    </div>
  </div>
  <div id="ctrls">
    <button class="ibtn" id="shuf" title="Shuffle (S)" data-i="shuffle"></button>
    <button class="ibtn" id="prev" title="Previous (P)" data-i="prev"></button>
    <button id="pp" title="Play / pause (Space)"></button>
    <button class="ibtn" id="nxt" title="Next (N)" data-i="next"></button>
    <button class="ibtn" id="rep" title="Repeat (R)" data-i="repeat"></button>
  </div>
  <div id="volrow"><button class="ibtn" id="mutebtn" title="Mute (Up/Down adjusts)"></button>
    <input type="range" id="vol" min="0" max="100" value="80"><span id="vpct">80%</span></div>
  <div id="lhead"><div id="tabs"></div><span class="r" id="lright"></span></div>
  <div id="fbar" hidden></div>
  <div id="list"></div>
  <div id="info" hidden>
    <div id="ihead"><div class="drag pywebview-drag-region"><div class="hicon" data-i="info"></div><span id="ititle">Song info</span></div>
      <button class="cbtn" id="iask" title="Ask about this song" data-i="spark"></button>
      <button class="cbtn" id="iclose" title="Close (Esc)" data-i="close"></button></div>
    <div id="ibody"></div>
  </div>
  <div id="dlg" hidden></div>
  <div class="menu" id="menu" hidden></div>
  <div id="toast"></div>
  <audio id="a" preload="auto"></audio>
</div>
<div id="mini">
  <img class="mart" id="mart" title="Expand" alt="">
  <div class="mmid">
    <div class="mdrag pywebview-drag-region"><div class="mtt" id="mtt">Nothing playing</div><div class="mar" id="mar"></div></div>
    <input type="range" id="mseek" min="0" max="1000" value="0" step="1">
    <div class="mrow"><span class="mtm"><span id="mcur">0:00</span> / <span id="mdur">0:00</span></span><canvas id="wave"></canvas></div>
  </div>
  <div class="mctl">
    <button class="ibtn" id="mprev" title="Previous" data-i="prev"></button>
    <button class="mpp" id="mpp" title="Play / pause"></button>
    <button class="ibtn" id="mnext" title="Next" data-i="next"></button>
    <button class="mx" id="mx" title="Close" data-i="close"></button>
  </div>
</div>
"""


MUSIC_JS = (repo_root() / "assets" / "music_player.js").read_text(encoding="utf-8")


MUSIC_PAGE = _page("Freeda Music", MUSIC_CSS, MUSIC_BODY, MUSIC_JS)


def main(argv: Optional[List[str]] = None) -> None:
    """Open the music player. ``mini``/``--mini`` opens the compact bar."""
    raw = list(sys.argv if argv is None else argv)
    args = [a.strip().lower() for a in raw[1:]]
    flags = set(args)
    if flags & {"-h", "--help", "help"}:
        print(__doc__)
        return

    # Dock identity before touching the hub (which reads the screens and so
    # starts AppKit): adopt() may re-exec into a real "Freeda Music.app".
    IDENTITY.adopt(raw[1:])
    IDENTITY.prepare()

    from freeda_app.surfaces import media_player          # local import keeps this module a thin shell
    import webview

    mini = bool(flags & {"mini", "--mini", "-m"})
    debug = bool(flags & {"--debug", "-d"})

    hub = media_player.HUB
    hub.standalone = True         # no dock window, no mini_orb level juggling
    hub.state["mini"]["music"] = mini
    media_player.open_music()

    # An in-place restart (SIGHUP from `freeda music restart`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    # ``mode`` keys the remembered geometry by full/mini so the two layouts can
    # never restore each other's rectangle.
    from freeda_app.runtime import inplace_restart
    inplace_restart.track(lambda: media_player.window_rect(hub.music))
    inplace_restart.install(
        "music",
        mode=lambda: "mini" if hub.state["mini"].get("music") else "full",
    )

    webview.start(debug=debug)


if __name__ == "__main__":
    main()
