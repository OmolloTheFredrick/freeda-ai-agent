"""Jira widget — frameless, always-on-top issue dashboard (pywebview).

Matches the Freeda / System glass theme: translucent dark panel, white text,
single accent hue, draggable header, tab-free single view.

Filtering rules:
  1. Only issues assigned to you, in the "In Progress" status category,
     that belong to an ACTIVE sprint (sprint in openSprints()).
  2. Primary work items (Epic / Story / Task / Bug) are shown if any exist.
  3. Sub-tasks are shown only when no primary work items are present.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

import webview
from dotenv import load_dotenv

# Load .env before importing jira_client (it reads env vars at module level)
load_dotenv()

from freeda_app.integrations import jira_client  # noqa: E402

from freeda_app.shared import apps  # noqa: E402 - the command mailbox this widget is driven through
from freeda_app.paths import assets_dir, repo_root

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 420
WINDOW_HEIGHT = 720
POLL_SECONDS = 600
MAX_ISSUES = 50
BOARD_ID = int(os.environ.get("JIRA_BOARD_ID", "1"))

REQUIRED_CLAUSES = (
    "assignee = currentUser() "
    "AND statusCategory = 'In Progress' "
    "AND sprint in openSprints()"
)
DEFAULT_ORDER = "ORDER BY priority DESC, updated DESC"


def build_jql(user_jql: str) -> str:
    parts = re.split(r"\border\s+by\b", user_jql or "", maxsplit=1, flags=re.IGNORECASE)
    extra = parts[0].strip()
    order = f"ORDER BY {parts[1].strip()}" if len(parts) > 1 and parts[1].strip() else DEFAULT_ORDER
    where = REQUIRED_CLAUSES + (f" AND ({extra})" if extra else "")
    return f"{where} {order}"


JQL = build_jql(os.environ.get("JIRA_JQL", ""))

PRIMARY_TYPES = {"epic", "story", "task", "bug", "spike", "initiative"}

PRIORITY_RANK = {
    "blocker": 0, "highest": 0, "critical": 0,
    "high": 1, "major": 1,
    "medium": 2,
    "low": 3, "minor": 3,
    "lowest": 4, "trivial": 4,
}


# ---------------------------------------------------------------------------
# Filtering / ordering
# ---------------------------------------------------------------------------
def filter_primary_or_fallback(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    primary = [
        i for i in issues
        if (i.get("type") or "").strip().lower() in PRIMARY_TYPES
    ]
    return primary if primary else issues


def sort_by_priority(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def rank(i: Dict[str, Any]) -> int:
        return PRIORITY_RANK.get((i.get("priority") or "").strip().lower(), 5)
    return sorted(issues, key=rank)


# ---------------------------------------------------------------------------
# HTML / CSS
# ---------------------------------------------------------------------------
PAGE = (assets_dir() / "jira_widget.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Issue details
# ---------------------------------------------------------------------------
_BASE_URL_ENV = ("JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN", "JIRA_SITE")
_BASE_URL_ATTR = ("BASE_URL", "JIRA_BASE_URL", "JIRA_URL", "JIRA_SERVER", "JIRA_HOST", "JIRA_DOMAIN")
_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*-\d+")
MAX_TEXT_CHARS = 20000


def _jira_base_url() -> str:
    value = ""
    for name in _BASE_URL_ENV:
        value = os.environ.get(name, "").strip()
        if value:
            break
    if not value:
        for attr in _BASE_URL_ATTR:
            candidate = getattr(jira_client, attr, "")
            if isinstance(candidate, str) and candidate.strip():
                value = candidate.strip()
                break
    if not value:
        raise RuntimeError(
            "Jira site URL not found. Set JIRA_BASE_URL "
            "(e.g. https://yourcompany.atlassian.net) in your .env file."
        )
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    return value.rstrip("/")


def _adf_to_text(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_adf_to_text(n) for n in node)
    if not isinstance(node, dict):
        return ""

    kind = node.get("type")
    attrs = node.get("attrs") or {}
    content = node.get("content") or []

    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    if kind == "mention":
        return attrs.get("text") or "@someone"
    if kind == "emoji":
        return attrs.get("text") or attrs.get("shortName", "")
    if kind in ("inlineCard", "blockCard", "embedCard"):
        return attrs.get("url", "")
    if kind == "rule":
        return "\n---\n\n"
    if kind in ("media", "mediaSingle", "mediaGroup", "mediaInline"):
        return "[attachment]\n"
    if kind in ("bulletList", "orderedList"):
        lines = []
        for i, item in enumerate(content, 1):
            prefix = "• " if kind == "bulletList" else f"{i}. "
            body = _adf_to_text(item).strip().replace("\n", "\n   ")
            lines.append(prefix + body)
        return "\n".join(lines) + "\n\n"
    if kind == "codeBlock":
        return _adf_to_text(content).strip("\n") + "\n\n"
    if kind == "table":
        return "".join(_adf_to_text(row) for row in content) + "\n"
    if kind == "tableRow":
        cells = [_adf_to_text(c).strip().replace("\n", " ") for c in content]
        return " | ".join(cells) + "\n"
    if kind in ("paragraph", "heading"):
        return _adf_to_text(content) + "\n\n"
    if kind == "blockquote":
        quoted = _adf_to_text(content).strip().replace("\n", "\n> ")
        return "> " + quoted + "\n\n"
    return _adf_to_text(content)


def _clean_text(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS].rstrip() + "\n… (truncated)"
    return text


def fetch_issue_details(key: str) -> Dict[str, Any]:
    if not _KEY_RE.fullmatch(key or ""):
        raise ValueError(f"Invalid issue key: {key!r}")

    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_TOKEN", "")
    if not email or not token:
        raise PermissionError("JIRA_EMAIL / JIRA_TOKEN are not set")

    url = f"{_jira_base_url()}/rest/api/3/issue/{key}?fields=description,comment"
    auth = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        url, headers={"Authorization": f"Basic {auth}", "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise PermissionError(f"HTTP {exc.code} from Jira") from exc
        raise RuntimeError(f"Jira returned HTTP {exc.code} for {key}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach Jira: {exc}") from exc

    fields = data.get("fields") or {}
    comments = (fields.get("comment") or {}).get("comments") or []
    last = max(comments, key=lambda c: c.get("created", "")) if comments else None

    return {
        "description": _clean_text(_adf_to_text(fields.get("description"))),
        "comment": (
            {
                "author": (last.get("author") or {}).get("displayName", "Unknown"),
                "created": last.get("created", ""),
                "body": _clean_text(_adf_to_text(last.get("body"))),
            }
            if last
            else None
        ),
        "error": None,
    }


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class Api:
    def get_details(self, key: str) -> Dict[str, Any]:
        try:
            return fetch_issue_details(key)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}

    def refresh(self) -> None:
        refresh_event.set()

    def close(self) -> None:
        stop_event.set()
        refresh_event.set()
        if window is not None:
            window.destroy()


window: Optional[webview.Window] = None
stop_event = threading.Event()
refresh_event = threading.Event()


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------
def poll_loop() -> None:
    print(f"[jira] JQL: {JQL}", flush=True)
    while not stop_event.is_set():
        refresh_event.clear()
        started = time.monotonic()
        if window is not None:
            try:
                window.evaluate_js("setRefreshing(true)")
            except Exception:
                break
        payload: Dict[str, Any] = {
            "board": f"Board {BOARD_ID} · active sprint",
            "time": time.strftime("%H:%M:%S"),
            "status": "Fetching…",
            "issues": [],
            "error": None,
        }
        try:
            raw = jira_client.get_board_issues(
                board_id=BOARD_ID, jql=JQL, max_results=MAX_ISSUES
            )
            issues = sort_by_priority(filter_primary_or_fallback(raw))
            hidden = len(raw) - len(issues)

            payload["issues"] = issues
            extra = ""
            if hidden > 0:
                extra = f" · {hidden} sub-task{'s' if hidden != 1 else ''} hidden"
            payload["status"] = (
                f"Updated {time.strftime('%H:%M')} · {len(issues)} issue(s){extra}"
                f" · next {time.strftime('%H:%M', time.localtime(time.time() + POLL_SECONDS))}"
            )
        except PermissionError as exc:
            payload["status"] = "Authentication error"
            payload["error"] = (
                f"Authentication failed: {exc}\n\n"
                "Check JIRA_EMAIL and JIRA_TOKEN in your .env file. "
                "Generate a new token at "
                "https://id.atlassian.com/manage-profile/security/api-tokens"
            )
        except Exception as exc:
            payload["status"] = "Fetch error"
            payload["error"] = f"{type(exc).__name__}: {exc}"

        if window is not None:
            try:
                window.evaluate_js(f"render({json.dumps(payload)})")
            except Exception:
                break

        elapsed = time.monotonic() - started
        refresh_event.wait(max(1.0, POLL_SECONDS - elapsed))


# ---------------------------------------------------------------------------
# Commands from the app tool (the file mailbox in ``apps``)
# ---------------------------------------------------------------------------
def _run_command(cmd: Dict[str, Any]) -> None:
    """Act on one command from the app tool (decision 0090)."""
    win = window
    if win is None:
        return
    action = str(cmd.get("action") or "").strip().lower()
    if action == "focus":
        win.evaluate_js(f"focusIssue({json.dumps(str(cmd.get('key') or ''))})")
    elif action == "refresh":
        refresh_event.set()
    elif action == "close":
        Api().close()


def command_loop() -> None:
    """Watch the ``jira`` command mailbox and run whatever the tool leaves."""
    while not stop_event.is_set():
        cmd = apps.take_command("jira")
        if cmd:
            try:
                _run_command(cmd)
            except Exception as exc:  # noqa: BLE001 - never let one bad command stop the loop
                print(f"[jira] command failed: {type(exc).__name__}: {exc}", flush=True)
        stop_event.wait(0.5)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    global window
    window = webview.create_window(
        "Jira",
        html=PAGE,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,
        on_top=True,
        transparent=True,
        resizable=True,
        background_color="#05070d",
        js_api=Api(),
    )

    started = {"done": False}

    def on_loaded() -> None:
        if started["done"]:
            return
        started["done"] = True
        threading.Thread(target=poll_loop, daemon=True).start()
        threading.Thread(target=command_loop, daemon=True).start()

    window.events.loaded += on_loaded
    window.events.closed += lambda: stop_event.set()

    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
