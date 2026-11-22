# 0022: A read-only media link query

- Date: 2026-11-23
- Status: accepted
- Source: discussion — "the recipient can copy-paste a playable link into a browser"

## Question
The `media` tool could play, list history and describe a track, but not hand back
the *stream* URL a player would receive. Asking in chat (e.g. on Telegram) for
"the link to this song" had no action to answer with, and no way to offer other
matches.

## Finding
A track has two URLs, and they are not the same thing:
- ``target`` — the stable page URL (a YouTube watch page, a provider page), the
  key ``media_store`` uses for history, queue and playlists
  (``media_store.py:35``, ``record_progress`` at ``media_store.py:308``).
- the resolved stream — what ``mobile_media.play`` returns: an ephemeral,
  signed, expiring URL with ``hls``/``audio``/``qualities``
  (``mobile_media.py:93``). Music resolves to a progressive m4a; video via the
  default clients yields video-only renditions plus a paired audio track, and
  the TV path resolves a single muxed stream
  (``media_player.py:509`` ``resolve_tv_audio``, ``:534`` ``resolve_tv_video``,
  ``:570`` ``resolve_video``). A movie link is an HMAC-signed LAN relay URL,
  live only while the process runs (``movie_providers.py:467`` ``expose``).

## Consequence
Add the query without a new permission and without side effects:

- ``mobile_media.link(kind, query, limit)`` (``mobile_media.py:181``) resolves
  the top hit(s) through the existing ``search`` + ``play`` path and returns each
  item's ``playable`` URL, its ``page``, the raw ``url``/``audio``/``qualities``
  and a parsed ``expires`` (query or path ``expire`` form, ``mobile_media.py:132``).
- The ``playable`` URL is chosen for a browser: a muxed rendition when the
  resolve offers one, else the TV's single muxed stream, so a pasted video link
  is not silent (``mobile_media.py:157``).
- ``media action=link`` (``media_control_tool.py:164``) formats that as
  copy-and-open text (``Link:`` then ``Page:``) with a short note on scope (a LAN
  relay, live radio) and link life (``_link_notes`` at ``media_control_tool.py:368``).
  ``all=true`` numbers several matches for "other options". Placed with the
  read-only actions, before the ``face != "phone"`` guard, so it works from any
  surface, Telegram included.
- It never calls ``emit``, the queue or ``song_info.nudge`` — a query changes
  nothing.
- ``media.link`` (``mobile_bridge.py:1258``) exposes the same data to the phone
  and TV clients.

Tests: ``tests/test_media_link.py`` (URL choice, expiry parsing, read-only, the
option list and the tool text). Caveat kept visible in the answer: stream links
expire (YouTube ~6h) and movie links only work on the LAN while Freeda runs.

## Follow-up: movie links must open in a browser (2026-11-23)
A pasted movie link did nothing in Firefox. Two causes: Firefox and Chrome have
no native HLS, and the link we handed out was the *video-only* variant — the
provider's master (``index.m3u8``) is what carries the audio rendition
(``#EXT-X-MEDIA:TYPE=AUDIO``), which the player payload dropped. VidBolt masters
also list a ``tiles.m3u8`` sprite as their top rendition, so a naive player picks
a thumbnail grid.

- ``media_player.resolve_video`` now keeps the relayed master as ``hlsMaster``
  (``media_player.py``), and ``mobile_media.play`` passes it through
  (``mobile_media.py``).
- ``PlaylistRelay`` grows ``page_for`` / a ``/w/<token>`` route that serves a
  small hls.js player page (``movie_providers.py``), and ``_rewrite`` drops
  ``tiles`` preview variants so no player (page or ``<video>``) picks the grid.
- ``mobile_media._browser_link`` returns that watch page for a provider movie,
  so Firefox/Chrome/Safari all play picture and sound. The tool notes
  "open in any browser".

Known limits kept honest in the answer: the page needs the hls.js CDN on first
load (Safari falls back to native HLS), and the relay's ephemeral port means a
movie link dies on a bridge restart.
