"""Page assembly for the improved workspace surface.

Extracted from ``workspace-improved`` — the per-session mode memory, the
icon/svg rewriting, the asset embedding and ``build_page`` itself. Pure string
and file work; nothing here touches the window or the API object.
"""
from __future__ import annotations

import base64
import os
import json
import re
from pathlib import Path

from freeda_app.paths import assets_dir
from freeda_app.surfaces import workspace

HERE = Path(__file__).resolve().parent
SOURCE = assets_dir() / "workspace_improvements.html"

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
_BRIDGE_JS = (assets_dir() / "workspace_improved_bridge.js").read_text(encoding="utf-8")

# Keep the window see-through like workspace.py: transparent html/body, a
# translucent (not opaque) centre so chat text stays readable, and the header
# as the drag region.
_TRANSPARENCY_CSS = (assets_dir() / "workspace_improved_transparency.css").read_text(encoding="utf-8")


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
_ORB_JS = (assets_dir() / "workspace_improved_orb.js").read_text(encoding="utf-8")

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

