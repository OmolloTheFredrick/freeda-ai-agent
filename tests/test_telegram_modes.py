"""Telegram mode helpers use ``mobile_bridge.phone_modes()``, not ``PHONE_MODES``.

Regression guard for commit ``1d48ed3``: the mode-config refactor replaced the
``PHONE_MODES`` constant with a ``phone_modes()`` function, but ``telegram_bridge``
still read the old name, so every Telegram mode check raised ``AttributeError``.

The imports are lazy on purpose: ``telegram_bridge`` (and ``mobile_bridge``) call
``load_dotenv(override=True)`` at import, and that must not run at collection time.
"""
from __future__ import annotations

import pytest


def test_set_and_read_a_phone_mode(tmp_path, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.bridges import telegram_bridge as tb

    monkeypatch.setattr(tb, "MODE_FILE", tmp_path / "telegram_mode.json")
    mode = str(mb.phone_modes()[0])
    assert tb.set_telegram_mode(mode) == mode
    assert tb.telegram_mode() == mode


def test_unknown_mode_is_refused(tmp_path, monkeypatch):
    from freeda_app.bridges import telegram_bridge as tb

    monkeypatch.setattr(tb, "MODE_FILE", tmp_path / "telegram_mode.json")
    with pytest.raises(ValueError):
        tb.set_telegram_mode("definitely-not-a-mode")


def test_unset_mode_returns_a_phone_mode(tmp_path, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.bridges import telegram_bridge as tb

    monkeypatch.setattr(tb, "MODE_FILE", tmp_path / "missing.json")
    assert tb.telegram_mode() in mb.phone_modes()