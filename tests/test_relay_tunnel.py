"""The quick-tunnel supervisor: URL parsing, binary lookup, publish/clear.

``relay_tunnel.run_once`` is exercised against a stand-in "cloudflared" script,
so the test never touches the network or a real tunnel.
"""
from __future__ import annotations

import time

import pytest

from freeda_app.runtime import relay_tunnel


def test_url_regex_finds_the_quick_tunnel_host():
    line = ("2026-11-23T01:00:00Z INF |  "
            "https://tub-editorial-scott-fabrics.trycloudflare.com  |")
    match = relay_tunnel.URL_RE.search(line)
    assert match is not None
    assert match.group(0) == "https://tub-editorial-scott-fabrics.trycloudflare.com"


def test_find_cloudflared_prefers_a_path_lookup(tmp_path, monkeypatch):
    fake = tmp_path / "cloudflared"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert relay_tunnel.find_cloudflared() == str(fake)


def test_find_cloudflared_explains_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(relay_tunnel, "BINARY_CANDIDATES", ("cloudflared",))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit, match="brew install cloudflared"):
        relay_tunnel.find_cloudflared()


def test_run_once_publishes_then_clears_the_url(tmp_path, monkeypatch):
    """The parsed URL is written while the tunnel lives and cleared when it dies."""
    seen: list[str] = []
    monkeypatch.setattr(relay_tunnel.relay_config, "set_public_base", seen.append)
    fake = tmp_path / "cloudflared"
    fake.write_text(
        "#!/bin/sh\n"
        "echo 'INF https://unit-test-tunnel.trycloudflare.com' 1>&2\n"
        "sleep 0.6\n")
    fake.chmod(0o755)
    url = relay_tunnel.run_once(str(fake), 58235, url_timeout=5)
    assert url == "https://unit-test-tunnel.trycloudflare.com"
    assert seen[0] == url
    assert seen[-1] == ""  # the tunnel is gone: no link should point at it


def test_run_once_gives_up_when_no_url_appears(tmp_path, monkeypatch):
    """A cloudflared that never announces a URL is stopped, not waited on forever."""
    seen: list[str] = []
    monkeypatch.setattr(relay_tunnel.relay_config, "set_public_base", seen.append)
    fake = tmp_path / "cloudflared"
    fake.write_text("#!/bin/sh\nsleep 30\n")
    fake.chmod(0o755)
    started = time.monotonic()
    url = relay_tunnel.run_once(str(fake), 58235, url_timeout=0.5)
    assert url == ""
    assert time.monotonic() - started < 10  # killed promptly, no 30s wait
    assert seen == [""]  # cleared, never a stale public link
