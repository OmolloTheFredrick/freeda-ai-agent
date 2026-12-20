"""Guards for the fan's Freeda marker and the shared Dock icon (decision 0076).

The launcher's fan gets one more marker: the big orb, wearing the same face as
the launcher's Dock tile, raising the orb when it is up and starting it when it
is not. Both orbs adopt one Dock identity, so the Dock holds one Freeda tile.
"""
from __future__ import annotations

import os
import sys
import types

import pytest

from freeda_app.surfaces import freeda
from freeda_app.surfaces import mini_orb


# ---------------------------------------------------------------------------
# The page and its marker (no host needed)
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _plain_pages():
    """Every test starts from the no-face page, whatever ran before it."""
    mini_orb.configure_face("")
    yield
    mini_orb.configure_face("")


def test_the_marker_wears_the_face_the_host_injects():
    mini_orb.configure_face("data:image/png;base64,AAAB")
    for page in (mini_orb.SINGLE_PAGE, mini_orb.ORB_PAGE, mini_orb.SURFACE_PAGE):
        assert "data:image/png;base64,AAAB" in page
        assert "__FREEDA_FACE__" not in page


def test_without_a_face_the_marker_keeps_a_drawn_glyph():
    assert "__FREEDA_FACE__" in mini_orb.PAGE          # host never configured one
    assert "app.icon || " in mini_orb.PAGE             # the drawn-glyph fallback


def test_the_fan_has_a_freeda_marker_that_opens_the_big_orb():
    page = mini_orb.PAGE
    assert "{ id: 'orb', name: 'Freeda'" in page
    assert "face: true" in page
    # It is wired like every other app marker: runApp(id) -> Api.run_app.
    assert "runApp(app.id)" in page
    assert "function runApp(id)" in page


def test_the_face_marker_is_cropped_to_the_marker_circle():
    assert ".radial-app-face" in mini_orb.PAGE
    assert "border-radius: 50%" in mini_orb.PAGE


def test_the_marker_falls_back_when_the_host_has_no_icon():
    # The page's own guard, not just the Python one: an unresolved placeholder
    # must not be used as an image source. The guard matches by shape, because
    # the host replaces the placeholder everywhere in the template.
    assert "/^data:image\\//.test(window.FREEDA_FACE" in mini_orb.PAGE


def test_an_injected_face_does_not_rewrite_the_guard_that_reads_it():
    # The host substitutes __FREEDA_FACE__ everywhere in the template. A guard
    # that compared against a literal sentinel would itself be rewritten to
    # compare the icon with itself (always false), so the marker would fall back
    # to the glyph even when a face was injected. The shape guard survives the
    # substitution. This is the regression the fix exists for.
    face = "data:image/png;base64,AAAB"
    mini_orb.configure_face(face)
    page = mini_orb.PAGE
    assert face in page
    assert "window.FREEDA_FACE !== '" + face + "'" not in page
    assert "/^data:image\\//.test(window.FREEDA_FACE" in page


# ---------------------------------------------------------------------------
# The host side: which process is "the big orb"
# ---------------------------------------------------------------------------

def _fake_process_iter(monkeypatch, cmdlines):
    class _Proc:
        def __init__(self, pid, cmdline):
            self.info = {"pid": pid, "cmdline": cmdline}

    def fake(attrs=None):
        for pid, cmdline in cmdlines:
            yield _Proc(pid, cmdline)

    monkeypatch.setattr(freeda.psutil, "process_iter", fake)


def test_the_launcher_is_not_counted_as_the_big_orb(monkeypatch):
    entry = os.path.join(freeda._MINI_APP_ROOT, "freeda.py")
    _fake_process_iter(monkeypatch, [
        (111, [sys.executable, entry, "--mini"]),   # this launcher's own shape
        (222, [sys.executable, entry]),             # a standalone big orb
    ])
    assert freeda._orb_pids() == [222]


def test_other_wake_modes_still_contain_the_big_orb(monkeypatch):
    entry = os.path.join(freeda._MINI_APP_ROOT, "freeda.py")
    _fake_process_iter(monkeypatch, [
        (333, [sys.executable, entry, "--dashboard"]),
        (444, [sys.executable, entry, "--full"]),
    ])
    assert freeda._orb_pids() == [333, 444]


def test_clicking_the_marker_raises_an_orb_that_is_up(monkeypatch):
    raised: list = []
    monkeypatch.setattr(freeda, "_orb_pids", lambda: [222])
    monkeypatch.setattr(freeda, "_raise_mini_app", lambda pids: raised.append(pids))
    monkeypatch.setattr(freeda, "_start_mini_app",
                        lambda name, script: pytest.fail("must not start a second orb"))

    result = freeda.open_mini_app("orb")

    assert result == {"app": "orb", "open": True, "raised": True, "pids": [222]}
    assert raised == [[222]]


def test_clicking_the_marker_starts_the_orb_when_none_is_up(monkeypatch):
    started: list = []
    monkeypatch.setattr(freeda, "_orb_pids", lambda: [])
    monkeypatch.setattr(freeda, "_start_mini_app", lambda name, script: started.append((name, script)))

    result = freeda.open_mini_app("orb")

    assert result == {"app": "orb", "open": True}
    assert started == [("orb", "freeda.py")]


def test_the_marker_raises_this_process_own_orb_on_the_dashboard(monkeypatch):
    presented: list = []
    monkeypatch.setattr(freeda, "orb_window", object())
    monkeypatch.setattr(freeda, "_present_orb", lambda: presented.append(True))
    monkeypatch.setattr(freeda, "_start_mini_app",
                        lambda name, script: pytest.fail("must not start a second orb"))

    result = freeda.open_mini_app("orb")

    assert result == {"app": "orb", "open": True, "raised": True}
    assert presented == [True]


def test_the_unknown_app_error_still_comes_back(monkeypatch):
    assert freeda.open_mini_app("nope") == {"app": "nope", "open": False,
                                           "error": "Unknown app."}


def test_the_states_carry_the_freeda_marker(monkeypatch):
    monkeypatch.setattr(freeda, "_mini_app_pids_map",
                        lambda: {name: [] for name in freeda.MINI_APP_SCRIPTS})
    monkeypatch.setattr(freeda, "_orb_pids", lambda: [222])
    monkeypatch.setattr(freeda, "_frontmost_pid", lambda: 222)

    states = freeda.mini_app_states()

    assert states["orb"] == {"open": True, "front": True}
    assert set(states) == set(freeda.MINI_APP_SCRIPTS) | {"orb"}


# ---------------------------------------------------------------------------
# One Dock identity for both orbs
# ---------------------------------------------------------------------------

class _FakeIdentity:
    icons = ("freeda-avatar.png",)

    def __init__(self) -> None:
        self.adopted: list = []

    def adopt(self, extra=()) -> None:
        self.adopted.append(list(extra))


@pytest.mark.parametrize("flag", ["--mini", "--orb", []])
def test_both_orbs_adopt_the_one_dock_identity(monkeypatch, flag):
    identity = _FakeIdentity()
    faces: list = []
    monkeypatch.setattr(freeda, "FREEDA_IDENTITY", identity)
    monkeypatch.setattr(freeda.mini_orb, "configure_face", lambda uri: faces.append(uri))
    monkeypatch.setattr(freeda, "_main_mini", lambda: None)
    monkeypatch.setattr(freeda, "_main_orb", lambda: None)
    monkeypatch.setattr(freeda.sys, "argv", ["freeda.py", *([flag] if flag else [])])

    freeda.main()

    assert identity.adopted == [([flag] if flag else [])]   # the same identity, both modes
    assert len(faces) == 1


def test_there_is_only_one_dock_identity():
    names = [n for n in dir(freeda) if n.endswith("IDENTITY") and n.isupper()]
    assert names == ["FREEDA_IDENTITY"]


def test_the_fan_face_is_the_committed_dock_icon():
    uri = freeda._launcher_face_uri()
    assert uri.startswith("data:image/png;base64,")
    assert len(uri) > 1000                       # a real icon, not an empty read
    # The same files the Dock identity uses, in the same order.
    assert freeda.FREEDA_IDENTITY.icons[1] == "freeda-avatar.jpg"
    assert freeda.FREEDA_IDENTITY.icon_path() is not None
    assert os.path.isfile(freeda.FREEDA_IDENTITY.icon_path())


def test_a_missing_icon_leaves_the_marker_on_its_glyph(monkeypatch):
    monkeypatch.setattr(freeda, "FREEDA_IDENTITY",
                        types.SimpleNamespace(icons=("no-such-icon.png",)))
    assert freeda._launcher_face_uri() == ""
