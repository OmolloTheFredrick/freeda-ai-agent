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
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root {
  --bg: #070b18;
  --card: rgba(255,255,255,.045);
  --line: rgba(90, 140, 230, .22);
  --line-hi: rgba(120, 180, 255, .5);
  --text: #eaf1ff;
  --dim: #8ea0c4;
  --accent: #8ab4ff;
  --ok: #8ab4ff;
  --warn: #c8b6ff;
  --bad: #f87171;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12.5px; font-weight: 400;
  overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap {
  height: 100vh;
  display: flex; flex-direction: column;
  background: radial-gradient(120% 90% at 20% 0%, rgba(16,26,54,.85) 0%, rgba(7,11,24,.88) 60%);
  border-radius: 18px;
  border: 1px solid rgba(80,130,220,.28);
  box-shadow: 0 0 24px rgba(30,90,200,.18), inset 0 0 0 1px rgba(255,255,255,.02);
  backdrop-filter: blur(14px);
  overflow: hidden;
}

#head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 16px 10px 16px;
  border-bottom: 1px solid var(--line);
  -webkit-app-region: drag;
  cursor: grab;
}
#head:active { cursor: grabbing; }
#head h1 {
  margin: 0; font-size: 13px; font-weight: 400; letter-spacing: .02em;
  color: var(--text);
}
#sub { margin-top: 2px; font-size: 10.5px; color: var(--dim); }
.btns { display: flex; gap: 6px; -webkit-app-region: no-drag; }
.iconbtn {
  background: transparent; color: var(--dim); border: 1px solid var(--line);
  border-radius: 6px; width: 24px; height: 24px; cursor: pointer; font-size: 11px;
  display: flex; align-items: center; justify-content: center;
}
.iconbtn:hover { color: #fff; border-color: var(--line-hi); background: rgba(138,180,255,.12); }
#refresh:disabled { cursor: default; color: var(--accent); }
#ricon { display: inline-block; font-size: 13px; line-height: 1; }
#refresh.spin #ricon { animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

#status-bar {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 16px; font-size: 10.5px; color: var(--dim);
  border-bottom: 1px solid var(--line);
}
#status-bar .grow { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

#summary {
  display: flex; flex-wrap: wrap; gap: 5px;
  padding: 10px 12px 4px 12px;
}

#scroll {
  flex: 1; overflow-y: auto; padding: 8px 12px 14px 12px;
}
#scroll::-webkit-scrollbar { width: 5px; }
#scroll::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }

.divider {
  font-size: 9.5px; letter-spacing: .12em; color: var(--dim);
  text-transform: uppercase;
  margin: 10px 2px 6px 2px;
}
.divider:first-child { margin-top: 0; }

.issue {
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 12px; margin-bottom: 8px; transition: border-color .15s;
  cursor: pointer;
}
.issue:hover { border-color: var(--line-hi); }
.issue.open { border-color: var(--line-hi); }
.issue.flash { box-shadow: 0 0 0 2px rgba(138,180,255,.4), 0 0 18px rgba(90,150,255,.3); }
.issue .row1 { display: flex; align-items: center; gap: 8px; margin-bottom: 5px; }
.issue .key {
  font-size: 10px; color: var(--accent);
  letter-spacing: .06em; background: rgba(138,180,255,.1);
  padding: 1px 6px; border-radius: 4px;
}
.issue .type { font-size: 10px; color: var(--dim); }
.issue .chev { margin-left: auto; color: var(--dim); font-size: 10px; transition: transform .15s; }
.issue.open .chev { transform: rotate(90deg); color: var(--accent); }
.issue .summary { font-size: 12.5px; line-height: 1.4; color: var(--text); margin-bottom: 6px; }
.issue .row2 { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }

.pill {
  display: inline-block; padding: 1px 8px; border-radius: 999px;
  font-size: 10px; letter-spacing: .02em;
}
.pill.todo       { background: rgba(138,180,255,.08); color: #a8afc1; }
.pill.inprogress { background: rgba(138,180,255,.15); color: var(--accent); }
.pill.review     { background: rgba(200,182,255,.15); color: var(--warn); }
.pill.hold       { background: rgba(200,182,255,.15); color: var(--warn); }
.pill.done       { background: rgba(138,180,255,.12); color: var(--accent); }
.pill.highest    { background: rgba(248,113,113,.20); color: var(--bad); }
.pill.high       { background: rgba(248,113,113,.15); color: var(--bad); }
.pill.medium     { background: rgba(200,182,255,.15); color: var(--warn); }
.pill.low        { background: rgba(138,180,255,.10); color: var(--accent); }
.pill.assignee   { background: rgba(255,255,255,.06); color: var(--dim); }

.details { margin-top: 10px; cursor: default; }
.details[hidden] { display: none; }
.sec { margin-bottom: 8px; }
.sec:last-child { margin-bottom: 0; }
.lbl {
  display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
  font-size: 9px; letter-spacing: .12em; color: var(--dim);
  margin-bottom: 4px;
}
.lbl .meta { letter-spacing: 0; text-transform: none; font-size: 10px; color: var(--dim); }
.txt {
  max-height: 130px; overflow-y: auto; overflow-x: hidden;
  background: rgba(0,0,0,.28); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 10px; font-size: 11px; line-height: 1.5; color: #c9cfdf;
  white-space: pre-wrap; overflow-wrap: anywhere;
  user-select: text; -webkit-user-select: text; cursor: text;
}
.txt::-webkit-scrollbar { width: 5px; }
.txt::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }
.txt .none, .loading { color: var(--dim); font-style: italic; }
.loading { font-size: 11px; padding: 4px 2px; }
.derr {
  background: rgba(248,113,113,.1); border: 1px solid rgba(248,113,113,.3);
  border-radius: 8px; padding: 8px 10px; color: #fca5a5; font-size: 10.5px;
  line-height: 1.45; user-select: text; -webkit-user-select: text;
}
.empty {
  text-align: center; color: var(--dim); padding: 40px 20px; font-size: 12px;
  line-height: 1.5;
}
.error {
  background: rgba(248,113,113,.1); border: 1px solid rgba(248,113,113,.3);
  border-radius: 10px; padding: 14px; color: #fca5a5; font-size: 11px;
  line-height: 1.5; word-break: break-word;
}
</style></head>
<body>
<div id="wrap">
  <div id="head">
    <div style="flex:1">
      <h1>JIRA · GTV</h1>
      <div id="sub">starting…</div>
    </div>
    <div class="btns">
      <button id="refresh" class="iconbtn" onclick="pywebview.api.refresh()" title="Refresh now"><span id="ricon">↻</span></button>
      <button class="iconbtn" onclick="pywebview.api.close()" title="Close">✕</button>
    </div>
  </div>
  <div id="status-bar">
    <div class="grow" id="status">Loading…</div>
    <div id="count" style="font-variant-numeric:tabular-nums"></div>
  </div>
  <div id="summary"></div>
  <div id="scroll"></div>
</div>
<script>
const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function statusClass(cat, statusName) {
  const name = (statusName || '').toLowerCase();
  const c = (cat || '').toLowerCase();
  if (c === 'done') return 'done';
  if (name.includes('hold') || name.includes('block')) return 'hold';
  if (name.includes('review')) return 'review';
  if (c === 'in-flight' || c === 'indeterminate' || c === 'in progress') return 'inprogress';
  return 'todo';
}

function priorityClass(p) {
  const l = (p || '').toLowerCase();
  if (l === 'highest' || l.includes('blocker') || l.includes('critical')) return 'highest';
  if (l === 'high' || l === 'major') return 'high';
  if (l === 'medium') return 'medium';
  if (l === 'low' || l === 'lowest' || l === 'minor' || l === 'trivial') return 'low';
  return '';
}

function setRefreshing(on) {
  const b = $('refresh');
  if (!b) return;
  b.disabled = on;
  b.classList.toggle('spin', on);
}

function render(data) {
  setRefreshing(false);
  $('sub').textContent = data.board + ' · ' + data.time;
  $('status').textContent = data.status || '';
  $('count').textContent = data.issues.length + ' issue' + (data.issues.length === 1 ? '' : 's');

  const box = $('scroll');
  const sum = $('summary');
  sum.innerHTML = '';

  if (data.error) {
    box.innerHTML = '<div class="error">' + esc(data.error) + '</div>';
    return;
  }
  if (!data.issues.length) {
    box.innerHTML = '<div class="empty">Nothing in progress and assigned to you in the active sprint.</div>';
    return;
  }

  const counts = {};
  data.issues.forEach(it => {
    const p = it.priority || 'None';
    counts[p] = (counts[p] || 0) + 1;
  });
  sum.innerHTML = Object.entries(counts).map(([p, n]) => {
    const pc = priorityClass(p);
    return '<span class="pill ' + pc + '">' + esc(p) + ' · ' + n + '</span>';
  }).join('');

  let lastPriority = null;
  box.innerHTML = data.issues.map(it => {
    const sc = statusClass(it.status_category, it.status);
    const pc = priorityClass(it.priority);

    let divider = '';
    if (it.priority !== lastPriority) {
      lastPriority = it.priority;
      divider = '<div class="divider">' + esc(it.priority || 'No priority') + '</div>';
    }

    const card =
      '<div class="issue" data-key="' + esc(it.key) + '">' +
        '<div class="row1"><span class="key">' + esc(it.key) + '</span>' +
        '<span class="type">' + esc(it.type) + '</span><span class="chev">▸</span></div>' +
        '<div class="summary">' + esc(it.summary) + '</div>' +
        '<div class="row2">' +
          '<span class="pill ' + sc + '">' + esc(it.status) + '</span>' +
          (pc ? '<span class="pill ' + pc + '">' + esc(it.priority) + '</span>' : '') +
          '<span class="pill assignee">' + esc(it.assignee) + '</span>' +
        '</div>' +
        '<div class="details" hidden></div>' +
      '</div>';

    return divider + card;
  }).join('');

  detailsCache = {};
  Array.from(expanded).forEach(k => {
    const card = document.querySelector('.issue[data-key="' + k.replace(/"/g, '') + '"]');
    if (card) openCard(card, true); else expanded.delete(k);
  });
}

const expanded = new Set();
let detailsCache = {};

function relTime(iso) {
  const t = Date.parse(iso);
  if (isNaN(t)) return '';
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + 'm ago';
  if (s < 86400) return Math.round(s / 3600) + 'h ago';
  if (s < 86400 * 30) return Math.round(s / 86400) + 'd ago';
  return new Date(t).toLocaleDateString();
}

function sec(label, meta, bodyHtml) {
  return '<div class="sec"><div class="lbl"><span>' + label + '</span>' +
         (meta ? '<span class="meta">' + meta + '</span>' : '') +
         '</div><div class="txt">' + bodyHtml + '</div></div>';
}

function detailsHTML(d) {
  if (d.error) return '<div class="derr">' + esc(d.error) + '</div>';
  const none = (t) => '<span class="none">' + t + '</span>';
  const desc = d.description ? esc(d.description) : none('No description');
  let comment;
  if (d.comment) {
    const meta = esc(d.comment.author || 'Unknown') +
                 (d.comment.created ? ' · ' + esc(relTime(d.comment.created)) : '');
    comment = sec('LAST COMMENT', meta, d.comment.body ? esc(d.comment.body) : none('(empty comment)'));
  } else {
    comment = sec('LAST COMMENT', '', none('No comments yet'));
  }
  return sec('DESCRIPTION', '', desc) + comment;
}

async function loadDetails(key, el) {
  if (detailsCache[key]) { el.innerHTML = detailsHTML(detailsCache[key]); return; }
  el.innerHTML = '<div class="loading">Loading…</div>';
  let d;
  try { d = await pywebview.api.get_details(key); }
  catch (e) { d = { error: String(e) }; }
  if (d && !d.error) detailsCache[key] = d;
  if (expanded.has(key)) el.innerHTML = detailsHTML(d || { error: 'No response' });
}

function openCard(card, open) {
  const key = card.dataset.key;
  const el = card.querySelector('.details');
  card.classList.toggle('open', open);
  el.hidden = !open;
  if (open) { expanded.add(key); loadDetails(key, el); }
  else { expanded.delete(key); }
}

// Focus one ticket: expand it, scroll it into view and flash it. Called by the
// Python command loop when the app tool asks for a ticket (decision 0090).
function focusIssue(key) {
  const wanted = String(key || '').replace(/"/g, '');
  const card = document.querySelector('.issue[data-key="' + wanted + '"]');
  if (!card) return false;
  openCard(card, true);
  card.scrollIntoView({ block: 'center', behavior: 'smooth' });
  card.classList.add('flash');
  setTimeout(() => card.classList.remove('flash'), 1800);
  return true;
}

$('scroll').addEventListener('click', (ev) => {
  if (ev.target.closest('.details')) return;
  const card = ev.target.closest('.issue');
  if (card) openCard(card, !card.classList.contains('open'));
});
</script>
</body></html>
"""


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
