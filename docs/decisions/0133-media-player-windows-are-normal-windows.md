# 0133: media player windows are normal windows

- Date: 2026-12-02
- Status: accepted
- Source: owner request — the close buttons on the radio/music/video/movie players
  should not keep the window above everything; make them behave like the terminal.

## Question

Should the media player windows (radio, music, video, movie) stay always-on-top,
or behave like ordinary windows that can be sent behind other apps and brought
forward again?

## Finding

- The terminal window is created without `on_top` (`terminal.py:918-921`), so it
  is a normal macOS window: it can go behind or come forward.
- The media players were pinned above everything:
  - `radio_player.py` created its window with `on_top=True` (radio).
  - `media_player.py` created the music/video window with `on_top=True`;
    `music_player.py`, `video_player.py` and `video_player.py --movies` open that
    window through `media_player.HUB` with `standalone=True`, which skips the
    mini_orb level juggling in `MediaHub._raise`. So `on_top` was the only thing
    keeping them in front.
- The hub's dock chip is a separate control, not a player; it is out of scope and
  stays as it was.

## Consequence

- Both player windows now pass `on_top=False`, so they can be drawn to the
  foreground and background like the terminal.
- Guarded by `tests/test_media_windows_not_on_top.py`, which drives the real
  `create_window` calls with a fake pywebview and asserts `on_top is False`.
- Recorded in `docs/CHANGELOG.md`.