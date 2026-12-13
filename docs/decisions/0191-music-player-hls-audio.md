# 0191: The music player resolves an HLS audio stream, and tries the default clients first

- Date: 2026-12-14
- Status: accepted
- Source: owner asked why some songs load slowly and one queued video
  (`4CsJPrHcaBs`) would not play

## Question

Why does the music player take long to load some songs and fail to play others,
and what should `Resolver.resolve_audio` select?

## Finding

- Every `resolve_audio` ran `_single` with the default `order=(0, 1)` — the tuned
  Android config first (`media_player.py:255-271`), the plain config second. yt-dlp's
  Android client now returns no usable URL for the tested videos (`Some android
  client https formats have been skipped … SABR-only streaming experiment`; `Only
  images are available`), so the first attempt always failed (~1.5–2.0 s) before the
  plain config succeeded (~1.5–2.5 s) — a wasted extraction on every resolve, and it
  flaps per session, which is why some songs loaded slowly and others did not.
- `AUDIO_FMT` was `bestaudio[ext=m4a]/bestaudio/best`, so the music path selected an
  itag-140 DASH track (`proto=https`, `audio/mp4`). `resolve_video` already documents
  that WKWebView cannot play that in a standalone `<audio>` element — it stalls at
  HAVE_NOTHING (commit `e349944`). The music player feeds exactly such an element
  (`music_player.py:845`) and its error handler re-resolves the same format once,
  then gives up with "Could not play this track" (`music_player.py:1026-1029`).
- The plain clients do expose an audio-only HLS rendition (itag 234,
  `m3u8_native`), which `WEBKIT_AUDIO_FMT` selects — but that was wired only into the
  video player's paired audio, not the music path.

## Consequence

- `Resolver.AUDIO_FMT` now prefers HLS:
  `bestaudio[protocol^=m3u8]/bestaudio[ext=m4a]/bestaudio/best`.
- `resolve_audio` calls `self._single(url, self.AUDIO_FMT, order=(1, 0))` — default
  clients first, the tuned Android config kept as the fallback — mirroring
  `resolve_video` (`media_player.py:591`).
- The fallback ranking (when yt-dlp sets no top-level URL) now prefers HLS, then m4a,
  then bitrate.
- Verified live: the named video and a working track both resolve to an HLS
  (`manifest.googlevideo.com`) stream, and the working track dropped from ~3.5 s to
  ~1.5 s. Pinned by `tests/test_media_resolve.py` (**3**); full suite **1,529
  passed, 5 failed** (the same five pre-existing). Highest decision number was 0190,
  so this is 0191.
