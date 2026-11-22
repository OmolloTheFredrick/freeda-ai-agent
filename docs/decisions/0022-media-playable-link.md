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

## Follow-up: movie links off the Mac's own network (2026-11-23)
A link only opened on the same Wi-Fi. The relay itself is not the blocker: it
already binds ``0.0.0.0``, its tokens are host-independent, and the watch page
loads its stream through a relative ``/p/`` path. The only LAN-bound part was the
*advertised* host — ``mobile_media`` handed out ``http://<LAN-ip>:<port>``.

- ``mobile_media._relay_base`` now returns ``FREEDA_RELAY_BASE_URL`` when set,
  else the LAN IP (``mobile_media.py``). A bare host still gets the relay port;
  a full URL (``https://host``) is used verbatim, so a tunnel or Tailscale front
  that terminates TLS on 443 drops the port
  (``PlaylistRelay._external_base``, ``movie_providers.py``).
- ``FREEDA_RELAY_PORT`` pins the listening port, so a handed-out link (and the
  tunnel pointed at it) survives a bridge restart; 0 stays ephemeral
  (``PlaylistRelay.__init__``/``start``).

The transport is a choice the spec constrains rather than one the code picks:
"TLS (wss) or Tailscale is mandatory before anything leaves the LAN"
(spec v3 §16.2). Tailscale is private (the recipient joins the tailnet);
a Cloudflare/ngrok tunnel is public (anyone with the link).

## Follow-up: the Cloudflare Tunnel front (2026-11-23)
Chosen route: a public Cloudflare quick tunnel, so anyone with the link can
watch. Two pieces were still missing.

- **A URL that changes per run needs a file.** A quick tunnel's
  ``https://*.trycloudflare.com`` host is new on every run, so it cannot live
  in the bridge's launch environment. ``relay_config.public_base()`` reads
  ``FREEDA_RELAY_BASE_URL``, else ``<home>/relay_base_url`` — which the
  supervisor rewrites. ``pinned_port()`` reads ``FREEDA_RELAY_PORT``, else
  ``<home>/relay_port`` (``relay_config.py``).
- **A pinned port is useless if the key changes.** ``PlaylistRelay`` minted a
  fresh HMAC secret each process, so tokens died on restart. It now uses
  ``relay_config.token_secret()``, created once at ``<home>/relay_secret``
  (0600) and reused, so a link outlives a bridge restart
  (``PlaylistRelay._key``, ``movie_providers.py``).

``relay_tunnel.py`` runs ``cloudflared tunnel --url http://127.0.0.1:<port>``,
publishes the printed URL to ``<home>/relay_base_url``, clears it on exit, and
restarts cloudflared if it drops. It is meant to run under launchd
(``com.freeda.relay-tunnel``) beside the bridge. Bandwidth caveat kept honest:
the Mac proxies the media bytes and the stream leaves through the Mac's uplink.

A named tunnel would give a stable hostname but needs a Cloudflare domain, so
the quick tunnel stays. It is hardened accordingly: a reader thread drains
cloudflared's stderr for the whole run (leaving the pipe unread would eventually
block cloudflared), the URL is published the moment it appears, a run that
prints no URL within 90s is killed and retried, and the file is cleared whenever
no tunnel is up so new links fall back to the LAN rather than a dead host.

Because the host changes, a *cached* resolve can carry a stale one. ``media_player``
caches the resolved movie payload (relayed ``/p/`` URLs included), so after a
tunnel restart the cached ``hlsMaster`` still pointed at the dead host and
returned Cloudflare's 530 Tunnel error — while the watch page worked, since
``page_for`` rebuilds from the current base. ``PlaylistRelay.rebase`` swaps a
``/p/`` or ``/w/`` URL's origin for the base in force now (the token is
host-independent), and ``mobile_media.play`` applies it to the resolved ``url``,
``audio``, ``hlsMaster`` and every quality, leaving the CDN's own URLs alone.

Tests: ``test_relay_advertises_the_public_base_off_lan``,
``test_relay_base_prefers_the_configured_public_url``,
``test_relay_pins_the_port_from_env``,
``test_relay_config_reads_the_files_a_tunnel_writes``,
``test_relay_config_keeps_a_stable_secret``,
``test_relay_tokens_survive_a_restart``,
``test_warm_movie_relay_starts_only_with_a_public_base``
(``tests/test_media_link.py``); ``test_url_regex_finds_the_quick_tunnel_host``,
``test_find_cloudflared_prefers_a_path_lookup``,
``test_find_cloudflared_explains_when_missing``,
``test_run_once_publishes_then_clears_the_url``,
``test_run_once_gives_up_when_no_url_appears`` (``tests/test_relay_tunnel.py``).
