"""The multi-window launcher is the default (decisions 0075 and 0078).

`FREEDA_MINI_SPLIT=0` (or false/off/no) falls back to the single window. The
flag stays in place after the default flip, so the old path is one env var away.
"""
from __future__ import annotations

from freeda_app.surfaces import freeda


def test_the_default_is_the_multi_window_launcher(monkeypatch):
    monkeypatch.delenv("FREEDA_MINI_SPLIT", raising=False)
    assert freeda._mini_split_enabled() is True


def test_zero_opts_out_to_the_single_window(monkeypatch):
    for value in ("0", "false", "off", "no", " FALSE ", "No"):
        monkeypatch.setenv("FREEDA_MINI_SPLIT", value)
        assert freeda._mini_split_enabled() is False, value


def test_other_values_keep_the_multi_window_launcher(monkeypatch):
    for value in ("1", "true", "on", "yes", ""):
        monkeypatch.setenv("FREEDA_MINI_SPLIT", value)
        assert freeda._mini_split_enabled() is True, value