
"""Native PyClaw tools for Jira.

These wrap ``freeda_app.integrations.jira_client`` so Freeda can search, read, and create Jira issues
without an MCP server. The env vars (JIRA_SITE, JIRA_EMAIL, JIRA_TOKEN) are read
by jira_client, not here.

Three tools:
    jira_search(jql, max_results)   -> list of issues
    jira_get(key)                   -> full issue with description + last comment
    jira_create(project, summary, description, issuetype) -> new issue key

Register them from agent.py by appending to the ordered tool list in
select_tools():

    from freeda_app.integrations.jira_tools import JiraSearchTool, JiraGetTool, JiraCreateTool
    ordered.extend([JiraSearchTool(), JiraGetTool(), JiraCreateTool()])
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
from typing import Any, Dict

import requests

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.integrations import jira_client


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _auth_headers() -> Dict[str, str]:
    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_TOKEN", "")
    site = os.environ.get("JIRA_SITE", "").rstrip("/")
    if not (email and token and site):
        raise PermissionError("JIRA_SITE, JIRA_EMAIL, and JIRA_TOKEN must be set.")
    raw = f"{email}:{token}".encode("utf-8")
    return {
        "Authorization": "Basic " + base64.b64encode(raw).decode("ascii"),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _site_url() -> str:
    site = os.environ.get("JIRA_SITE", "").rstrip("/")
    if not site:
        raise PermissionError("JIRA_SITE is not set.")
    return f"https://{site}"


def _format_issue(row: Dict[str, Any]) -> str:
    """One-line-per-issue summary, suitable for a model to read."""
    return (
        f"{row.get('key','?'):>12}  "
        f"[{row.get('status','?'):<15}]  "
        f"{row.get('priority','None'):<10}  "
        f"{row.get('summary','(no summary)')}"
    )


# ---------------------------------------------------------------------------
# jira_search
# ---------------------------------------------------------------------------
class JiraSearchTool(BaseTool):
    @property
    def name(self) -> str:
        return "jira_search"

    @property
    def description(self) -> str:
        return (
            "Search Jira issues with a JQL query. Returns a short list of key, "
            "status, priority, and summary. Use it for questions like "
            "'what's assigned to me', 'what's in the current sprint', 'show my blockers'. "
            "Arguments: jql (string, required), max_results (int, default 10)."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "jql": {"type": "string", "description": "JQL query, e.g. assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC"},
                "max_results": {"type": "integer", "description": "Maximum number of issues to return", "default": 10},
            },
            "required": ["jql"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        jql = str(arguments.get("jql", "")).strip()
        if not jql:
            return ToolResult.text("jira_search: `jql` is required.", is_error=True)
        n = int(arguments.get("max_results", 10))
        try:
            rows = jira_client.search_issues(jql=jql, max_results=n)
        except Exception as exc:
            return ToolResult.text(f"jira_search failed: {type(exc).__name__}: {exc}", is_error=True)
        if not rows:
            return ToolResult.text(f"No issues for: {jql}")
        header = f"{len(rows)} issue(s) for: {jql}\n"
        return ToolResult.text(header + "\n".join(_format_issue(r) for r in rows))


# ---------------------------------------------------------------------------
# jira_get
# ---------------------------------------------------------------------------
class JiraGetTool(BaseTool):
    @property
    def name(self) -> str:
        return "jira_get"

    @property
    def description(self) -> str:
        return (
            "Read one Jira issue by key (e.g. GTV-88). Returns the description "
            "and the most recent comment, plus status and priority. Use it when "
            "the user asks for the details of a specific ticket."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Issue key, e.g. GTV-88"},
            },
            "required": ["key"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        key = str(arguments.get("key", "")).strip().upper()
        if not key:
            return ToolResult.text("jira_get: `key` is required.", is_error=True)
        try:
            url = f"{_site_url()}/rest/api/3/issue/{key}?fields=summary,description,status,priority,assignee,comment,issuetype"
            r = await asyncio.to_thread(requests.get, url, headers=_auth_headers(), timeout=15)
            if r.status_code == 401:
                return ToolResult.text("jira_get: 401 Unauthorized — check JIRA_EMAIL/JIRA_TOKEN.", is_error=True)
            if r.status_code == 404:
                return ToolResult.text(f"jira_get: {key} not found.", is_error=True)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            return ToolResult.text(f"jira_get failed: {type(exc).__name__}: {exc}", is_error=True)

        fields = data.get("fields") or {}
        # Reuse the ADF->text converter that already lives in freeda.py? No: it's
        # in freeda.py, not agent.py. Import lazily so this file is usable both
        # from the REPL and from the widget.
        try:
            from freeda_app.surfaces.freeda import _jira_adf_to_text, _jira_clean_text  # type: ignore
        except Exception:
            def _jira_adf_to_text(node):  # type: ignore
                return json.dumps(node) if node else ""
            def _jira_clean_text(text):  # type: ignore
                return (text or "").strip()

        desc = _jira_clean_text(_jira_adf_to_text(fields.get("description")))
        comments = (fields.get("comment") or {}).get("comments") or []
        last = max(comments, key=lambda c: c.get("created", "")) if comments else None
        status = (fields.get("status") or {}).get("name", "?")
        priority = (fields.get("priority") or {}).get("name", "None")
        assignee = (fields.get("assignee") or {}).get("displayName", "Unassigned")
        summary = fields.get("summary", "(no summary)")

        lines = [
            f"{key}  {summary}",
            f"Status:   {status}",
            f"Priority: {priority}",
            f"Assignee: {assignee}",
            "",
            "Description:",
            desc or "(none)",
        ]
        if last:
            author = (last.get("author") or {}).get("displayName", "Unknown")
            body = _jira_clean_text(_jira_adf_to_text(last.get("body")))
            lines += ["", f"Last comment ({author}):", body or "(empty)"]
        return ToolResult.text("\n".join(lines))


# ---------------------------------------------------------------------------
# jira_create
# ---------------------------------------------------------------------------
class JiraCreateTool(BaseTool):
    @property
    def name(self) -> str:
        return "jira_create"

    @property
    def description(self) -> str:
        return (
            "Create a new Jira issue. Requires project key (e.g. GTV), summary, and "
            "optionally description and issuetype (default: Task). Returns the new "
            "issue key and URL. Use it only when the user explicitly asks to create "
            "a ticket."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project key, e.g. GTV"},
                "summary": {"type": "string", "description": "Short issue title"},
                "description": {"type": "string", "description": "Long description (plain text)"},
                "issuetype": {"type": "string", "description": "Task, Bug, Story, ...", "default": "Task"},
            },
            "required": ["project", "summary"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        project = str(arguments.get("project", "")).strip().upper()
        summary = str(arguments.get("summary", "")).strip()
        description = str(arguments.get("description", "") or "").strip()
        issuetype = str(arguments.get("issuetype", "Task") or "Task").strip()
        if not project or not summary:
            return ToolResult.text("jira_create: `project` and `summary` are required.", is_error=True)

        # Jira Cloud v3 expects ADF for description; plain paragraph is enough.
        adf = {
            "type": "doc",
            "version": 1,
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": description or " "}]}
            ],
        }
        payload = {
            "fields": {
                "project": {"key": project},
                "summary": summary,
                "issuetype": {"name": issuetype},
                "description": adf,
            }
        }
        try:
            url = f"{_site_url()}/rest/api/3/issue"
            r = await asyncio.to_thread(requests.post, url, headers=_auth_headers(), data=json.dumps(payload), timeout=20)
            if r.status_code == 401:
                return ToolResult.text("jira_create: 401 Unauthorized.", is_error=True)
            if r.status_code == 400:
                return ToolResult.text(f"jira_create: 400 Bad Request — {r.text[:300]}", is_error=True)
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            return ToolResult.text(f"jira_create failed: {type(exc).__name__}: {exc}", is_error=True)

        key = data.get("key", "?")
        site = os.environ.get("JIRA_SITE", "").rstrip("/")
        return ToolResult.text(f"Created {key}\nhttps://{site}/browse/{key}")


