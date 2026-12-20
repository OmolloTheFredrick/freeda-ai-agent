"""Launcher orb: minimize tracking, dismiss-first click, and panel hiding."""
from __future__ import annotations

from freeda_app.surfaces import mini_orb


def test_set_minimized_tracks_and_clears():
    mini_orb._minimized.clear()
    mini_orb.set_minimized("orb", True)
    assert "orb" in mini_orb._minimized
    mini_orb.set_minimized("orb", False)
    assert "orb" not in mini_orb._minimized


def test_hide_panel_is_a_noop_when_the_box_is_down(monkeypatch):
    monkeypatch.setattr(mini_orb, "panel_open", False)
    assert mini_orb.hide_panel() is False


def test_hide_panel_marks_hidden_when_up(monkeypatch):
    monkeypatch.setattr(mini_orb, "panel_open", True)
    monkeypatch.setattr(mini_orb, "refresh_panel", lambda: None)
    monkeypatch.setattr(mini_orb, "_panel_hidden", False, raising=False)
    assert mini_orb.hide_panel() is True
    assert mini_orb._panel_hidden is True


def test_dismiss_closes_the_fan(monkeypatch):
    monkeypatch.setattr(mini_orb, "panel_open", False)
    monkeypatch.setattr(mini_orb, "radial_open", True)
    monkeypatch.setattr(mini_orb, "set_radial", lambda _opened: False)
    assert mini_orb.dismiss() is True


def test_orb_click_closes_the_box_first(monkeypatch):
    monkeypatch.setattr(mini_orb, "hide_panel", lambda: True)
    calls = {"n": 0}

    def _toggle():
        calls["n"] += 1
        return True

    monkeypatch.setattr(mini_orb, "toggle_radial", _toggle)
    assert mini_orb.orb_click() == "panel-closed"
    assert calls["n"] == 0                    # the fan is left alone while the box closes


def test_orb_click_flips_the_fan_when_the_box_is_down(monkeypatch):
    monkeypatch.setattr(mini_orb, "hide_panel", lambda: False)
    monkeypatch.setattr(mini_orb, "toggle_radial", lambda: True)
    assert mini_orb.orb_click() == "fan-open"
    monkeypatch.setattr(mini_orb, "toggle_radial", lambda: False)
    assert mini_orb.orb_click() == "fan-closed"