"""The ``career_profile`` tool: approval on every write, owner only, flag gated."""
from __future__ import annotations

import asyncio
import json
import stat

import pytest

from freeda_app.runtime import approvals
from freeda_app.integrations import career_tools
from freeda_core import access, career
from freeda_core.career import profile as prof

CV = "# Fred\n\nSenior Backend Engineer at Acme (2019-2024). Python, Go."


@pytest.fixture(autouse=True)
def _career_on(monkeypatch):
    monkeypatch.setenv("FREEDA_CAREER", "1")


def _sink(approve: bool):
    """A UI sink that answers each card as it is shown."""
    def presenter(payload):
        approvals.BROKER.resolve(payload.get("id", ""), approve)
        return True
    return presenter


@pytest.fixture
def approved(monkeypatch):
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_sink(True)])


@pytest.fixture
def denied(monkeypatch):
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_sink(False)])


def _run(action: str, **args) -> str:
    tool = career_tools.CareerProfileTool()
    result = asyncio.run(tool.execute("c1", {"action": action, **args}))
    return result.content[0]["text"] if result.content else ""


def _run_error(action: str, **args) -> bool:
    tool = career_tools.CareerProfileTool()
    return asyncio.run(tool.execute("c1", {"action": action, **args})).is_error


# ---------------------------------------------------------------- writes gated
def test_set_cv_writes_only_after_approval(freeda_home, approved):
    said = _run("set_cv", text=CV)
    assert "CV saved" in said
    assert prof.read_cv().strip() == CV
    import os

    assert stat.S_IMODE(os.stat(prof.cv_path()).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(career.root()).st_mode) == 0o700


def test_set_cv_denied_writes_nothing(freeda_home, denied):
    said = _run("set_cv", text=CV)
    assert "not saved" in said
    assert not prof.cv_path().exists()


def test_set_cv_with_no_ui_is_denied(freeda_home, monkeypatch):
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])
    assert "not saved" in _run("set_cv", text=CV)
    assert not prof.cv_path().exists()


def test_set_prefs_merges_and_reports_changes(freeda_home, approved):
    said = _run("set_prefs", prefs={"titles": ["Backend Engineer", "Platform"],
                                    "remote": True, "daily_cap": 25,
                                    "unknown_key": "ignored"})
    assert "Preferences saved" in said
    stored = json.loads(prof.prefs_path().read_text())
    assert stored["titles"] == ["Backend Engineer", "Platform"]
    assert stored["remote"] is True and stored["daily_cap"] == 25
    assert "unknown_key" not in stored
    assert prof.read_prefs()["threshold"] == prof.DEFAULT_PREFS["threshold"]


def test_import_cv_reads_a_text_file(freeda_home, approved, tmp_path):
    path = tmp_path / "cv.md"
    path.write_text(CV, encoding="utf-8")
    said = _run("import_cv", path=str(path))
    assert "Imported cv.md" in said
    assert prof.read_cv().strip() == CV


def test_import_cv_refuses_an_unknown_type(freeda_home, approved, tmp_path):
    path = tmp_path / "cv.pages"
    path.write_text("binary-ish", encoding="utf-8")
    assert _run_error("import_cv", path=str(path)) is True


def test_forget_removes_the_tree_only_when_approved(freeda_home, monkeypatch, approved):
    _run("set_cv", text=CV)          # approved: writes
    assert career.root().exists()
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_sink(False)])
    assert "declined" in _run("forget").lower()
    assert career.root().exists()
    monkeypatch.setattr(approvals.BROKER, "_sinks", [_sink(True)])
    said = _run("forget")
    assert "Deleted the career folder" in said
    assert not career.root().exists()


# --------------------------------------------------------------------- reads
def test_get_returns_the_cv_and_preferences(freeda_home, approved):
    _run("set_cv", text=CV)
    said = _run("get")
    assert "Backend Engineer at Acme" in said
    assert "Preferences:" in said and '"daily_cap"' in said


def test_get_with_nothing_stored(freeda_home):
    said = _run("get")
    assert "CV: not set" in said


# -------------------------------------------------------- ownership and flag
def test_a_non_owner_is_refused(freeda_home, approved):
    partner = access.Principal(id="partner", name="Partner", kind="human",
                               role="partner", surface="phone", auth="token")
    with access.use(partner):
        assert _run_error("get") is True
        assert _run_error("set_cv", text=CV) is True
    assert not prof.cv_path().exists()


def test_the_tool_refuses_when_the_flag_is_off(freeda_home, monkeypatch, approved):
    monkeypatch.setenv("FREEDA_CAREER", "0")
    assert _run_error("get") is True
    assert not career.root().exists()


def test_an_unknown_action_is_an_error(freeda_home):
    assert _run_error("sing") is True


def test_the_flag_gates_registration(monkeypatch):
    """Off: the tool is not registered at all. On: work gets it, chat does not."""
    from freeda_app.cli import agent

    def names(mode: str) -> set[str]:
        found, modules, _skipped = agent.discover_tools()
        tools, _left = agent.select_tools(found, modules, mode=mode)
        return {t.name for t in tools}

    monkeypatch.setenv("FREEDA_CAREER", "0")
    assert "career_profile" not in names("work")
    monkeypatch.setenv("FREEDA_CAREER", "1")
    assert "career_profile" in names("work")
    assert "career_profile" not in names("chat")
    assert "career_profile" not in names("research")
