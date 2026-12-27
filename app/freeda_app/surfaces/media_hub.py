"""The media hub: window ownership for the music and video surfaces.

Extracted wholesale from ``media_player`` — window geometry, docking, state
persistence and the open/close lifecycle. Constants, helpers and the API
classes resolve lazily through ``_mp()`` since several of them are defined
after the hub in the facade.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import webview

from freeda_app.integrations import media_store
from freeda_app.runtime import inplace_restart
from freeda_app.surfaces.media_resolver import Resolver


def _mp():
    import sys
    return sys.modules.get("freeda_app.surfaces.media_player") or sys.modules.get("media_player") or __import__("freeda_app.surfaces.media_player", fromlist=["x"])

class MediaHub:
    def __init__(self) -> None:
        self.res = Resolver()
        self.music: Optional[webview.Window] = None
        self.video: Optional[webview.Window] = None
        self.dock: Optional[webview.Window] = None
        self.dock_anchor: Optional[Callable[[], tuple]] = None
        self._geo: Dict[str, Optional[tuple]] = {"music": None, "video": None}   # full-size rect while mini/max
        self._fs: Dict[str, bool] = {"video": False}                             # native fullscreen state (video)
        self._playing: Dict[str, bool] = {}
        self.stop_event: Optional[threading.Event] = None
        self.screen: Optional[Callable[[], Dict[str, int]]] = None
        self.window_kwargs: Dict[str, Any] = {"transparent": True}
        self._lock = threading.RLock()
        self._active = "music"
        self._autoplay_music = False
        self._pending_video = ""
        # Set by video_player.py --movies: the window opens as the movie player
        # (a catalogue search built into the normal video page).
        self.movie_mode = False
        # Standalone players (music_player.py) want one window and nothing else:
        # no dock window and no mini_orb level juggling, both of which add
        # startup cost and import Quartz.
        self.standalone = False
        self.state = self._load()

    # -- persistence
    def _load(self) -> Dict[str, Any]:
        state = json.loads(json.dumps(_mp()._DEFAULT_STATE))
        try:
            data = json.loads(_mp().STATE_PATH.read_text())
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in state and isinstance(state[k], dict) and isinstance(v, dict):
                        state[k].update(v)
                    elif k in state:
                        state[k] = v
        except (OSError, ValueError):
            pass
        return state

    def _save(self) -> None:
        # Other processes (the phone, Freeda's tools) write the queue and the
        # shared library too, so only this window's own settings are saved here.
        # The queue itself goes through ``media_store`` (see ``_mp().MusicApi.sync``).
        try:
            with media_store.locked() as disk:
                for k, v in self.state.items():
                    if k not in media_store.SHARED_KEYS and k not in ("queue", "index"):
                        disk[k] = v
            self.reload_shared()
        except OSError:
            pass

    def reload_shared(self) -> None:
        """Adopt the queue, likes and playlists as the other devices left them."""
        disk = media_store.read()
        for k in (*media_store.SHARED_KEYS, "queue"):
            self.state[k] = disk.get(k, self.state.get(k))

    # -- geometry
    def _surface_name(self, kind: str) -> str:
        """The ``inplace_restart`` name for this window.

        Movie and video share ``video_player.py``, so the kind alone is not
        enough: the CLI records them separately and the window is reopened the
        same way, so honour ``movie_mode``.
        """
        if kind == "music":
            return "music"
        return "movie" if self.movie_mode else "video"

    def _area(self) -> Dict[str, int]:
        if self.screen:
            try:
                return self.screen()
            except Exception:  # noqa: BLE001
                pass
        try:
            s = webview.screens[0]
            return {"ux": 0, "uy": 38, "uw": int(s.width), "uh": int(s.height) - 110}
        except Exception:  # noqa: BLE001
            return {"ux": 0, "uy": 38, "uw": 1512, "uh": 870}

    def _default_geometry(self, kind: str) -> tuple:
        a = self._area()
        mw, mh = _mp().MUSIC_SIZE
        vw, vh = _mp().VIDEO_SIZE
        mh, vh = min(mh, a["uh"] - 20), min(vh, a["uh"] - 20)
        total = mw + _mp().WINDOW_GAP + vw
        x0 = a["ux"] + max(10, (a["uw"] - total) // 2)
        if kind == "music":
            return x0, a["uy"] + max(10, (a["uh"] - mh) // 2), mw, mh
        return x0 + mw + _mp().WINDOW_GAP, a["uy"] + max(10, (a["uh"] - vh) // 2), vw, vh

    # -- windows
    def configure(self, *, screen_area: Optional[Callable[[], Dict[str, int]]] = None,
                  stop_event: Optional[threading.Event] = None,
                  window_kwargs: Optional[Dict[str, Any]] = None,
                  dock_anchor: Optional[Callable[[], tuple]] = None) -> None:
        self.dock_anchor = dock_anchor
        self.screen = screen_area
        self.stop_event = stop_event
        if window_kwargs:
            self.window_kwargs = dict(window_kwargs)

    @staticmethod
    def _js(win: Optional[webview.Window], code: str) -> None:
        if win is None:
            return
        try:
            win.evaluate_js(code)
        except Exception:  # noqa: BLE001
            pass

    def _raise(self, win: webview.Window, role: str) -> None:
        """Match the launcher's native window levels: players above the widgets, dock above the globe."""
        if self.standalone:
            return
        try:
            from freeda_app.surfaces import mini_orb
            level = mini_orb.LEVEL_ORB + 1 if role == "dock" else mini_orb.LEVEL_FRONT
            ns = mini_orb._ns_window(win)
            if ns is None:
                return

            def work() -> None:
                ns.setCollectionBehavior_(mini_orb._BEHAVIOR)
                ns.setLevel_(level)
                ns.orderFrontRegardless()

            mini_orb._on_main(work)
        except Exception:  # noqa: BLE001  (not on macOS, or mini_orb unavailable: pywebview's on_top is enough)
            pass

    def relayout_dock(self) -> None:
        self._refresh_dock()

    def _mini_geometry(self, kind: str) -> tuple:
        a = self._area()
        w, h = _mp().MINI_SIZE[kind]
        w = min(w, a["uw"] - 20)
        pos = self.state.get("mini_pos", {}).get(kind)
        if pos:
            x, y = int(pos[0]), int(pos[1])
        else:
            x = a["ux"] + (a["uw"] - w) // 2
            y = a["uy"] + int(a["uh"] * 0.10)
            if kind == "video" and self.state["mini"].get("music"):
                y += _mp().MINI_SIZE["music"][1] + _mp().MINI_GAP
        x = max(a["ux"], min(x, a["ux"] + a["uw"] - w))
        y = max(a["uy"], min(y, a["uy"] + a["uh"] - h))
        return x, y, w, h

    def _remember_pos(self, kind: str, win: webview.Window) -> None:
        if not self.state["mini"].get(kind):
            return
        try:
            self.state["mini_pos"][kind] = [int(win.x), int(win.y)]
            self._save()
        except Exception:  # noqa: BLE001
            pass

    def _open(self, kind: str) -> webview.Window:
        with self._lock:
            existing = self.music if kind == "music" else self.video
            if existing is not None:
                try:
                    existing.restore()
                    existing.show()
                except Exception:  # noqa: BLE001
                    pass
                return existing
            is_music = kind == "music"
            mini = bool(self.state["mini"].get(kind))
            surface = self._surface_name(kind)
            if mini:
                self._geo[kind] = self._default_geometry(kind)
                x, y, w, h = self._mini_geometry(kind)
                if self.standalone:
                    # Reopen where an in-place restart left the mini bar. The
                    # geometry is keyed by mode, so this file only ever holds a
                    # mini rectangle.
                    saved = inplace_restart.saved_geometry(f"{surface}-mini")
                    if saved and saved["height"] <= _mp().MINI_SIZE[kind][1]:
                        x, y, w, h = (saved["x"], saved["y"],
                                      saved["width"], saved["height"])
            else:
                x, y, w, h = self._default_geometry(kind)
                if self.standalone:
                    # Reopen where an in-place restart left the full player.
                    # The geometry is keyed by mode, and the height guard makes
                    # a stray mini-sized rect fall back to the full default, so
                    # a restart that happened while minimised can never strand
                    # the full window at the mini bar's size.
                    saved = inplace_restart.saved_geometry(f"{surface}-full")
                    if saved and saved["height"] > _mp().MINI_SIZE[kind][1]:
                        x, y, w, h = (saved["x"], saved["y"],
                                      saved["width"], saved["height"])
            page = _mp().MUSIC_PAGE if is_music else _mp().VIDEO_PAGE
            if mini:
                page = page.replace("<body>", '<body class="mini">', 1)
            win = webview.create_window(
                "Freeda Music" if is_music else "Freeda Video",
                html=page,
                js_api=_mp().MusicApi() if is_music else _mp().VideoApi(),
                x=x, y=y, width=w, height=h,
                min_size=(300, 90),            # small enough for the mini bar; the page enforces sane layouts
                # Not always-on-top: the player is a normal window the owner can
                # send behind or bring forward, exactly like the terminal window
                # (decision 0133). The standalone shells set ``standalone``, so
                # the mini_orb level juggling in ``_raise`` is skipped for them.
                frameless=True, easy_drag=False, resizable=True, on_top=False,
                **self.window_kwargs,
            )
            win.events.closed += lambda: self._on_closed(kind, win)
            win.events.loaded += lambda: self._raise(win, "player")
            if not is_music:
                # pywebview reports native fullscreen transitions (including Esc
                # and the green window button) as maximized/restored.
                win.events.maximized += lambda: self._native_fullscreen(win, True)
                win.events.restored += lambda: self._native_fullscreen(win, False)
            if is_music:
                self.music = win
            else:
                self.video = win
        self._refresh_dock()
        return win

    def _on_closed(self, kind: str, win: webview.Window) -> None:
        with self._lock:
            if kind == "music" and self.music is win:
                self.music = None
            elif kind == "video" and self.video is win:
                self.video = None
            else:
                return
            self._geo[kind] = None
            self._playing[kind] = False
            if kind in self._fs:
                self._fs[kind] = False
            self.state["mini"][kind] = False      # reopen as the full player next time
            self._save()
        threading.Thread(target=self._refresh_dock, daemon=True).start()

    # -- dock: one round chip per open player, left of the launcher orb
    def _dock_geometry(self, n: int) -> tuple:
        w = n * _mp().DOCK_BTN + (n - 1) * _mp().DOCK_GAP + 2 * _mp().DOCK_PAD
        h = _mp().DOCK_BTN + 2 * _mp().DOCK_PAD
        a = self._area()
        right, y = a["ux"] + a["uw"] - 115, a["uy"] + a["uh"] - 94      # just left of the bottom-right globe
        if self.dock_anchor:
            try:
                right, y = self.dock_anchor()
            except Exception:  # noqa: BLE001
                pass
        return int(right - w), int(y), w, h

    def _refresh_dock(self) -> None:
        if self.standalone:
            return
        with self._lock:
            kinds = [k for k, w in (("music", self.music), ("video", self.video)) if w is not None]
            info = {k: {"mini": bool(self.state["mini"].get(k)), "playing": bool(self._playing.get(k))} for k in kinds}
            if not kinds:
                dock, self.dock = self.dock, None
                if dock is not None:
                    try:
                        dock.destroy()
                    except Exception:  # noqa: BLE001
                        pass
                return
            x, y, w, h = self._dock_geometry(len(kinds))
            if self.dock is None:
                win = webview.create_window(
                    "Freeda Media Dock", html=_mp().DOCK_PAGE.replace("__INFO__", json.dumps(info)), js_api=_mp().DockApi(),
                    x=x, y=y, width=w, height=h, min_size=(40, 40),
                    frameless=True, easy_drag=False, resizable=False, on_top=True, **self.window_kwargs,
                )
                win.events.closed += lambda: setattr(self, "dock", None) if self.dock is win else None
                win.events.loaded += lambda: self._raise(win, "dock")
                self.dock = win
            else:
                self._js(self.dock, f"setInfo({json.dumps(info)})")
                try:
                    self.dock.resize(w, h)
                    self.dock.move(x, y)
                except Exception:  # noqa: BLE001
                    pass

    # -- mini mode
    def set_mini(self, kind: str, on: bool) -> bool:
        win = self.music if kind == "music" else self.video
        if win is None:
            return False
        try:
            if on:
                if self._geo[kind] is None:
                    self._geo[kind] = (win.x, win.y, win.width, win.height)
                self.state["mini"][kind] = True
                x, y, w, h = self._mini_geometry(kind)
            else:
                self._remember_pos(kind, win)
                self.state["mini"][kind] = False
                x, y, w, h = self._geo[kind] or self._default_geometry(kind)
                self._geo[kind] = None
            win.resize(w, h)
            win.move(x, y)
        except Exception:  # noqa: BLE001
            return False
        self._save()
        self._refresh_dock()
        return True

    def toggle_mini(self, kind: str) -> None:
        self._js(self.music if kind == "music" else self.video, "toggleMini()")

    def open_music(self) -> None:
        self._open("music")

    def open_video(self) -> None:
        self._open("video")

    def present(self, kind: str) -> bool:
        """Bring a player window that already exists to the front.

        True when there was one to raise, so callers can fall back to opening a
        player elsewhere. The window is restored and shown first, because
        ``_raise`` only lifts what is already on screen.
        """
        win = self.music if kind == "music" else self.video
        if win is None:
            return False
        try:
            win.restore()
            win.show()
        except Exception:  # noqa: BLE001
            pass
        self._raise(win, "player")
        return True

    def close_window(self, kind: str) -> None:
        win = self.music if kind == "music" else self.video
        if win is not None:
            self._remember_pos(kind, win)
            # Defer: destroying inside the JS-API call would stop the run loop
            # before pywebview delivers the call's return value, leaving its
            # non-daemon bridge thread stuck and the process unable to exit.
            _mp().destroy_soon(win)

    def close_all(self) -> None:
        for kind in ("music", "video"):
            self.close_window(kind)
        dock, self.dock = self.dock, None
        if dock is not None:
            try:
                dock.destroy()
            except Exception:  # noqa: BLE001
                pass

    # -- max mode (video)
    def set_max(self, on: bool) -> bool:
        win = self.video
        if win is None:
            return False
        try:
            if on:
                if self._geo["video"] is None:
                    self._geo["video"] = (win.x, win.y, win.width, win.height)
                a = self._area()
                w, h = int(a["uw"] * _mp().MAX_FRACTION), int(a["uh"] * _mp().MAX_FRACTION)
                win.resize(w, h)
                win.move(a["ux"] + (a["uw"] - w) // 2, a["uy"] + (a["uh"] - h) // 2)
            else:
                x, y, w, h = self._geo["video"] or self._default_geometry("video")
                win.resize(w, h)
                win.move(x, y)
                self._geo["video"] = None
        except Exception:  # noqa: BLE001
            return False
        return True

    # -- full screen (video)
    def _native_fullscreen(self, win: webview.Window, on: bool) -> None:
        """Keep the page in step when fullscreen changes outside the button."""
        if win is not self.video:
            return
        if not on:
            # Restore the player's floating-over-fullscreen behavior (the launcher
            # sets FullScreenAuxiliary), which fullscreen entry had to drop. This
            # event can arrive on a worker thread, and AppKit must run on the main
            # thread, so schedule the change there.
            prev = getattr(win, "_fs_prev_behavior", None)
            ns = getattr(win, "native", None)
            win._fs_prev_behavior = None
            if prev is not None and ns is not None:
                try:
                    from PyObjCTools import AppHelper
                    AppHelper.callAfter(lambda p=prev: ns.setCollectionBehavior_(p))
                except Exception:  # noqa: BLE001
                    pass
        self._fs["video"] = bool(on)
        self._js(win, f"syncFullscreen({'true' if on else 'false'})")

    def set_fullscreen(self, on: bool) -> bool:
        win = self.video
        if win is None:
            return False
        on = bool(on)
        if self._fs["video"] == on:
            return True
        self._fs["video"] = on
        try:
            _mp()._toggle_native_fullscreen(win, on)
        except Exception:  # noqa: BLE001
            self._fs["video"] = not on
            return False
        return True

    # -- coordination
    def notify_playing(self, kind: str, on: bool = True) -> None:
        self._playing[kind] = on
        if on:
            self._active = kind
            other = self.video if kind == "music" else self.music
            self._playing["video" if kind == "music" else "music"] = False
            self._js(other, "pauseExternal()")
        # Keep the shared "what each device is playing" view in step with play/pause
        # immediately, instead of waiting for the throttled progress reports. Write
        # the entry directly: calling media_store.set_now() here would open a second
        # ``locked()`` while we already hold the lock, which deadlocks on flock().
        try:
            with media_store.locked() as disk:
                idx = disk.get("index", -1)
                if isinstance(idx, int) and 0 <= idx < len(disk["queue"]):
                    now = disk["queue"][idx]
                    disk["devices"]["desktop"] = {
                        "title": now.get("title", ""), "artist": now.get("artist", ""),
                        "url": now.get("url", ""), "playing": on, "at": time.time()}
        except Exception:  # noqa: BLE001
            pass
        self._refresh_dock()

    def duck(self, on: bool) -> None:
        flag = "true" if on else "false"
        for win in (self.music, self.video):
            self._js(win, f"setDuck({flag})")

    def control(self, cmd: str) -> bool:
        wins = {"music": self.music, "video": self.video}
        if cmd == "pause":
            targets = [w for w in wins.values() if w is not None]
        else:
            active = wins.get(self._active) or self.music or self.video
            targets = [active] if active is not None else []
        for win in targets:
            self._js(win, f"remoteControl({json.dumps(cmd)})")
        return bool(targets)

    # -- high level actions (voice / buttons)
    def play_music(self, query: str) -> str:
        q = (query or "").strip()
        try:
            entries = self.res.expand(q) if _mp()._is_url(q) else self.res.search(q, 1)
        except Exception as exc:  # noqa: BLE001
            return f"I couldn't search for that: {_mp()._clean_err(exc)}"
        if not entries:
            return f"I couldn't find “{q}”."
        with self._lock:
            if self.music is not None:
                self._js(self.music, f"enqueue({json.dumps(entries)}, true)")
            else:
                media_store.enqueue([media_store.to_hit(e) for e in entries], play=True)
                self.reload_shared()
                self._autoplay_music = True
                self.open_music()
        self._active = "music"
        extra = f" and {len(entries) - 1} more" if len(entries) > 1 else ""
        return f"Playing {entries[0]['title']}{extra}."

    def play_video(self, text: str) -> str:
        text = (text or "").strip()
        with self._lock:
            if self.video is not None:
                self._js(self.video, f"loadVideo({json.dumps(text)}, {{play: true}})")
            else:
                self._pending_video = text
                self.open_video()
        self._active = "video"
        return f"Opening a video for {text}." if not _mp()._is_url(text) else "Opening that video."

    # -- voice / text commands
    def handle_command(self, text: str) -> Optional[str]:
        """Return a short reply if the text was a media command, else None."""
        t = re.sub(r"^(?:hey |ok |okay )?freeda[,:]?\s*", "", (text or "").strip(), flags=re.I)
        low = t.lower().rstrip(".!? ")
        if not low:
            return None
        if re.fullmatch(r"(?:please )?pause(?: the)?(?: music| video| playback| song)?", low) or \
                re.fullmatch(r"(?:please )?stop(?: the)? (?:music|video|playback|song)", low):
            return "Paused." if self.control("pause") else "Nothing is playing."
        if re.fullmatch(r"(?:please )?(?:resume|unpause)(?: the)?(?: music| video| playback| song)?", low):
            return "Resuming." if self.control("play") else "Nothing to resume. Try “play <song>”."
        if re.fullmatch(r"(?:please )?(?:next|skip)(?: the)?(?: song| track| video)", low):
            return "Skipping." if self.control("next") else "Nothing is playing."
        if re.fullmatch(r"(?:please )?(?:previous|go back)(?: song| track)", low):
            return "Going back." if self.control("prev") else "Nothing is playing."
        m = re.fullmatch(r"(?:please )?(open|show|launch)(?: the)? (music|video|media)(?: player)?", low)
        if m:
            if m.group(2) in ("music", "media"):
                self.open_music()
            if m.group(2) in ("video", "media"):
                self.open_video()
            return f"Opened the {m.group(2)} player."
        m = re.fullmatch(r"(?:please )?(close|hide)(?: the)? (music|video|media)(?: player)?", low)
        if m:
            if m.group(2) in ("music", "media"):
                self.close_window("music")
            if m.group(2) in ("video", "media"):
                self.close_window("video")
            return f"Closed the {m.group(2)} player."
        m = re.fullmatch(r"(?:please )?(shrink|minimi[sz]e|collapse|expand|enlarge)(?: the)?(?: (music|video))? player", low)
        if m:
            kind = m.group(2) or self._active
            win = self.music if kind == "music" else self.video
            if win is None:
                return f"The {kind} player isn't open."
            on = m.group(1) in ("shrink", "minimize", "minimise", "collapse")
            self._js(win, f"setMini({'true' if on else 'false'})")
            return f"{'Shrunk' if on else 'Expanded'} the {kind} player."
        m = re.match(r"^(?:please )?(play|watch|queue)\s+(?:(music|songs?|videos?|the video|a video)\s+)?(.+?)[.!?\s]*$", t, re.I)
        if m:
            verb, kind, query = m.group(1).lower(), (m.group(2) or "").lower(), m.group(3).strip()
            # "play music" with no specific query: just open the player.
            if query.lower() in ("music", "some music", "songs", "a song") and not kind:
                self.open_music()
                self.control("play")
                return "Opened the music player."
            query = re.sub(r"\s+(?:on|from|in) youtube$", "", query, flags=re.I)
            # "watch ..." is always video; "play video(s) ..." is video;
            # "play music/song ..." is music; a bare "play <query>" defaults to music
            # because that is what users mean 90% of the time.
            is_video = verb == "watch" or kind.startswith("video") or kind in ("the video", "a video")
            if is_video:
                return self.play_video(query)
            return self.play_music(query)
        return None

