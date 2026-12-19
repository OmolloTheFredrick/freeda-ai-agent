"""The read-only ``media`` link query: resolve a title to a playable URL.

Covers ``mobile_media.link`` (which URL it picks, how it reads a link's expiry,
that it never touches the shared store) and the ``media action=link`` text the
model hands back, since the answer is meant to be pasted into a browser.
"""
from __future__ import annotations

import time

from freeda_app.integrations import media_control_tool as mct
from freeda_app.integrations import media_store
from freeda_app.integrations import mobile_media


def _hit(title="Bohemian Rhapsody", subtitle="Queen", target="https://youtu.be/fJ9rUzIMcZQ"):
    return {"title": title, "subtitle": subtitle, "thumb": "", "target": target}


def test_link_prefers_a_muxed_quality(monkeypatch):
    """A video link must carry sound, so a muxed rendition wins over the pick."""
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit("Kenya", target="https://yt/1")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "video", "url": "https://video-only", "hls": True, "audio": "https://audio",
        "title": "Kenya", "subtitle": "", "shareUrl": "https://yt/1",
        "qualities": [
            {"id": "137", "height": 1080, "url": "https://v1080", "muxed": False},
            {"id": "18", "height": 360, "url": "https://muxed360", "muxed": True},
        ]})
    item = mobile_media.link("video", "kenya")["items"][0]
    assert item["playable"] == "https://muxed360"
    assert item["playable_hls"] is False


def test_link_falls_back_to_the_tv_muxed_stream(monkeypatch):
    """With no muxed rendition, resolve the single muxed stream the TV uses."""
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit("Kenya", target="https://yt/1")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "video", "url": "https://hls-master", "hls": True, "audio": "https://audio",
        "title": "Kenya", "subtitle": "", "shareUrl": "https://yt/1",
        "qualities": [{"id": "137", "height": 1080, "url": "https://v1080", "muxed": False}]})

    class _Res:
        @staticmethod
        def resolve_tv_video(page):
            return {"url": "https://progressive-mp4", "hls": False}

    class _Hub:
        res = _Res()

    monkeypatch.setattr(mobile_media, "_hub", lambda: _Hub())
    item = mobile_media.link("video", "kenya")["items"][0]
    assert item["playable"] == "https://progressive-mp4"
    # The resolved_video result was HLS; the returned link is not.
    assert item["playable_hls"] is False


def test_link_reads_expiry_from_query_and_path(monkeypatch):
    soon = int(time.time()) + 7200
    assert 7100 < mobile_media._expires_in(f"https://cdn/x?expire={soon}&sig=1") < 7300
    assert 7100 < mobile_media._expires_in(f"https://manifest/x/expire/{soon}/ei/abc") < 7300
    assert mobile_media._expires_in("https://stream.example/radio.mp3") == 0.0


def test_link_flags_only_real_lan_urls():
    """The "opens on your own network" note must not fire on public streams."""
    assert mobile_media._is_lan("http://192.168.1.3:58235/p/tok.m3u8")
    assert mobile_media._is_lan("http://10.0.0.5/x")
    assert mobile_media._is_lan("http://172.16.4.9/x")
    assert mobile_media._is_lan("http://127.0.0.1:8000/x")
    assert not mobile_media._is_lan("https://rr1---sn-x.googlevideo.com/videoplayback?x=1")
    assert not mobile_media._is_lan("https://stream.example/radio.mp3")


def test_link_is_read_only(monkeypatch):
    """A link query must not queue, clear or otherwise write anything."""
    def boom(*a, **k):
        raise AssertionError("link wrote to the shared store")

    monkeypatch.setattr(media_store, "enqueue", boom)
    monkeypatch.setattr(media_store, "clear_queue", boom)
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit()]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "music", "url": "https://audio-stream", "hls": False, "audio": "",
        "title": "Bohemian Rhapsody", "subtitle": "Queen", "thumb": ""})
    item = mobile_media.link("music", "bohemian rhapsody")["items"][0]
    assert item["playable"] == "https://audio-stream"
    assert item["page"] == "https://youtu.be/fJ9rUzIMcZQ"


def test_link_radio_uses_the_station_stream(monkeypatch):
    monkeypatch.setattr(mobile_media, "play_radio", lambda station: {
        "kind": "radio", "url": "https://stream.example/radio.mp3", "hls": False,
        "audio": "", "title": "Capital FM", "subtitle": "Live radio", "thumb": ""})
    item = mobile_media.link("radio", "capital")["items"][0]
    assert item["playable"] == "https://stream.example/radio.mp3"
    assert item["expires"] == 0.0


def test_link_keeps_the_other_options_when_one_hit_dies(monkeypatch):
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [
        _hit("Hit A", target="https://a"), _hit("Hit B", target="https://b")]})

    def play(kind, target):
        if target == "https://a":
            raise RuntimeError("no results")
        return {"kind": "music", "url": "https://ok", "hls": False, "audio": "",
                "title": "Hit B", "subtitle": "Y", "thumb": ""}

    monkeypatch.setattr(mobile_media, "play", play)
    items = mobile_media.link("music", "stuff", 8)["items"]
    assert items[0]["error"].startswith("RuntimeError")
    assert items[1]["playable"] == "https://ok"


def test_link_text_single_is_pasteable(monkeypatch):
    """The single-result text leads with the playable URL to copy."""
    soon = int(time.time()) + 6 * 3600
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit(target="https://yt/1")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "music", "url": f"https://cdn/audio?expire={soon}", "hls": False, "audio": "",
        "title": "Bohemian Rhapsody", "subtitle": "Queen", "thumb": ""})
    result = mobile_media.link("music", "bohemian rhapsody")
    text = mct.MediaControlTool._link_text(result, False)
    assert "Bohemian Rhapsody — Queen" in text
    assert f"Link: https://cdn/audio?expire={soon}" in text
    assert "Page: https://yt/1" in text
    assert "valid ~6 hours" in text
    assert "options for" not in text


def test_link_text_options_are_numbered(monkeypatch):
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [
        _hit("Hit A", target="https://a"), _hit("Hit B", target="https://b")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "music", "url": f"https://s/{target.rsplit('/', 1)[-1]}", "hls": False,
        "audio": "", "title": "T", "subtitle": "S", "thumb": ""})
    text = mct.MediaControlTool._link_text(mobile_media.link("music", "stuff", 8), True)
    assert "2 options for 'stuff'" in text
    assert "1. " in text and "2. " in text
    assert "https://s/a" in text and "https://s/b" in text


def test_link_movie_hands_out_a_watch_page(monkeypatch):
    """A movie with a relayed master becomes a browser page, not a silent HLS."""
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit("Dune (2021)", "Movie", target="https://prov/page")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "movie", "url": "http://127.0.0.1:9/p/variant.m3u8", "hls": True, "audio": "http://127.0.0.1:9/p/audio.m3u8",
        "title": "Dune (2021)", "subtitle": "Movie", "thumb": "", "shareUrl": "https://prov/page",
        "hlsMaster": "http://127.0.0.1:9/p/MASTER.m3u8", "qualities": []})
    item = mobile_media.link("movie", "dune")["items"][0]
    assert item["playable"].endswith("/w/MASTER")
    assert item["browser_page"] is True
    assert item["playable_hls"] is False
    text = mct.MediaControlTool._link_text(mobile_media.link("movie", "dune"), False)
    assert "open in any browser" in text


def test_play_keeps_the_relayed_master(monkeypatch, freeda_home):
    """``play`` must pass ``hlsMaster`` through — dropping it silently lost audio."""
    from freeda_app.surfaces import movie_providers

    freeda_home.mkdir(parents=True, exist_ok=True)
    # ``play`` calls RELAY.expose(); keep it off the shared global relay.
    monkeypatch.setattr(movie_providers, "RELAY", movie_providers.PlaylistRelay())
    # A cached resolve may carry a stale relay host; play repoints it.
    monkeypatch.setenv("FREEDA_RELAY_BASE_URL", "https://front.example")

    class _Res:
        @staticmethod
        def resolve_video(page):
            return {"url": "https://v", "hls": True, "audio": "https://a", "title": "T",
                    "channel": "C", "thumb": "", "pageUrl": "https://page",
                    "qualities": [], "hlsMaster": "http://127.0.0.1:9/p/master.m3u8"}

    class _Hub:
        res = _Res()

    monkeypatch.setattr(mobile_media, "_hub", lambda: _Hub())
    monkeypatch.setattr(mobile_media, "_first_hit", lambda target: target)
    out = mobile_media.play("movie", "https://provider.example/page")
    assert out["hlsMaster"] == "https://front.example/p/master.m3u8"


def test_relay_rebase_repoints_a_cached_host(freeda_home):
    """A relay URL minted under an old tunnel host moves to the current base."""
    from freeda_app.surfaces import movie_providers

    freeda_home.mkdir(parents=True, exist_ok=True)
    relay = movie_providers.PlaylistRelay()
    relay.expose("https://new.example")
    assert relay.rebase("http://192.168.1.3:58235/p/abc.m3u8") == "https://new.example/p/abc.m3u8"
    assert relay.rebase("http://old.trycloudflare.com/w/tok") == "https://new.example/w/tok"
    # A non-relay URL (the CDN itself) is left alone, and no server is started.
    assert relay.rebase("https://cdn.example/x.m3u8") == "https://cdn.example/x.m3u8"
    relay.close()


def test_watch_page_is_served_as_html(monkeypatch, freeda_home):
    """The watch route returns a player page that points at the /p/ stream."""
    import urllib.request

    from freeda_app.surfaces import movie_providers

    freeda_home.mkdir(parents=True, exist_ok=True)
    url = movie_providers.RELAY.url_for("https://cdn.example/index.m3u8",
                                        "https://provider.example/", "api_key=k")
    page = movie_providers.RELAY.page_for(url)
    assert "/w/" in page and page.rsplit("/", 1)[-1] == url.rsplit("/", 1)[-1].removesuffix(".m3u8")
    with urllib.request.urlopen(page, timeout=5) as resp:
        body = resp.read().decode()
        assert resp.status == 200
        assert resp.headers.get("Content-Type", "").startswith("text/html")
    assert 'src = "/p/' in body and "hls.js" in body


def test_master_rewrite_drops_the_tiles_preview():
    from freeda_app.surfaces import movie_providers

    master = "\n".join([
        "#EXTM3U",
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aac",NAME="1. English",URI="track_english.m3u8"',
        '#EXT-X-STREAM-INF:BANDWIDTH=5000000,AUDIO="aac",RESOLUTION=1920x1080',
        "tiles.m3u8",
        '#EXT-X-STREAM-INF:BANDWIDTH=2000000,AUDIO="aac",RESOLUTION=1280x720',
        "video_720p.m3u8",
    ])
    out = movie_providers.PlaylistRelay._drop_preview_variants(master)
    assert "tiles" not in out
    assert "video_720p.m3u8" in out
    assert "track_english.m3u8" in out


def test_relay_advertises_the_public_base_off_lan():
    """A full external base is used verbatim; a bare LAN host still gets the port."""
    from freeda_app.surfaces import movie_providers

    relay = movie_providers.PlaylistRelay()
    relay._public = "https://freeda.example.ts.net"
    assert relay._external_base(12345) == "https://freeda.example.ts.net"
    relay._public = "http://100.101.1.2:58235"
    assert relay._external_base(12345) == "http://100.101.1.2:58235"
    relay._public = "192.168.1.3"
    assert relay._external_base(12345) == "http://192.168.1.3:12345"
    relay._public = ""
    assert relay._external_base(12345) == "http://127.0.0.1:12345"


def test_relay_base_prefers_the_configured_public_url(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_RELAY_BASE_URL", "https://movie.example.com")
    assert mobile_media._relay_base() == "https://movie.example.com"
    monkeypatch.delenv("FREEDA_RELAY_BASE_URL")
    monkeypatch.setattr(mobile_media, "_lan_ip", lambda: "192.168.1.3")
    assert mobile_media._relay_base() == "192.168.1.3"


def test_relay_config_reads_the_files_a_tunnel_writes(monkeypatch, freeda_home):
    """Env wins; the supervisor's files are the fallback for a changing URL."""
    from freeda_app.runtime import relay_config

    monkeypatch.delenv("FREEDA_RELAY_BASE_URL", raising=False)
    monkeypatch.delenv("FREEDA_RELAY_PORT", raising=False)
    assert relay_config.public_base() == "" and relay_config.pinned_port() == 0
    freeda_home.mkdir(parents=True, exist_ok=True)
    (freeda_home / "relay_base_url").write_text("https://abc.trycloudflare.com\n")
    (freeda_home / "relay_port").write_text("58235\n")
    assert relay_config.public_base() == "https://abc.trycloudflare.com"
    assert relay_config.pinned_port() == 58235
    assert mobile_media._relay_base() == "https://abc.trycloudflare.com"
    monkeypatch.setenv("FREEDA_RELAY_BASE_URL", "https://override.example")
    assert relay_config.public_base() == "https://override.example"


def test_relay_pins_the_port_from_env(monkeypatch, freeda_home):
    """FREEDA_RELAY_PORT makes handed-out links survive a restart."""
    from freeda_app.surfaces import movie_providers

    monkeypatch.setenv("FREEDA_RELAY_PORT", "58235")
    assert movie_providers.PlaylistRelay()._fixed() == 58235
    monkeypatch.setenv("FREEDA_RELAY_PORT", "not-a-port")
    assert movie_providers.PlaylistRelay()._fixed() == 0


def test_relay_config_keeps_a_stable_secret(freeda_home):
    """The HMAC key is created once and reused, so tokens outlive a process."""
    from freeda_app.runtime import relay_config

    first = relay_config.token_secret()
    assert len(first) >= 16 and relay_config.token_secret() == first


def test_relay_tokens_survive_a_restart(freeda_home):
    """A pinned port is useless if the signing key changes, so it is persisted."""
    from freeda_app.surfaces import movie_providers

    freeda_home.mkdir(parents=True, exist_ok=True)
    before = movie_providers.PlaylistRelay()
    token = before._token("https://cdn/x.m3u8", "https://ref/", "api_key=k")
    after = movie_providers.PlaylistRelay()  # stands in for a restarted process
    assert after._decode(token)[0] == "https://cdn/x.m3u8"


def test_warm_movie_relay_starts_only_with_a_public_base(monkeypatch, freeda_home):
    """At boot the relay binds early so an old link opens without a new request."""
    from freeda_app.surfaces import movie_providers

    freeda_home.mkdir(parents=True, exist_ok=True)
    fresh = movie_providers.PlaylistRelay()
    monkeypatch.setattr(movie_providers, "RELAY", fresh)
    monkeypatch.delenv("FREEDA_RELAY_BASE_URL", raising=False)
    assert mobile_media.warm_movie_relay() == ""
    assert fresh._server is None
    monkeypatch.setenv("FREEDA_RELAY_BASE_URL", "https://front.example/")
    assert mobile_media.warm_movie_relay() == "https://front.example"
    assert fresh._server is not None
    fresh.close()


def test_link_tool_asks_for_a_query_before_resolving():
    """An empty query answers with a nudge, never a network call."""
    said = mct.MediaControlTool._run(None, "link", {"action": "link"})
    assert said == "Tell me what to look up."


def test_link_tool_notes_a_lan_only_movie_link(monkeypatch):
    monkeypatch.setattr(mobile_media, "search", lambda kind, query: {"items": [_hit("Dune (2021)", "Movie", target="https://prov/page")]})
    monkeypatch.setattr(mobile_media, "play", lambda kind, target: {
        "kind": "movie", "url": "http://192.168.1.3:5555/p/token.m3u8", "hls": True, "audio": "",
        "title": "Dune (2021)", "subtitle": "Movie", "thumb": "", "shareUrl": "https://prov/page",
        "qualities": []})
    monkeypatch.setattr(mobile_media, "_hub", lambda: (_ for _ in ()).throw(RuntimeError("provider page")))
    text = mct.MediaControlTool._link_text(mobile_media.link("movie", "dune"), False)
    assert "only on your own network" in text
    assert "HLS" in text
