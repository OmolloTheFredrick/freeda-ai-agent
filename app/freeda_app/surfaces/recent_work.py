"""Recent Work widget for the Freeda launcher.

A glass panel (same theme as the System / Jira / News widgets) listing the
most recently modified files and folders under ~/Documents.

  * grouped by Today / Yesterday / This week / Earlier
  * filter chips (Docs, Code, Data, Media, Folders, Other) and live search
  * click a row to open it, hover for "Reveal" (shows it in Finder)
  * pure-Python scan (no Spotlight dependency), time-boxed, skips noise
    such as node_modules / .git / .venv and treats bundles (.app, .pages,
    .xcodeproj ...) as single items

Wiring (see freeda.py):
    recent_window = webview.create_window(..., html=recent_work.PAGE,
                                          js_api=recent_work.Api(), ...)
    recent_work.attach(recent_window, stop_event, _close_all)
    # in the window's `loaded` handler:
    recent_work.start()
"""
from __future__ import annotations

import heapq
import json
import os
import stat as _stat
import subprocess
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SCAN_ROOT = os.path.expanduser(os.environ.get("RECENT_ROOT", "~/Documents"))
REFRESH_SECONDS = 60
MAX_ITEMS = 60
SCAN_BUDGET_SECONDS = 4.0
MAX_VISITED = 80_000

SKIP_NAMES = {
    ".DS_Store", ".git", "node_modules", "__pycache__", ".venv", "venv",
    ".idea", ".vscode", ".cache", "Library", "DerivedData", "Pods", ".next",
    ".gradle", ".terraform", ".pytest_cache", ".mypy_cache", "Thumbs.db",
}
SKIP_PREFIXES = (".", "~$")
SKIP_SUFFIXES = (".tmp", ".swp", ".crdownload", ".part", ".pyc")

# Directories with these extensions are packages: show once, don't descend.
BUNDLE_EXTS = {
    ".app", ".pages", ".numbers", ".key", ".xcodeproj", ".xcworkspace",
    ".rtfd", ".photoslibrary", ".sparsebundle", ".playground", ".framework",
    ".bundle", ".logicx", ".band", ".imovielibrary",
}

# Opening these would execute something; reveal them in Finder instead.
RISKY_EXTS = {".command", ".tool", ".terminal", ".workflow", ".scpt", ".action"}

EXT_KIND = {}
for _kind, _exts in {
    "code": ".py .js .ts .jsx .tsx .rb .go .rs .java .c .cpp .h .swift .sh .php "
            ".html .css .scss .json .yml .yaml .toml .xml .sql .kt .dart .vue .ipynb",
    "doc": ".md .txt .pdf .doc .docx .rtf .pages .ppt .pptx .key .epub .odt",
    "data": ".csv .tsv .xls .xlsx .numbers .parquet",
    "media": ".png .jpg .jpeg .gif .webp .heic .svg .mp4 .mov .mp3 .wav .m4a",
    "archive": ".zip .tar .gz .7z .dmg .pkg",
}.items():
    for _e in _exts.split():
        EXT_KIND[_e] = _kind

FILTER_GROUPS = {"doc", "code", "data", "media", "folder"}

# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------
def _human_size(n: float) -> str:
    if n < 1024:
        return f"{int(n)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1024
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if n >= 100 else f"{n:.1f} {unit}"
    return ""


def _pretty_type(name: str, is_folder: bool, is_bundle: bool) -> str:
    if is_folder:
        return "Folder"
    ext = os.path.splitext(name)[1].lstrip(".")
    if is_bundle:
        return ext.upper() or "Package"
    return ext.upper() if ext else "File"


def scan_recent(root: str = SCAN_ROOT, limit: int = MAX_ITEMS) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Return (items, info): the `limit` most recently modified entries under `root`.

    Breadth-first so shallow, recently touched things are always seen even if
    the time budget runs out on a huge tree.
    """
    deadline = time.monotonic() + SCAN_BUDGET_SECONDS
    heap: List[Tuple[float, int, str, bool, bool, int]] = []
    queue: Deque[str] = deque([root])
    seq = 0
    visited = 0
    truncated = False

    while queue:
        if visited >= MAX_VISITED or time.monotonic() > deadline:
            truncated = True
            break
        directory = queue.popleft()
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    name = entry.name
                    if name in SKIP_NAMES or name.startswith(SKIP_PREFIXES) or name.endswith(SKIP_SUFFIXES):
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    mode = st.st_mode
                    if _stat.S_ISLNK(mode):
                        continue
                    is_dir = _stat.S_ISDIR(mode)
                    if not (is_dir or _stat.S_ISREG(mode)):
                        continue
                    visited += 1
                    bundle = is_dir and os.path.splitext(name)[1].lower() in BUNDLE_EXTS
                    folder = is_dir and not bundle
                    if folder:
                        queue.append(entry.path)
                    seq += 1
                    item = (st.st_mtime, seq, entry.path, folder, bundle, 0 if is_dir else st.st_size)
                    if len(heap) < limit:
                        heapq.heappush(heap, item)
                    elif item[0] > heap[0][0]:
                        heapq.heapreplace(heap, item)
        except OSError:
            continue

    items: List[Dict[str, Any]] = []
    for mtime, _seq, path, folder, bundle, size in sorted(heap, reverse=True):
        name = os.path.basename(path)
        if folder:
            kind = "folder"
        elif bundle:
            kind = EXT_KIND.get(os.path.splitext(name)[1].lower(), "file")
        else:
            kind = EXT_KIND.get(os.path.splitext(name)[1].lower(), "file")
        parent = os.path.relpath(os.path.dirname(path), root)
        items.append({
            "name": name,
            "path": path,
            "parent": "" if parent == "." else parent,
            "kind": kind,
            "group": kind if kind in FILTER_GROUPS else "other",
            "type": _pretty_type(name, folder, bundle),
            "size": _human_size(size) if (size and not folder) else "",
            "mtime": mtime,
        })
    return items, {"visited": visited, "truncated": truncated}


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root {
  --card: rgba(255,255,255,.045);
  --line: rgba(90, 140, 230, .22);
  --line-hi: rgba(120, 180, 255, .5);
  --text: #eaf1ff; --dim: #8ea0c4; --accent: #8ab4ff; --warn: #c8b6ff; --bad: #f87171;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12.5px; font-weight: 400;
  overflow: hidden; user-select: none; -webkit-user-select: none;
}
#wrap {
  height: 100vh; display: flex; flex-direction: column;
  background: radial-gradient(120% 90% at 20% 0%, rgba(16,26,54,.85) 0%, rgba(7,11,24,.88) 60%);
  border-radius: 18px; border: 1px solid rgba(80,130,220,.28);
  box-shadow: 0 0 24px rgba(30,90,200,.18), inset 0 0 0 1px rgba(255,255,255,.02);
  -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px); overflow: hidden;
}
#head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 16px 10px 16px; border-bottom: 1px solid var(--line);
}
#head .title { flex: 1; align-self: stretch; cursor: grab; }
#head .title:active { cursor: grabbing; }
.pywebview-drag-region * { pointer-events: none; }
#head h1 { margin: 0; font-size: 13px; font-weight: 400; letter-spacing: .02em; color: var(--text); }
#sub { margin-top: 2px; font-size: 10.5px; color: var(--dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.btns { display: flex; gap: 6px; }
.iconbtn {
  background: transparent; color: var(--dim); border: 1px solid var(--line);
  border-radius: 6px; width: 24px; height: 24px; cursor: pointer; font-size: 11px;
  display: flex; align-items: center; justify-content: center; font-family: inherit;
}
.iconbtn:hover { color: #fff; border-color: var(--line-hi); background: rgba(138,180,255,.12); }
#refresh:disabled { cursor: default; color: var(--accent); }
#ricon { display: inline-block; font-size: 13px; line-height: 1; }
#refresh.spin #ricon { animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

#searchwrap {
  display: flex; align-items: center; gap: 8px;
  margin: 10px 12px 8px 12px; padding: 6px 10px;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  transition: border-color .15s;
}
#searchwrap:focus-within { border-color: var(--line-hi); }
#searchwrap svg { flex: none; width: 13px; height: 13px; stroke: var(--dim); fill: none; stroke-width: 2; }
#search {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: var(--text); font-size: 12px; font-family: inherit;
  user-select: text; -webkit-user-select: text;
}
#search::placeholder { color: var(--dim); }
#clear { display: none; background: transparent; border: none; color: var(--dim); cursor: pointer; font-size: 10px; padding: 0 2px; }
#clear:hover { color: #fff; }
#chips {
  display: flex; gap: 4px; padding: 0 12px 8px 12px;
  border-bottom: 1px solid var(--line); overflow-x: auto; white-space: nowrap;
}
#chips::-webkit-scrollbar { display: none; }
.chip {
  flex: none; background: transparent; border: 1px solid var(--line);
  color: var(--dim); font-family: inherit; font-size: 10.5px;
  padding: 3px 9px; border-radius: 999px; cursor: pointer; transition: all .15s;
}
.chip:hover { color: var(--text); border-color: var(--line-hi); }
.chip.on { color: var(--text); background: rgba(138,180,255,.1); border-color: rgba(138,180,255,.4); }

#scroll { flex: 1; overflow-y: auto; overflow-x: hidden; padding: 8px 12px 12px 12px; }
#scroll::-webkit-scrollbar { width: 5px; }
#scroll::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }
.divider {
  font-size: 9.5px; letter-spacing: .12em; color: var(--dim);
  text-transform: uppercase; margin: 10px 2px 6px 2px;
}
.divider:first-child { margin-top: 0; }
.item {
  display: flex; align-items: center; gap: 10px;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 8px 10px; margin-bottom: 6px; cursor: pointer; transition: border-color .15s;
}
.item:hover { border-color: var(--line-hi); }
.ficon {
  flex: none; width: 30px; height: 30px; border-radius: 8px;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.06);
}
.ficon svg { width: 16px; height: 16px; }
.body { flex: 1; min-width: 0; }
.name { font-size: 12.5px; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.meta { margin-top: 2px; font-size: 10.5px; color: var(--dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.right { flex: none; min-width: 54px; text-align: right; }
.time { font-size: 10.5px; color: var(--dim); }
.reveal {
  display: none; font-size: 10px; color: var(--accent); letter-spacing: .02em;
  padding: 1px 8px; border-radius: 999px; background: rgba(138,180,255,.1);
  border: 1px solid rgba(138,180,255,.3);
}
.reveal:hover { background: rgba(138,180,255,.22); color: #fff; }
.item:hover .time { display: none; }
.item:hover .reveal { display: inline-block; }
.empty { text-align: center; color: var(--dim); padding: 34px 20px; font-size: 12px; line-height: 1.5; }
.error {
  background: rgba(248,113,113,.1); border: 1px solid rgba(248,113,113,.3);
  border-radius: 10px; padding: 12px; color: #fca5a5; font-size: 11px;
  line-height: 1.5; word-break: break-word;
}
</style></head>
<body>
<div id="wrap">
  <div id="head">
    <div class="title pywebview-drag-region">
      <h1>Recent Work</h1>
      <div id="sub">starting&hellip;</div>
    </div>
    <div class="btns">
      <button id="refresh" class="iconbtn" onclick="setRefreshing(true); pywebview.api.refresh()" title="Rescan now"><span id="ricon">&#8635;</span></button>
      <button class="iconbtn" onclick="pywebview.api.close_all()" title="Close">&#10005;</button>
    </div>
  </div>
  <div id="searchwrap">
    <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="search" placeholder="Search files and folders&hellip;" autocomplete="off" spellcheck="false">
    <button id="clear" title="Clear">&#10005;</button>
  </div>
  <div id="chips"></div>
  <div id="scroll"><div class="empty">Scanning&hellip;</div></div>
</div>
<script>
const $ = (id) => document.getElementById(id);
const COLORS = { code: '#8ab4ff', doc: '#c8b6ff', data: '#7fd1c9', media: '#e9a8f0',
                 archive: '#d6c28a', folder: '#5b9dff', file: '#8ea0c4' };
const ICONS = {
  code:    'M9 18l-5-6 5-6 M15 6l5 6-5 6',
  doc:     'M7 3h8l4 4v14H7z M15 3v4h4',
  data:    'M4 6h16v4H4z M4 12h16v4H4z M4 18h16',
  media:   'M4 5h16v14H4z M8 11l3 3 5-6',
  archive: 'M5 8h14v12H5z M5 8l2-3h10l2 3 M10 12h4',
  folder:  'M3 7h7l2 2h9v11H3z',
  file:    'M7 3h8l4 4v14H7z M15 3v4h4',
};
const CHIPS = [['all','All'],['doc','Docs'],['code','Code'],['data','Data'],['media','Media'],['folder','Folders'],['other','Other']];
let ALL = [], FILTER = 'all', ROOT = '', ROOT_NAME = '', ERROR = null;

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function icon(kind) {
  const c = COLORS[kind] || COLORS.file;
  return '<svg viewBox="0 0 24 24" fill="none" stroke="' + c + '" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' + (ICONS[kind] || ICONS.file) + '"/></svg>';
}
function relTime(ts) {
  const d = Math.max(0, Date.now() / 1000 - ts);
  if (d < 60) return 'just now';
  if (d < 3600) return Math.floor(d / 60) + 'm ago';
  if (d < 86400) return Math.floor(d / 3600) + 'h ago';
  if (d < 86400 * 2) return 'yesterday';
  if (d < 86400 * 7) return Math.floor(d / 86400) + 'd ago';
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
function groupOf(ts) {
  const n = new Date();
  const today = new Date(n.getFullYear(), n.getMonth(), n.getDate()).getTime() / 1000;
  if (ts >= today) return 'Today';
  if (ts >= today - 86400) return 'Yesterday';
  if (ts >= today - 6 * 86400) return 'This week';
  return 'Earlier';
}
function setRefreshing(on) {
  const b = $('refresh');
  b.disabled = on;
  b.classList.toggle('spin', on);
}
function visible() {
  const q = $('search').value.trim().toLowerCase();
  return ALL.filter(it =>
    (FILTER === 'all' || it.group === FILTER) &&
    (!q || it.name.toLowerCase().includes(q) || it.type.toLowerCase().includes(q) ||
           (it.parent || '').toLowerCase().includes(q)));
}
function renderChips() {
  const counts = {};
  ALL.forEach(it => { counts[it.group] = (counts[it.group] || 0) + 1; });
  if (FILTER !== 'all' && !counts[FILTER]) FILTER = 'all';
  $('chips').innerHTML = CHIPS.filter(c => c[0] === 'all' || counts[c[0]]).map(c =>
    '<button class="chip' + (c[0] === FILTER ? ' on' : '') + '" data-f="' + c[0] + '">' + c[1] +
    (c[0] === 'all' ? '' : ' &middot; ' + counts[c[0]]) + '</button>').join('');
}
function render() {
  const box = $('scroll');
  const top = box.scrollTop;
  if (ERROR) { box.innerHTML = '<div class="error">' + esc(ERROR) + '</div>'; return; }
  const items = visible();
  if (!items.length) {
    box.innerHTML = '<div class="empty">' +
      (ALL.length ? 'No matches.' : 'No recent files found in ' + esc(ROOT) + '.') + '</div>';
    return;
  }
  let last = null;
  const out = [];
  items.forEach(it => {
    const g = groupOf(it.mtime);
    if (g !== last) { last = g; out.push('<div class="divider">' + g + '</div>'); }
    const meta = [it.type, it.size, it.parent || ROOT_NAME].filter(Boolean).join(' \u00b7 ');
    out.push(
      '<div class="item" data-path="' + esc(it.path) + '" title="' + esc(it.path) + '">' +
        '<div class="ficon">' + icon(it.kind) + '</div>' +
        '<div class="body"><div class="name">' + esc(it.name) + '</div>' +
        '<div class="meta">' + esc(meta) + '</div></div>' +
        '<div class="right"><div class="time">' + esc(relTime(it.mtime)) + '</div>' +
        '<div class="reveal">Reveal</div></div>' +
      '</div>');
  });
  box.innerHTML = out.join('');
  box.scrollTop = top;
}
function update(d) {
  setRefreshing(false);
  ALL = d.items || [];
  ROOT = d.root || ''; ROOT_NAME = d.root_name || '';
  ERROR = d.error || null;
  $('sub').textContent = d.status || '';
  renderChips();
  render();
}

$('search').addEventListener('input', () => {
  $('clear').style.display = $('search').value ? 'block' : 'none';
  render();
});
$('clear').addEventListener('click', () => { $('search').value = ''; $('clear').style.display = 'none'; render(); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if ($('search').value) { $('search').value = ''; $('clear').style.display = 'none'; render(); }
    else $('search').blur();
  }
});
$('chips').addEventListener('click', (ev) => {
  const b = ev.target.closest('.chip');
  if (!b) return;
  FILTER = b.dataset.f;
  renderChips();
  render();
});
$('scroll').addEventListener('click', (ev) => {
  const card = ev.target.closest('.item');
  if (!card || !window.pywebview) return;
  if (ev.target.closest('.reveal')) pywebview.api.reveal(card.dataset.path);
  else pywebview.api.open(card.dataset.path);
});
setInterval(render, 30000);  // keep "2h ago" labels fresh between scans
</script>
</body></html>
"""

# ---------------------------------------------------------------------------
# Window plumbing
# ---------------------------------------------------------------------------
window: Any = None
stop_event: threading.Event = threading.Event()
refresh_event = threading.Event()
_on_close: Optional[Callable[[], None]] = None
_started = False
_start_lock = threading.Lock()


def _safe_path(path: Any) -> Optional[str]:
    """Resolve `path` only if it exists and lives inside SCAN_ROOT."""
    if not isinstance(path, str) or not path:
        return None
    real = os.path.realpath(path)
    root = os.path.realpath(SCAN_ROOT)
    if real != root and not real.startswith(root + os.sep):
        return None
    return real if os.path.exists(real) else None


class Api:
    """JS bridge. Stateless on purpose: pywebview introspects public attributes."""

    def open(self, path: str) -> None:
        real = _safe_path(path)
        if not real:
            return
        if os.path.splitext(real)[1].lower() in RISKY_EXTS:
            subprocess.Popen(["open", "-R", real])
        else:
            subprocess.Popen(["open", real])

    def reveal(self, path: str) -> None:
        real = _safe_path(path)
        if real:
            subprocess.Popen(["open", "-R", real])

    def refresh(self) -> None:
        refresh_event.set()

    def close_all(self) -> None:
        if _on_close is not None:
            _on_close()


def attach(win: Any, stop: threading.Event, on_close: Callable[[], None]) -> None:
    """Bind the pywebview window, the launcher's stop event and its close handler."""
    global window, stop_event, _on_close
    window, stop_event, _on_close = win, stop, on_close


def _root_label() -> str:
    home = os.path.expanduser("~")
    return "~" + SCAN_ROOT[len(home):] if SCAN_ROOT.startswith(home) else SCAN_ROOT


def _scan_loop() -> None:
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
            "root": _root_label(),
            "root_name": os.path.basename(SCAN_ROOT.rstrip("/")) or SCAN_ROOT,
            "items": [], "status": "", "error": None,
        }
        try:
            items, info = scan_recent()
            payload["items"] = items
            note = " \u00b7 partial scan" if info["truncated"] else ""
            payload["status"] = (
                f"{payload['root']} \u00b7 {len(items)} items \u00b7 updated {time.strftime('%H:%M')}{note}"
            )
        except Exception as exc:  # noqa: BLE001
            payload["status"] = "Scan error"
            payload["error"] = f"{type(exc).__name__}: {exc}"

        if window is not None:
            try:
                window.evaluate_js(f"update({json.dumps(payload)})")
            except Exception:
                break
        elapsed = time.monotonic() - started
        refresh_event.wait(max(2.0, REFRESH_SECONDS - elapsed))


def start() -> None:
    """Start the background scanner (safe to call from every `loaded` event)."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_scan_loop, daemon=True).start()
