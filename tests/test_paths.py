from __future__ import annotations

import stat
from pathlib import Path

from freeda_core import paths


def test_home_honours_env(freeda_home):
    assert paths.home() == freeda_home


def test_home_defaults_without_env(monkeypatch):
    monkeypatch.delenv("FREEDA_HOME", raising=False)
    assert paths.home() == Path.home() / ".freeda"


def test_principal_root(freeda_home):
    assert paths.principal_root("owner") == freeda_home / "principals" / "owner"


def test_ensure_private_dir_mode(freeda_home):
    d = paths.ensure_private_dir(freeda_home / "state")
    assert d.is_dir()
    assert stat.S_IMODE(d.stat().st_mode) == 0o700


def test_write_private_mode_and_content(freeda_home):
    target = freeda_home / "state" / "bridge_token"
    returned = paths.write_private(target, "s3cret")
    assert returned == target
    assert target.read_text(encoding="utf-8") == "s3cret"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_write_private_creates_parents(freeda_home):
    target = freeda_home / "a" / "b" / "c.txt"
    paths.write_private(target, "x")
    assert target.read_text(encoding="utf-8") == "x"
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700


def test_write_private_replaces_atomically(freeda_home):
    target = freeda_home / "state" / "f.txt"
    paths.write_private(target, "one")
    paths.write_private(target, "two")
    assert target.read_text(encoding="utf-8") == "two"
    # No temp file left beside the target.
    leftovers = [p.name for p in target.parent.iterdir() if p.name != target.name]
    assert leftovers == []


def test_write_private_bytes(freeda_home):
    target = freeda_home / "state" / "blob"
    paths.write_private(target, b"\x00\x01")
    assert target.read_bytes() == b"\x00\x01"
