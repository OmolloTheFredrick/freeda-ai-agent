"""The generic ``app`` tool and the Jira widget it drives (decision 0090).

One tool opens, focuses and closes the desktop apps; Jira is the first app, and
``action=show`` opens the widget, focuses the most important open ticket and
returns a summary with next steps. The whole feature ships behind
``FREEDA_APP_TOOL`` (default off), so the flag-off toolset is unchanged.
"""
from __future__ import annotations

import asyncio

import pytest

from freeda_app.cli import agent
from freeda_app.tools import app_tools
from freeda_app.shared import apps


def _text(result) -> str:
    return result.content[0]["text"]


# ---------------------------------------------------------------------------
# Flag gating: the flag-off path is unchanged
# ---------------------------------------------------------------------------
def test_flag_off_offers_no_app_tool(monkeypatch):
    monkeypatch.delenv("FREEDA_APP_TOOL", raising=False)
    assert apps.enabled() is False
    for mode in ("chat", "work", "voice"):
        names = {t.name for t in agent.select_tools({}, {}, mode=mode)[0]}
        assert "app" not in names


def test_flag_on_registers_the_app_tool(monkeypatch):
    monkeypatch.setenv("FREEDA_APP_TOOL", "1")
    assert apps.enabled() is True
    # The per-mode allowlists are the real gate: chat is where the owner asks,
    # work/terminal allow everything, and voice inherits the chat list.
    for mode in ("chat", "work", "voice"):
        names = {t.name for t in agent.select_tools({}, {}, mode=mode)[0]}
        assert "app" in names, f"app missing in {mode}"


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def test_jira_is_a_registered_app():
    assert apps.APPS["jira"]["script"] == "jira_widget.py"
    for name in ("github", "ide", "terminal", "radio", "music", "video", "movie", "workspace", "orb"):
        assert name in apps.APPS


def test_github_is_a_registered_app():
    from pathlib import Path

    assert apps.APPS["github"]["script"] == "github.py"
    assert (Path(apps._SURFACES) / "github.py").is_file()


def test_shared_apps_match_the_fan_registry():
    from freeda_app.surfaces import freeda

    for name, script in freeda.MINI_APP_SCRIPTS.items():
        assert apps.APPS[name]["script"] == script
    assert apps.APPS["movie"]["args"] == freeda.MINI_APP_ARGS["movie"]


# ---------------------------------------------------------------------------
# Open / focus / close
# ---------------------------------------------------------------------------
class _Proc:
    pid = 4242


def test_open_starts_when_nothing_is_running(monkeypatch):
    seen = {}

    def start(name):
        seen["started"] = name
        return _Proc()

    monkeypatch.setattr(apps, "_app_pids", lambda name: [])
    monkeypatch.setattr(apps, "_start", start)

    res = apps.open_app("jira")

    assert res["open"] is True and res.get("pid") == 4242
    assert seen["started"] == "jira"


def test_open_raises_an_app_that_is_already_up(monkeypatch):
    raised = []
    monkeypatch.setattr(apps, "_app_pids", lambda name: [111])
    monkeypatch.setattr(apps, "_raise", lambda pids: raised.extend(pids))

    res = apps.open_app("jira")

    assert res["raised"] is True and raised == [111]


def test_close_terminates_the_running_process(monkeypatch):
    killed = []
    monkeypatch.setattr(apps, "_app_pids", lambda name: [222])
    monkeypatch.setattr(apps, "_terminate", lambda pid: killed.append(pid))

    res = apps.close_app("jira")

    assert res["closed"] is True and killed == [222]


def test_close_reports_when_nothing_is_running(monkeypatch):
    monkeypatch.setattr(apps, "_app_pids", lambda name: [])
    res = apps.close_app("jira")
    assert res["closed"] is False


def test_unknown_app_is_rejected():
    res = apps.open_app("nope")
    assert res["open"] is False and "Unknown" in res["error"]


# ---------------------------------------------------------------------------
# The command mailbox
# ---------------------------------------------------------------------------
def test_command_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(apps, "_COMMAND_DIR", str(tmp_path))
    apps.send_command("jira", {"action": "focus", "key": "GTV-1"})
    assert apps.take_command("jira") == {"action": "focus", "key": "GTV-1"}
    assert apps.take_command("jira") is None


# ---------------------------------------------------------------------------
# action=show for Jira
# ---------------------------------------------------------------------------
def _board():
    return [
        {"key": "GTV-2", "summary": "Small thing", "status": "In Progress",
         "priority": "Low", "assignee": "Fred", "type": "Task",
         "status_category": "indeterminate", "updated": "2026-11-27T10:00:00.000+0000"},
        {"key": "GTV-1", "summary": "Blocker thing", "status": "In Progress",
         "priority": "Highest", "assignee": "Fred", "type": "Bug",
         "status_category": "indeterminate", "updated": "2026-11-27T09:00:00.000+0000"},
    ]


def test_show_picks_the_most_important_ticket_and_summarises(monkeypatch):
    sent = {}
    monkeypatch.setattr(apps, "open_app", lambda name: {"app": name, "open": True})
    monkeypatch.setattr(apps, "send_command", lambda name, cmd: sent.update({name: cmd}))

    from freeda_app.integrations import jira_client
    from freeda_app.surfaces import jira_widget

    monkeypatch.setattr(jira_client, "get_board_issues", lambda **kw: _board())
    monkeypatch.setattr(jira_widget, "fetch_issue_details", lambda key: {
        "description": "It falls over on launch.",
        "comment": {"author": "Jane", "created": "2026-11-27T11:00:00.000+0000",
                    "body": "Can you take a look?"},
        "error": None,
    })

    out = asyncio.run(app_tools.AppTool().execute("id", {"action": "show", "app": "jira"}))
    text = _text(out)

    assert "GTV-1" in text                 # the Highest priority ticket, not GTV-2
    assert "Jane" in text                  # its latest comment author
    assert "next steps" in text.lower()
    assert sent["jira"] == {"action": "focus", "key": "GTV-1"}


def test_show_with_a_key_focuses_that_ticket(monkeypatch):
    sent = {}
    monkeypatch.setattr(apps, "open_app", lambda name: {"app": name, "open": True})
    monkeypatch.setattr(apps, "send_command", lambda name, cmd: sent.update({name: cmd}))

    from freeda_app.integrations import jira_client
    from freeda_app.surfaces import jira_widget

    monkeypatch.setattr(jira_client, "get_board_issues", lambda **kw: _board())
    monkeypatch.setattr(jira_widget, "fetch_issue_details", lambda key: {
        "description": "", "comment": None, "error": None})

    out = asyncio.run(app_tools.AppTool().execute(
        "id", {"action": "show", "app": "jira", "key": "gtv-2"}))
    assert "GTV-2" in _text(out)
    assert sent["jira"] == {"action": "focus", "key": "GTV-2"}


def test_show_reports_an_empty_board(monkeypatch):
    from freeda_app.integrations import jira_client

    monkeypatch.setattr(jira_client, "get_board_issues", lambda **kw: [])
    out = asyncio.run(app_tools.AppTool().execute("id", {"action": "show", "app": "jira"}))
    assert "no in-progress issues" in _text(out)


# ---------------------------------------------------------------------------
# The widget side of the channel
# ---------------------------------------------------------------------------
def test_widget_page_can_focus_a_ticket():
    from freeda_app.surfaces import jira_widget

    assert "function focusIssue(" in jira_widget.PAGE
    assert hasattr(jira_widget, "command_loop")
    assert hasattr(jira_widget, "_run_command")


def test_list_and_status_do_not_need_a_window(monkeypatch):
    monkeypatch.setattr(apps, "_app_pids", lambda name: [])
    monkeypatch.setattr(apps, "_frontmost_pid", lambda: 0)
    out = asyncio.run(app_tools.AppTool().execute("id", {"action": "list"}))
    assert "jira" in _text(out)
    out = asyncio.run(app_tools.AppTool().execute("id", {"action": "status", "app": "jira"}))
    assert "closed" in _text(out)
