"""The IDE remembers which panels are open.

pywebview's ``html=`` window has a null origin, so ``localStorage`` raises
SecurityError and panel state never survived a reload — the Freeda chat panel
came back every time. It is saved to disk beside the other Freeda state instead.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.surfaces import ide
from freeda_app.surfaces import workspace


@pytest.fixture()
def ui_path(tmp_path, monkeypatch):
    path = tmp_path / "ide_ui.json"
    monkeypatch.setattr(ide.Api, "_UI_PATH", str(path))
    return path


def test_ui_state_round_trips(ui_path):
    api = ide.Api(root=".")

    assert api.ui_get() == {}
    assert api.ui_set("freeda", "0")["ok"] is True
    assert api.ui_get() == {"freeda": "0"}
    assert json.loads(ui_path.read_text()) == {"freeda": "0"}


def test_ui_set_rejects_an_empty_key(ui_path):
    assert ide.Api(root=".").ui_set("", "1")["ok"] is False


def test_workspace_lets_the_embedded_page_reach_ui_state():
    # The embedded IDE calls these through FreedaIDEHost -> ide_call, which only
    # forwards allowlisted names.
    assert {"ui_get", "ui_set"} <= workspace.WorkspaceApi._IDE_METHODS


def test_the_page_saves_and_restores_the_freeda_panel():
    page = ide.PAGE
    assert "ui_set('freeda'" in page          # the toggle writes the new state
    assert "ui_get()" in page                 # boot reads it back
    assert "u.freeda==='0'" in page           # and applies it