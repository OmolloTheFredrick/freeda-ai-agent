"""The orb's single-mode path: the mode fan reaches the turn.

``OrbApi.set_mode`` is what the page's fan calls. Base modes (chat / plan /
work / code) map onto the orb's (brain, work, code) toggles; the P5 modes
(research / review / voice / guest) have no toggle shape, so they ride in
``s.m['mode']`` and ``ask`` folds them back into the turn's mode set. Every
mode file lives under ``Path.home()`` and ``context.set_mode`` writes
``pyclaw.json``, so the fixtures point both at throwaway paths.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def orb(monkeypatch, tmp_path):
    from freeda_app.runtime import assistant
    from freeda_app.runtime import context as ctx

    # ``assistant.P`` and ``ctx.set_mode`` both resolve under the real home;
    # redirect them so a test never rewrites the owner's mode files.
    monkeypatch.setattr(assistant, "P", tmp_path / "freeda_modes.json")
    monkeypatch.setattr(ctx, "set_mode", lambda mode: mode)
    monkeypatch.setattr(assistant.Z, "m", {"brain": False, "work": False,
                                           "code": False, "mode": "chat"})
    monkeypatch.setattr(assistant.Z, "ow", lambda: None)
    monkeypatch.setattr(assistant.Z, "sinks", [])
    return assistant


def test_base_mode_maps_onto_the_toggles(orb):
    info = orb.Z.ssm("plan")
    assert orb.Z.m == {"brain": True, "work": False, "code": False,
                       "mode": "plan"}
    assert info["mode"] == "plan"
    assert info["modes"] == ["chat", "plan"]


def test_work_and_code_land_on_the_right_toggle(orb):
    work = orb.Z.ssm("work")
    assert work["mode"] == "work" and orb.Z.m["work"] is True
    code = orb.Z.ssm("code")
    assert code["mode"] == "code" and orb.Z.m["code"] is True


@pytest.mark.parametrize("mode", ["research", "review", "voice", "guest"])
def test_p5_mode_is_carried_not_toggled(orb, mode):
    info = orb.Z.ssm(mode)
    assert orb.Z.m == {"brain": False, "work": False, "code": False,
                       "mode": mode}
    assert info["mode"] == mode
    assert mode in info["modes"]


def test_carried_mode_is_folded_into_the_turn(orb):
    orb.Z.ssm("research")
    assert orb.Z._carried() == "research"


def test_base_and_terminal_modes_are_not_carried(orb):
    orb.Z.ssm("chat")
    assert orb.Z._carried() is None
    orb.Z.m["mode"] = "terminal"
    assert orb.Z._carried() is None


def test_unknown_and_surface_only_modes_are_ignored(orb):
    orb.Z.ssm("research")
    before = dict(orb.Z.m)
    assert orb.Z.ssm("terminal")["mode"] == "research"
    assert orb.Z.ssm("nonsense")["mode"] == "research"
    assert orb.Z.m == before


def test_get_modes_reports_the_single_mode(orb):
    orb.Z.sm(False, True, False)  # the legacy toggles -> work
    assert orb.Z.gm()["mode"] == "work"


def test_the_page_bridge_delegates(orb):
    assert orb.OrbApi().set_mode("plan")["mode"] == "plan"


def test_orb_api_offers_set_mode():
    from freeda_app.runtime import assistant

    assert hasattr(assistant.OrbApi, "set_mode")


def test_orb_page_has_the_wired_mode_fan():
    from freeda_app.surfaces import orb_widget

    page = orb_widget.ORB_PAGE
    assert "id=\"mode-options\"" in page
    assert "pywebview.api.set_mode(" in page
    assert "MODE_OPTIONS" in page and "renderModes" in page
    for mode in ("chat", "plan", "work", "code", "research", "review",
                 "voice", "guest"):
        assert "id: '" + mode + "'" in page
