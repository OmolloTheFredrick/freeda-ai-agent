"""Recent Work widget — a glassy, always-on-top list of your most recently
modified files and folders in ~/Documents.

Design follows the "Project Command Center" reference:
  * dark translucent glass cards with a soft blue border glow
  * a small coloured icon per item, keyed to the file type
  * the item name, a metadata line, and a status pill on the right
  * relative timestamps ("2h ago", "yesterday")

Interaction:
  * Click a card to open the file or folder in the default macOS app.
  * Click "Reveal" to show it in Finder.
  * Scroll to see more.
  * Refresh button re-scans immediately; auto-rescan every REFRESH_SECONDS.
"""
from __future__ import annotations

import html
import os
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import webview

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 620
WINDOW_HEIGHT = 720
REFRESH_SECONDS = 60
MAX_ITEMS = 40
SCAN_ROOT = os.path.expanduser("~/Documents")

# Directories that are noise for a "recent work" view.
SKIP_NAMES = {
    ".DS_Store", ".git", "node_modules", "__pycache__", ".venv", "venv",
    ".idea", ".vscode", ".cache", "Library",
}
SKIP_PREFIXES = (".", "~$")

# Extensions we treat as "code" / "docs" / "data" / "media" for icon colour.
EXT_KIND = {
    ".py": "code", ".js": "code", ".ts": "code", ".jsx": "code", ".tsx": "code",
    ".rb": "code", ".go": "code", ".rs": "code", ".java": "code", ".c": "code",
    ".cpp": "code", ".h": "code", ".swift": "code", ".sh": "code", ".php": "code",
    ".html": "code", ".css": "code", ".json": "code", ".yml": "code", ".yaml": "code",
    ".md": "doc", ".txt": "doc", ".pdf": "doc", ".doc": "doc", ".docx": "doc",
    ".rtf": "doc", ".pages": "doc",
    ".csv": "data", ".xls": "data", ".xlsx": "data", ".numbers": "data",
    ".tsv": "data", ".parquet": "data",
    ".png": "media", ".jpg": "media", ".jpeg": "media", ".gif": "media",
    ".webp": "media", ".heic": "media", ".svg": "media",
    ".mp4": "media", ".mov": "media", ".mp3": "media", ".wav": "media",
    ".zip": "archive", ".tar": "archive", ".gz": "archive", ".7z": "archive",
    ".dmg": "archive", ".pkg": "archive",
}

KIND_COLORS = {
    "code":    ("#38bdf8", "M4 6h16M4 12h16M4 18h10"),  # lines
    "doc":     ("#a78bfa", "M6 4h9l5 5v11H6z M15 4v5h5"),  # page
    "data":    ("#34d399", "M4 6h16v4H4z M4 12h16v4H4z"),  # rows
    "media":   ("#f472b6", "M5 5h14v14H5z M8 12l3 3 5-6"),  # image
    "archive": ("#fbbf24", "M4 7h16v13H4z M4 7l2-3h12l2 3"),
    "folder":  ("#60a5fa", "M3 7h7l2 2h9v10H3z"),
    "file":    ("#94a3b8", "M6 4h9l5 5v11H6z M15 4v5h5"),
}

# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------
def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n/1:.1f} {unit}" if False else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _rel_time(ts: float) -> str:
    delta = max(0, time.time() - ts)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    if delta < 86400 * 2:
        return "yesterday"
    if delta < 86400 * 7:
        return f"{int(delta // 86400)}d ago"
    return time.strftime("%b %d", time.localtime(ts))


def _kind_for(path: Path) -> str:
    if path.is_dir():
        return "folder"
    ext = path.suffix.lower()
    return EXT_KIND.get(ext, "file")


def _pretty_type(path: Path) -> str:
    if path.is_dir():
        return "Folder"
    ext = path.suffix.lower().lstrip(".")
    return ext.upper() if ext else "File"


def scan_recent(root: str = SCAN_ROOT, limit: int = MAX_ITEMS) -> List[Dict[str, Any]]:
    """Return the most recently modified files and folders under `root`.

    Uses `mdfind` (Spotlight) when available — it's fast and skips ignored
    folders like node_modules automatically. Falls back to a walk of `root`.
    """
    entries: List[Tuple[float, Path]] = []

    # Fast path: Spotlight
    if os.path.exists("/usr/bin/mdfind"):
        try:
            out = subprocess.run(
                ["mdfind", "-onlyin", root, "kMDItemFSName == '*'"],
                capture_output=True, text=True, timeout=8,
            ).stdout.splitlines()
            for line in out:
                p = Path(line)
                if p.name in SKIP_NAMES or p.name.startswith(SKIP_PREFIXES):
                    continue
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                entries.append((mtime, p))
        except (subprocess.TimeoutExpired, OSError):
            entries = []

    # Fallback: bounded directory walk
    if not entries:
        root_path = Path(root)
        for dirpath, dirnames, filenames in os.walk(root_path):
            # Prune noisy dirs in place so os.walk doesn't descend into them.
            dirnames[:] = [
                d for d in dirnames
                if d not in SKIP_NAMES and not d.startswith(SKIP_PREFIXES)
            ]
            for name in dirnames + filenames:
                if name in SKIP_NAMES or name.startswith(SKIP_PREFIXES):
                    continue
                p = Path(dirpath) / name
                try:
                    entries.append((p.stat().st_mtime, p))
                except OSError:
                    continue
            if len(entries) > 5000:
                break

    entries.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for mtime, p in entries[:limit]:
        try:
            is_dir = p.is_dir()
            size = 0 if is_dir else p.stat().st_size
        except OSError:
            continue
        kind = _kind_for(p)
        color, _svg = KIND_COLORS.get(kind, KIND_COLORS["file"])
        items.append({
            "name": p.name,
            "path": str(p),
            "parent": str(p.parent),
            "kind": kind,
            "color": color,
            "type": _pretty_type(p),
            "size": _human_size(size) if not is_dir else "",
            "mtime": mtime,
            "rel": _rel_time(mtime),
        })
    return items


# ---------------------------------------------------------------------------
# HTML / CSS
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root {
  --bg-0: #070b18;
  --bg-1: #0b1226;
  --panel: rgba(14, 22, 44, .72);
  --panel-2: rgba(10, 17, 36, .85);
  --line: rgba(90, 140, 230, .22);
  --line-hi: rgba(120, 180, 255, .55);
  --text: #e6edf8;
  --dim: #8ea0c4;
  --accent: #5b9dff;
  --ok: #34d399;
  --warn: #fbbf24;
  --info: #38bdf8;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: radial-gradient(120% 90% at 20% 0%, #101a36 0%, #070b18 55%);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 13px; overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap { display: flex; flex-direction: column; height: 100vh; }

/* Header */
#head {
  display: flex; align-items: center; gap: 12px;
  padding: 16px 20px 14px 20px;
  border-bottom: 1px solid var(--line);
}
#head .icon {
  width: 26px; height: 26px; border-radius: 8px;
  background: linear-gradient(180deg, #1b3a72, #102348);
  border: 1px solid var(--line-hi);
  display: flex; align-items: center; justify-content: center;
  color: var(--info); font-size: 13px;
  box-shadow: 0 0 12px rgba(90,150,255,.35);
}
#head h1 {
  margin: 0; font-size: 15px; font-weight: 600; letter-spacing: .01em;
}
#head .count {
  margin-left: auto; font-size: 11px; color: var(--dim);
  padding: 3px 10px; border-radius: 999px;
  background: rgba(90, 150, 255, .12);
  border: 1px solid rgba(90, 150, 255, .28);
}
.btns { display: flex; gap: 6px; }
.iconbtn {
  width: 26px; height: 26px; border-radius: 8px; cursor: pointer;
  background: rgba(20, 32, 62, .7); border: 1px solid var(--line);
  color: var(--dim); font-size: 12px; display: flex; align-items: center; justify-content: center;
}
.iconbtn:hover { color: #fff; border-color: var(--line-hi); background: rgba(30,50,96,.8); }
.iconbtn.spin { color: var(--accent); animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

/* Search */
#searchwrap {
  display: flex; align-items: center; gap: 10px;
  margin: 12px 16px 4px 16px; padding: 9px 14px;
  border-radius: 12px;
  background: var(--panel);
  border: 1px solid var(--line);
}
#searchwrap svg { width: 15px; height: 15px; stroke: var(--dim); fill: none; stroke-width: 2; }
#search {
  flex: 1; background: transparent; border: none; outline: none;
  color: var(--text); font-size: 13px; font-family: inherit;
  user-select: text; -webkit-user-select: text;
}
#search::placeholder { color: var(--dim); }

/* List */
#list {
  flex: 1; overflow-y: auto; padding: 12px 16px 18px 16px;
}
#list::-webkit-scrollbar { width: 6px; }
#list::-webkit-scrollbar-thumb { background: rgba(90,140,230,.35); border-radius: 3px; }

.card {
  display: flex; align-items: center; gap: 14px;
  padding: 14px 16px; margin-bottom: 8px;
  border-radius: 14px;
  background: linear-gradient(180deg, rgba(16,26,50,.85), rgba(10,18,38,.85));
  border: 1px solid var(--line);
  transition: all .18s;
  cursor: pointer;
}
.card:hover {
  border-color: var(--line-hi);
  box-shadow: 0 0 18px rgba(90, 150, 255, .18);
  transform: translateY(-1px);
}
.card .ficon {
  flex: none; width: 44px; height: 44px; border-radius: 12px;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,.04);
  border: 1px solid rgba(255,255,255,.06);
}
.card .ficon svg { width: 22px; height: 22px; }
.card .body { flex: 1; min-width: 0; }
.card .name {
  font-size: 14px; font-weight: 600; color: var(--text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  margin-bottom: 3px;
}
.card .meta {
  font-size: 11.5px; color: var(--dim);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.card .right {
  flex: none; display: flex; flex-direction: column; align-items: flex-end; gap: 6px;
  min-width: 90px;
}
.card .time { font-size: 11px; color: var(--dim); }
.card .reveal {
  font-size: 10.5px; color: var(--accent); cursor: pointer;
  padding: 2px 8px; border-radius: 6px;
  border: 1px solid rgba(90,150,255,.3);
  background: rgba(90,150,255,.08);
}
.card .reveal:hover { background: rgba(90,150,255,.2); color: #fff; }

/* Section headers */
.section {
  font-size: 10.5px; letter-spacing: .14em; color: var(--dim);
  text-transform: uppercase; font-weight: 600;
  margin: 14px 4px 8px 4px;
}
.section:first-child { margin-top: 2px; }

/* Empty state */
.empty {
  text-align: center; color: var(--dim);
  padding: 60px 30px; font-size: 12.5px; line-height: 1.5;
}
.error {
  background: rgba(248,113,113,.08); border: 1px solid rgba(248,113,113,.3);
  border-radius: 12px; padding: 14px 16px; color: #fca5a5; font-size: 12px;
  line-height: 1.5; margin: 0 16px;
}
.footer {
  padding: 10px 20px; font-size: 11px; color: var(--dim);
  border-top: 1px solid var(--line); display: flex; justify-content: space-between;
}
</style></head>
<body>
<div id="wrap">
  <div id="head">
    <div class="icon">◧</div>
    <h1>Recent Work</h1>
    <div class="count" id="count">—</div>
    <div class="btns">
      <button class="iconbtn" id="refresh" title="Refresh now" onclick="pywebview.api.refresh()">↻</button>
      <button class="iconbtn" title="Close" onclick="pywebview.api.close()"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
    </div>
  </div>

  <div id="searchwrap">
    <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="search" placeholder="Search files and folders…" autocomplete="off" spellcheck="false">
  </div>

  <div id="list"></div>

  <div class="footer">
    <span id="root"></span>
    <span id="status">Loading…</span>
  </div>
</div>
<script>
const $ = (id) => document.getElementById(id);
const CIRC = '';

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

const ICONS = {
  code:    'M9 18l-5-6 5-6 M15 6l5 6-5 6',
  doc:     'M7 3h8l4 4v14H7z M15 3v4h4',
  data:    'M4 6h16v4H4z M4 12h16v4H4z M4 18h16',
  media:   'M4 5h16v14H4z M8 11l3 3 5-6',
  archive: 'M5 8h14v12H5z M5 8l2-3h10l2 3 M10 12h4',
  folder:  'M3 7h7l2 2h9v11H3z',
  file:    'M7 3h8l4 4v14H7z M15 3v4h4',
};

function icon(kind, color) {
  const path = ICONS[kind] || ICONS.file;
  return '<svg viewBox="0 0 24 24" fill="none" stroke="' + color +
         '" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
         '<path d="' + path + '"/></svg>';
}

let ALL = [];

function render() {
  const q = $('search').value.trim().toLowerCase();
  const items = q
    ? ALL.filter(it => it.name.toLowerCase().includes(q) || it.type.toLowerCase().includes(q))
    : ALL;

  const box = $('list');
  if (!items.length) {
    box.innerHTML = '<div class="empty">' +
      (ALL.length ? 'No matches.' : 'No recent files found in ~/Documents.') +
      '</div>';
    return;
  }

  box.innerHTML = items.map(it => {
    const meta = esc(it.type) +
      (it.size ? ' · ' + esc(it.size) : '') +
      ' · ' + esc(it.rel);
    return '<div class="card" data-path="' + esc(it.path) + '">' +
      '<div class="ficon">' + icon(it.kind, it.color) + '</div>' +
      '<div class="body">' +
        '<div class="name" title="' + esc(it.path) + '">' + esc(it.name) + '</div>' +
        '<div class="meta">' + meta + '</div>' +
      '</div>' +
      '<div class="right">' +
        '<div class="time">' + esc(it.rel) + '</div>' +
        '<div class="reveal" data-reveal="1">Reveal</div>' +
      '</div>' +
    '</div>';
  }).join('');
}

$('search').addEventListener('input', render);

$('list').addEventListener('click', (ev) => {
  const card = ev.target.closest('.card');
  if (!card) return;
  const path = card.dataset.path;
  if (ev.target.dataset.reveal) {
    pywebview.api.reveal(path);
  } else {
    pywebview.api.open(path);
  }
});

function setRefreshing(on) {
  const b = $('refresh');
  if (!b) return;
  b.classList.toggle('spin', on);
  b.disabled = on;
}

function update(data) {
  setRefreshing(false);
  ALL = data.items || [];
  $('count').textContent = ALL.length + ' item' + (ALL.length === 1 ? '' : 's');
  $('root').textContent = '~' + (data.root || '/Documents');
  $('status').textContent = data.status || '';
  if (data.error) {
    $('list').innerHTML = '<div class="error">' + esc(data.error) + '</div>';
    return;
  }
  render();
}
</script>
</body></html>
"""


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class Api:
    def open(self, path: str) -> None:
        if not path or not os.path.exists(path):
            return
        subprocess.Popen(["open", path])

    def reveal(self, path: str) -> None:
        if not path or not os.path.exists(path):
            return
        subprocess.Popen(["open", "-R", path])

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
def scan_loop() -> None:
    print(f"[recent] scanning {SCAN_ROOT}", flush=True)
    while not stop_event.is_set():
        refresh_event.clear()
        started = time.monotonic()

        if window is not None:
            try:
                window.evaluate_js("setRefreshing(true)")
            except Exception:
                break

        payload: Dict[str, Any] = {
            "root": "/Documents",
            "status": "Scanning…",
            "items": [],
            "error": None,
        }
        try:
            items = scan_recent(SCAN_ROOT, MAX_ITEMS)
            payload["items"] = items
            payload["status"] = (
                f"Updated {time.strftime('%H:%M')} · "
                f"next {time.strftime('%H:%M', time.localtime(time.time() + REFRESH_SECONDS))}"
            )
        except Exception as exc:
            payload["status"] = "Scan error"
            payload["error"] = f"{type(exc).__name__}: {exc}"

        if window is not None:
            try:
                window.evaluate_js(f"update({__import__('json').dumps(payload)})")
            except Exception:
                break

        elapsed = time.monotonic() - started
        refresh_event.wait(max(2.0, REFRESH_SECONDS - elapsed))


def main() -> None:
    global window
    window = webview.create_window(
        "Recent Work",
        html=PAGE,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,
        on_top=True,
        resizable=True,
        background_color="#070b18",
        js_api=Api(),
    )

    started = {"done": False}

    def on_loaded() -> None:
        if started["done"]:
            return
        started["done"] = True
        threading.Thread(target=scan_loop, daemon=True).start()

    window.events.loaded += on_loaded
    window.events.closed += lambda: stop_event.set()

    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()

