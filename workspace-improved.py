"""Freeda Workspace - improved preview.

A *separate*, testable window that renders the redesign in
``workspace_improvements.html`` and wires it to the real ``WorkspaceApi``
bridge, so the owner can try the new layout before switching ``workspace.py``
over to it.

Run it directly:

    python workspace-improved.py

What it reuses from ``workspace.py``
------------------------------------
The Python side is unchanged: ``WorkspaceApi`` (turns, sessions, streaming,
approvals, usage), the Dock identity machinery, ``inplace_restart`` geometry and
``load_env``. Only the page changes, plus a small bridge adapter (below) that
maps the mockup's demo controls onto the real bridge calls.

What the adapter wires
----------------------
- composer ``submit`` -> ``ask(text, mode, null)`` and streamed ``text`` /
  ``done`` / ``error`` events into the thread
- the left sidebar -> ``list_sessions`` and ``open_session``; the Projects tab ->
  ``list_projects``, then ``list_project_sessions`` per project, opening the
  project's **Default Session** when it has one, and ``+ New Project`` ->
  ``new_project`` (folder picker -> ``set_code_folder`` -> fresh session)
- the Session Log fold -> the live bridge log (``window.log``), capped at 60 rows
- the speech toggle -> ``toggle_voice``
- the mode dropdown -> ``set_mode`` (the live workspace's gate, including its
  approval card) and the mode passed with the next turn
- window close / minimise -> ``close_window`` / ``minimize_window``
- approvals -> the broker's full payload (title, message, code, meta, question,
  options, fields) answered through ``resolve_approval``

The mode of a session's last turn is remembered per session in
``~/.freeda/workspace_session_modes.json`` and restored when that session is
reopened or the window restarts, so the selector shows the mode the session was
actually used in.

What it deliberately does not do (yet)
--------------------------------------
- tool-call cards and reasoning folds are still collapsed rows: work goes to the
  Session Log, not into a per-turn fold in the thread
- attachments, the PDF modal, the Workspace card art and the file list are still
  the mockup's static placeholders

Icon set and transparency
-------------------------
The mockup's inline ``ui-ico`` SVGs are swapped for the workspace's Lucide icon
set (the same ``lucide@0.454.0`` CDN the current workspace loads). The window
keeps ``transparent=True`` and a transparent ``html, body``, so the desktop
shows through the gaps exactly as the current workspace does.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

import inplace_restart
import macos_app
import webview

import workspace
from workspace import WorkspaceApi


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "workspace_improvements.html"
SURFACE = "workspace-improved"


# ---------------------------------------------------------------------------
# Dock identity (a separate bundle, so this never collides with workspace.py)
# ---------------------------------------------------------------------------
IDENTITY = macos_app.Identity(
    name="Freeda Workspace Improved",
    bundle_id="ai.freeda.workspace-improved",
    icons=("workspace-icon.png", "freeda-avatar.png"),
    script=__file__,
)


# ---------------------------------------------------------------------------
# Per-session mode memory
# ---------------------------------------------------------------------------
# The live workspace keeps one mode for the whole window (``assistant.get_modes``
# in ``~/.pyclaw/freeda_modes.json``). The redesign remembers the mode of the
# last turn *per session*, so reopening "Default Session" comes back in Code
# even when another session was last used in Chat. The record is a small sidecar
# keyed by the session the turn will be recorded in:
#
#   chat:<transcript name>   a chat transcript (freeda_sessions)
#   code:<conversation id>   a project/code conversation (code_backend)
#   default                  no session open yet
#
# It is UI state only: nothing here changes policy, grants or provider config.
MODE_STORE = Path.home() / ".freeda" / "workspace_session_modes.json"
MODE_STORE_MAX = 200
VALID_MODES = ("chat", "plan", "work", "code")


def _modes_path() -> Path:
    """Where the per-session modes live (a temp dir in tests)."""
    override = os.environ.get("FREEDA_SESSION_MODES_PATH", "").strip()
    return Path(override) if override else MODE_STORE


def read_session_modes() -> dict[str, str]:
    """Every remembered session mode, ignoring anything malformed."""
    try:
        data = json.loads(_modes_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    clean: dict[str, str] = {}
    for key, value in data.items():
        mode = str(value or "").strip().lower()
        if key and mode in VALID_MODES:
            clean[str(key)] = mode
    return clean


def write_session_modes(modes: dict[str, str]) -> None:
    """Persist the map atomically, keeping the newest ``MODE_STORE_MAX`` keys."""
    kept = list(modes.items())[-MODE_STORE_MAX:]
    path = _modes_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(kept), indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:  # a widget never fails the window
        print(f"[workspace-improved] session modes: {exc}", flush=True)


def remember_session_mode(key: str, mode: str) -> None:
    """Record ``mode`` as the mode of ``key``, moving it to the newest slot."""
    key, mode = str(key or "").strip(), str(mode or "").strip().lower()
    if not key or mode not in VALID_MODES:
        return
    modes = read_session_modes()
    modes.pop(key, None)
    modes[key] = mode
    write_session_modes(modes)


def stored_session_mode(key: str, default: str = "") -> str:
    """The remembered mode for ``key``, or ``default`` when none is stored."""
    return read_session_modes().get(str(key or "").strip(), default)


def _session_key(kind: str, ident: str) -> str:
    """The store key for a session, so the same session always maps to one."""
    ident = str(ident or "").strip()
    return f"{kind}:{ident}" if ident else "default"


# ---------------------------------------------------------------------------
# Icons: swap the mockup's hand-inlined "ui-ico" SVGs for Lucide
# ---------------------------------------------------------------------------
def _norm_svg(inner: str) -> str:
    """Normalise an SVG's children so the self-closing and paired forms match."""
    s = re.sub(r">\s*</(?:path|polyline|polygon|line|circle|rect|ellipse)>", "/>", inner)
    s = re.sub(r">\s*<", "><", s)
    s = s.replace(" />", "/>")
    return re.sub(r"\s+", " ", s).strip()


# Normalised inner SVG -> Lucide name. Every distinct ui-ico icon in the mockup
# is covered; anything unmatched is left as-is rather than dropped.
_ICON_MAP: dict[str, str] = {
    '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>': "code",
    '<polyline points="20 6 9 17 4 12"/>': "check",
    '<path d="m6 9 6 6 6-6"/>': "chevron-down",
    '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>': "folder",
    '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>': "message-square",
    '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8"/><path d="M8 13h5"/>': "message-square-text",
    '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>': "sparkles",
    '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>': "sparkles",
    '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>': "copy",
    '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>': "search",
    '<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>': "git-branch",
    '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/><path d="M8 14h.01"/><path d="M12 14h4"/><path d="M8 18h.01"/><path d="M12 18h4"/>': "calendar-days",
    '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 7V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2"/><path d="M2 12h20"/>': "briefcase",
    '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>': "terminal",
    '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>': "x",
    '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/>': "pencil",
    '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>': "pencil-line",
    '<circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8"/><path d="M3.6 15h16.8"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>': "globe",
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>': "file-text",
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 13h6"/><path d="M9 17h4"/>': "file-text",
    '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>': "arrow-right",
    '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>': "image",
    '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="3" x2="9" y2="21"/>': "panel-left",
    '<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" y1="2" x2="12" y2="15"/>': "upload",
    '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>': "ellipsis",
    '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/>': "panel-right",
    '<line x1="5" y1="12" x2="19" y2="12"/>': "minus",
    '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>': "activity",
    '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5"/><path d="M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3"/>': "database",
    '<line x1="7" y1="17" x2="17" y2="7"/><polyline points="7 7 17 7 17 17"/>': "arrow-up-right",
    '<path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/>': "thumbs-down",
    '<path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/>': "thumbs-up",
    '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>': "external-link",
    '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>': "zap",
    '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>': "paperclip",
    '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/>': "mic",
    '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>': "send",
    '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3"/><path d="M15 1v3"/><path d="M9 20v3"/><path d="M15 20v3"/><path d="M20 9h3"/><path d="M20 14h3"/><path d="M1 9h3"/><path d="M1 14h3"/>': "cpu",
    '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>': "wrench",
    '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>': "mic",
    '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>': "clock",
    '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>': "link",
}

_SVG_RE = re.compile(r'<svg class="([^"]*ui-ico[^"]*)"([^>]*)>(.*?)</svg>', re.S)


def _lucide_icons(html: str) -> str:
    """Replace the mockup's inline ui-ico SVGs with Lucide placeholders."""

    def repl(match: re.Match[str]) -> str:
        classes, rest, inner = match.group(1), match.group(2), match.group(3)
        name = _ICON_MAP.get(_norm_svg(inner))
        if not name:
            return match.group(0)
        # Keep an element id (for example ``speechSpeakerIcon``) so scripts that
        # look it up keep working after the SVG becomes a Lucide placeholder.
        id_match = re.search(r'\bid="([^"]*)"', rest)
        id_attr = f' id="{id_match.group(1)}"' if id_match else ""
        return f'<i data-lucide="{name}"{id_attr} class="{classes}"></i>'

    return _SVG_RE.sub(repl, html)


# ---------------------------------------------------------------------------
# The bridge adapter: maps the mockup's harness onto the real WorkspaceApi
# ---------------------------------------------------------------------------
_BRIDGE_JS = r"""
<script>
(function () {
  // -- bridge log ----------------------------------------------------------
  // workspace.py writes this panel through ``_log`` (a global ``log`` call) and
  // through its own event stream. The mockup's five demo lines are replaced by
  // live ones on first use; the panel keeps at most LOG_MAX rows and pins itself
  // to the bottom, exactly like the live workspace's "Bridge log".
  const LOG_MAX = 60;
  function logStamp() {
    const d = new Date(), p = n => String(n).padStart(2, '0');
    return '[' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) + ']';
  }
  function logLine(msg, color) {
    const text = String(msg == null ? '' : msg);
    try { console.log('[freeda]', text); } catch (e) {}
    const box = document.getElementById('sessionLogList');
    if (!box) return;
    if (!box.dataset.live) { box.innerHTML = ''; box.dataset.live = '1'; }
    const row = document.createElement('div');
    row.className = 'session-log-entry' + (color ? ' text-' + color + '-300' : '');
    const stamp = document.createElement('span');
    stamp.className = 'session-log-time';
    stamp.textContent = logStamp();
    const body = document.createElement('span');
    body.className = 'session-log-text';
    body.textContent = ' ' + text;
    row.appendChild(stamp);
    row.appendChild(body);
    box.appendChild(row);
    while (box.children.length > LOG_MAX) box.firstChild.remove();
    box.scrollTop = box.scrollHeight;
  }
  window.log = logLine;
  window.FreedaLog = logLine;
  window.refreshProjects = window.refreshProjects || function () {};

  const HAS_PY = () => !!(window.pywebview && window.pywebview.api);
  function bridgeCall(method, ...args) {
    if (HAS_PY() && typeof window.pywebview.api[method] === 'function') {
      try {
        return Promise.resolve(window.pywebview.api[method](...args)).catch(err => {
          logLine('bridge error: ' + method + ': ' + ((err && err.message) || err), 'rose');
          return null;
        });
      } catch (e) {
        logLine('bridge error: ' + method + ': ' + e, 'rose');
        return Promise.resolve(null);
      }
    }
    return Promise.resolve(null);
  }
  window.bridgeCall = bridgeCall;

  let currentMode = 'Chat';
  let busy = false;
  let cur = null;

  const live = () => document.getElementById('liveMessages');
  const scroller = () => document.getElementById('chatScroll');
  const scroll = () => { const s = scroller(); if (s) s.scrollTop = s.scrollHeight; };
  const icons = () => { if (window.lucide) { try { lucide.createIcons(); } catch (_) {} } };
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>]/g,
      c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  }
  function escAttr(s) {
    return esc(s).replace(/["']/g, c => (c === '"' ? '&quot;' : '&#39;'));
  }

  function clearDemo() {
    const host = document.querySelector('#chatScroll .max-w-4xl');
    if (!host) return;
    for (const node of Array.from(host.children)) {
      if (node.id !== 'liveMessages') node.remove();
    }
  }
  function mount() { clearDemo(); return live(); }

  function renderSend() {
    const label = document.querySelector('form.composer-box .send-btn span');
    if (label) label.textContent = busy ? 'Stop' : 'Send';
  }

  function fmtTok(n) {
    n = Number(n) || 0;
    if (n >= 1e9) return (n / 1e9).toFixed(1).replace(/\.0$/, '') + 'B';
    if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M';
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'k';
    return String(Math.round(n));
  }
  function titleCase(s) {
    s = String(s || 'Chat');
    return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
  }
  function modeKey() { return String(currentMode || 'Chat').toLowerCase(); }

  async function refreshModelInfo() {
    const label = document.getElementById('modelValue');
    try {
      const info = await bridgeCall('model_info', modeKey());
      if (info && !info.error) {
        // Never show the chain label: it can carry a key alias and account
        // email. Provider/model (or the OpenCode id) is enough here.
        let text = '';
        if (info.provider && info.model) text = info.provider + '/' + info.model;
        else if (info.opencode) text = 'OpenCode \u00b7 ' + info.opencode;
        else if (info.brain) text = String(info.brain);
        else if (info.label) text = String(info.label).replace(/\s*\(.*$/, '');
        if (text && label) label.textContent = text;
      }
    } catch (e) { console.error('[improved] model_info', e); }
    await renderCtx();
    await renderTools();
  }

  async function renderTools() {
    const data = await bridgeCall('get_tools', modeKey());
    const tools = Array.isArray(data && data.tools) ? data.tools : [];
    const count = document.getElementById('toolsCount');
    if (count) count.textContent = tools.length + ' active';
    const label = document.getElementById('composerToolsLabel');
    if (label) label.textContent = tools.length + ' tools \u2022 ' + currentMode;
    const box = document.getElementById('toolsList');
    if (box) {
      box.innerHTML = tools.length ? tools.slice(0, 14).map(t =>
        '<div class="flex items-center gap-2 text-[#b9cdef]">' +
        '<span class="font-mono text-sky-300/90 text-[11px]">' + esc(t.name || '') + '</span>' +
        '<span class="text-[#7d98c7]">' + esc(t.desc || '') + '</span></div>').join('')
        : '<div class="text-[#7d98c7]">No tools in this mode.</div>';
    }
  }

  async function renderCtx() {
    const c = await bridgeCall('context_info', modeKey());
    if (!c) return;
    const used = Number(c.used) || 0, limit = Number(c.limit) || 0;
    const txt = document.getElementById('ctxTxt');
    if (txt) txt.textContent = fmtTok(used) + ' / ' + fmtTok(limit);
    const pct = limit ? Math.min(100, used / limit * 100) : 0;
    const bar = document.getElementById('ctxBar');
    if (bar) bar.style.width = pct.toFixed(2) + '%';
    const p = document.getElementById('ctxPct');
    if (p) p.textContent = pct.toFixed(1).replace(/\.0$/, '') + '% used';
    const tps = document.getElementById('ctxTps');
    if (tps) tps.textContent = (c.tps ? Number(c.tps).toFixed(1) : '--') + ' tok/s';
  }
  window.renderCtx = renderCtx;

  // -- projects ------------------------------------------------------------
  // A project card carries OpenCode's project id; its sessions are fetched on
  // click (``list_project_sessions``) and the card opens the project's
  // "Default Session" when it has one, so one click lands in the conversation
  // the project is actually continuing.
  const PROJECTS = {};
  let curProject = '';
  function projectById(id) { return PROJECTS[String(id || '')] || { name: String(id || ''), path: '', ids: String(id || '') }; }
  function setHeadings(title) {
    if (!title) return;
    const main = document.getElementById('mainSessionTitle');
    if (main) main.textContent = title;
    const right = document.getElementById('rightSessionTitle');
    if (right) right.textContent = title;
  }
  function newProjectButton() {
    return '<button type="button" id="newProjectBtn" class="new-proj-btn cursor-pointer" ' +
      'title="Start a session in another folder">' +
      '<i data-lucide="folder-plus" class="ui-ico ui-ico-sm"></i><span>New Project</span></button>';
  }

  async function refreshProjects() {
    const data = await bridgeCall('list_projects');
    const box = document.getElementById('projectsList');
    if (!box) return;
    curProject = '';
    const list = (data && data.projects) || [];
    for (const key of Object.keys(PROJECTS)) delete PROJECTS[key];
    list.forEach(p => {
      const id = String(p.id || p.name || '');
      if (!id) return;
      PROJECTS[id] = {
        name: p.name || id,
        path: p.path || '',
        ids: (p.ids && p.ids.length ? p.ids.join(',') : String(p.id || '')),
      };
    });
    if (!data || !data.ok || !list.length) {
      box.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">' +
        esc((data && data.error) || 'No projects found.') + '</div>' + newProjectButton();
      icons();
      logLine('projects: ' + ((data && data.error) || 'none'), 'amber');
      return;
    }
    box.innerHTML = list.map(p => {
      const id = String(p.id || p.name || '');
      const name = p.name || id || 'project';
      const path = p.path || '';
      const repo = p.vcs || '';
      const badge = p.current ? '' : ' hidden';
      // The live card's three actions: open the folder in Freeda Code, open it
      // on the Git panel, or reveal it in the OS file manager.
      const acts = !path ? '' :
        '<div class="flex flex-wrap items-center gap-1.5 pt-0.5">' +
        '<button type="button" class="proj-pill-btn cursor-pointer" data-ide="' + escAttr(path) + '" title="Open in Freeda Code">' +
        '<i data-lucide="code-2" class="ui-ico ui-ico-xs text-[#9cb2db]"></i><span>Open in IDE</span></button>' +
        '<button type="button" class="proj-pill-btn cursor-pointer" data-git="' + escAttr(path) + '" title="Open on the Git panel">' +
        '<i data-lucide="git-branch" class="ui-ico ui-ico-xs text-[#9cb2db]"></i><span>Open in Git</span></button>' +
        '<button type="button" class="proj-pill-btn cursor-pointer" data-browse="' + escAttr(path) + '" title="Reveal this folder on disk">' +
        '<i data-lucide="folder" class="ui-ico ui-ico-xs text-[#9cb2db]"></i><span>Files</span></button>' +
        '</div>';
      return '<div data-project="' + escAttr(id) + '" data-path="' + escAttr(path) + '" ' +
        'class="sidebar-entry proj-card' + (p.current ? ' is-current' : '') + ' cursor-pointer space-y-2">' +
        '<div class="flex items-center justify-between gap-2">' +
        '<span class="text-[14.5px] font-medium text-[#dce8ff] truncate">' + esc(name) + '</span>' +
        '<span class="proj-status' + badge + ' text-[12px] font-medium text-[#6aa6ff] shrink-0">Current</span>' +
        '</div>' +
        '<p class="text-[12px] text-[#8a9ec2] leading-snug break-all font-normal">' + esc(path) + '</p>' +
        (repo ? '<div class="text-[12px] text-[#8a9ec2]">' + esc(repo) + '</div>' : '') +
        acts + '</div>';
    }).join('<div class="glass-line mx-1 my-1"></div>') + newProjectButton();
    icons();
    // Coming back from a project's session list: restore the tab's own heading.
    try {
      if (typeof activeSidebarTab !== 'undefined' && activeSidebarTab === 'projects') {
        const heading = document.getElementById('sidebarListHeading');
        if (heading) heading.textContent = 'Projects';
      }
    } catch (e) { /* the design's tab state is optional */ }
    logLine('projects: ' + list.length + ' loaded');
  }
  window.refreshProjects = refreshProjects;

  function projectSessionRow(row) {
    const id = String(row.id || '');
    const title = String(row.title || row.name || id);
    const sub = String(row.subtitle || row.outcome || row.directory || '');
    const age = String(row.age || '');
    const conv = String(row.kind || '') === 'conversation';
    return '<div data-psession="' + escAttr(id) + '" data-title="' + escAttr(title) + '" ' +
      'class="sidebar-entry rounded-xl px-2.5 py-2.5 flex items-start gap-2.5 cursor-pointer">' +
      '<div class="w-8 h-8 rounded-lg bg-sky-500/15 flex items-center justify-center shrink-0 mt-0.5">' +
      '<i data-lucide="' + (conv ? 'message-square' : 'terminal') + '" class="w-4 h-4 text-sky-300"></i></div>' +
      '<div class="min-w-0 flex-1"><div class="flex items-center justify-between gap-1.5">' +
      '<span class="text-[12.5px] font-medium text-slate-200 truncate">' + esc(title) + '</span>' +
      '<span class="text-[11px] text-[#7d98c7] shrink-0">' + esc(age) + '</span></div>' +
      (sub ? '<p class="text-[11px] text-[#8fa8d6] truncate mt-0.5">' + esc(sub) + '</p>' : '') +
      '</div></div>';
  }

  async function openProject(id) {
    if (busy) { logLine('project click ignored: a turn is still running', 'amber'); return; }
    const p = projectById(id);
    curProject = String(id || '');
    const box = document.getElementById('projectsList');
    if (!box) return;
    box.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Loading sessions\u2026</div>';
    const heading = document.getElementById('sidebarListHeading');
    if (heading) heading.textContent = p.name + ' \u00b7 sessions';
    const data = await bridgeCall('list_project_sessions', p.ids || String(id || ''), p.path || '');
    const rows = (data && data.sessions) || [];
    const back = '<button type="button" id="projectsBack" class="proj-pill-btn cursor-pointer mb-1" ' +
      'title="All projects"><i data-lucide="arrow-left" class="ui-ico ui-ico-xs"></i>' +
      '<span>All projects</span></button>';
    if (!rows.length) {
      box.innerHTML = back + '<div class="text-[12px] text-[#7d98c7] px-2 py-3">' +
        'No sessions in this project yet. Send a message in Code mode to start one.</div>';
      icons();
      logLine('project ' + p.name + ': no sessions', 'amber');
      return;
    }
    box.innerHTML = back + rows.map(projectSessionRow).join('<div class="glass-line mx-2 my-0.5"></div>');
    icons();
    logLine('project ' + p.name + ': ' + rows.length + ' session' + (rows.length === 1 ? '' : 's'));
    // The project's Default Session is what its card opens.
    const def = rows.find(r => /^default\s+session$/i.test(String(r.title || '').trim()));
    if (def) await openProjectSession(def.id, def.title || 'Default Session');
  }
  window.openProject = openProject;

  function markActiveSession(id) {
    document.querySelectorAll('[data-psession]').forEach(row => {
      row.classList.toggle('conv-item-active', String(row.dataset.psession || '') === String(id || ''));
    });
    document.querySelectorAll('#conversationList [data-session]').forEach(row => {
      row.classList.toggle('conv-item-active', String(row.dataset.session || '') === String(id || ''));
    });
  }

  async function openProjectSession(id, title) {
    if (busy || !id) return;
    const p = projectById(curProject);
    logLine('open session: ' + (title || id));
    const data = await bridgeCall('open_project_session', String(id), p.path || '');
    if (!data || !data.ok) {
      const why = (data && data.error) || 'Could not open that session.';
      if (typeof showToast === 'function') showToast(why);
      logLine('open failed: ' + why, 'rose');
      return;
    }
    renderItems(data.items || []);
    setHeadings(title || (data.session && data.session.title) || String(id));
    markActiveSession(id);
    refreshModelInfo();
  }
  window.openProjectSession = openProjectSession;

  // The transcript of a project session, in the mockup's bubble style. The
  // work rows (tools, notices, compaction) go to the log, like the live fold.
  function renderItems(items) {
    clearDemo();
    const host = live();
    if (host) host.innerHTML = '';
    cur = null;
    for (const item of items) {
      const kind = String((item && item.kind) || '');
      if (kind === 'user') appendUser(item.text || '');
      else if (kind === 'assistant') {
        if (!item.text) continue;
        startAssistant();
        appendText(item.text);
        endAssistant(true);
      } else if (kind === 'reasoning') { /* visual only in this preview */ }
      else if (kind === 'tool') logLine('tool: ' + (item.name || item.label || item.title || 'call'));
      else if (kind === 'error') { startAssistant(); appendText('[error] ' + (item.message || item.title || '')); endAssistant(false); }
      else if (kind === 'compaction') logLine('session: context compacted');
      else if (item.label || kind) logLine('session: ' + (item.label || kind));
    }
    icons();
    scroll();
  }

  async function newProject() {
    logLine('new project: choosing a folder');
    const res = await bridgeCall('new_project');
    if (!res || !res.ok) {
      const why = (res && res.error) || '';
      if (why && typeof showToast === 'function') showToast(why);
      logLine('new project cancelled' + (why ? ': ' + why : ''), 'amber');
      return;
    }
    logLine('new project: ' + (res.path || ''));
    if (typeof showToast === 'function') showToast('New project: ' + (res.name || res.path || ''));
    await refreshProjects();
    await refreshSessions();
    await requestMode('code');
  }
  window.newProject = newProject;

  function wireLists() {
    const projects = document.getElementById('projectsList');
    if (projects && !projects.dataset.wired) {
      projects.dataset.wired = '1';
      projects.addEventListener('click', (e) => {
        const nw = e.target.closest('#newProjectBtn');
        if (nw) { e.stopPropagation(); newProject(); return; }
        const back = e.target.closest('#projectsBack');
        if (back) { e.stopPropagation(); refreshProjects(); return; }
        const browse = e.target.closest('[data-browse]');
        if (browse) {
          e.stopPropagation();
          bridgeCall('reveal_path', browse.dataset.browse);
          return;
        }
        const ide = e.target.closest('[data-ide]');
        if (ide) { e.stopPropagation(); openIDE(ide.dataset.ide, {}); return; }
        const git = e.target.closest('[data-git]');
        if (git) { e.stopPropagation(); openIDE(git.dataset.git, { panel: 'git' }); return; }
        const row = e.target.closest('[data-psession]');
        if (row) { e.stopPropagation(); openProjectSession(row.dataset.psession, row.dataset.title); return; }
        const card = e.target.closest('[data-project]');
        if (card) { openProject(card.dataset.project); return; }
      });
    }
    const conv = document.getElementById('conversationList');
    if (conv && !conv.dataset.wired) {
      conv.dataset.wired = '1';
      conv.addEventListener('click', (e) => {
        const row = e.target.closest('[data-session]');
        if (row) openSession(row.dataset.session);
      });
    }
  }

  function appendUser(text) {
    const host = mount();
    if (!host) return;
    host.insertAdjacentHTML('beforeend', `
      <div class="flex items-start gap-3.5 flex-row-reverse">
        <div class="w-9 h-9 rounded-full avatar-glow flex items-center justify-center shrink-0 mt-0.5">
          <i data-lucide="user" class="w-4 h-4 text-sky-300"></i>
        </div>
        <div class="flex-1 min-w-0">
          <div class="neon-card rounded-2xl px-4 py-3 text-[13.5px] text-slate-100 whitespace-pre-wrap">${esc(text)}</div>
        </div>
      </div>`);
    icons(); scroll();
  }

  function startAssistant() {
    const host = mount();
    if (!host || cur) return;
    const id = 'turn-' + Date.now() + '-' + Math.floor(Math.random() * 1000);
    host.insertAdjacentHTML('beforeend', `
      <div id="${id}" class="flex items-start gap-3.5">
        <div class="w-9 h-9 rounded-full freeda-star-badge flex items-center justify-center shrink-0 mt-0.5 overflow-hidden">
          <img class="freeda-avatar-img" src="${window.FREEDA_AVATAR || ''}" alt="Freeda">
        </div>
        <div class="flex-1 min-w-0 space-y-2">
          <div class="flex items-center gap-2">
            <span class="text-[14px] font-semibold text-white">Freeda</span>
            <span class="turn-status text-[11.5px] font-mono text-emerald-400">&bull; working&hellip;</span>
          </div>
          <div class="turn-body text-[13.5px] text-slate-100 leading-relaxed whitespace-pre-wrap"></div>
        </div>
      </div>`);
    const root = document.getElementById(id);
    cur = { root: root, body: root ? root.querySelector('.turn-body') : null };
    icons(); scroll();
  }

  function appendText(text) {
    if (!cur) startAssistant();
    if (!cur || !cur.body) return;
    cur.body.textContent += text;
    scroll();
  }

  function endAssistant(ok) {
    if (!cur) return;
    const status = cur.root && cur.root.querySelector('.turn-status');
    if (status) {
      status.textContent = ok ? '\u2022 done' : '\u2022 stopped';
      status.className = 'turn-status text-[11.5px] font-mono ' + (ok ? 'text-emerald-400' : 'text-rose-300');
    }
    cur = null;
    busy = false;
    renderSend();
  }

  async function sendUserMessage(e) {
    if (e) e.preventDefault();
    if (busy) { await bridgeCall('stop'); window.FreedaBridge.setState('idle'); endAssistant(false); return; }
    const input = document.getElementById('composerInput');
    const text = input ? (input.value || '').trim() : '';
    if (!text) return;
    input.value = '';
    appendUser(text);
    busy = true;
    renderSend();
    window.FreedaBridge.onEvent('turn_start');
    try { await bridgeCall('ask', text, currentMode.toLowerCase(), null); }
    catch (err) { appendText('\n[error] ' + err); window.FreedaBridge.setState('idle'); endAssistant(false); }
  }
  window.sendUserMessage = sendUserMessage;

  // -- mode ---------------------------------------------------------------
  // The selector is the same one workspace.py has (Chat/Plan/Work/Code). A
  // change goes through ``set_mode``, which runs the live workspace's gates and
  // can raise an approval card; the design's own pickMode then paints the
  // dropdown, the round header button, the right panel and the composer from
  // that one mode.
  const MODE_BY_KEY = { chat: 'Chat', plan: 'Plan', work: 'Work', code: 'Code' };
  function modeLabel(mode) { return MODE_BY_KEY[String(mode || '').toLowerCase()] || 'Chat'; }

  function paintMode(mode, quiet) {
    const label = modeLabel(mode);
    currentMode = label;
    const pick = window.__origPickMode;
    const btn = Array.from(document.querySelectorAll('.mode-dropdown-item'))
      .find(b => String(b.dataset.mode || '') === label);
    if (pick && btn) {
      // The design's pickMode ends with a "Switched to ..." toast; a restore
      // (startup, or reopening a session in its own mode) is not a switch.
      const prevToast = window.showToast;
      if (quiet) window.showToast = function () {};
      try { pick(btn); } catch (e) { console.error('[improved] pickMode', e); }
      finally { if (prevToast) window.showToast = prevToast; }
    }
    const value = document.getElementById('rightModeValue');
    if (value) value.textContent = label;
    icons();
    refreshModelInfo();
  }
  function setModeUI(mode) { paintMode(mode, true); }
  window.setModeUI = setModeUI;
  window.paintMode = paintMode;

  async function requestMode(mode) {
    const key = String(mode || '').toLowerCase();
    if (!MODE_BY_KEY[key]) {
      // Terminal and the P5 modes are not in this workspace's toggles, so the
      // selector offers them but the bridge refuses them (the live gate).
      const why = String(mode || key) + ' is not available in this workspace';
      if (typeof showToast === 'function') showToast(why);
      logLine('mode not available: ' + key, 'amber');
      return false;
    }
    if (busy) { logLine('mode change ignored: a turn is still running', 'amber'); return false; }
    if (key === modeKey()) { paintMode(key); return true; }
    const res = await bridgeCall('set_mode', key);
    if (!res || res.ok === false) {
      logLine('mode change cancelled, still ' + modeKey(), 'amber');
      return false;
    }
    logLine('mode -> ' + key);
    paintMode(res.mode || key);
    return true;
  }
  window.requestMode = requestMode;

  if (typeof window.pickMode === 'function') {
    window.__origPickMode = window.pickMode;
    // The dropdown item only paints once the bridge has allowed the switch, so
    // a refused or unconfirmed change never moves the selector.
    window.pickMode = function (btn) {
      const mode = btn && btn.dataset ? btn.dataset.mode : 'Chat';
      requestMode(mode);
    };
  }

  async function refreshSessions() {
    const list = document.getElementById('conversationList');
    if (!list) return;
    let rows = [];
    try { rows = await bridgeCall('list_sessions'); } catch (e) { rows = []; }
    if (!Array.isArray(rows) || !rows.length) {
      list.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">No saved conversations yet.</div>';
      return;
    }
    list.innerHTML = rows.slice(0, 30).map(row => `
      <div data-session="${escAttr(row.name || '')}"
           class="sidebar-entry ${row.active ? 'conv-item-active' : 'hover:bg-sky-400/10'} rounded-xl px-2.5 py-2.5 flex items-start gap-2.5 cursor-pointer transition-all">
        <div class="w-8 h-8 rounded-lg bg-sky-500/15 flex items-center justify-center shrink-0 mt-0.5">
          <i data-lucide="message-square" class="w-4 h-4 text-sky-300"></i>
        </div>
        <div class="min-w-0 flex-1">
          <div class="flex items-center justify-between gap-1.5">
            <span class="text-[12.5px] font-medium ${row.active ? 'text-white' : 'text-slate-200'} truncate">${esc(row.title || row.name || '')}</span>
            <span class="text-[11px] text-[#7d98c7] shrink-0">${esc(row.age || '')}</span>
          </div>
          <p class="text-[11px] text-[#8fa8d6] truncate mt-0.5">${esc(row.preview || '')}</p>
        </div>
      </div>`).join('');
    icons();
    const active = rows.find(r => r.active);
    if (active) setHeadings(active.title || active.name || '');
    logLine('conversations: ' + rows.length + ' loaded' + (active ? ' (active)' : ''));
  }
  window.refreshSessions = refreshSessions;

  async function openSession(name) {
    if (busy || !name) return;
    const data = await bridgeCall('open_session', name);
    if (!data || !data.ok) {
      const why = (data && data.error) || 'Could not open that conversation.';
      if (typeof showToast === 'function') showToast(why);
      logLine('open failed: ' + why, 'rose');
      return;
    }
    logLine('open chat: ' + (data.title || name));
    renderItems(data.items || []);
    if (data.warning) logLine(data.warning, 'amber');
    setHeadings(data.title || name);
    markActiveSession(name);
    renderCtx();
    refreshSessions();
  }
  window.openSession = openSession;

  if (typeof window.toggleSpeechState === 'function') {
    const origSpeech = window.toggleSpeechState;
    window.toggleSpeechState = function () {
      origSpeech();
      const btn = document.getElementById('speechToggleBtn');
      bridgeCall('toggle_voice', !!(btn && btn.classList.contains('active')));
    };
  }

  // IDE overlay, ported from workspace.py. ``ide.PAGE`` runs in a same-origin
  // srcdoc iframe and reaches Python through ``window.FreedaIDEHost``.
  let ideRoot = '';
  function ideHost() {
    if (!HAS_PY()) return null;
    return new Proxy({}, {
      get: (_, name) => (name === 'then' || typeof name !== 'string') ? undefined
        : (...args) => Promise.resolve(window.pywebview.api.ide_call(name, args)),
    });
  }
  function ideForward(kind, payload) {
    const frame = document.getElementById('ideFrame');
    const w = frame && frame.contentWindow;
    if (w && typeof w.ideEvent === 'function') { try { w.ideEvent(kind, payload || {}); } catch (e) {} }
  }
  async function openIDE(path, opts) {
    opts = opts || {};
    if (!path) return;
    let info = { ok: true, path: path, root: String(path).split('/').filter(Boolean).pop() || path,
      session: opts.session || '' };
    if (HAS_PY()) {
      const r = await bridgeCall('ide_open', path, opts.session || '');
      if (!r || !r.ok) {
        if (typeof window.showToast === 'function') window.showToast('Could not open ' + path);
        return;
      }
      info = r;
    }
    window.FreedaIDEHost = ideHost();
    const layer = document.getElementById('ideLayer'), frame = document.getElementById('ideFrame');
    if (!layer || !frame) return;
    layer.classList.remove('hidden');
    layer.setAttribute('aria-hidden', 'false');
    if (!frame.getAttribute('srcdoc')) {
      window.FreedaIDEBoot = { info: info, opts: opts };
      frame.setAttribute('srcdoc', document.getElementById('ideSrc').value);
    } else if (frame.contentWindow && frame.contentWindow.ideReload) {
      frame.contentWindow.ideReload(info, opts);
    }
    ideRoot = info.path || path;
    setTimeout(() => { try { frame.focus(); } catch (e) {} }, 60);
  }
  function closeIDE() {
    const layer = document.getElementById('ideLayer'); if (!layer) return;
    layer.classList.add('hidden');
    layer.setAttribute('aria-hidden', 'true');
  }
  window.openIDE = openIDE;
  window.closeIDE = closeIDE;
  window.ideForward = ideForward;

  // Window controls (frameless window) + approval fallback.
  document.querySelectorAll('button[title="Minimize"]').forEach(b => { b.onclick = () => bridgeCall('minimize_window'); });
  document.querySelectorAll('button[title="Close"]').forEach(b => { b.onclick = () => bridgeCall('close_window'); });

  function approvalCard(p) {
    const host = live();
    if (!host) { logLine('approval requested, but the chat is not mounted', 'amber'); return; }
    const id = String(p.id || '');
    const meta = Array.isArray(p.meta) ? p.meta : [];
    const options = Array.isArray(p.options) ? p.options : [];
    const fields = Array.isArray(p.fields) ? p.fields : [];
    const metaHtml = meta.length
      ? '<div class="text-[11.5px] text-[#8fa8d6] space-y-0.5">' + meta.map(m =>
          '<div><span class="text-[#7d98c7]">' + esc(m.label || '') + ':</span> ' +
          esc(m.value || '') + '</div>').join('') + '</div>'
      : '';
    const fieldsHtml = fields.map(f => {
      const key = String(f.key || f.id || '');
      const type = String(f.type || 'text');
      const title = esc(f.title || key);
      if (type === 'choice' || type === 'select' || type === 'multi') {
        const opts = Array.isArray(f.options) ? f.options : [];
        return '<label class="block text-[12px] text-slate-300 pt-1">' + title + '</label>' +
          '<select data-approval-field="' + escAttr(key) + '" class="w-full rounded-lg ' +
          'bg-[#06112c]/70 border border-sky-400/20 px-2 py-1.5 text-[12px] text-slate-100">' +
          opts.map(o => '<option value="' + escAttr(o.value || o.id || '') + '">' +
            esc(o.label || o.value || '') + '</option>').join('') + '</select>';
      }
      return '<label class="block text-[12px] text-slate-300 pt-1">' + title + '</label>' +
        '<input data-approval-field="' + escAttr(key) + '" type="text" class="w-full rounded-lg ' +
        'bg-[#06112c]/70 border border-sky-400/20 px-2 py-1.5 text-[12px] text-slate-100">';
    }).join('');
    const optionsHtml = options.length
      ? '<div class="flex flex-wrap gap-2 pt-1">' + options.map(o =>
          '<button type="button" data-approval-option="' + escAttr(o.id || o.value || '') + '" ' +
          'class="px-3 py-1.5 rounded-lg bg-sky-500/15 text-sky-200 text-[12px]">' +
          esc(o.label || o.id || '') + '</button>').join('') + '</div>'
      : '';
    host.insertAdjacentHTML('beforeend',
      '<div class="neon-panel rounded-2xl p-4 space-y-2" data-approval="' + escAttr(id) + '">' +
      '<div class="text-[13px] font-semibold text-amber-200">' + esc(p.title || 'Approval needed') + '</div>' +
      (p.message ? '<div class="text-[12.5px] text-slate-200 whitespace-pre-wrap">' + esc(p.message) + '</div>' : '') +
      (p.code ? '<pre class="text-[11.5px] font-mono text-sky-200 bg-[#06112c]/60 rounded-lg p-2 ' +
        'overflow-x-auto whitespace-pre-wrap">' + esc(p.code) + '</pre>' : '') +
      metaHtml +
      (p.question ? '<div class="text-[12.5px] text-slate-100">' + esc(p.question) + '</div>' : '') +
      fieldsHtml + optionsHtml +
      '<div class="flex gap-2 pt-1">' +
      '<button type="button" data-approval-answer="1" class="px-3 py-1.5 rounded-lg ' +
      'bg-emerald-500/20 text-emerald-200 text-[12px]">' + esc(p.approve_label || 'Approve') + '</button>' +
      '<button type="button" data-approval-answer="0" class="px-3 py-1.5 rounded-lg ' +
      'bg-rose-500/20 text-rose-200 text-[12px]">' + esc(p.deny_label || 'Deny') + '</button>' +
      '</div></div>');
    logLine('approval requested' + (p.kind ? ' (' + p.kind + ')' : ''));
    scroll();
  }

  // One resolver for every button on a card: the option buttons approve with
  // that option, the footer buttons approve or deny, and any filled fields travel
  // with the answer (the broker's ``answers`` argument).
  function resolveApprovalCard(card, approved, option) {
    if (!card) return;
    const id = String(card.dataset.approval || '');
    const answers = {};
    card.querySelectorAll('[data-approval-field]').forEach(el => {
      answers[el.dataset.approvalField] = el.value || '';
    });
    const payload = Object.keys(answers).length ? answers : null;
    bridgeCall('resolve_approval', id, !!approved, option || '', payload);
    logLine((approved ? 'approved' : 'denied') + (option ? ' ' + option : '') + ' ' + id,
      approved ? 'emerald' : 'amber');
    card.remove();
  }
  document.addEventListener('click', (e) => {
    const opt = e.target.closest('[data-approval-option]');
    if (opt) { resolveApprovalCard(opt.closest('[data-approval]'), true, opt.dataset.approvalOption); return; }
    const ans = e.target.closest('[data-approval-answer]');
    if (ans) { resolveApprovalCard(ans.closest('[data-approval]'), ans.dataset.approvalAnswer === '1', ''); }
  });

  async function attachRecovery(root) {
    if (!root || !window.FREEDA_TURN_RECOVERY_ENABLED) return;
    try {
      const result = await bridgeCall('turn_recovery_html', '');
      if (!result || !result.html || !root.isConnected) return;
      const host = document.createElement('div');
      host.innerHTML = result.html;
      root.appendChild(host);
      icons(); scroll();
    } catch (e) { console.error('[improved] recovery', e); }
  }

  window.FreedaBridge = {
    onEvent(kind, p) {
      p = p || {};
      if (kind === 'turn_start') {
        busy = true; renderSend(); startAssistant(); this.setState('thinking');
        logLine('turn started in ' + currentMode);
      }
      else if (kind === 'text') { this.setState('speaking'); appendText(p.text || ''); }
      else if (kind === 'reasoning') { /* visual only in this preview */ }
      else if (kind === 'error') {
        this.setState('idle');
        if (!cur) startAssistant();
        const root = cur && cur.root;
        appendText('\n[error] ' + (p.error || 'unknown'));
        endAssistant(false);
        logLine('turn error: ' + (p.error || 'unknown'), 'rose');
        attachRecovery(root);
      }
      else if (kind === 'done') {
        this.setState('idle'); endAssistant(true); refreshSessions(); refreshModelInfo();
        logLine('turn finished');
      }
      else if (kind === 'mode') { if (p.mode) setModeUI(p.mode); }
      else if (kind === 'model') { refreshModelInfo(); }
      else if (kind === 'route' || kind === 'brain_switch') {
        logLine(kind.replace('_', ' ') + ': ' + (p.label || p.brain || ''));
      }
      else if (kind === 'approval_request') { approvalCard(p); }
      else if (kind === 'approval_closed') {
        const card = document.querySelector('[data-approval="' + CSS.escape(String(p.id || '')) + '"]');
        if (card) card.remove();
        logLine('approval withdrawn: ' + (p.reason || p.id || ''));
      }
    },
    setState(state) {
      busy = (state === 'thinking');
      renderSend();
      // Orb.setState already writes #orbLabel and #orbDots; do not also clobber
      // them here, or the label and its dots animation would fight each other.
      try { Orb.setState(state); } catch (e) {}
    },
    setMode(mode) { setModeUI(mode); },
    refreshSessions() { refreshSessions(); },
    refreshProjects() { refreshProjects(); },
    newSession() {
      bridgeCall('new_session').then(() => {
        logLine('new session');
        renderItems([]);
        setHeadings('New session');
        refreshSessions();
      });
    },
    log(msg, color) { logLine(msg, color); },
    setContext() {}, setUsageSession() {}, usageChanged() {}, setTps() {},
    setVoice() {}, pushOrbData(d) { try { Orb.feed(d || {}); } catch (e) {} },
  };

  wireLists();
  window.addEventListener('pywebviewready', () => {
    logLine('bridge ready');
    icons(); wireLists(); refreshSessions(); refreshProjects(); refreshModelInfo();
  });
  window.addEventListener('load', () => {
    icons(); wireLists();
    setTimeout(() => { refreshSessions(); refreshProjects(); refreshModelInfo(); }, 400);
  });
})();
</script>
"""

# Keep the window see-through like workspace.py: transparent html/body, a
# translucent (not opaque) centre so chat text stays readable, and the header
# as the drag region.
_TRANSPARENCY_CSS = r"""
<style id="improved-theme">
/* Freeda's own palette, taken from workspace.py (:root), so the preview reads
   as the same product: one blue accent, no mint. */
:root {
  --line: rgba(110, 140, 255, .15);
  --acc: #6a96ff; --acc2: #4a78f5; --vio: #a56bff;
  --cyan: #6a96ff; --emerald: #6a96ff;
  --border-glow: rgba(106, 150, 255, .34);
  --border-bright: rgba(106, 150, 255, .65);
  --border-subtle: rgba(74, 120, 245, .22);
  --bg-panel: rgba(10, 19, 44, .97);
  --bg-card: rgba(12, 22, 48, .95);
  --text-muted: #8fa8d6;
}
html, body { background: transparent !important; }
body::before { opacity: .28; }
/* The window edge stays transparent, but every surface is as opaque as the
   live workspace's panels; the desktop must not show through the UI. */
main, #leftSidebar, #rightSidebar {
  background: linear-gradient(180deg, rgba(12, 21, 48, .97), rgba(8, 16, 31, .95)) !important;
}
main > header { background: rgba(4, 12, 34, .95) !important; }
/* The mockup's mint success styling becomes Freeda's blue. */
.success-pill { background: rgba(74, 120, 245, .18) !important;
  border-color: rgba(106, 150, 255, .45) !important; color: #9cc0ff !important; }
.bg-emerald-400, .bg-emerald-500, .bg-teal-400, .bg-teal-500 { background-color: #6a96ff !important; }
.text-emerald-400, .text-emerald-300, .text-teal-300, .text-teal-400 { color: #8fb4ff !important; }
.border-emerald-400, .border-teal-400 { border-color: rgba(106, 150, 255, .45) !important; }
.pywebview-drag-region { -webkit-app-region: drag; }
.pywebview-drag-region button { -webkit-app-region: no-drag; }
/* One header row: title on the left, every control pinned to the far right. */
main > header { display: flex !important; flex-wrap: nowrap !important; align-items: center !important; justify-content: space-between !important; }
main > header > div:first-child { flex: 0 1 auto; min-width: 0; }
main > header > div:last-child { flex: 0 0 auto; margin-left: auto; }
.freeda-avatar-img { width: 100%; height: 100%; object-fit: cover; border-radius: 9999px; display: block; }
/* The live IDE overlay, reused from workspace.py. */
#ideLayer { position: fixed; inset: 0; z-index: 105; display: flex; padding: 18px;
  background: rgba(2, 6, 18, .58); -webkit-backdrop-filter: blur(12px); backdrop-filter: blur(12px); }
#ideLayer.hidden { display: none; }
#ideShell { position: relative; flex: 1; border-radius: 18px;
  box-shadow: 0 30px 90px rgba(0, 0, 0, .65), 0 0 0 1px rgba(80, 130, 220, .18); }
#ideFrame { position: absolute; inset: 0; width: 100%; height: 100%; border: 0;
  border-radius: 18px; background: transparent; color-scheme: dark; }
/* Calmer glow: keep the neon identity but halve the bloom so it reads as lit
   glass, not a halo. Loaded after the design file, so it overrides it. */
.avatar-glow { box-shadow: 0 0 8px rgba(106, 150, 255, .22), inset 0 0 6px rgba(106, 150, 255, .14); }
.freeda-star-badge { box-shadow: 0 0 10px rgba(106, 150, 255, .26), inset 0 0 6px rgba(106, 150, 255, .16); }
.send-btn { box-shadow: 0 0 12px -2px rgba(106, 150, 255, .38), inset 0 1px 0 rgba(255, 255, 255, .3); }
.send-btn:hover { box-shadow: 0 0 16px -2px rgba(106, 150, 255, .48), inset 0 1px 0 rgba(255, 255, 255, .34); }
.composer-box { box-shadow: 0 14px 40px -10px rgba(0, 0, 0, .9), 0 0 12px -8px rgba(106, 150, 255, .16), inset 0 1px 0 rgba(186, 230, 253, .1); }
.composer-box:focus-within { box-shadow: 0 14px 40px -10px rgba(0, 0, 0, .9), 0 0 16px -8px rgba(106, 150, 255, .24), inset 0 1px 0 rgba(186, 230, 253, .14); }
.header-pill-active { box-shadow: 0 0 10px -4px rgba(106, 150, 255, .2), inset 0 1px 0 rgba(186, 230, 253, .16); }
.mode-dropdown { box-shadow: 0 22px 50px -10px rgba(0, 0, 0, .92), 0 0 14px -6px rgba(106, 150, 255, .22), inset 0 1px 0 rgba(186, 230, 253, .12); }
.neon-panel { box-shadow: 0 16px 40px -14px rgba(0, 0, 0, .65), 0 0 14px -10px rgba(106, 150, 255, .05), inset 0 1px 0 rgba(186, 230, 253, .05); }
.neon-card { box-shadow: 0 10px 28px -12px rgba(0, 0, 0, .65), 0 0 10px -8px rgba(106, 150, 255, .06), inset 0 1px 0 rgba(186, 230, 253, .05); }
.timeline-step::before { box-shadow: 0 0 5px rgba(106, 150, 255, .55); }
.timeline-list::before { box-shadow: 0 0 3px rgba(106, 150, 255, .3); }
/* "+ New Project" sits below the project cards, in the same pill language as
   each card's own actions, but full width so it reads as a new row. */
.new-proj-btn { width: 100%; margin-top: 10px; padding: 9px 12px; border-radius: 12px;
  display: flex; align-items: center; justify-content: center; gap: 8px;
  font-size: 12.5px; font-weight: 500; color: #9cc0ff;
  border: 1px dashed rgba(106, 150, 255, .38); background: rgba(10, 24, 56, .55);
  transition: background .15s, border-color .15s, color .15s; }
.new-proj-btn:hover { background: rgba(30, 64, 140, .45); border-color: rgba(140, 178, 255, .7);
  color: #dce8ff; }
#projectsBack { margin-bottom: 6px; }
</style>
"""


# The live orb dock styles, scoped to the preview. The mockup has no #orbDock
# rules of its own, so these do not collide with anything.
_ORB_CSS = r"""
<style id="improved-orb">
/* Copied from workspace.py (#orbDock/#stage/#orbFace) so the preview's orb has
   the same size, colour and glow as the live workspace. The live values are
   19rem at a 16px root (304px dock, 57.6px bottom band); the mockup's root is
   13.5px, so use the equivalent pixels to keep the orb the same size. */
#orbDock { position: relative; height: 304px; flex-shrink: 0; overflow: hidden;
  margin-left: -14px; margin-right: -14px; /* break out of the aside's px-3.5 */
  border-top: 1px solid var(--line);
  background: radial-gradient(75% 62% at 50% 38%, rgba(74, 120, 245, .18), transparent 75%); }
#stage { position: absolute; inset: 0 0 58px 0; }
#stage canvas { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
#orbFace { position: absolute; opacity: 0; pointer-events: none;
  filter: drop-shadow(0 0 16px rgba(106, 150, 255, .5)); transition: filter .8s; }
#orbDock[data-state="thinking"] #orbFace { filter: hue-rotate(62deg) drop-shadow(0 0 22px rgba(165, 107, 255, .75)); }
#orbDock[data-state="speaking"] #orbFace { filter: brightness(1.15) saturate(1.2) drop-shadow(0 0 24px rgba(106, 150, 255, .8)); }
#orbDock[data-state="listening"] #orbFace { filter: drop-shadow(0 0 22px rgba(106, 150, 255, .7)); }
.dots::after { content: ''; animation: orbDots 1.4s steps(4) infinite; }
@keyframes orbDots { 0% { content: ''; } 25% { content: '.'; } 50% { content: '..'; } 75% { content: '...'; } }
.orb-bottom-bar { position: absolute; left: 12px; right: 12px; bottom: 12px;
  display: flex; align-items: center; gap: 10px; }
.orb-bottom-bar #holoEqPill { flex: 1; min-width: 0; padding: 7px 14px; }
.orb-connected { display: inline-flex; align-items: center; gap: 6px; color: #8fb4ff;
  font-size: 12px; font-weight: 500; white-space: nowrap; }
.orb-connected-dot { width: 8px; height: 8px; border-radius: 9999px; background: #6a96ff;
  box-shadow: 0 0 10px rgba(106, 150, 255, .9); }
</style>
"""


# The live face / particles / belt engine, ported from workspace.py. It expects
# the global helpers `$`, `log`, `lsGet` and `lsSet`, which the small preamble
# installs; the face image itself is embedded in the dock markup.
_ORB_JS = r"""
<script>
(function () {
  window.FREEDA_AVATAR = "__AVATAR__";
  window.$ = window.$ || function (id) { return document.getElementById(id); };
  window.log = window.log || function () {};
  window.lsGet = window.lsGet || function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } };
  window.lsSet = window.lsSet || function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} };
})();
</script>
<script>
const Orb = (() => {
  const back = $('orbBack'), front = $('orbFront'), bg = back.getContext('2d'), fg = front.getContext('2d'), faceEl = $('orbFace'), stageEl = $('stage');
  const S = { idle: [222, .5, .15], listening: [214, .8, .28], thinking: [268, 1.5, .55], speaking: [210, .9, .7] };
  const VIEWS = { face: ['face', 'orbit'], particles: ['dots'], orb: ['orb'], all: ['dots', 'orb', 'face', 'orbit'] };
  const KEYS = ['dots', 'orb', 'face', 'orbit'], ORDER = Object.keys(VIEWS);
  const L = { dots: 0, orb: 0, face: 0, orbit: 0 };
  let view = 'all'; try { view = lsGet('freeda.view') || 'all'; } catch (e) {}
  if (!VIEWS[view]) view = 'all';
  let st = 'idle', hue = 222, spin = .5, glow = .15, level = 0, kick = 0, W = 0, H = 0, D = 1, hueOverride = null, rot = 0, last = 0, tt = 0;
  let faceOk = false, faceBad = false, S_ = .25, OX = 0, OY = 0, GX = 0, GY = 0, GR = 60;
  faceEl.addEventListener('load', () => faceOk = true);
  faceEl.addEventListener('error', () => { faceBad = true; faceEl.remove(); });
  if (faceEl.complete) { if (faceEl.naturalWidth) faceOk = true; else faceBad = true; }
  const P = Array.from({ length: 140 }, () => { const u = Math.random() * 2 - 1, th = Math.random() * 6.283, r = Math.cbrt(Math.random()) * .9 + .1, s = Math.sqrt(1 - u * u); return [Math.cos(th) * s * r, u * r, Math.sin(th) * s * r]; });
  const BELTS = [[0, .42, 1, 1], [.8, -.3, 1.14, -.7], [-.6, .2, .9, .5]];
  const hs = (h, l, a) => 'hsla(' + h + ',100%,' + l + '%,' + a + ')';
  const ART_W = 1108, ART_H = 960;

  function size() {
    D = Math.min(2, devicePixelRatio || 1);
    const r = stageEl.getBoundingClientRect(); W = r.width; H = r.height; if (!W || !H) return;
    for (const c of [back, front]) { c.width = W * D; c.height = H * D; }
    S_ = Math.min(W / ART_W, H / ART_H) * .98; OX = W / 2 - 543 * S_; OY = H / 2 - 459 * S_;
    Object.assign(faceEl.style, { left: OX + 'px', top: OY + 'px', width: ART_W * S_ + 'px', height: ART_H * S_ + 'px' });
  }
  new ResizeObserver(size).observe(stageEl); size();

  function drawDots(a, h, v, t) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'lighter';
    const c = Math.cos(rot), s = Math.sin(rot), ct = Math.cos(.3), sn = Math.sin(.3), pr = [], src = (api.nodes || P).slice(0, 200);
    for (const p of src) {
      const x = p[0] * c + p[2] * s, z = -p[0] * s + p[2] * c, y = p[1] * ct - z * sn, z2 = p[1] * sn + z * ct, k = 1 + v * .07 * Math.sin(p[1] * 9 - t * 11);
      pr.push([GX + x * GR * k, GY + y * GR * k, (z2 + 1) / 2]);
    }
    const lim = GR * .42; bg.lineWidth = .8;
    for (let i = 0; i < pr.length; i++) for (let j = i + 1; j < pr.length; j++) {
      const dx = pr[i][0] - pr[j][0], dy = pr[i][1] - pr[j][1], d = Math.hypot(dx, dy);
      if (d < lim) { bg.strokeStyle = hs(h, 70, (1 - d / lim) * .4 * (.3 + (pr[i][2] + pr[j][2]) / 2)); bg.beginPath(); bg.moveTo(pr[i][0], pr[i][1]); bg.lineTo(pr[j][0], pr[j][1]); bg.stroke(); }
    }
    for (const q of pr) { bg.fillStyle = hs(h, 78, .2 + .8 * q[2]); bg.beginPath(); bg.arc(q[0], q[1], .6 + 1.7 * q[2], 0, 7); bg.fill(); }
    bg.globalCompositeOperation = 'source-over';
  }
  function drawOrb(a, h, v) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'source-over';
    const x = GX, y = GY, r = GR * (1 + v * .05);
    for (let i = 0; i < 4; i++) { bg.strokeStyle = hs(h, 70, .42 - i * .09); bg.lineWidth = 1.2; bg.beginPath(); bg.ellipse(x, y + r * 1.28, r * (1.55 - i * .3), r * (.34 - i * .07), 0, 0, 7); bg.stroke(); }
    const body = bg.createRadialGradient(x - r * .3, y - r * .35, r * .1, x, y, r);
    body.addColorStop(0, hs(h, 70, .26)); body.addColorStop(.7, 'hsla(' + h + ',90%,12%,.45)'); body.addColorStop(1, hs(h, 55, .4));
    bg.fillStyle = body; bg.beginPath(); bg.arc(x, y, r, 0, 7); bg.fill();
    bg.lineWidth = 1.4; bg.strokeStyle = hs(h, 70, .85); bg.stroke();
    bg.strokeStyle = 'rgba(255,255,255,.35)'; bg.lineWidth = 1.6; bg.beginPath(); bg.arc(x, y, r * .86, 3.6, 4.4); bg.stroke();
  }
  function drawOrbit(a, h, v) {
    fg.globalAlpha = a; fg.globalCompositeOperation = 'lighter';
    const cx = OX + 535 * S_, cy = OY + 370 * S_, R0 = 330 * S_ * (1 + v * .03);
    BELTS.forEach((b, i) => {
      const ry = Math.abs(Math.sin(.9 + b[1])) * .55 + .2, rr = R0 * b[2], head = rot * 2.2 * b[3] + i * 2.1;
      fg.save(); fg.translate(cx, cy); fg.rotate(b[0]);
      fg.strokeStyle = hs(h + i * 14, 70, .12); fg.lineWidth = 1; fg.beginPath(); fg.ellipse(0, 0, rr, rr * ry, 0, 0, 7); fg.stroke();
      for (let k = 0; k < 40; k++) {
        const ang = head - k * .075 * b[3], f = 1 - k / 40, back = Math.sin(ang) < 0;
        fg.fillStyle = hs(h + i * 14, 76, f * f * (back ? .3 : .95));
        fg.beginPath(); fg.arc(Math.cos(ang) * rr, Math.sin(ang) * rr * ry, .6 + 2.4 * f * (back ? .7 : 1), 0, 7); fg.fill();
      }
      const hx = Math.cos(head) * rr, hy = Math.sin(head) * rr * ry, gl = fg.createRadialGradient(hx, hy, 0, hx, hy, 9);
      gl.addColorStop(0, hs(h + i * 14, 88, .9)); gl.addColorStop(1, hs(h, 70, 0)); fg.fillStyle = gl; fg.beginPath(); fg.arc(hx, hy, 9, 0, 7); fg.fill();
      fg.restore();
    });
  }
  function frame(now) {
    const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; tt += dt;
    const tgt = S[st], k = 1 - Math.exp(-dt * 5);
    hue += (tgt[0] - hue) * .05; spin += (tgt[1] - spin) * .05; glow += (tgt[2] - glow) * .05; rot += dt * spin * .9; kick *= .94;
    let on = VIEWS[view].filter(x => !(x === 'face' && faceBad));
    if (!on.length || (on.length === 1 && on[0] === 'orbit')) on = ['orb'];
    for (const key of KEYS) { const g = on.includes(key) ? 1 : 0; L[key] += (g - L[key]) * k; if (Math.abs(g - L[key]) < .003) L[key] = g; }
    if (W && H) {
      const h = (hueOverride ?? hue) + api.hueBias, fa = faceOk ? L.face : 0;
      const sv = st === 'speaking' ? .35 + .3 * Math.abs(Math.sin(tt * 7) * Math.sin(tt * 2.3)) : st === 'listening' ? .15 + .15 * Math.abs(Math.sin(tt * 4)) : 0;
      const v = Math.max(level, kick, sv);
      GX = W / 2 + (OX + 535 * S_ - W / 2) * fa; GY = H * .46 + (OY + 370 * S_ - H * .46) * fa; GR = Math.min(W, H) * .3 + (338 * S_ - Math.min(W, H) * .3) * fa;
      for (const c of [bg, fg]) { c.setTransform(D, 0, 0, D, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.clearRect(0, 0, W, H); }
      bg.globalCompositeOperation = 'lighter';
      const halo = bg.createRadialGradient(GX, GY, GR * .4, GX, GY, GR * 2);
      halo.addColorStop(0, hs(h, 55, .2 + glow * .3)); halo.addColorStop(1, hs(h, 50, 0)); bg.fillStyle = halo; bg.fillRect(0, 0, W, H);
      if (L.dots > .01) drawDots(L.dots, h, v, tt);
      if (L.orb > .01) drawOrb(L.orb, h, v);
      faceEl.style.opacity = fa;
      if (L.orbit > .01 && faceOk) drawOrbit(L.orbit, h, v);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  $('avatarBox').addEventListener('click', () => { kick = 1; });
  function paint() { document.querySelectorAll('.view-btn').forEach(b => { const o = b.dataset.v === view; b.classList.toggle('on', o); b.setAttribute('aria-checked', o); }); }
  document.querySelectorAll('.view-btn').forEach(b => b.addEventListener('click', () => api.setView(b.dataset.v)));
  document.addEventListener('keydown', (e) => { if (e.key === 'v' && !e.metaKey && !e.ctrlKey && !/TEXTAREA|INPUT/.test(e.target.tagName)) api.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); });
  const api = {
    hueBias: 0, nodes: null,
    setView(v) { if (!VIEWS[v]) return; view = v; try { lsSet('freeda.view', v); } catch (e) {} paint(); log('orb view -> ' + v); },
    setState(s) {
      if (!S[s]) return; st = s;
      $('orbDock').dataset.state = s;
      $('orbLabel').textContent = s === 'idle' ? 'Idle' : s === 'listening' ? 'Listening' : s === 'thinking' ? 'Thinking' : 'Speaking';
      $('orbDots').className = s === 'thinking' ? 'dots' : '';
    },
    feed(d) { if (d.level != null) level = d.level; if (d.hue != null) hueOverride = d.hue; if (d.nodes) this.nodes = d.nodes; },
    kick() { kick = 1; },
    cycle() { this.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); },
  };
  paint();
  return api;
})();
</script>
"""

_LUCIDE = ('<script src="https://unpkg.com/lucide@0.454.0/dist/umd/lucide.min.js"></script>')


def _data_uri(filename: str) -> str:
    """Inline a local image as a data URI (pywebview has no base URL)."""
    path = HERE / filename
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    mime = {
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
    }.get(path.suffix.lower(), "application/octet-stream")
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def _replace_hologram(html: str) -> str:
    """Swap the mockup's wireframe portrait for the live orb dock.

    The markup and the ids are the live workspace's (#orbDock/#stage/#orbFace,
    #avatarBox, #orbLabel/#orbDots), so the ported engine finds exactly what it
    expects. Only the host's chrome (state label, speech toggle, equaliser and
    Connected pill) comes from the mockup, moved into the dock's own bands.
    """
    face = _data_uri("freeda-face.png") or "freeda-face.png"
    eq_bars = "".join(
        f'<i style="height: {h}px;"></i>'
        for h in (9, 13, 7, 11, 15, 10, 17, 12, 8, 14, 18, 11,
                  15, 9, 13, 17, 10, 14, 8, 16, 11, 13, 8))
    dock = (
        '<!-- Bottom left: Freeda\'s orb, exactly as the live workspace draws it. -->\n'
        '      <section id="orbDock" data-state="idle">\n'
        '        <div id="stage">\n'
        '          <canvas id="orbBack"></canvas>\n'
        f'          <img id="orbFace" src="{face}" alt="">\n'
        '          <canvas id="orbFront"></canvas>\n'
        '          <div id="avatarBox" class="absolute inset-0 cursor-pointer" title="Click to pulse Freeda"></div>\n'
        '          <div class="absolute left-4 top-3 pointer-events-none">\n'
        '            <div class="tag text-cyan-300 mt-1.5">'
        '<span id="orbLabel">Idle</span><span id="orbDots" class="dots"></span></div>\n'
        '          </div>\n'
        '          <div class="absolute right-3 top-3 flex items-center gap-2">\n'
        '            <span id="speechStatusLabel" class="tag">Speech off</span>\n'
        '            <button id="speechToggleBtn" type="button" onclick="toggleSpeechState()" '
        'class="speech-circle-btn cursor-pointer" title="Toggle speech" aria-label="Toggle speech">\n'
        '              <svg id="speechSpeakerIcon" class="ui-ico ui-ico-sm" viewBox="0 0 24 24">\n'
        '                <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>\n'
        '                <line x1="22" y1="9" x2="16" y2="15"/>\n'
        '                <line x1="16" y1="9" x2="22" y2="15"/>\n'
        '              </svg>\n'
        '            </button>\n'
        '          </div>\n'
        '        </div>\n'
        '        <div class="orb-bottom-bar">\n'
        f'          <div id="holoEqPill" class="eq-pill-bar" aria-hidden="true">{eq_bars}</div>\n'
        '          <span class="orb-connected"><span class="orb-connected-dot"></span>Connected</span>\n'
        '        </div>\n'
        '      </section>\n    '
    )
    start = html.find("<!-- Bottom Left: AI Hologram")
    end = html.find("</aside>", start) if start >= 0 else -1
    if start < 0 or end < 0:
        return html
    return html[:start] + dock + html[end:]


def _freeda_avatars(html: str) -> str:
    """Use Freeda's real portrait for the assistant avatar in the chat."""
    uri = _data_uri("freeda-avatar.jpg") or "freeda-avatar.jpg"
    img = f'<img class="freeda-avatar-img" src="{uri}" alt="Freeda">'
    # The mockup marks assistant avatars with ``freeda-star-badge`` and puts a
    # sparkles icon inside. Replace just that icon, keeping the badge.
    return re.sub(
        r'(freeda-star-badge[^>]*>)\s*(?:<i data-lucide="sparkles"[^>]*></i>|<svg\b.*?</svg>)',
        lambda m: m.group(1) + img, html, count=0, flags=re.S)


def _session_info_icons(html: str) -> str:
    """Brain for Model, gauge for Context, matching the real workspace."""
    # cpu and clock each appear once (the Model and Context-window rows).
    html = html.replace('<i data-lucide="cpu"', '<i data-lucide="brain"')
    html = html.replace('<i data-lucide="clock"', '<i data-lucide="gauge"')
    # The Context fold header is a folder icon followed by the "Context" label.
    html = re.sub(
        r'(<i data-lucide=")folder("[^>]*></i>\s*<span[^>]*>Context</span>)',
        r"\1gauge\2", html, count=1)
    return html


def _session_log_hook(html: str) -> str:
    """Give the "Session Log" fold's list an id so the bridge can fill it.

    The mockup ships five demo lines inside an anonymous div. They are dropped
    here rather than in the browser, so the panel can never show invented
    history; a muted "waiting" line fills the space until the first real row.
    """
    # The four timestamped demo rows, then the stray plain line above them.
    html = re.sub(
        r'<div class="session-log-entry">\s*<span class="session-log-time">[^<]*</span>'
        r'\s*<span class="session-log-text">[^<]*</span>\s*</div>',
        "", html)
    html = re.sub(r'<p class="session-log-entry[^"]*">[^<]*</p>', "", html)
    return html.replace(
        '<div class="rounded-xl px-2.5 py-2 space-y-1 overflow-y-auto max-h-[120px] bg-sky-950/20">',
        '<div id="sessionLogList" class="rounded-xl px-2.5 py-2 space-y-1 '
        'overflow-y-auto max-h-[120px] bg-sky-950/20">'
        '<p class="session-log-entry text-[11px] text-[#6e86b3] leading-snug">'
        'Waiting for the bridge\u2026</p>', 1)


def _embed_ide(html: str) -> str:
    """Append the live IDE overlay and its source, exactly as workspace.py does.

    ``ide.PAGE`` is inlined into a hidden textarea; the overlay iframe loads it
    from that srcdoc the first time "Open in IDE" asks. The markup and ids match
    ``workspace.py`` so the ported ``openIDE``/``closeIDE`` find them.
    """
    import html as _html

    try:
        import ide

        source = _html.escape(ide.PAGE, quote=False)
    except Exception as exc:  # pragma: no cover - the preview must still load
        print(f"[workspace-improved] IDE page unavailable: {exc}", flush=True)
        source = ""
    layer = (
        '<div id="ideLayer" class="hidden" role="dialog" aria-modal="true" '
        'aria-label="Freeda Code">'
        '<div id="ideShell"><iframe id="ideFrame" title="Freeda Code"></iframe></div>'
        '</div>'
        f'<textarea id="ideSrc" hidden>{source}</textarea>'
    )
    return html.replace("</body>", layer + "\n</body>", 1)


def build_page() -> str:
    """Read the mockup, then swap icons, assets, header, orb and bridge."""
    html = SOURCE.read_text(encoding="utf-8")
    html = _lucide_icons(html)
    # Include the opening quote: otherwise the injected class attribute ends
    # early and the header loses ``flex``, which stacks it into two rows.
    html = html.replace('<header class="', '<header class="pywebview-drag-region ', 1)
    html = _replace_hologram(html)
    html = _freeda_avatars(html)
    html = _session_info_icons(html)
    html = _session_log_hook(html)
    html = _embed_ide(html)
    # Frameless window: the close/minimise controls must show at every width.
    html = html.replace(
        'class="hidden xl:flex items-center gap-1 ml-1 text-slate-400"',
        'class="flex items-center gap-1 ml-1 text-slate-400"', 1)
    # Give the right-panel rows ids so the bridge can fill them with real data.
    html = html.replace(
        '<div class="text-[#8fa8d6] text-[11px]" style="font-weight: 600;font-size: 12.5px;">Chat Mode</div>',
        '<div id="rightModeValue" class="text-[#8fa8d6] text-[11px]" '
        'style="font-weight: 600;font-size: 12.5px;">Chat</div>', 1)
    html = html.replace(
        '<div class="text-[#8fa8d6] text-[11px]">tokenharbour/deepseek-v4-flash:free</div>',
        '<div id="modelValue" class="text-[#8fa8d6] text-[11px]">Reading model…</div>', 1)
    html = html.replace('<span class="text-[12px]">3 active</span>',
                        '<span id="toolsCount" class="text-[12px]">—</span>', 1)
    html = html.replace('<div class="pl-7 space-y-1.5 text-[12px]">',
                        '<div id="toolsList" class="pl-7 space-y-1.5 text-[12px]"></div>'
                        '<div class="pl-7 space-y-1.5 text-[12px]" style="display:none;">', 1)
    html = html.replace(
        '<span class="text-[11.5px] font-mono text-sky-300/90">2,771 / 1,048,576</span>',
        '<span id="ctxTxt" class="text-[11.5px] font-mono text-sky-300/90">— / —</span>', 1)
    html = html.replace(
        '<div class="h-full rounded-full bg-gradient-to-r from-sky-500/80 to-sky-400/60" style="width: 0.26%"></div>',
        '<div id="ctxBar" class="h-full rounded-full bg-gradient-to-r from-sky-500/80 to-sky-400/60" '
        'style="width: 0%"></div>', 1)
    html = html.replace('<span class="text-[#7d98c7]">0% used</span>',
                        '<span id="ctxPct" class="text-[#7d98c7]">—</span>', 1)
    html = html.replace('3.3 tokens/second', '<span id="ctxTps">—</span>', 1)
    # The mockup's floating-particle loop targets the removed canvas.
    html = re.sub(
        r"// Subtle Floating Sparkle Particles around Left Hologram\s*\(\(\) => \{.*?\}\)\(\);",
        "", html, count=1, flags=re.S)
    orb_js = _ORB_JS.replace("__AVATAR__", _data_uri("freeda-avatar.jpg") or "freeda-avatar.jpg")
    html = html.replace("</head>", _LUCIDE + _TRANSPARENCY_CSS + _ORB_CSS + "</head>", 1)
    html = html.replace("</body>", orb_js + _BRIDGE_JS + "</body>", 1)
    # The same opt-in recovery block the live workspace uses: its CSS, the
    # delegated click listener and the validated host handler. It must run after
    # the bridge is present, and it no-ops when FREEDA_TURN_RECOVERY_UI is off.
    html = workspace._enable_turn_recovery_page(html)
    return html


# ---------------------------------------------------------------------------
# API: everything WorkspaceApi has, plus the two window controls
# ---------------------------------------------------------------------------
class ImprovedApi(WorkspaceApi):
    def close_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.destroy()
        return True

    def minimize_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.minimize()
        return True

    # -- per-session mode ---------------------------------------------------
    def _mode_key(self) -> str:
        """The store key of the session the next turn will be recorded in.

        Same precedence as ``WorkspaceApi._open_session``: a resumed chat
        transcript first, then the open project conversation, then the chat file
        the client is still holding (a restart resumes it before any click).
        """
        title = str(getattr(self, "_chat_title", "") or "")
        if title:
            return _session_key("chat", title)
        conv = str(getattr(self, "_open_conv", "") or "")
        if conv:
            return _session_key("code", conv)
        try:
            client = self._client()
            path = client.active_session_path() if client is not None else ""
        except Exception:
            path = ""
        return _session_key("chat", Path(path).name if path else "")

    def _remember_mode(self, mode: str) -> None:
        remember_session_mode(self._mode_key(), mode)

    def _restore_mode(self, key: str) -> None:
        """Tell the page the mode this session was last used in.

        A restore never re-runs ``set_mode``: the gate exists to warn before a
        *switch* rewrites a live session, and coming back to a session's own mode
        is not a switch.
        """
        stored = stored_session_mode(key, "")
        if stored:
            self._emit("mode", {"mode": stored})

    def ask(self, text: str, mode: str, files: Optional[list] = None) -> None:
        """Remember the turn's mode for its session, then run the turn."""
        self._remember_mode(mode)
        return super().ask(text, mode, files)

    def set_mode(self, mode: str) -> dict[str, Any]:
        """The live workspace's mode gate, plus remembering a successful switch."""
        result = super().set_mode(mode)
        if isinstance(result, dict) and result.get("ok"):
            self._remember_mode(str(result.get("mode") or mode))
        return result

    def open_session(self, name: str) -> dict[str, Any]:
        data = super().open_session(name)
        if isinstance(data, dict) and data.get("ok", True):
            self._restore_mode(_session_key("chat", name))
        return data

    def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
        data = super().open_project_session(session_id, folder)
        if isinstance(data, dict) and data.get("ok"):
            conv = str(data.get("conversation") or "")
            if not conv:
                conv = str(session_id or "")
                prefix = getattr(WorkspaceApi, "_CONV_PREFIX", "conv:")
                if conv.startswith(prefix):
                    conv = conv[len(prefix):]
            self._restore_mode(_session_key("code", conv))
        return data

    def sync_state(self) -> None:
        """Populate the page and bring back the active session's own mode."""
        super().sync_state()
        self._restore_mode(self._mode_key())

    # -- new project --------------------------------------------------------
    def new_project(self, path: str = "") -> dict[str, Any]:
        """Choose a folder and start a fresh session in it.

        The button below the project cards is the only caller. A folder picked
        here becomes the code folder, exactly as ``set_code_folder`` does it; the
        conversation list then shows the new session once its first turn runs.
        """
        folder = str(path or "").strip()
        if not folder:
            win = getattr(self, "_window", None)
            if win is None:
                return {"ok": False, "error": "No window is open to choose a folder."}
            try:
                dialog = getattr(webview, "FileDialog", None)
                kind = getattr(dialog, "FOLDER", None) or webview.FOLDER_DIALOG
                picked = win.create_file_dialog(kind)
            except Exception as exc:  # noqa: BLE001 - a cancel is not a crash
                return {"ok": False, "error": f"Could not open the folder picker: {exc}"}
            if isinstance(picked, (list, tuple)):
                picked = picked[0] if picked else ""
            folder = str(picked or "").strip()
            if not folder:
                return {"ok": False, "error": ""}
        try:
            expanded = Path(folder).expanduser()
            if not expanded.is_dir():
                return {"ok": False, "error": f"{folder} is not a folder."}
            folder = str(expanded)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        result = self.set_code_folder(folder)
        if isinstance(result, dict) and result.get("error"):
            return {"ok": False, "error": str(result.get("error"))}
        self.new_session()
        self._remember_mode("code")
        self._log(f"new project: {folder}")
        return {"ok": True, "path": folder, "name": Path(folder).name}

    def context_info(self, mode: str = "") -> dict[str, Any]:
        """Real context-window gauge for the right panel.

        The limit comes from the model the next turn will use; the used count
        comes from the active Freeda transcript's last recorded turn, when one
        exists. Falls back to the model's window with zero used.
        """
        info: dict[str, Any] = {}
        try:
            info = self.model_info(mode) or {}
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace-improved] context model: {exc}", flush=True)
        provider = str(info.get("provider") or "")
        model = str(info.get("model") or "")
        used = 0
        tps = 0.0
        try:
            import freeda_sessions as sessions
            import usage_metrics

            client = self._client()
            path = client.active_session_path() if client is not None else ""
            if path:
                sid = str(sessions.describe(Path(path)).get("id") or "")
                if sid:
                    gauge = usage_metrics.session_context("freeda", sid) or {}
                    used = int(gauge.get("used") or 0)
                    tps = float(gauge.get("tps") or 0.0)
                    provider = str(gauge.get("provider") or provider)
                    model = str(gauge.get("model") or model)
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace-improved] context usage: {exc}", flush=True)
        try:
            import context_utils

            return context_utils.context_info(provider, model, used, tps=tps)
        except Exception as exc:  # noqa: BLE001
            return {"used": used, "limit": 0, "tps": tps, "error": str(exc)}


def main() -> None:
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    if not SOURCE.is_file():
        raise SystemExit(f"workspace-improved: missing design file {SOURCE}")

    print("Starting Freeda Workspace (improved preview)...", flush=True)

    import assistant
    from local_qwen_client import LocalLMClient

    try:
        client = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - let the bridge surface it
        print(f"[workspace-improved] model client failed to start: {exc}", flush=True)
        client = None
    assistant.configure(client=client, orb_window=lambda: None)

    page = build_page()
    api = ImprovedApi()
    geo = {"width": 1280, "height": 850}
    geo.update(inplace_restart.saved_geometry(SURFACE))
    window = webview.create_window(
        "Freeda Workspace (Improved Preview)",
        html=page,
        js_api=api,
        min_size=(900, 600),
        frameless=True,
        easy_drag=False,
        on_top=False,
        transparent=True,
        **geo,
    )
    api.attach(window)
    window.events.loaded += api.sync_state
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install(SURFACE, entry=__file__,
                            before_restart=api.finish_live_turns_for_restart)
    webview.start(IDENTITY.on_gui_ready, debug=False)


if __name__ == "__main__":
    workspace.load_env()
    main()