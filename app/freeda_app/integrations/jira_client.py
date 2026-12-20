"""Jira Cloud REST API v3 client — Basic Auth with API token.

Requires environment variables:
    JIRA_SITE   e.g. "your-domain.atlassian.net"
    JIRA_EMAIL  e.g. "you@example.com"
    JIRA_TOKEN  API token from https://id.atlassian.com/manage-profile/security/api-tokens
"""
from __future__ import annotations

import base64
import os
from typing import Any, Dict, List, Optional

import requests

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# Load .env first: the constants below are read once at import, so a later
# load_dotenv() would leave them empty for entry points that do not preload it.
load_dotenv()

SITE = os.environ.get("JIRA_SITE", "").rstrip("/")
EMAIL = os.environ.get("JIRA_EMAIL", "")
TOKEN = os.environ.get("JIRA_TOKEN", "")

# Default JQL — your open work, ordered by priority then recency.
DEFAULT_JQL = "assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, updated DESC"

# Fields to request (keeps response small and fast)
DEFAULT_FIELDS = ["summary", "status", "priority", "assignee", "updated", "issuetype"]


def _auth_header() -> Dict[str, str]:
    """Build the Basic auth header: base64(email:token)."""
    raw = f"{EMAIL}:{TOKEN}".encode("utf-8")
    return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}


def _check_config() -> None:
    missing = [k for k, v in (("JIRA_SITE", SITE), ("JIRA_EMAIL", EMAIL), ("JIRA_TOKEN", TOKEN)) if not v]
    if missing:
        raise RuntimeError(
            "Missing env vars: " + ", ".join(missing) +
            ". Set them in .env and load with python-dotenv."
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def test_connection() -> Dict[str, Any]:
    """Quick auth check — returns your own user record or raises."""
    _check_config()
    url = f"https://{SITE}/rest/api/3/myself"
    r = requests.get(url, headers={**_auth_header(), "Accept": "application/json"}, timeout=15)
    if r.status_code == 401:
        raise PermissionError("401 Unauthorized — check JIRA_EMAIL and JIRA_TOKEN.")
    if r.status_code == 403:
        raise PermissionError("403 Forbidden — token may lack the required scope.")
    r.raise_for_status()
    return r.json()


def search_issues(
    jql: str = DEFAULT_JQL,
    max_results: int = 20,
    fields: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Search Jira issues by JQL using the v3 enhanced search endpoint.

    Returns a list of simplified issue dicts ready for the widget.
    """
    _check_config()
    url = f"https://{SITE}/rest/api/3/search/jql"
    params = {
        "jql": jql,
        "maxResults": max_results,
        "fields": ",".join(fields or DEFAULT_FIELDS),
    }
    r = requests.get(
        url,
        headers={**_auth_header(), "Accept": "application/json"},
        params=params,
        timeout=20,
    )

    if r.status_code == 401:
        raise PermissionError("401 Unauthorized — token may be expired or revoked.")
    if r.status_code == 429:
        retry = r.headers.get("Retry-After", "?")
        raise RuntimeError(f"Rate limited (429). Retry after {retry}s.")
    if r.status_code >= 500:
        raise RuntimeError(f"Jira server error {r.status_code}: {r.text[:200]}")
    r.raise_for_status()

    data = r.json()
    issues = data.get("issues", [])

    simplified: List[Dict[str, Any]] = []
    for it in issues:
        f = it.get("fields", {})
        status = f.get("status") or {}
        priority = f.get("priority") or {}
        assignee = f.get("assignee") or {}
        issuetype = f.get("issuetype") or {}
        simplified.append({
            "key": it.get("key", "?"),
            "summary": f.get("summary", "(no summary)"),
            "status": status.get("name", "Unknown"),
            # statusCategory.key is the stable, workflow-agnostic value[citation:7][citation:8]
            "status_category": (status.get("statusCategory") or {}).get("key", "unknown"),
            "priority": priority.get("name", "None"),
            "assignee": assignee.get("displayName", "Unassigned"),
            "type": issuetype.get("name", "Issue"),
            "updated": f.get("updated", ""),
        })
    return simplified


def get_board_issues(
    board_id: int,
    jql: str = "",
    max_results: int = 50,
    fields: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Fetch issues from a Jira Software board (all issues by default)."""
    _check_config()
    url = f"https://{SITE}/rest/agile/1.0/board/{board_id}/issue"
    params: Dict[str, Any] = {
        "maxResults": max_results,
        "fields": ",".join(fields or DEFAULT_FIELDS),
    }
    if jql:
        params["jql"] = jql

    r = requests.get(
        url,
        headers={**_auth_header(), "Accept": "application/json"},
        params=params,
        timeout=20,
    )

    if r.status_code == 401:
        raise PermissionError("401 Unauthorized — token may be expired or revoked.")
    if r.status_code == 403:
        raise PermissionError("403 Forbidden — you don't have permission to view this board.")
    if r.status_code == 404:
        raise RuntimeError(f"Board {board_id} not found.")
    if r.status_code == 429:
        raise RuntimeError(f"Rate limited (429). Retry after {r.headers.get('Retry-After', '?')}s.")
    r.raise_for_status()

    issues = r.json().get("issues", [])
    simplified: List[Dict[str, Any]] = []
    for it in issues:
        f = it.get("fields", {})
        status = f.get("status") or {}
        priority = f.get("priority") or {}
        assignee = f.get("assignee") or {}
        issuetype = f.get("issuetype") or {}
        simplified.append({
            "key": it.get("key", "?"),
            "summary": f.get("summary", "(no summary)"),
            "status": status.get("name", "Unknown"),
            "status_category": (status.get("statusCategory") or {}).get("key", "unknown"),
            "priority": priority.get("name", "None"),
            "assignee": assignee.get("displayName", "Unassigned"),
            "type": issuetype.get("name", "Issue"),
            "updated": f.get("updated", ""),
        })
    return simplified
# ---------------------------------------------------------------------------
# CLI self-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("Testing Jira connection…")
    try:
        me = test_connection()
        print(f"✅ Authenticated as: {me.get('displayName')} <{me.get('emailAddress', 'hidden')}>")
    except Exception as exc:
        print(f"❌ Auth failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)

    print("\nFetching open issues assigned to you…")
    try:
        issues = search_issues()
        print(f"Found {len(issues)} issue(s):\n")
        for i in issues:
            print(f"  {i['key']:>10}  [{i['status']:>12}]  {i['priority']:>8}  {i['summary'][:60]}")
    except Exception as exc:
        print(f"❌ Query failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)
