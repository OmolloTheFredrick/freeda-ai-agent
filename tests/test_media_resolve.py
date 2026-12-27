"""``Resolver.resolve_audio`` must hand the music player a stream WebKit can play.

The music player feeds a bare ``<audio>`` element. WKWebView plays an audio-only
HLS rendition there, but cannot play a DASH fMP4 track (itag 140, ``proto=https``)
— it stalls at HAVE_NOTHING and stays silent (see commit e349944). Resolving also
must not waste an extraction on the SABR-prone Android config first.
"""
from __future__ import annotations

from freeda_app.surfaces import media_player

URL = "https://www.youtube.com/watch?v=abcdefghijk"


def _hls(url: str = "https://cdn/x/hls.m3u8", abr: int = 128) -> dict:
    return {"url": url, "format_id": "234", "protocol": "m3u8_native", "ext": "m4a",
            "acodec": "mp4a.40.2", "vcodec": "none", "abr": abr}


def _dash(url: str = "https://cdn/x/dash.m4a", abr: int = 130) -> dict:
    return {"url": url, "format_id": "140", "protocol": "https", "ext": "m4a",
            "acodec": "mp4a.40.2", "vcodec": "none", "abr": abr}


def test_resolve_audio_prefers_hls_and_the_default_clients_first(monkeypatch):
    res = media_player.Resolver()
    seen = {}

    def fake_single(url, fmt=None, order=(0, 1), headers=None):
        seen["fmt"] = fmt
        seen["order"] = order
        return {"id": "vid1", "title": "Song", "url": "https://cdn/x/hls.m3u8",
                "formats": [_dash(), _hls()]}

    monkeypatch.setattr(res, "_single", fake_single)
    out = res.resolve_audio(URL)

    # The working default clients are tried before the SABR-prone Android config.
    assert seen["order"] == (1, 0)
    # The format string itself leads with the WebKit-safe HLS rendition.
    assert seen["fmt"].startswith("bestaudio[protocol^=m3u8]")
    assert out["url"] == "https://cdn/x/hls.m3u8"


def test_resolve_audio_fallback_prefers_hls_over_dash(monkeypatch):
    """When yt-dlp sets no top-level url, the fallback ranking still prefers HLS."""
    res = media_player.Resolver()
    monkeypatch.setattr(res, "_single", lambda *a, **k: {
        "id": "vid1", "title": "Song", "formats": [_dash(), _hls()]})  # no "url"
    out = res.resolve_audio(URL)
    assert out["url"] == "https://cdn/x/hls.m3u8"


def test_resolve_audio_falls_back_to_m4a_without_an_hls_rendition(monkeypatch):
    res = media_player.Resolver()
    monkeypatch.setattr(res, "_single", lambda *a, **k: {
        "id": "vid1", "title": "Song", "formats": [_dash()]})
    out = res.resolve_audio(URL)
    assert out["url"] == "https://cdn/x/dash.m4a"
