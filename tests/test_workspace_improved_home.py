"""The improved workspace home page: widgets, bell, orb card, inbox.\nSplit from test_workspace_improved.py (the shell/session half stays there).\n"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app" / "freeda_app" / "surfaces" / "workspace-improved.py"


def _module():
    """Import ``workspace-improved.py`` (the filename has a hyphen)."""
    spec = importlib.util.spec_from_file_location("workspace_improved", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def improved(monkeypatch, tmp_path):
    module = _module()
    monkeypatch.setenv("FREEDA_SESSION_MODES_PATH", str(tmp_path / "modes.json"))
    return module


# ---------------------------------------------------------------------------
# The bridge log


def test_home_html_is_the_static_homepage(improved):
    from freeda_app.surfaces import workspace

    html = workspace._home_page()
    assert "AI Assistant Workspace" in html
    assert "<textarea" not in html  # display-only: no chat prompt box
    assert "AI Assistant Workspace" in workspace.WorkspaceApi().home_html()


def test_home_html_renders_the_owner_notifications(improved, tmp_path, monkeypatch):
    """The header bell shows the store's notifications now the widget is gone."""
    from freeda_app.surfaces import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    store.add(access.OWNER_LOCAL, "Career briefing ready", "5 new matches",
              level="success", source="Career")

    html = workspace.WorkspaceApi().home_html()
    assert "Career briefing ready" in html
    # The in-page notifications widget was removed; the header bell carries it.
    assert 'id="notifications-widget-card"' not in html
    assert "<!--FREEDA_NOTIFICATIONS-->" not in html
    assert "1 unread" in html
    # The demo rows are gone: the bell is driven by the store.
    assert 'notif-bell-row' in html
    # Each row carries its id so the bell can act on it.
    assert 'data-notif-id="n_' in html


def test_notification_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The widget's dismiss / read actions reach the store through the bridge."""
    from freeda_app.surfaces import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    api = workspace.WorkspaceApi()

    first = store.add(access.OWNER_LOCAL, "Hello")
    deleted = api.notifications_delete(first["id"])
    assert deleted["ok"] is True and deleted["unread"] == 0
    assert store.items() == []

    second = store.add(access.OWNER_LOCAL, "Again")
    assert api.notifications_mark_read(second["id"])["unread"] == 0
    assert api.notifications_mark_all_read()["ok"] is True

    # The host page bridges the iframe's messages; the Home page posts them.
    page = improved.build_page()
    assert "msg.freeda !== 'notifications'" in page
    assert "bridgeCall('notifications_delete'" in page
    assert "bridgeCall('notifications_mark_all_read')" in page
    assert "notifyHost('delete'" in workspace._home_page()
    assert "notifyHost('read_all'" in workspace._home_page()


def test_home_header_bell_shows_unread_and_a_panel(improved, tmp_path, monkeypatch):
    """The header bell pairs a white unread bubble with a namespaced panel."""
    from freeda_app.surfaces import workspace
    from freeda_core import access, notifications as store

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    store.add(access.OWNER_LOCAL, "Career briefing ready", "5 new matches",
              level="success", source="Career")

    html = workspace.WorkspaceApi().home_html()
    # The bell and its bubble sit beside "Connected".
    assert 'id="notifBellBtn"' in html
    assert 'id="notifBellBadge"' in html
    # Both markers were replaced: the bubble carries the count, the panel its label.
    assert "<!--FREEDA_NOTIF_BELL_BADGE-->" not in html
    assert "<!--FREEDA_NOTIF_BELL_ROWS-->" not in html
    assert "1 unread" in html
    # The panel rows are namespaced so they never collide with the widget's list.
    assert 'id="notifBellList"' in html
    assert 'notif-bell-row py-3' in html
    assert 'data-notif-id="n_' in html
    # The page's script drives the bell (open/close, read, delete, count).
    page = workspace._home_page()
    assert "getElementById('notifBellBtn')" in page
    assert "function syncBellState()" in page
    assert "function markEveryNotificationRead()" in page


def test_home_header_bell_is_empty_when_there_is_nothing(improved, tmp_path, monkeypatch):
    """With no notifications the bell renders no rows and an 'All read' label."""
    from freeda_app.surfaces import workspace

    monkeypatch.setenv("FREEDA_NOTIFICATIONS_PATH", str(tmp_path / "notifications.json"))
    html = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_NOTIF_BELL_ROWS-->" not in html
    assert 'notif-bell-row py-3' not in html
    assert "All read" in html


def test_home_html_renders_the_owner_reminders(improved, tmp_path, monkeypatch):
    from freeda_app.surfaces import workspace
    from freeda_core import access, reminders as store

    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    store.add(access.OWNER_LOCAL, "Call the bank", 1_900_000_000)

    html = workspace.WorkspaceApi().home_html()
    assert "Call the bank" in html
    assert "<!--FREEDA_REMINDERS-->" not in html  # marker replaced
    assert 'data-reminder-id="r_' in html
    assert "1 due" in html


def test_reminder_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The Reminders widget's actions reach the store through the bridge."""
    from freeda_app.surfaces import workspace
    from freeda_core import access, reminders as store

    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    api = workspace.WorkspaceApi()

    added = api.reminders_add("Standup", "")
    assert added["ok"] is True and added["due"] == 1
    rid = store.items()[0]["id"]
    assert api.reminders_done(rid)["due"] == 0
    assert api.reminders_undo(rid)["due"] == 1
    assert api.reminders_snooze(rid, 15)["ok"] is True
    assert api.reminders_delete(rid)["ok"] is True
    assert store.items() == []

    # The Home page posts reminder actions; the host bridges them.
    assert "notifyReminders(checkbox.checked ? 'done' : 'undo'" in workspace._home_page()
    assert "notifyReminders('snooze'" in workspace._home_page()
    page = improved.build_page()
    assert "msg.freeda !== 'reminders'" in page
    assert "bridgeCall('reminders_add'" in page
    assert "bridgeCall('reminders_snooze'" in page


def test_home_html_renders_the_task_planner(improved, tmp_path, monkeypatch):
    from freeda_app.surfaces import workspace
    from freeda_core import access, tasks as store

    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    goal = store.add_goal(access.OWNER_LOCAL, "Ship v2", kind="product",
                          due=1_900_900_000)
    store.add(access.OWNER_LOCAL, "Review PR #93", assignee="freeda",
              goal=goal["id"], due=1_900_000_000, cadence="daily")

    html = workspace.WorkspaceApi().home_html()
    assert "Review PR #93" in html
    assert "Ship v2" in html
    for marker in ("FREEDA_TASKS_FREEDA", "FREEDA_TASKS_ME", "FREEDA_GOALS",
                   "FREEDA_TASKS_COUNT", "FREEDA_GOAL_OPTIONS"):
        assert "<!--" + marker + "-->" not in html  # every marker replaced
    assert 'data-task-id="t_' in html
    assert 'data-goal-id="g_' in html
    assert "Daily" in html  # the due tag falls back to the cadence


def test_task_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The tasks widget's actions reach the store through the bridge."""
    from freeda_app.surfaces import workspace
    from freeda_core import access, tasks as store

    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    api = workspace.WorkspaceApi()

    added = api.tasks_add("Standup", "me", "daily", "", "")
    assert added["ok"] is True and added["open"] == 1
    tid = store.items()[0]["id"]
    assert store.items()[0]["cadence"] == "daily"

    assert api.tasks_done(tid)["ok"] is True      # daily rolls over, stays open
    assert store.items()[0]["status"] == "open"
    assert api.tasks_undo(tid)["ok"] is True
    assert api.tasks_assign(tid, "freeda")["freeda"] == 1
    assert api.tasks_delete(tid)["all"] == 0

    goal = api.tasks_goal_add("Ship v2", "product", "")
    assert goal["ok"] is True and goal["goals"] == 1
    gid = store.goals()[0]["id"]
    assert api.tasks_goal_delete(gid)["goals"] == 0

    # The Home page posts task actions; the host bridges them.
    home = workspace._home_page()
    assert "notifyTasks(checkbox.checked ? 'done' : 'undo'" in home
    assert "notifyTasks('add_goal'" in home
    assert "addTaskForm" in home and "addGoalForm" in home
    page = improved.build_page()
    assert "msg.freeda !== 'tasks'" in page
    assert "bridgeCall('tasks_add'" in page
    assert "bridgeCall('tasks_done'" in page
    assert "bridgeCall('tasks_goal_add'" in page


def test_home_html_renders_the_calendar_agenda(improved, tmp_path, monkeypatch):
    import time

    from freeda_app.surfaces import workspace
    from freeda_core import access, calendar as store, reminders, tasks

    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    day_start = store.day_bounds(time.time())[0]
    fixed_now = day_start + 9 * 3600
    monkeypatch.setattr(time, "time", lambda: fixed_now)
    noon = day_start + 12 * 3600
    store.add(access.OWNER_LOCAL, "Architecture sync", noon, duration_minutes=30,
              location="Google Meet", notes="Agenda: review the PR")
    reminders.add(access.OWNER_LOCAL, "Call the bank", noon + 3600)
    tasks.add(access.OWNER_LOCAL, "Review PR", due=noon + 7200)

    html = workspace.WorkspaceApi().home_html()
    assert "Architecture sync" in html
    assert "Call the bank" in html and "Review PR" in html
    assert 'data-cal-kind="event"' in html
    assert 'data-cal-kind="reminder"' in html
    assert 'data-cal-kind="task"' in html
    assert "Prep Brief" in html                      # the event has notes
    assert "3 today" in html                         # the badge
    for marker in ("FREEDA_CALENDAR", "FREEDA_CALENDAR_BADGE", "FREEDA_CALENDAR_DATE"):
        assert "<!--" + marker + "-->" not in html


def test_calendar_widget_actions_persist(improved, tmp_path, monkeypatch):
    """The calendar widget's add/delete reach the store through the bridge."""
    import time
    from datetime import datetime

    from freeda_app.surfaces import workspace
    from freeda_core import access, calendar as store

    monkeypatch.setenv("FREEDA_CALENDAR_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setenv("FREEDA_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("FREEDA_TASKS_PATH", str(tmp_path / "tasks.json"))
    api = workspace.WorkspaceApi()
    noon = store.day_bounds(time.time())[0] + 12 * 3600
    iso = datetime.fromtimestamp(noon).isoformat()

    added = api.calendar_add("Standup", iso, 30, "Meet")
    assert added["ok"] is True and added["today"] == 1
    row = store.items()[0]
    assert row["title"] == "Standup" and row["end"] == noon + 1800
    assert row["location"] == "Meet"

    assert api.calendar_delete(row["id"])["today"] == 0

    # The Home page posts calendar actions; the host bridges them.
    home = workspace._home_page()
    assert "notifyCalendar('delete'" in home
    assert "notifyCalendar('add'" in home
    page = improved.build_page()
    assert "msg.freeda !== 'calendar'" in page
    assert "bridgeCall('calendar_add'" in page
    assert "bridgeCall('calendar_delete'" in page


def test_the_home_orb_is_the_mini_orb_card(improved):
    """The Home card mounts the launcher's own orb, not the old bespoke canvas."""
    import base64

    from freeda_app.surfaces import mini_orb
    from freeda_app.surfaces import workspace

    page = workspace.WorkspaceApi().home_html()
    assert 'id="homeOrbFrame"' in page
    assert 'id="homeOrbData"' in page
    assert "<!--FREEDA_HOME_ORB-->" not in page          # marker replaced
    assert "freedaOrbCanvas" not in page                 # old canvas gone
    assert "drawOrbFrame" not in page                    # old draw loop gone
    assert "<textarea" not in page                        # still display-only
    # The wrapper keeps its click action (the iframe ignores pointer events).
    assert "activateTurn(\"What's on my calendar?\", 'Freeda Assistant')" in page
    # The data attribute carries the mini orb's orb-only page, byte-exact.
    assert base64.b64decode(workspace._home_orb_page()).decode("utf-8") == \
        mini_orb.ORBCARD_PAGE
    assert workspace._home_orb_page() in page


def test_the_orb_card_role_is_orb_only_and_centred():
    from freeda_app.surfaces import mini_orb

    page = mini_orb.ORBCARD_PAGE
    assert 'window.MINI_ROLE = "orbcard"' in page
    assert "body.orb-card { --orb: 100%; }" in page
    assert "body.orb-card #wrap { align-items: center; justify-content: center; }" in page
    # The launcher chrome is hidden in the card.
    assert "body.orb-card #panel" in page
    assert "#radial-track" in page and "#radial-apps" in page and "#link" in page
    assert "#name" in page
    # The glow is faded before the canvas boundary (its halo would be cut off).
    assert "body.orb-card #c" in page
    assert "mask-image: radial-gradient(circle at 50% 50%, #000 52%, transparent 86%)" in page


def test_the_mode_dropdown_reads_the_shared_config(improved):
    from freeda_app.runtime import context
    from freeda_app.surfaces import workspace

    info = workspace.WorkspaceApi().modes_info()
    assert [m["id"] for m in info["modes"]] == ["chat", "plan", "work", "code"]
    assert info["modes"][1]["label"] == context.MODE_LABELS["plan"]   # "Brain Mode"
    assert info["models"] == list(context.MODELS)


def test_the_mode_selector_repaints_from_the_bridge(improved):
    js = improved._BRIDGE_JS
    assert "async function loadModes()" in js
    assert "bridgeCall('modes_info')" in js


def test_home_html_has_the_inbox_widget(improved):
    from freeda_app.surfaces import workspace

    page = workspace.WorkspaceApi().home_html()
    assert 'id="email-inbox-card"' in page                  # the widget card is present
    assert "inboxDashboardFrame" not in page                # no embedded iframe
    assert "<!--FREEDA_INBOX_DASHBOARD-->" not in page


def test_home_inbox_columns_are_hidden_by_default(improved):
    """Folders, Categories and Filters start hidden; the pills start unpressed."""
    from freeda_app.surfaces import workspace

    page = workspace._home_page()
    assert 'id="inbox-col-folders" class="hidden"' in page
    assert 'id="inbox-col-categories" class="hidden"' in page
    assert 'id="inbox-col-filters" class="hidden"' in page
    # The three toggles start in their off appearance and unpressed.
    assert page.count('aria-pressed="false"') == 3
    assert 'aria-pressed="true"' not in page
    # "Needs a reply" is never toggled off, so the widget always shows something.
    assert "Needs a reply" in page


def test_home_inbox_is_off_by_default(improved, monkeypatch):
    """With FREEDA_HOME_INBOX unset, the card keeps its demo body."""
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_HOME_INBOX", raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert 'data-mode="demo"' in page
    assert "<!--FREEDA_INBOX" not in page          # every inbox marker was replaced
    assert 'id="email-inbox-card"' in page


def test_home_inbox_refresh_is_wired_through_the_host(improved):
    """The Home page posts an inbox refresh; the host bridges it to the API."""
    from freeda_app.surfaces import workspace

    page = improved.build_page()
    assert "msg.freeda !== 'inbox'" in page
    assert "bridgeCall('inbox_refresh')" in page
    assert "notifyInbox('refresh')" in workspace._home_page()


def test_home_outlook_calendar_refresh_is_wired_through_the_host(improved):
    """The calendar widget posts an Outlook refresh; the host bridges it."""
    from freeda_app.surfaces import workspace

    page = improved.build_page()
    assert "msg.freeda !== 'outlook_calendar'" in page
    assert "bridgeCall('outlook_calendar_refresh')" in page
    assert "outlook_calendar" in workspace._home_page()
    # The widget's refresh marker is always replaced on render.
    assert "<!--FREEDA_CALENDAR_REFRESH-->" not in workspace.WorkspaceApi().home_html()


def test_home_refreshes_one_widget_at_a_time(improved):
    """Home re-syncs per widget on a slow timer, only while it is on screen."""
    page = improved.build_page()
    assert "HOME_REFRESH_MS" in page
    assert "const HOME_REFRESH_MS = 3000" in page     # prompt enough for a new bell item
    assert "setInterval(refreshHomeIfVisible, HOME_REFRESH_MS)" in page
    # Gated: nothing happens when Home is hidden or the window is backgrounded.
    assert "view.style.display === 'none'" in page
    assert "document.hidden" in page
    # Refreshes through HomeSync (a per-widget merge), not a full iframe replace.
    assert "const HomeSync" in page
    assert "await HomeSync.sync();" in page
    assert "data-widget" in page
    # Catches up once when the window comes back into focus.
    assert "visibilitychange" in page


# ---------------------------------------------------------------------------
# Ihsan demo wiring (behind FREEDA_IHSAN_DEMO)
# ---------------------------------------------------------------------------
def test_home_html_has_no_demo_banner(improved, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_IHSAN_DEMO", raising=False)
    monkeypatch.delenv("FREEDA_IHSAN_DEMO_LIVE", raising=False)
    off = workspace.WorkspaceApi().home_html()
    assert "<!--FREEDA_IHSAN_DEMO-->" not in off
    assert "ihsanDemoBanner" not in off

    monkeypatch.setenv("FREEDA_IHSAN_DEMO", "1")
    on = workspace.WorkspaceApi().home_html()
    assert "ihsanDemoBanner" not in on                     # the banner is gone
    assert "IHSAN_FUND_BODY" not in on                     # widgets render instead


def test_the_workspace_has_the_demo_dashboard_bridge(improved):
    from freeda_app.surfaces import workspace

    assert hasattr(workspace.WorkspaceApi, "ihsan_demo_dashboard")
    page = improved.build_page()
    assert "msg.freeda !== 'ihsan_dashboard'" in page
    assert "bridgeCall('ihsan_demo_dashboard')" in page


def test_the_demo_dashboard_bridge_is_a_noop_when_off(improved, monkeypatch):
    from freeda_app.surfaces import workspace

    monkeypatch.delenv("FREEDA_IHSAN_DEMO", raising=False)
    assert workspace.WorkspaceApi().ihsan_demo_dashboard()["ok"] is False
