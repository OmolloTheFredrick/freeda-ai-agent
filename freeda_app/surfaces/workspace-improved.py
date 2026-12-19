"""Freeda Workspace - improved preview.

A *separate*, testable window that renders the redesign in
``workspace_improvements.html`` and wires it to the real ``WorkspaceApi``
bridge, so the owner can try the new layout before switching ``workspace.py``
over to it.

Run it directly:

    python workspace-improved.py

What it reuses from ``workspace.py``
------------------------------------
The improved window reuses ``WorkspaceApi`` for turns, sessions, streaming,
approvals and usage, plus the Dock identity machinery, ``inplace_restart``
geometry and ``load_env``. Its separate ``ImprovedApi`` adapter maps the
mockup's controls onto real bridge calls and owns preview-specific session
history presentation and recovery.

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

The page is still separate from ``workspace.py`` while it is being evaluated.
It uses the same WorkspaceApi backend and renders prompts, responses, thoughts,
tool calls, notices and approvals as nested, text-first disclosure cards.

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
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

from freeda_app.runtime import inplace_restart
from freeda_app.shared import macos_app
import webview

from freeda_app.surfaces import workspace
from freeda_app.runtime import response_feedback
from freeda_app.surfaces.workspace import WorkspaceApi
from freeda_app.paths import repo_root


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent / "assets" / "workspace_improvements.html"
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
_BRIDGE_JS = (repo_root() / "assets" / "workspace_improved_bridge.js").read_text(encoding="utf-8")

# Keep the window see-through like workspace.py: transparent html/body, a
# translucent (not opaque) centre so chat text stays readable, and the header
# as the drag region.
_TRANSPARENCY_CSS = (repo_root() / "assets" / "workspace_improved_transparency.css").read_text(encoding="utf-8")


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
  border-top: 1px solid rgba(75,184,255,.3);
  background:radial-gradient(75% 62% at 50% 38%,rgba(22,111,231,.27),transparent 75%),linear-gradient(180deg,rgba(5,22,58,.14),rgba(5,28,76,.38)); }
#orbDock::before { content:""; position:absolute; inset:0; pointer-events:none; opacity:.46;
  background:linear-gradient(118deg,transparent 0 16%,rgba(72,195,255,.1) 16.2%,transparent 16.5% 78%,rgba(72,195,255,.08) 78.2%,transparent 78.5%),
    linear-gradient(0deg,transparent 0 27%,rgba(72,195,255,.07) 27.2%,transparent 27.5% 73%,rgba(72,195,255,.06) 73.2%,transparent 73.5%),
    radial-gradient(circle,rgba(91,205,255,.58) 1px,transparent 1.8px);
  background-size:auto,auto,32px 32px; mask-image:radial-gradient(ellipse at 50% 50%,#000,transparent 74%); }
#stage { position: absolute; inset: 0 0 58px 0; }
#stage canvas { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
#orbFace { position: absolute; opacity: 0; pointer-events: none;
  filter:saturate(1.14) drop-shadow(0 0 18px rgba(38,150,255,.66)); transition:filter .8s; }
#orbDock[data-state="thinking"] #orbFace { filter: saturate(1.16) drop-shadow(0 0 24px rgba(59, 176, 255, .82)); }
#orbDock[data-state="speaking"] #orbFace { filter:brightness(1.18) saturate(1.3) drop-shadow(0 0 28px rgba(44,184,255,.92)); }
#orbDock[data-state="listening"] #orbFace { filter:saturate(1.2) drop-shadow(0 0 24px rgba(54,174,255,.82)); }
.dots::after { content: ''; animation: orbDots 1.4s steps(4) infinite; }
@keyframes orbDots { 0% { content: ''; } 25% { content: '.'; } 50% { content: '..'; } 75% { content: '...'; } }
.orb-bottom-bar { position: absolute; left: 12px; right: 12px; bottom: 7px;
  display: flex; align-items: center; justify-content: center; pointer-events:none; }
.orb-bottom-bar #holoEqPill { display:none; flex:none; width:min(72%,230px); min-width:0; padding:4px 8px;
  border:0 !important; border-radius:0 !important; background:transparent !important; box-shadow:none !important; }
#orbDock[data-state="speaking"] .orb-bottom-bar #holoEqPill { display:flex; }
.orb-bottom-bar #holoEqPill i { background:#5faaff; box-shadow:0 0 5px rgba(65,160,255,.35); }
.orb-bottom-bar #holoEqPill.speaking i { background:#8bdcff; }
#orbLabel { font:500 11px/1.2 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; letter-spacing:.035em; color:#9fc7ff !important; }
</style>
"""


# The live face / particles / belt engine, ported from workspace.py. It expects
# the global helpers `$`, `log`, `lsGet` and `lsSet`, which the small preamble
# installs; the face image itself is embedded in the dock markup.
_ORB_JS = (repo_root() / "assets" / "workspace_improved_orb.js").read_text(encoding="utf-8")

_LUCIDE = ('<script src="https://unpkg.com/lucide@0.454.0/dist/umd/lucide.min.js"></script>')


def _data_uri(filename: str) -> str:
    """Inline a local image as a data URI (pywebview has no base URL)."""
    from freeda_app.paths import asset_path

    path = asset_path(filename) or HERE / filename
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
        '            <span id="speechStatusLabel" class="tag">Voice Off</span>\n'
        '            <button id="speechToggleBtn" type="button" onclick="toggleSpeechState()" '
        'class="speech-circle-btn cursor-pointer" title="Turn voice on" aria-label="Turn voice on" aria-pressed="false">\n'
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
        from freeda_app.surfaces import ide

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


_APPROVAL_CSS = r"""<style>
#approvalLayer { position:fixed; inset:0; z-index:320; display:flex; align-items:center; justify-content:center;
  padding:22px; background:rgba(1,7,22,.76); backdrop-filter:blur(12px); -webkit-backdrop-filter:blur(12px); }
#approvalLayer.hidden { display:none; }
.fap-card { width:min(100%,620px); max-height:min(86vh,820px); overflow:auto; position:relative;
  padding:24px; color:#e7f1ff; background:linear-gradient(145deg,rgba(8,24,58,.98),rgba(4,13,35,.985));
  border:1px solid rgba(76,165,255,.38); border-radius:22px;
  box-shadow:0 28px 90px rgba(0,5,22,.7),0 0 0 1px rgba(79,170,255,.08),0 0 38px rgba(23,119,255,.16),inset 0 1px rgba(218,239,255,.08); }
.fap-card:before { content:""; position:absolute; inset:0 18px auto; height:1px; pointer-events:none;
  background:linear-gradient(90deg,transparent,rgba(91,205,255,.78),transparent); }
.fap-head { display:flex; align-items:center; justify-content:space-between; gap:14px; padding-bottom:17px; }
.fap-head-left { display:flex; align-items:center; gap:12px; min-width:0; }
.fap-icon { width:38px; height:38px; display:grid; place-items:center; flex:none; border-radius:12px;
  border:1px solid rgba(88,188,255,.44); background:linear-gradient(145deg,rgba(25,114,230,.28),rgba(15,45,103,.38));
  color:#72d7ff; box-shadow:0 0 20px rgba(38,151,255,.18); }
.fap-title { margin:0; color:#f1f7ff; font:600 17px/1.3 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }
.fap-x { width:32px; height:32px; display:grid; place-items:center; border:1px solid rgba(100,159,225,.18); border-radius:10px; color:#9eb8dc; transition:.18s ease; }
.fap-x:hover { color:#fff; border-color:rgba(90,192,255,.46); background:rgba(42,125,221,.16); }
.fap-message { margin:0 0 17px; color:#c1d4ee; white-space:pre-wrap; font-size:13px; line-height:1.65; }
.fap-message.hidden,.fap-code.hidden,.fap-meta.hidden,.fap-fields.hidden,.fap-options.hidden { display:none; }
.fap-code { margin:0 0 17px; padding:14px; border:1px solid rgba(68,136,221,.25); border-radius:14px;
  background:rgba(2,10,29,.62); }
.fap-code-row,.fap-code-left { display:flex; align-items:flex-start; gap:11px; min-width:0; }
.fap-code-row { justify-content:space-between; }
.fap-prompt { color:#5ccaff; font:600 12px ui-monospace,SFMono-Regular,Menlo,monospace; }
.fap-pre { margin:0; max-height:220px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; color:#afd2ff; font:12px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace; }
.fap-copy { flex:none; padding:6px; color:#90afd6; border-radius:8px; }
.fap-copy:hover { color:#bcecff; background:rgba(51,145,240,.15); }
.fap-meta { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px 18px; padding:3px 0 17px; margin-bottom:16px; border-bottom:1px solid rgba(67,132,219,.2); }
.fap-meta-item { display:flex; gap:9px; align-items:center; min-width:0; }
.fap-meta-icon { color:#62cfff; flex:none; }
.fap-meta-label { display:block; color:#7698c5; font-size:10px; }
.fap-meta-value { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:#c6dcf7; font:11px ui-monospace,SFMono-Regular,Menlo,monospace; }
.fap-fields { display:flex; flex-direction:column; gap:16px; max-height:45vh; overflow:auto; padding:2px 2px 17px; margin-bottom:16px; border-bottom:1px solid rgba(67,132,219,.2); }
.fap-field { display:flex; flex-direction:column; gap:7px; }
.fap-field-title { color:#e4f0ff; font-size:13px; font-weight:600; }
.fap-field-desc { color:#91aacb; white-space:pre-wrap; font-size:11.5px; line-height:1.5; }
.fap-field-opts { display:flex; flex-wrap:wrap; gap:7px; }
.fap-opt { padding:8px 11px; text-align:left; color:#b9d4f3; background:rgba(14,44,91,.52); border:1px solid rgba(79,143,222,.26); border-radius:10px; font-size:11.5px; transition:.16s ease; }
.fap-opt:hover { border-color:rgba(84,192,255,.58); background:rgba(25,81,151,.44); }
.fap-opt.sel { color:#eafaff; border-color:rgba(79,201,255,.78); background:rgba(30,125,205,.28); box-shadow:0 0 0 1px rgba(72,185,255,.22),0 0 15px rgba(25,137,255,.12); }
.fap-opt-desc { display:block; margin-top:3px; color:#829fC6; font-size:10px; line-height:1.4; }
.fap-input { box-sizing:border-box; width:100%; padding:10px 12px; color:#e4f1ff; background:rgba(2,10,29,.66); border:1px solid rgba(71,142,225,.3); border-radius:10px; outline:none; font-size:12px; }
.fap-input:focus { border-color:rgba(80,191,255,.7); box-shadow:0 0 0 3px rgba(36,143,255,.13); }
.fap-foot { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:14px; padding-top:2px; }
.fap-question { color:#afc8e8; font-size:12px; font-weight:550; }
.fap-actions,.fap-options { display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
.fap-btn { min-height:36px; padding:0 14px; border-radius:10px; font-size:11.5px; font-weight:600; transition:.18s ease; }
.fap-deny { color:#bfd0e7; background:rgba(12,34,72,.52); border:1px solid rgba(88,143,213,.25); }
.fap-deny:hover { color:#fff; border-color:rgba(110,174,240,.5); background:rgba(28,63,116,.55); }
.fap-approve { display:flex; align-items:center; gap:7px; color:#f2fbff; background:linear-gradient(110deg,#1978e7,#158bc8); border:1px solid rgba(109,213,255,.44); box-shadow:0 5px 18px rgba(16,113,228,.24); }
.fap-approve:hover { filter:brightness(1.13); box-shadow:0 0 22px rgba(52,165,255,.34); }
.fap-alt { color:#bceeff; background:rgba(17,74,123,.46); border:1px solid rgba(75,183,236,.3); }
.fap-alt:hover { border-color:rgba(88,210,255,.65); background:rgba(24,104,153,.52); }
@media (max-width:640px) { #approvalLayer { padding:12px; } .fap-card { padding:18px; border-radius:18px; } .fap-meta { grid-template-columns:1fr; } .fap-foot { align-items:flex-start; flex-direction:column; } .fap-actions { width:100%; } }
@media (prefers-reduced-motion:reduce) { .fap-card,.fap-btn,.fap-opt,.fap-x { transition:none; } }
</style>"""


def _approval_dialog_markup() -> str:
    """Reusable modal for permission approvals and multi-field questions."""
    return r'''<div id="approvalLayer" class="hidden" role="dialog" aria-modal="true" aria-labelledby="approvalTitle" aria-hidden="true">
  <div class="fap-card" role="document">
    <div class="fap-head"><div class="fap-head-left"><div class="fap-icon"><i data-lucide="shield-check" class="w-5 h-5"></i></div><h3 id="approvalTitle" class="fap-title">Freeda needs your approval</h3></div>
      <button type="button" class="fap-x" data-approval-dismiss title="Deny and close" aria-label="Deny and close"><i data-lucide="x" class="w-4 h-4"></i></button></div>
    <p id="approvalMessage" class="fap-message hidden"></p>
    <div id="approvalCodeBox" class="fap-code hidden"><div class="fap-code-row"><div class="fap-code-left"><span class="fap-prompt">&gt;_</span><pre id="approvalCode" class="fap-pre"></pre></div>
      <button type="button" class="fap-copy" data-approval-copy title="Copy details" aria-label="Copy details"><i data-lucide="copy" class="w-4 h-4"></i></button></div></div>
    <div id="approvalMeta" class="fap-meta hidden"></div><div id="approvalFields" class="fap-fields hidden"></div>
    <div class="fap-foot"><span id="approvalQuestion" class="fap-question">Do you want me to proceed?</span>
      <div class="fap-actions"><button type="button" class="fap-btn fap-deny" data-approval-answer="0"><span id="approvalDenyLabel">Deny</span></button>
        <span id="approvalOptions" class="fap-options hidden"></span>
        <button type="button" class="fap-btn fap-approve" data-approval-answer="1"><span id="approvalApproveLabel">Approve</span><i data-lucide="arrow-right" class="w-3.5 h-3.5"></i></button></div></div>
  </div></div>'''


def build_page() -> str:
    """Read the mockup, then swap icons, assets, header, orb and bridge."""
    html = SOURCE.read_text(encoding="utf-8")
    # The improved workspace opens with the context panel tucked away. Keep the
    # toggle's initial styling and accessibility state in sync with that layout.
    html = html.replace(
        '<aside id="rightSidebar" class="w-[286px]',
        '<aside id="rightSidebar" class="hidden w-[286px]', 1)
    html = html.replace(
        'class="header-pill-active w-8 h-8 rounded-lg flex items-center justify-center text-sky-200 hover:text-white cursor-pointer" title="Toggle right sidebar" aria-label="Toggle right sidebar"',
        'class="header-pill w-8 h-8 rounded-lg flex items-center justify-center text-sky-200 hover:text-white cursor-pointer" title="Open right sidebar" aria-label="Open right sidebar" aria-expanded="false"', 1)
    html = html.replace(
        "    btn.classList.toggle('header-pill', isHidden);\n  }",
        "    btn.classList.toggle('header-pill', isHidden);\n"
        "    btn.setAttribute('aria-expanded', String(!isHidden));\n"
        "    btn.setAttribute('aria-label', (isHidden ? 'Open' : 'Close') + ' ' + side + ' sidebar');\n"
        "    btn.title = (isHidden ? 'Open' : 'Close') + ' ' + side + ' sidebar';\n  }", 1)
    # Terminal is an IDE surface, not one of WorkspaceApi's selectable modes.
    html = re.sub(r'\s*<button type="button" data-mode="Terminal".*?</button>', '', html,
                  count=1, flags=re.S)
    html = html.replace(
        '<span id="sidebarListHeading" style="margin-bottom: 18px;margin-top: 12px;" class="text-[12px] font-semibold text-sky-300">Recent conversations</span>',
        '<span id="sidebarListHeading" style="margin-bottom: 18px;margin-top: 12px;" class="text-[12px] font-semibold text-sky-300">Recent conversations</span>'
        '<button id="newSessionBtn" type="button" class="new-session-btn" title="New chat">＋ New</button>', 1)
    html = _lucide_icons(html)
    # Include the opening quote: otherwise the injected class attribute ends
    # early and the header loses ``flex``, which stacks it into two rows.
    html = html.replace('<header class="', '<header class="pywebview-drag-region ', 1)
    html = _replace_hologram(html)
    html = _freeda_avatars(html)
    html = _session_info_icons(html)
    html = _session_log_hook(html)
    html = _embed_ide(html)
    html = html.replace("</body>", _approval_dialog_markup() + "\n</body>", 1)
    # Frameless window: the close/minimise controls must show at every width.
    html = html.replace(
        'class="hidden xl:flex items-center gap-1 ml-1 text-slate-400"',
        'class="flex items-center gap-1 ml-1 text-slate-400"', 1)
    # Keep the right sidebar toggle as the final control in the top bar,
    # after the window actions, so it sits at the far-right edge.
    right_toggle = re.search(
        r'\s*(<button id="toggleRightBtn".*?</button>)', html, flags=re.S)
    window_controls = re.search(
        r'<div class="flex items-center gap-1 ml-1 text-slate-400">.*?</div>',
        html, flags=re.S)
    if right_toggle and window_controls:
        toggle_markup = right_toggle.group(1)
        html = html[:right_toggle.start()] + html[right_toggle.end():]
        window_controls = re.search(
            r'<div class="flex items-center gap-1 ml-1 text-slate-400">.*?</div>',
            html, flags=re.S)
        if window_controls:
            html = (html[:window_controls.end()] + "\n          " + toggle_markup +
                    html[window_controls.end():])
    # Give the right-panel rows ids so the bridge can fill them with real data.
    html = html.replace(
        '<div class="text-[#8fa8d6] text-[11px]" style="font-weight: 600;font-size: 12.5px;">Chat Mode</div>',
        '<div id="rightModeValue" class="text-[#8fa8d6] text-[11px]" '
        'style="font-weight: 600;font-size: 12.5px;">Chat</div>', 1)
    html = html.replace(
        '<div class="text-[#8fa8d6] text-[11px]">tokenharbour/deepseek-v4-flash:free</div>',
        '<div id="modelValue" class="text-[#8fa8d6] text-[11px]">Reading model…</div>', 1)
    html = html.replace('Last active: 9:42 PM', '<span id="rightLastActive">Last active · —</span>', 1)
    html = html.replace('<div class="text-[13px] font-medium text-white">Kenya Tech Summit Plan</div>',
                        '<div id="workspaceSessionTitle" class="text-[13px] font-medium text-white">New session</div>', 1)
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
    html = html.replace("</head>", _LUCIDE + _TRANSPARENCY_CSS + _ORB_CSS + _APPROVAL_CSS + "</head>", 1)
    html = html.replace("</body>", orb_js + _BRIDGE_JS + "</body>", 1)
    # The same opt-in recovery block the live workspace uses: its CSS, the
    # delegated click listener and the validated host handler. It must run after
    # the bridge is present, and it no-ops when FREEDA_TURN_RECOVERY_UI is off.
    html = workspace._enable_turn_recovery_page(html)
    html = html.replace("</head>", r"""<style>
.freeda-extra-actions.improved-recovery {
  margin:12px 0 3px; width:100%; max-width:100%; min-width:0; box-sizing:border-box;
  padding:15px 17px 16px; position:relative; overflow:hidden;
  border:1px solid rgba(77,157,255,.25); border-left:2px solid rgba(67,184,255,.82);
  border-radius:14px; color:#dceaff;
  background:linear-gradient(118deg,rgba(17,51,107,.42),rgba(6,17,42,.73));
  box-shadow:inset 0 1px rgba(190,222,255,.035),0 8px 26px rgba(0,6,22,.2);
  font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}
.improved-recovery .freeda-extra-actions__head { color:#79cfff; font-size:10px; letter-spacing:.15em; }
.improved-recovery .freeda-extra-actions__spark { background:#57c9ff; box-shadow:0 0 11px rgba(70,185,255,.72); }
.improved-recovery .freeda-extra-actions__title { color:#e7f1ff; font-size:14px; letter-spacing:.01em; }
.improved-recovery .freeda-extra-actions__message { color:#a9bfdf; font-size:12px; line-height:1.62; }
.improved-recovery .freeda-extra-actions__state { color:#8db8eb; font-size:11px; }
.improved-recovery .freeda-extra-actions__state--ready { color:#7ee0ed; }
.improved-recovery .freeda-extra-actions__buttons { gap:8px; margin-top:12px; }
.improved-recovery .freeda-extra-actions__button { min-height:35px; padding:0 12px; border-radius:9px;
  border-color:rgba(95,162,239,.25); color:#cfe5ff; background:rgba(14,39,82,.66);
  font:600 11.5px Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }
.improved-recovery .freeda-extra-actions__button:hover:not(:disabled) { border-color:rgba(82,193,255,.68);
  background:rgba(24,67,127,.76); box-shadow:0 0 16px rgba(44,149,255,.14); }
.improved-recovery .freeda-extra-actions__button--primary { border-color:rgba(66,180,255,.58);
  color:#f4faff; background:linear-gradient(110deg,rgba(38,122,235,.86),rgba(35,155,214,.78));
  box-shadow:0 0 17px rgba(42,144,255,.16); }
.improved-recovery__handover { margin-top:10px; color:#9fb8dd; }
.improved-recovery__handover summary { list-style:none; display:flex; align-items:center; gap:7px; width:max-content;
  max-width:100%; cursor:pointer; color:#88baf0; font-size:11px; }
.improved-recovery__handover summary::-webkit-details-marker { display:none; }
.improved-recovery__handover .ui-ico { color:#69cfff; }
.improved-recovery__chevron { margin-left:2px; transition:transform .18s ease; }
.improved-recovery__handover:not([open]) .improved-recovery__chevron { transform:rotate(-90deg); }
.improved-recovery__handover p { max-width:620px; margin:7px 0 0 23px; color:#91a9cf; font-size:11px; line-height:1.55; }
@media (max-width:640px) { .freeda-extra-actions.improved-recovery { margin-left:0; } }
@media (prefers-reduced-motion:reduce) { .improved-recovery__chevron { transition:none; } }
</style></head>""", 1)
    return html


# ---------------------------------------------------------------------------
# API: everything WorkspaceApi has, plus the two window controls
# ---------------------------------------------------------------------------
class ImprovedApi(WorkspaceApi):
    _CAPTURED_CLIENT_EVENTS = frozenset({
        'mode', 'route', 'brain_switch', 'brain_model', 'reasoning',
        'tool_start', 'tool_args', 'tool_end', 'text', 'error', 'notice',
        'model', 'opencode_session', 'prompt_details',
        'delegation_start', 'delegation_end', 'delegation_wait',
    })

    def __init__(self) -> None:
        super().__init__()
        self._prompt_observer = self._capture_prompt_details

    def _on_client_event(self, kind: str, payload: Optional[dict[str, Any]]) -> None:
        super()._on_client_event(kind, payload)
        if kind == 'prompt_details' and isinstance(payload, dict):
            self._capture_prompt_details(payload)
            return
        if kind in self._CAPTURED_CLIENT_EVENTS:
            return
        with self._lock:
            active = self._active and not self._stop
        if active:
            self._emit('activity_event', {'event': str(kind or 'event'),
                                          'payload': dict(payload or {})})

    def _capture_prompt_details(self, detail: dict[str, Any]) -> None:
        # Keep prompt text in the dedicated provenance store (never the live
        # event journal), keyed by the active turn so a failed turn can still
        # restore its disclosure after a restart.
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import prompt_store

            session = self._live_view_session()
            turns = live_turn.session_history(None, session) if session else []
            current = next((turn for turn in reversed(turns)
                            if str(turn.get("status") or "") == "active"), None)
            if current and current.get("id"):
                prompt_store.append(session, f"turn:{current['id']}", detail)
        except Exception as exc:  # noqa: BLE001 - capture must never break a turn
            print(f"[workspace-improved] prompt details save failed: {type(exc).__name__}", flush=True)
        self._emit("prompt_details", detail)

    @classmethod
    def _merge_project_prompt_details(cls, conv: str, rows: list[dict[str, Any]],
                                      native_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Preserve prompt metadata recovered from OpenCode's native history."""
        from freeda_app.runtime import code_backend

        native_prompt_rows = [item for item in native_items
                              if isinstance(item, dict) and item.get("kind") == "user"
                              and isinstance(item.get("prompt_details"), dict)]
        claimed: set[int] = set()
        for row in rows:
            existing = row.get("prompt_details")
            placeholder = (isinstance(existing, dict)
                          and not str(existing.get("system_prompt") or "").strip()
                          and "not saved" in str(existing.get("system_note") or "").lower())
            if row.get("role") != "user" or (isinstance(existing, dict) and not placeholder):
                continue
            key = cls._history_text_key(row.get("content"))
            for pos, item in enumerate(native_prompt_rows):
                if pos in claimed:
                    continue
                native_key = cls._history_text_key(item.get("text"))
                if key and (key == native_key or (len(key) >= 48 and key in native_key)
                            or (len(native_key) >= 48 and native_key in key)):
                    detail = item["prompt_details"]
                    row["prompt_details"] = detail
                    claimed.add(pos)
                    try:
                        code_backend.set_prompt_details(
                            conv, str(row.get("backend") or "opencode"),
                            str(row.get("content") or ""), detail)
                    except Exception:
                        pass
                    break
        return rows

    def close_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.destroy()
        return True

    def open_git_app(self, path: str) -> dict[str, Any]:
        """Open Freeda's GitHub app with the selected project as its repository."""
        try:
            project = Path(os.path.expanduser(str(path or ""))).resolve()
            if not project.is_dir():
                return {"ok": False, "error": "That project folder is no longer available."}
            script = HERE / "github.py"
            if not script.is_file():
                return {"ok": False, "error": "Freeda Git could not be found."}
            log_dir = Path.home() / ".freeda" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env["FREEDA_PROJECT"] = str(project)
            with (log_dir / "github.log").open("ab") as log:
                process = subprocess.Popen(
                    [sys.executable, str(script)], cwd=str(HERE), env=env,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            threading.Thread(target=process.wait, daemon=True).start()
            return {"ok": True, "project": str(project)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Could not open Freeda Git: {type(exc).__name__}: {exc}"}

    def minimize_window(self) -> bool:
        win = getattr(self, "_window", None)
        if win is not None:
            win.minimize()
        return True

    def preview_attachment(self, path: str) -> dict[str, Any]:
        """Return a bounded in-window preview for a local attachment."""
        try:
            from freeda_app.runtime import attachments

            target = Path(str(path or "")).expanduser()
            if not target.is_file():
                raise FileNotFoundError(f"{target} is no longer on disk")
            mime = attachments.guess_mime(target.name)
            if mime.startswith("image/"):
                return {"ok": True, **attachments.preview(str(target))}
            if mime == "application/pdf":
                if target.stat().st_size > attachments.MAX_PREVIEW_BYTES:
                    raise ValueError("PDF is too large to preview in the workspace.")
                data = base64.b64encode(target.read_bytes()).decode("ascii")
                return {"ok": True, "mime": mime, "url": f"data:{mime};base64,{data}"}
            if attachments.is_text(target, mime):
                return {"ok": True, "mime": mime, **attachments.text_preview(str(target))}
            return {"ok": False, "error": "This file type opens in its default app."}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def transcribe_dictation(self, audio_base64: str, audio_format: str = "webm") -> dict[str, Any]:
        """Transcribe a short composer recording with Freeda's local ASR worker."""
        path = ""
        try:
            raw = base64.b64decode(str(audio_base64 or ""), validate=True)
            if not raw:
                raise ValueError("The recording is empty.")
            if len(raw) > 15 * 1024 * 1024:
                raise ValueError("The recording is too large to transcribe.")
            suffix = re.sub(r"[^a-z0-9]", "", str(audio_format or "webm").lower())[:8] or "webm"
            fd, path = tempfile.mkstemp(prefix="freeda-dictation-", suffix="." + suffix)
            with os.fdopen(fd, "wb") as audio_file:
                audio_file.write(raw)
            result = subprocess.run(
                [sys.executable, str(HERE.parent / "workers" / "transcribe_mobile.py"), path],
                capture_output=True, text=True, timeout=180, check=False,
            )
            if result.returncode:
                detail = (result.stderr or result.stdout or "Local transcription failed.").strip()
                raise RuntimeError(detail[-400:])
            return {"ok": True, "text": result.stdout.strip()}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def save_response_feedback(self, feedback_id: str, rating: str,
                               session: str = "", mode: str = "",
                               model: str = "") -> dict[str, Any]:
        """Persist a response rating without storing prompt or answer text."""
        try:
            result = response_feedback.save(
                feedback_id, rating, session=session, mode=mode, model=model,
            )
            return {"ok": True, **result}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_response_feedback(self, feedback_ids: list[str]) -> dict[str, str]:
        """Restore ratings for the currently rendered sliding transcript window."""
        try:
            return response_feedback.get_many(list(feedback_ids or [])[:1000])
        except Exception:
            return {}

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

    def ask(self, text: str, mode: str, files: Optional[list] = None) -> dict[str, bool]:
        """Remember the turn's mode, then start it for the preview composer."""
        self._remember_mode(mode)
        super().ask(text, mode, files)
        return {"ok": True}

    def set_mode(self, mode: str) -> dict[str, Any]:
        """The live workspace's mode gate, plus remembering a successful switch."""
        result = super().set_mode(mode)
        if isinstance(result, dict) and result.get("ok"):
            self._remember_mode(str(result.get("mode") or mode))
        return result

    def open_session(self, name: str, cursor: int = 0) -> dict[str, Any]:
        data = super().open_session(name, cursor)
        if isinstance(data, dict) and data.get("ok", True):
            self._restore_mode(_session_key("chat", name))
        return data

    @staticmethod
    def _restore_failed_chat_activity(data: dict[str, Any]) -> dict[str, Any]:
        """Restore failed chat prompts using the actual transcript journal key."""
        name = str(data.get("name") or "")
        session_key = Path(name).stem if name else ""
        if not session_key:
            return WorkspaceApi._restore_failed_chat_activity(data)
        original_id = data.get("id")
        data["id"] = session_key
        try:
            from freeda_app.runtime import live_turn
            from freeda_app.runtime import prompt_store
            snapshots = live_turn.session_history(None, session_key)
            items = data.get("items") if isinstance(data.get("items"), list) else []
            prompts = []
            for item in items:
                if item.get("kind") == "user":
                    try:
                        from freeda_core import inject
                        prompts.append(inject.request(str(item.get("text") or "")).casefold().strip())
                    except Exception:
                        prompts.append(str(item.get("text") or "").casefold().strip())
            stamps = [float(item.get("_ts") or 0) for item in items
                      if item.get("kind") == "user" and item.get("_ts")]
            if stamps:
                low, high = min(stamps) - 300, max(stamps) + 300
                candidates = [turn for turn in snapshots
                              if low <= float(turn.get("started_at") or 0) <= high]
            else:
                candidates = snapshots[-8:]
            for turn in candidates:
                if str(turn.get("status") or "") not in {"error", "stopped"}:
                    continue
                raw_prompt = str(turn.get("prompt") or "").strip()
                try:
                    from freeda_core import inject
                    authored = inject.request(raw_prompt)
                    key = inject.request(raw_prompt).casefold().strip()
                except Exception:
                    authored = raw_prompt
                    key = raw_prompt.casefold().strip()
                if not key or any(key == old or (len(key) >= 48 and key in old)
                                  or (len(old) >= 48 and old in key) for old in prompts):
                    continue
                detail = prompt_store.load(session_key).get(f"turn:{turn.get('id')}")
                if not detail:
                    detail = prompt_store.backfill_legacy(
                        session_key, f"turn:{turn.get('id')}", raw_prompt)
                row = {"kind": "user", "text": authored,
                       "_ts": float(turn.get("started_at") or 0),
                       "prompt_details": detail}
                at = next((i for i, item in enumerate(items)
                           if float(item.get("_ts") or 0) > float(row["_ts"])), len(items))
                restored = WorkspaceApi._restore_failed_chat_activity(
                    {"id": session_key, "items": [row]})
                items[at:at] = restored.get("items") or [row]
                prompts.append(key)
            data["items"] = items
            return data
        except Exception as exc:  # noqa: BLE001 - history remains viewable
            print(f"[workspace-improved] chat prompt recovery failed: {type(exc).__name__}", flush=True)
            return data
        finally:
            data["id"] = original_id

    @classmethod
    def _restore_missing_project_prompts(cls, conv: str,
                                         rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Restore failed prompts that never reached the canonical code log.

        The turn journal begins before the backend saves its user row. If
        ``append_turn`` itself fails, the journal is the only durable copy of
        that prompt, and the standard recovery fold has no row to attach to.
        Add a display-only prompt row so the fold can restore its activity.
        """
        if not conv:
            return rows
        try:
            from freeda_app.runtime import live_turn

            snapshots = live_turn.session_history(None, conv)
        except Exception as exc:  # noqa: BLE001 - history remains readable
            print(f"[workspace-improved] prompt recovery {conv}: {exc}", flush=True)
            return rows

        user_positions = [i for i, row in enumerate(rows)
                          if str(row.get("role") or "") == "user"]
        claimed: set[int] = set()
        missing: list[dict[str, Any]] = []

        def matches(left: Any, right: Any) -> bool:
            a, b = cls._history_text_key(left), cls._history_text_key(right)
            if not a or not b:
                return False
            return a == b or (len(a) >= 48 and a in b) or (len(b) >= 48 and b in a)

        for snapshot in snapshots:
            if str(snapshot.get("status") or "") not in {"error", "stopped"}:
                continue
            prompt = str(snapshot.get("prompt") or "").strip()
            if not prompt:
                continue
            existing = next((pos for pos in user_positions if pos not in claimed
                             and matches(prompt, rows[pos].get("content"))), None)
            if existing is not None:
                claimed.add(existing)
                continue
            try:
                timestamp = float(snapshot.get("started_at") or snapshot.get("finished_at") or 0)
            except (TypeError, ValueError):
                timestamp = 0.0
            missing.append({"backend": "opencode", "role": "user", "content": prompt,
                            "ts": timestamp or time.time(), "recovered": True})

        if not missing:
            return rows
        restored = list(rows)
        for prompt_row in missing:
            at = float(prompt_row["ts"])
            index = next((i for i, row in enumerate(restored)
                          if float(row.get("ts") or 0) > at), len(restored))
            restored.insert(index, prompt_row)
        return restored

    @classmethod
    def _order_project_turns_from_journal(cls, conv: str,
                                          rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Put failed code-turn activity after its journal-matched prompt.

        Legacy code logs can contain an assistant error placeholder whose row
        timestamp/order predates the user prompt. The mobile history reader
        orders journal-backed rows using turn start/finish times; the improved
        workspace previously passed the raw code-log order straight to the
        renderer. Use the journal as the authority for each matched failed turn,
        remove only a matching orphan placeholder before the prompt, then order
        the page chronologically with stable ties.
        """
        if not conv or not rows:
            return rows
        try:
            from freeda_app.runtime import live_turn

            snapshots = live_turn.session_history(None, conv)
        except Exception as exc:  # noqa: BLE001 - history remains viewable
            print(f"[workspace-improved] turn ordering unavailable: {type(exc).__name__}", flush=True)
            return rows
        if not snapshots:
            return rows

        ordered = list(rows)
        claimed_users: set[int] = set()
        remove: set[int] = set()
        insert_after: dict[int, list[dict[str, Any]]] = {}

        def prompt_matches(left: Any, right: Any) -> bool:
            a, b = cls._history_text_key(left), cls._history_text_key(right)
            return bool(a and b and (a == b or (len(a) >= 48 and a in b)
                                     or (len(b) >= 48 and b in a)))

        for snapshot in snapshots:
            prompt = str(snapshot.get("prompt") or "").strip()
            if not prompt:
                continue
            user_pos = next((i for i, row in enumerate(ordered)
                             if i not in claimed_users
                             and str(row.get("role") or "") == "user"
                             and prompt_matches(prompt, row.get("content"))), None)
            if user_pos is None:
                continue
            claimed_users.add(user_pos)
            user = ordered[user_pos]
            try:
                started_at = float(snapshot.get("started_at") or 0)
                finished_at = float(snapshot.get("finished_at") or
                                    snapshot.get("updated_at") or started_at)
            except (TypeError, ValueError):
                started_at = finished_at = 0.0
            if started_at:
                user["ts"] = started_at

            next_user = next((i for i in range(user_pos + 1, len(ordered))
                              if str(ordered[i].get("role") or "") == "user"), len(ordered))
            assistant_pos = next((i for i in range(user_pos + 1, next_user)
                                  if str(ordered[i].get("role") or "") == "assistant"), None)
            status = str(snapshot.get("status") or "complete")
            if status in {"error", "stopped"}:
                # A stale placeholder may sit immediately before the matched
                # user. Match its error text or close timestamp before removing
                # it; never sweep unrelated historical error rows.
                previous_user = max((i for i, row in enumerate(ordered[:user_pos])
                                     if str(row.get("role") or "") == "user"), default=-1)
                expected_error = str(snapshot.get("error") or "").strip().casefold()
                for i in range(previous_user + 1, user_pos):
                    candidate = ordered[i]
                    if i in remove or str(candidate.get("role") or "") != "assistant":
                        continue
                    content = str(candidate.get("content") or "").strip().casefold()
                    detail = str(candidate.get("error") or "").strip().casefold()
                    is_error = bool(detail or str(candidate.get("status") or "").lower()
                                    in {"error", "failed", "stopped"}
                                    or content.startswith(("error:", "apierror:", "typeerror:"))
                                    or "request timed out" in content
                                    or "unexpected keyword argument" in content)
                    if not is_error:
                        continue
                    text = detail or content.removeprefix("error:").strip()
                    exact = bool(expected_error and text and
                                 (expected_error in text or text in expected_error))
                    try:
                        candidate_at = float(candidate.get("ts") or 0)
                    except (TypeError, ValueError):
                        candidate_at = 0.0
                    close = bool(started_at and candidate_at
                                 and abs(started_at - candidate_at) <= 900)
                    if exact or close:
                        remove.add(i)

            if assistant_pos is not None:
                assistant = ordered[assistant_pos]
                if status in {"error", "stopped"} and finished_at:
                    assistant["ts"] = finished_at
                continue
            if status not in {"error", "stopped"}:
                continue

            try:
                recovered = live_turn._row_from_turn(snapshot, user)
            except Exception:
                continue
            insert_after.setdefault(user_pos, []).append(recovered)

        if remove or insert_after:
            rebuilt: list[dict[str, Any]] = []
            for i, row in enumerate(ordered):
                if i not in remove:
                    rebuilt.append(row)
                rebuilt.extend(insert_after.get(i, ()))
            ordered = rebuilt

        def sort_stamp(pair: tuple[int, dict[str, Any]]) -> tuple[float, int]:
            index, row = pair
            try:
                stamp = float(row.get("ts") or 0)
            except (TypeError, ValueError):
                stamp = 0.0
            return (stamp if stamp > 0 else float("inf"), index)

        return [row for _index, row in sorted(enumerate(ordered), key=sort_stamp)]

    def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
        data = super().open_project_session(session_id, folder)
        if isinstance(data, dict) and data.get("ok"):
            conv = str(data.get("conversation") or "")
            if not conv:
                conv = str(session_id or "")
                prefix = getattr(WorkspaceApi, "_CONV_PREFIX", "conv:")
                if conv.startswith(prefix):
                    conv = conv[len(prefix):]
            if conv:
                try:
                    from freeda_app.runtime import code_backend

                    rows = code_backend.read_turns(conv)
                    rows = self._restore_missing_project_prompts(conv, rows)
                    rows = self._recover_lost_turn(conv, rows)
                    rows = self._order_project_turns_from_journal(conv, rows)
                    try:
                        from freeda_app.runtime import live_turn
                        from freeda_app.runtime import prompt_store
                        captured = prompt_store.load(conv)
                        for snapshot in live_turn.session_history(None, conv):
                            detail = captured.get(f"turn:{snapshot.get('id')}")
                            prompt = self._history_text_key(snapshot.get("prompt"))
                            if not detail or not prompt:
                                continue
                            for row in rows:
                                if row.get("role") != "user" or row.get("prompt_details"):
                                    continue
                                key = self._history_text_key(row.get("content"))
                                if key and (key == prompt or (len(key) >= 48 and key in prompt)
                                            or (len(prompt) >= 48 and prompt in key)):
                                    row["prompt_details"] = detail
                                    break
                    except Exception as exc:  # noqa: BLE001 - optional history metadata
                        print(f"[workspace-improved] prompt history merge failed: {type(exc).__name__}", flush=True)
                    # The base loader also reads OpenCode's native transcript,
                    # where legacy turns may still contain the full prompt even
                    # if the canonical row was written before prompt capture.
                    # Preserve those details when this improved view rebuilds
                    # the page from canonical rows, then backfill the canonical
                    # log so mobile and future desktop opens see the same data.
                    native_items = list(data.get("items") or [])
                    needs_native = any(
                        row.get("role") == "user"
                        and str(row.get("backend") or "") == "opencode"
                        and (not isinstance(row.get("prompt_details"), dict)
                             or (not str(row["prompt_details"].get("system_prompt") or "").strip()
                                 and "not saved" in str(row["prompt_details"].get("system_note") or "").lower()
                                 and not row["prompt_details"].get("native_recovery_checked")))
                        for row in rows)
                    if needs_native:
                        try:
                            slot = ((code_backend._load_sessions().get(conv) or {}).get("backends") or {}).get("opencode") or {}
                            native_id = str(slot.get("session") or "")
                            if native_id:
                                from freeda_app.surfaces import workspace as _workspace
                                service = getattr(self, "_opencode_projects", None) or _workspace._OpenCodeProjectService()
                                first_page = service.session_transcript(native_id)
                                native_items = list(first_page.get("items") or [])
                                cursor = int(first_page.get("cursor") or 0)
                                has_more = bool(first_page.get("has_more"))
                                seen_cursors: set[int] = set()
                                older_items: list[dict[str, Any]] = []
                                while has_more and cursor not in seen_cursors:
                                    seen_cursors.add(cursor)
                                    older = service.transcript_page(native_id, cursor)
                                    older_items.extend(older.get("items") or [])
                                    next_cursor = int(older.get("cursor") or 0)
                                    has_more = bool(older.get("has_more"))
                                    if next_cursor == cursor:
                                        break
                                    cursor = next_cursor
                                native_items = older_items + native_items
                        except Exception as exc:  # noqa: BLE001 - provider history is optional
                            print(f"[workspace-improved] native prompt backfill unavailable: {type(exc).__name__}", flush=True)
                    rows = self._merge_project_prompt_details(conv, rows, native_items)
                    code_backend.backfill_prompt_details(conv, native_checked=True)
                    # Reload the migrated metadata so the current page and the
                    # next desktop/mobile open render an identical disclosure.
                    persisted = code_backend.read_turns(conv)
                    if persisted:
                        recovered_keys = {(str(row.get("backend") or ""),
                                           str(row.get("role") or ""),
                                           self._history_text_key(row.get("content")))
                                          for row in rows}
                        for row in persisted:
                            if row.get("role") == "user" and row.get("prompt_details"):
                                key = (str(row.get("backend") or ""), "user",
                                       self._history_text_key(row.get("content")))
                                if key in recovered_keys:
                                    target = next((candidate for candidate in rows
                                                   if candidate.get("role") == "user"
                                                   and self._history_text_key(candidate.get("content")) == key[2]
                                                   and not candidate.get("prompt_details")), None)
                                    if target:
                                        target["prompt_details"] = row["prompt_details"]
                    if rows:
                        page = self._conversation_page(rows, conversation=conv)
                        session = data.get("session") if isinstance(data.get("session"), dict) else {}
                        title = str(session.get("title") or " ".join(
                            next((str(row.get("content") or "") for row in rows
                                  if row.get("role") == "user"), "").split())[:80])
                        data.update({
                            "session": {
                                "id": getattr(WorkspaceApi, "_CONV_PREFIX", "conv:") + conv,
                                "title": title,
                            },
                            "items": page["items"],
                            "cursor": page["cursor"],
                            "has_more": page["has_more"],
                            "loaded_messages": page["loaded_messages"],
                            "conversation": conv,
                        })
                except Exception as exc:  # noqa: BLE001 - keep native page fallback
                    print(f"[workspace-improved] project recovery {conv}: {exc}", flush=True)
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
            from freeda_app.runtime import freeda_sessions as sessions
            from freeda_app.runtime import usage_metrics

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
            from freeda_app.runtime import context_utils

            return context_utils.context_info(provider, model, used, tps=tps)
        except Exception as exc:  # noqa: BLE001
            return {"used": used, "limit": 0, "tps": tps, "error": str(exc)}


def main() -> None:
    # Voice starts off whatever .env says; the orb's speaker toggle turns it on.
    os.environ["FREEDA_TTS"] = "0"
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    if not SOURCE.is_file():
        raise SystemExit(f"workspace-improved: missing design file {SOURCE}")

    print("Starting Freeda Workspace (improved preview)...", flush=True)

    from freeda_app.runtime import assistant
    from freeda_app.runtime.local_qwen_client import LocalLMClient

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
