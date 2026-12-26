"""The ``app`` tool: Freeda's hands on the desktop apps.

One tool for every app in :mod:`apps` — list, open (or raise), focus, close,
status. Per-app actions add finer control; the first is Jira: ``action=show``
opens the Jira widget, focuses the most important open ticket (highest priority,
most recently updated) with its latest comment, and returns a summary with
suggested next steps.

The principle is deliberate: every app answers the same verbs, and an app adds
its own ``show`` when it has something worth surfacing.

Ships behind ``FREEDA_APP_TOOL`` (default off); with the flag off the tool is
not registered and today's toolset is unchanged.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.shared import apps


def enabled() -> bool:
    """True when the app tool is on (``FREEDA_APP_TOOL``)."""
    return apps.enabled()


# ---------------------------------------------------------------------------
# Small formatting helpers
# ---------------------------------------------------------------------------
def _ago(iso: str) -> str:
    """A coarse "how long ago" for a Jira ISO timestamp ('' when unreadable)."""
    if not iso:
        return ""
    try:
        text = iso.replace("Z", "+00:00")
        # Jira writes "+0000"; fromisoformat wants "+00:00".
        if len(text) >= 5 and text[-5] in "+-" and text[-3] != ":":
            text = text[:-2] + ":" + text[-2:]
        when = datetime.fromisoformat(text)
    except ValueError:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    delta = max(0.0, (datetime.now(timezone.utc) - when).total_seconds())
    for size, word in ((86400, "d"), (3600, "h"), (60, "m")):
        if delta >= size:
            return f"{int(delta // size)}{word} ago"
    return "just now"


def _browse_url(key: str) -> str:
    """The ``/browse/<key>`` link when the Jira site is configured, else ''."""
    try:
        from freeda_app.surfaces import jira_widget

        return f"{jira_widget._jira_base_url()}/browse/{key}"
    except Exception:  # noqa: BLE001 - the link is a nicety, never required
        return ""


# ---------------------------------------------------------------------------
# Jira: the most important ticket, with its latest comment
# ---------------------------------------------------------------------------
def _pick_issue(key: str) -> Any:
    """The board's most important issue, or the one named by ``key``.

    "Most important" is the widget's own rule: filter to the primary work items,
    then sort by priority — and within a priority the board's ``ORDER BY
    priority DESC, updated DESC`` already puts the most recently updated (which
    is what a fresh comment moves) first, and ``sort`` is stable, so it stays.
    Returns a row dict, or a string when there is nothing to show or the board
    could not be read.
    """
    from freeda_app.integrations import jira_client
    from freeda_app.surfaces import jira_widget

    try:
        raw = jira_client.get_board_issues(
            board_id=jira_widget.BOARD_ID,
            jql=jira_widget.JQL,
            max_results=jira_widget.MAX_ISSUES,
        )
    except Exception as exc:  # noqa: BLE001 - report, never raise into the turn
        return f"Jira: could not read the board ({type(exc).__name__}: {exc})."

    if key:
        wanted = key.strip().upper()
        for row in raw or []:
            if (row.get("key") or "").upper() == wanted:
                return row
        # Not on the board right now: still summarise it from its own details.
        return {"key": wanted, "summary": "", "status": "?", "priority": None,
                "assignee": "?", "type": "Issue", "updated": ""}

    issues = jira_widget.sort_by_priority(jira_widget.filter_primary_or_fallback(raw or []))
    if not issues:
        return "Jira: no in-progress issues assigned to you in the active sprint right now."
    return issues[0]


def _next_steps(picked: Dict[str, Any], comment: Any) -> list:
    """A short, sensible default set of next steps for the model to refine."""
    priority = (picked.get("priority") or "").strip().lower()
    status = (picked.get("status") or "").strip().lower()
    steps = []
    if priority in ("blocker", "highest", "critical"):
        steps.append("Top priority — take it before lower-priority work.")
    if comment:
        who = comment.get("author") or "the last commenter"
        steps.append(f"Read {who}'s latest comment and reply with your next move.")
    else:
        steps.append("No comments yet — open it and post the first update or a plan.")
    if status in ("to do", "open", "backlog", "todo", "new"):
        steps.append("Move it to In Progress when you start.")
    else:
        steps.append("Continue from the last update and post a short status comment.")
    return steps


def _jira_show(key: str) -> str:
    """Open the Jira widget, focus the ticket, and return the summary."""
    from freeda_app.surfaces import jira_widget

    picked = _pick_issue(key)
    if isinstance(picked, str):
        return picked

    key = picked.get("key", "?")
    try:
        details = jira_widget.fetch_issue_details(key)
    except Exception as exc:  # noqa: BLE001 - still answer if details fail
        details = {"description": "", "comment": None,
                   "error": f"{type(exc).__name__}: {exc}"}

    opened = apps.open_app("jira")
    apps.send_command("jira", {"action": "focus", "key": key})

    if opened.get("raised"):
        where = "raised the Jira widget"
    elif opened.get("open"):
        where = "opened the Jira widget"
    else:
        where = "could not open the Jira widget"

    lines = [
        f"Jira — most important ticket ({where})",
        f"{key}  {picked.get('summary', '')}".rstrip(),
        "Status: {status} · Priority: {priority} · Assignee: {assignee}".format(
            status=picked.get("status") or "?",
            priority=picked.get("priority") or "None",
            assignee=picked.get("assignee") or "Unassigned",
        ),
    ]
    url = _browse_url(key)
    if url:
        lines.append(f"Link: {url}")

    desc = (details.get("description") or "").strip()
    lines += ["", "Description:", desc or "(none)"]
    if details.get("error"):
        lines += ["", f"(details error: {details['error']})"]

    comment = details.get("comment")
    if comment:
        when = _ago(comment.get("created", ""))
        head = comment.get("author", "Unknown") + (f" · {when}" if when else "")
        lines += ["", f"Latest comment — {head}:", (comment.get("body") or "(empty)").strip()]
    else:
        lines += ["", "Latest comment: none yet."]

    lines += ["", "Suggested next steps:"]
    lines += [f"- {step}" for step in _next_steps(picked, comment)]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Reports for the plain verbs
# ---------------------------------------------------------------------------
def _state_word(st: Dict[str, Any]) -> str:
    if not st.get("open"):
        return "closed"
    return "open · in front" if st.get("front") else "open"


def _list_text() -> str:
    lines = ["Apps:"]
    for name in sorted(apps.APPS):
        lines.append(f"- {name} ({apps.APPS[name]['label']}): {_state_word(apps.state(name))}")
    return "\n".join(lines)


def _status_text(app: str) -> str:
    spec = apps.APPS[app]
    return f"{app} ({spec['label']}): {_state_word(apps.state(app))}"


def _fmt(app: str, action: str, result: Dict[str, Any]) -> str:
    label = apps.APPS[app]["label"]
    if result.get("error"):
        return f"app: could not {action} {app}: {result['error']}"
    if action == "close" and not result.get("closed"):
        return f"{label} was not running."
    past = {"open": "opened", "focus": "focused", "show": "opened", "close": "closed"}.get(action, action)
    raised = " (brought to the front)" if result.get("raised") else ""
    return f"{label}: {past}{raised}."


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------
class AppTool(BaseTool):
    @property
    def name(self) -> str:
        return "app"

    @property
    def description(self) -> str:
        apps_list = ", ".join(sorted(apps.APPS))
        return (
            "Open, focus, close and inspect the desktop apps. action=list shows every "
            f"app and whether it is open; app is one of: {apps_list}. "
            "action=open starts an app or raises it when it is already up; focus brings "
            "it to the front (starting it if needed); close quits it; status reports one "
            "app. action=show opens an app and surfaces its most useful view — for "
            "app=jira it opens the Jira widget, focuses the most important open ticket "
            "(highest priority, most recently updated) with its latest comment, and "
            "returns a summary with suggested next steps (pass key, e.g. GTV-88, for a "
            "specific ticket instead)."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "open", "focus", "close", "status", "show"],
                    "description": "What to do. list needs no app; every other action needs app.",
                },
                "app": {
                    "type": "string",
                    "description": "App id (e.g. jira, github, terminal, radio, music, video, movie, "
                                   "workspace, ide, orb). Required for every action except list.",
                },
                "key": {
                    "type": "string",
                    "description": "show + app=jira only: a specific issue key (e.g. GTV-88) "
                                   "instead of the most important ticket.",
                },
            },
            "required": ["action"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        action = str(arguments.get("action") or "").strip().lower()

        if action == "list":
            return ToolResult.text(_list_text())

        app = str(arguments.get("app") or "").strip().lower()
        if not app:
            return ToolResult.text(
                f"app: `app` is required for action={action or '?'}.", is_error=True)
        if app not in apps.APPS:
            return ToolResult.text(
                f"app: unknown app {app!r}. Known apps: {', '.join(sorted(apps.APPS))}.",
                is_error=True)

        if action == "status":
            return ToolResult.text(_status_text(app))

        if action == "show":
            if app == "jira":
                key = str(arguments.get("key") or "").strip()
                return ToolResult.text(await asyncio.to_thread(_jira_show, key))
            return ToolResult.text(_fmt(app, "show", apps.open_app(app)))

        if action in ("open", "focus", "close"):
            fn = {"open": apps.open_app, "focus": apps.focus_app, "close": apps.close_app}[action]
            return ToolResult.text(_fmt(app, action, fn(app)))

        return ToolResult.text(
            f"app: unknown action {action!r}. Use list, open, focus, close, status or show.",
            is_error=True)
