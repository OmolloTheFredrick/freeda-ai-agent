"""Standalone Freeda video player (pywebview).

A single frameless glass window: paste a link or search, quality + speed menu,
captions (CC), Up Next, autoplay-next, loop, a MAX mode that grows the window to
~92% of the screen (press the expand button, double-click the video, or press M;
Esc leaves), and a true full screen mode (press the full screen button or F).
In mini mode the video keeps playing inside the little thumbnail. It reuses the
media hub's video window, yt-dlp resolver, and JS bridge from ``media_player`` -
but it opens the video window on its own, without the dock or the mini_orb
window-level juggling, so it starts as quickly as possible.

Run it directly::

    python video_player.py                       # full player
    python video_player.py https://youtu.be/...  # open with a video
    python video_player.py "lofi beats"          # open with a search
    python video_player.py --mini                # compact bar

It needs neither the inference backend nor any model.
"""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from freeda_app.shared import macos_app

# Dock identity (macOS): re-exec into a real "Freeda Video.app" so the tile is
# named and iconed instead of showing the generic Python rocket. The movie
# player gets its own, so the video and movie apps are distinct in the Dock.
VIDEO_IDENTITY = macos_app.Identity(
    name="Freeda Video",
    bundle_id="ai.freeda.video",
    icons=("video-icon.png", "freeda-avatar.png"),
    script=__file__,
)
MOVIE_IDENTITY = macos_app.Identity(
    name="Freeda Movie",
    bundle_id="ai.freeda.movie",
    icons=("movie-icon.png", "video-icon.png", "freeda-avatar.png"),
    script=__file__,
)

_MODE_WORDS = {"mini", "--mini", "-m"}


def main(argv: Optional[List[str]] = None) -> None:
    """Open the video player. ``mini``/``--mini`` opens the compact bar."""
    from freeda_app.surfaces import media_player          # local import keeps this module a thin shell
    import webview

    parser = argparse.ArgumentParser(prog="video_player.py", description="Freeda standalone video player.")
    parser.add_argument("target", nargs="*", help="A video URL or search to open.")
    parser.add_argument("--mini", "-m", action="store_true", help="Open the compact bar.")
    parser.add_argument("--movies", action="store_true",
                        help="Open as the movie player (catalogue search built in).")
    parser.add_argument("--debug", "-d", action="store_true", help="Stream WebKit diagnostics.")
    raw = list(sys.argv if argv is None else argv)
    args = parser.parse_args(raw[1:])

    # Dock identity before the hub reads the screens (which starts AppKit):
    # adopt() may re-exec into a real "Freeda Video.app" or, in catalogue mode,
    # "Freeda Movie.app".
    identity = MOVIE_IDENTITY if args.movies else VIDEO_IDENTITY
    identity.adopt(raw[1:])
    identity.prepare()

    words = [w for w in args.target if w.strip()]
    mini = bool(args.mini)
    if words and words[0].strip().lower() in _MODE_WORDS:
        mini = True
        words = words[1:]
    target = " ".join(words).strip()

    hub = media_player.HUB
    hub.standalone = True         # no dock window, no mini_orb level juggling
    hub.state["mini"]["video"] = mini
    hub.movie_mode = bool(args.movies)
    if target:
        hub._pending_video = target
    hub.open_video()

    # An in-place restart (SIGHUP from `freeda video|movie restart`) re-execs
    # this script and reopens the window where it was (see ``inplace_restart``).
    # ``mode`` keys the remembered geometry by full/mini so the two layouts can
    # never restore each other's rectangle.
    from freeda_app.runtime import inplace_restart
    inplace_restart.track(lambda: media_player.window_rect(hub.video))
    inplace_restart.install(
        "movie" if args.movies else "video",
        mode=lambda: "mini" if hub.state["mini"].get("video") else "full",
    )

    webview.start(debug=args.debug)


if __name__ == "__main__":
    main()