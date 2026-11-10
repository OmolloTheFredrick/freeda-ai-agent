"""Standalone Freeda radio player (pywebview).

A compact glass mini bar that streams a Nairobi FM station. It opens in **mini
mode** (station name, prev / play / next / close, and a live synth-wave) and
expands into a window that lists the **saved stations**, so you can pick one.

The stations come from ``freeda-tv/radio_local.py`` (``STREAMS`` and
``STATION_LABELS``) - there is still only one place to add a station. Playback
is a plain ``<audio>`` element pointed at the station's stream URL, so no
``ffplay``/ffmpeg is needed and it starts through the same WebKit mini player
as music.

Run it directly::

    python radio_player.py            # mini bar on the default station
    python radio_player.py kiss       # mini bar on Kiss 100
    python radio_player.py --full     # open the expanded station list

It needs neither the inference backend nor any model. On macOS it renames the
process and sets a Dock icon (``radio-icon.png``) so it is identifiable at a
glance instead of showing the generic Python entry.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import webview

from media_core import _page

RADIO_SIZE = (410, 640)
RADIO_MINI = (560, 108)


# ---------------------------------------------------------------------------
# Station table (loaded from freeda-tv/radio_local.py)
# ---------------------------------------------------------------------------
def _table_path() -> Optional[Path]:
    here = Path(__file__).resolve().parent
    candidates: List[Path] = []
    env_path = os.environ.get("FREEDA_RADIO_SCRIPT")
    if env_path:
        candidates.append(Path(env_path))
    candidates += [
        here / "freeda-tv" / "radio_local.py",
        here / "radio_local.py",
        Path.cwd() / "freeda-tv" / "radio_local.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _load_table() -> Dict[str, Any]:
    path = _table_path()
    if path is None:
        return {}
    spec = importlib.util.spec_from_file_location("freeda_radio_local", path)
    if spec is None or spec.loader is None:
        return {}
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        "streams": dict(getattr(module, "STREAMS", {})),
        "labels": dict(getattr(module, "STATION_LABELS", {})),
        "default": getattr(module, "DEFAULT_STATION", "kiss"),
    }


def _station_payload(table: Dict[str, Any]) -> List[Dict[str, str]]:
    streams: Dict[str, str] = table.get("streams", {})
    labels: Dict[str, str] = table.get("labels", {})
    payload: List[Dict[str, str]] = []
    for key, url in streams.items():
        label = labels.get(key) or key.title()
        name = label.split(" (")[0].strip() or key.title()
        payload.append({"key": key, "name": name, "label": label, "url": url})
    return payload


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
RADIO_CSS = r"""
#card{margin:0 14px;padding:14px;display:flex;gap:14px;align-items:center;border:1px solid var(--line);
border-radius:16px;background:var(--card);flex:none}
#art{width:104px;height:104px;border-radius:14px;flex:none;border:1px solid var(--line-hi);display:grid;place-items:center;
color:#c3d6ff;background:radial-gradient(circle at 30% 20%,#2a3f88,#101a3c 72%)}
#art .ri{width:46px;height:46px;stroke-width:1.4}
#meta{flex:1;min-width:0;display:flex;flex-direction:column}
#tt{font-size:17px;line-height:1.25;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#ar{margin-top:3px;font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#badge{margin-top:9px;display:inline-flex;align-items:center;gap:6px;font-size:10.5px;letter-spacing:.16em;color:#8ab4ff}
#badge .dot{width:7px;height:7px;border-radius:50%;background:#ff5a5a;box-shadow:0 0 8px #ff5a5a;animation:live 1.5s ease-in-out infinite}
#badge.paused{color:var(--dim)}
#badge.paused .dot{background:#5f6d8c;box-shadow:none;animation:none}
@keyframes live{50%{opacity:.3}}
#st{font-size:10.5px;color:var(--dim);min-height:13px;margin-top:6px}
#st.err{color:#fca5a5}
#ctrls{display:flex;justify-content:center;align-items:center;gap:30px;padding:16px 0 8px;flex:none}
#pp{width:62px;height:62px;border-radius:50%;border:2px solid #7d6bff;color:var(--text);cursor:pointer;
background:rgba(40,36,110,.38);box-shadow:0 0 16px rgba(125,107,255,.55),inset 0 0 12px rgba(125,107,255,.25);
display:grid;place-items:center;padding:0;transition:transform .12s}
#pp:active{transform:scale(.95)}
#pp svg{width:27px;height:27px}
#volrow{display:flex;align-items:center;gap:12px;padding:2px 18px 10px;flex:none}
#vpct{width:34px;text-align:right;font-size:12px;color:var(--dim);font-variant-numeric:tabular-nums}
#lhead{display:flex;justify-content:space-between;align-items:center;padding:11px 18px 8px;border-top:1px solid var(--line);
font-size:14px;flex:none}
#lhead .r{color:var(--dim);font-size:12px}
#list{flex:1;overflow-y:auto;padding:0 10px 12px;min-height:0}
.stn{display:grid;grid-template-columns:28px 1fr auto;gap:10px;align-items:center;padding:11px 10px;
border-bottom:1px solid rgba(90,140,230,.12);cursor:pointer;border-radius:8px}
.stn:hover{background:rgba(138,180,255,.07)}
.stn.act{background:rgba(70,110,230,.24);border:1px solid var(--line-hi)}
.stn .ix{text-align:center;color:var(--dim);font-size:12px}
.stn .tm{min-width:0}
.stn .t1{font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stn .t2{font-size:11px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px}
.stn .d{font-size:10px;letter-spacing:.12em;color:var(--dim)}
.stn.act .d{color:#ff8a8a}
.eq{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
.eq i{display:block;width:3px;background:#8ab4ff;border-radius:1px;height:4px}
.eq.on i{animation:eq 0.9s ease-in-out infinite}
.eq.on i:nth-child(2){animation-delay:.2s}.eq.on i:nth-child(3){animation-delay:.4s}
@keyframes eq{0%,100%{height:3px}50%{height:14px}}
.empty{text-align:center;color:var(--dim);padding:34px 20px;line-height:1.6}
#mart{display:grid;place-items:center;color:#c3d6ff}
#mart .ri{width:32px;height:32px}
"""

RADIO_BODY = r"""
<div id="wrap">
  <div id="head">
    <div class="drag pywebview-drag-region"><div class="hicon" data-i="radio"></div><span class="ttl">Freeda Radio</span></div>
    <div class="grow pywebview-drag-region"></div>
    <div class="btns">
      <button class="cbtn" id="minimode" title="Mini player" data-i="pip"></button>
      <button class="cbtn" id="minbtn" title="Minimise" data-i="min"></button>
      <button class="cbtn" id="closebtn" title="Close" data-i="close"></button>
    </div>
  </div>
  <div id="card">
    <div id="art"><span class="ri" data-i="radio"></span></div>
    <div id="meta">
      <div id="tt">Not playing</div>
      <div id="ar" class="dim">Pick a station below</div>
      <div id="badge"><span class="dot"></span>LIVE</div>
      <div id="st"></div>
    </div>
  </div>
  <div id="ctrls">
    <button class="ibtn" id="prev" title="Previous station (P / &#8592;)" data-i="prev"></button>
    <button id="pp" title="Play / pause (Space)"></button>
    <button class="ibtn" id="nxt" title="Next station (N / &#8594;)" data-i="next"></button>
  </div>
  <div id="volrow"><button class="ibtn" id="mutebtn" title="Mute"></button>
    <input type="range" id="vol" min="0" max="100" value="80"><span id="vpct">80%</span></div>
  <div id="lhead"><span id="ltitle">Saved stations</span><span class="r" id="lcount">0 stations</span></div>
  <div id="list"></div>
  <div id="toast"></div>
  <audio id="a" preload="none"></audio>
</div>
<div id="mini">
  <div class="mart" id="mart" title="Show stations"><span class="ri" data-i="radio"></span></div>
  <div class="mmid">
    <div class="mdrag pywebview-drag-region"><div class="mtt" id="mtt">Radio</div><div class="mar" id="mar">Choose a station</div></div>
    <div class="mrow"><span class="mtm" id="mstatus">LIVE</span><canvas id="wave"></canvas></div>
  </div>
  <div class="mctl">
    <button class="ibtn" id="mprev" title="Previous station" data-i="prev"></button>
    <button class="mpp" id="mpp" title="Play / pause"></button>
    <button class="ibtn" id="mnext" title="Next station" data-i="next"></button>
    <button class="mx" id="mx" title="Close" data-i="close"></button>
  </div>
</div>
"""

RADIO_JS = r"""
ICONS.radio = P_('<rect x="2.5" y="8" width="19" height="13" rx="2.6"/><circle cx="8" cy="14.6" r="3.1"/>' +
  '<path d="M14.4 12.4h4.4M14.4 16.4h4.4"/><path d="M7.4 8 16.4 4.2"/>');

const DATA = __RADIO__;
const STATIONS = DATA.stations || [];
let idx = Math.max(0, Math.min(DATA.index || 0, STATIONS.length - 1));
const a = $('a');
let S = {volume: 0.8, muted: false};
let isMini = false, inited = false, duck = 1, retried = 0;

const cur = () => STATIONS[idx] || null;
const playing = () => !!a.src && !a.paused && !a.ended;

// ---- synth-wave (simulated on purpose: the stream is cross-origin, so tapping it with Web Audio would mute it)
const wv = {lvl: [], phase: 0, last: 0, on: false, bpm: 110, seed: 1};
function seedTrack(s) {
  let h = 2166136261; const str = (s && (s.url || s.name)) || '';
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  h = h >>> 0; wv.seed = (h % 1000) / 10; wv.bpm = 96 + (h % 40);
}
function waveKick() { if (!isMini || wv.on) return; wv.on = true; wv.last = performance.now(); requestAnimationFrame(waveFrame); }
function waveFrame(now) {
  const c = $('wave');
  if (!c || !isMini || !c.clientWidth) { wv.on = false; return; }
  const dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const dt = Math.min(0.05, (now - wv.last) / 1000); wv.last = now;
  const active = playing();
  const vol = S.muted ? 0.12 : 0.45 + 0.55 * Math.min(1, S.volume);
  wv.phase += dt * wv.bpm / 60;
  const beat = Math.pow(1 - (wv.phase % 1), 3), off = Math.pow(1 - ((wv.phase * 2 + 0.5) % 1), 4);
  const t = now / 1000, step = 4, n = Math.max(8, Math.floor(W / step)), mid = (n - 1) / 2;
  if (wv.lvl.length !== n) wv.lvl = new Array(n).fill(0);
  const ctx = c.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  const g = ctx.createLinearGradient(0, 0, W, 0);
  g.addColorStop(0, '#5b9dff'); g.addColorStop(0.5, '#b57bff'); g.addColorStop(1, '#5b9dff');
  ctx.strokeStyle = g; ctx.lineCap = 'round'; ctx.lineWidth = 2; ctx.shadowColor = 'rgba(150,110,255,.95)'; ctx.shadowBlur = 8;
  const x0 = (W - n * step) / 2 + step / 2; let peak = 0;
  for (let i = 0; i < n; i++) {
    const u = Math.abs(i - mid) / mid, env = Math.exp(-2.2 * Math.pow(u, 1.5));
    const a1 = 0.5 + 0.5 * Math.sin(t * (2.3 + i * 0.31) + i * 1.7 + wv.seed);
    const a2 = 0.5 + 0.5 * Math.sin(t * (4.1 + i * 0.17) + i * 0.9 + wv.seed * 2);
    const energy = 0.5 * a1 * a2 + 0.3 * beat * (1 - 0.6 * u) + 0.2 * off * (0.4 + 0.6 * u);
    const target = active ? vol * env * (0.16 + 0.84 * Math.min(1, energy * 1.6)) : 0;
    wv.lvl[i] += (target - wv.lvl[i]) * (target > wv.lvl[i] ? 0.45 : 0.14);
    peak = Math.max(peak, wv.lvl[i]);
    const hh = 2 + wv.lvl[i] * (H - 4), x = x0 + i * step;
    ctx.globalAlpha = 0.35 + 0.65 * Math.min(1, wv.lvl[i] * 2.2);
    ctx.beginPath(); ctx.moveTo(x, H / 2 - hh / 2); ctx.lineTo(x, H / 2 + hh / 2); ctx.stroke();
  }
  ctx.globalAlpha = 1;
  if (active || peak > 0.02) requestAnimationFrame(waveFrame); else wv.on = false;
}

function setStatus(msg, err) {
  const s = $('st'); s.textContent = msg || ''; s.className = err ? 'err' : '';
  if (err && msg && isMini) $('mar').textContent = msg;   // the status line lives in the expanded panel
}

function applyVolume() {
  a.volume = Math.max(0, Math.min(1, S.volume * duck));
  a.muted = !!S.muted;
  const p = Math.round(S.volume * 100);
  $('vol').value = p; fillRange($('vol'), S.muted ? 0 : p);
  $('vpct').textContent = String(p).padStart(2, '0') + '%';
  setIcon('mutebtn', (S.muted || p === 0) ? 'mute' : 'vol');
}

function renderTransport() {
  setIcon('pp', playing() ? 'pause' : 'play'); setIcon('mpp', playing() ? 'pause' : 'play');
  $('badge').classList.toggle('paused', !playing());
  const eq = document.querySelector('.stn.act .eq'); if (eq) eq.classList.toggle('on', playing());
  const s = cur();
  $('mar').textContent = s ? (playing() ? 'LIVE' : 'Paused') : 'Choose a station';
  $('mstatus').textContent = s ? (playing() ? 'LIVE' : 'Paused') : 'LIVE';
  waveKick();
}

function row(s, i) {
  const act = i === idx;
  const ix = act ? '<span class="eq' + (playing() ? ' on' : '') + '"><i></i><i></i><i></i></span>' : (i + 1);
  return '<div class="stn' + (act ? ' act' : '') + '" data-i="' + i + '"><div class="ix">' + ix + '</div>' +
    '<div class="tm"><div class="t1">' + esc(s.name) + '</div><div class="t2">' + esc(s.label) + '</div></div>' +
    '<div class="d">' + (act ? 'LIVE' : '') + '</div></div>';
}

function renderList() {
  $('lcount').textContent = STATIONS.length + (STATIONS.length === 1 ? ' station' : ' stations');
  $('list').innerHTML = STATIONS.length ? STATIONS.map((s, i) => row(s, i)).join('')
    : '<div class="empty">No stations saved.</div>';
  const act = $('list').querySelector('.stn.act'); if (act && act.scrollIntoView) act.scrollIntoView({block: 'nearest'});
}

function show() {
  const s = cur();
  $('tt').textContent = s ? s.name : 'Not playing';
  $('ar').textContent = s ? s.label : 'Pick a station below';
  $('mtt').textContent = s ? s.name : 'Radio';
  seedTrack(s);
  renderTransport(); renderList();
  mediaMeta(s);
}

function tune(i, autoplay) {
  if (!STATIONS.length) return;
  idx = ((i % STATIONS.length) + STATIONS.length) % STATIONS.length;
  const s = cur();
  retried = 0; setStatus('Tuning...');
  a.src = s.url; a.load(); applyVolume();
  show();
  if (autoplay === false) return;
  a.play().then(() => setStatus('')).catch((err) => {
    if (err && err.name === 'NotAllowedError') setStatus('Press play to start');
    else setStatus('⚠ ' + ((err && err.message) || err), true);
  });
}
function next() { tune(idx + 1); toast(cur() ? cur().name : 'Next station'); }
function prev() { tune(idx - 1); toast(cur() ? cur().name : 'Previous station'); }
function toggle() { if (!a.src) { tune(idx); return; } if (a.paused) a.play().catch(() => {}); else a.pause(); }

// ---- interactions
$('list').addEventListener('click', (ev) => { const t = ev.target.closest('.stn'); if (t) tune(+t.dataset.i); });
$('pp').addEventListener('click', toggle);
$('nxt').addEventListener('click', next);
$('prev').addEventListener('click', prev);
$('mpp').addEventListener('click', toggle);
$('mnext').addEventListener('click', next);
$('mprev').addEventListener('click', prev);
$('mx').addEventListener('click', () => api().close());
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());
$('minimode').addEventListener('click', () => setMini(true));
$('mart').addEventListener('click', () => setMini(false));
$('vol').addEventListener('input', (e) => { S.volume = e.target.value / 100; S.muted = false; applyVolume(); });
$('mutebtn').addEventListener('click', () => { S.muted = !S.muted; applyVolume(); });
$('mini').addEventListener('wheel', (e) => {
  e.preventDefault(); S.volume = Math.max(0, Math.min(1, S.volume + (e.deltaY < 0 ? 0.03 : -0.03))); S.muted = false; applyVolume();
}, {passive: false});

document.addEventListener('keydown', (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const t = e.target;
  if (t && t.tagName === 'INPUT') return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); toggle(); }
  else if (k === 'ArrowRight' || k === 'n' || k === 'N') next();
  else if (k === 'ArrowLeft' || k === 'p' || k === 'P') prev();
  else if (k === 'ArrowUp') { e.preventDefault(); S.volume = Math.min(1, S.volume + .05); S.muted = false; applyVolume(); }
  else if (k === 'ArrowDown') { e.preventDefault(); S.volume = Math.max(0, S.volume - .05); S.muted = false; applyVolume(); }
});

// ---- audio events
a.addEventListener('play', () => { renderTransport(); try { api().notify_playing(true); } catch (e) {} });
a.addEventListener('playing', () => { retried = 0; setStatus(''); renderTransport(); try { api().notify_playing(true); } catch (e) {} });
a.addEventListener('pause', () => { renderTransport(); try { api().notify_playing(false); } catch (e) {} });
a.addEventListener('waiting', () => { if (playing()) setStatus('Buffering...'); });
a.addEventListener('error', () => {
  if (!a.getAttribute('src')) return;
  if (retried < 3) {
    retried++; const at = idx; setStatus('Reconnecting...');
    setTimeout(() => { if (idx === at) tune(at); }, 1200);
  } else setStatus('⚠ Could not play this station', true);
});

// ---- mini mode
async function setMini(on) {
  on = !!on; if (on === isMini) return;
  if (on) {
    isMini = true; document.body.classList.add('mini');
    try { await api().set_mini(true); } catch (e) {}
    waveKick();
  } else {
    try { await api().set_mini(false); } catch (e) {}
    isMini = false; document.body.classList.remove('mini');
    renderList(); applyVolume();
  }
  renderTransport();
}
window.setMini = setMini; window.toggleMini = () => setMini(!isMini);
window.remoteControl = (cmd) => {
  if (cmd === 'pause') a.pause();
  else if (cmd === 'play') { if (a.paused) a.play().catch(() => {}); }
  else if (cmd === 'next') next();
  else if (cmd === 'prev') prev();
};

function mediaMeta(s) {
  try {
    if (!('mediaSession' in navigator) || !s) return;
    navigator.mediaSession.metadata = new MediaMetadata({title: s.name, artist: 'Freeda Radio', album: s.label});
    const ms = navigator.mediaSession;
    ms.setActionHandler('play', () => a.play());
    ms.setActionHandler('pause', () => a.pause());
    ms.setActionHandler('nexttrack', next);
    ms.setActionHandler('previoustrack', prev);
  } catch (e) {}
}

async function init() {
  if (inited) return; inited = true;
  bindIcons();
  isMini = document.body.classList.contains('mini');  // the page is injected already in mini
  applyVolume();
  if (!STATIONS.length) { setStatus('No stations saved', true); return; }
  show();
  tune(idx);
}
window.addEventListener('pywebviewready', init);
if (window.pywebview && window.pywebview.api) init();
"""

RADIO_PAGE = _page("Freeda Radio", RADIO_CSS, RADIO_BODY, RADIO_JS)


# ---------------------------------------------------------------------------
# Window / bridge
# ---------------------------------------------------------------------------
class RadioApi:
    """The JS bridge: enough to resize, minimise, close and mirror play state."""

    def __init__(self) -> None:
        self.win: Optional[webview.Window] = None
        self.mini = True
        self._full: Optional[tuple] = None
        self.playing = False

    @staticmethod
    def _area() -> tuple:
        try:
            s = webview.screens[0]
            return 0, 38, int(s.width), int(s.height) - 110
        except Exception:  # noqa: BLE001
            return 0, 38, 1512, 870

    def _mini_geometry(self) -> tuple:
        ux, uy, uw, uh = self._area()
        w, h = RADIO_MINI
        w = min(w, uw - 20)
        return ux + (uw - w) // 2, uy + int(uh * 0.10), w, h

    def _full_geometry(self) -> tuple:
        ux, uy, uw, uh = self._area()
        w, h = RADIO_SIZE
        w, h = min(w, uw - 20), min(h, uh - 20)
        return ux + (uw - w) // 2, uy + max(10, (uh - h) // 2), w, h

    def set_mini(self, on: bool) -> bool:
        if self.win is None:
            return False
        try:
            if on:
                if self._full is None:
                    self._full = (self.win.x, self.win.y, self.win.width, self.win.height)
                x, y, w, h = self._mini_geometry()
            else:
                x, y, w, h = self._full or self._full_geometry()
                self._full = None
            self.win.resize(w, h)
            self.win.move(x, y)
        except Exception:  # noqa: BLE001
            return False
        self.mini = bool(on)
        return True

    def minimize(self) -> None:
        if self.win is not None:
            try:
                self.win.minimize()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:  # noqa: BLE001
                pass

    def notify_playing(self, on: bool = True) -> None:
        self.playing = bool(on)

    def open_external(self, url: str) -> None:
        import webbrowser
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            webbrowser.open(url)


# ---------------------------------------------------------------------------
# macOS Dock identity
# ---------------------------------------------------------------------------
# The player runs as a plain ``python`` script, so it inherits the shared
# Homebrew ``Python.app``: the Dock shows the Python rocket labelled "Python".
# Renaming the bundle in memory is not enough - the Dock labels a process from
# its *on-disk* bundle - so on macOS we copy the hosting Python.app into a real
# "Freeda Radio.app" and ``exec`` into it. That also gives the tile our name and
# icon before the window even opens.
APP_NAME = "Freeda Radio"
_BUNDLE_ID = "ai.freeda.radio"
_ICON_NAMES = ("radio-icon.png", "freeda-avatar.png")


def _app_support_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Freeda"


def _freeda_app_path() -> Path:
    return _app_support_dir() / f"{APP_NAME}.app"


def _host_python_app() -> Optional[Path]:
    """The ``Python.app`` bundle hosting this interpreter, if there is one."""
    try:
        from Foundation import NSBundle
        path = Path(NSBundle.mainBundle().bundlePath())
    except Exception:  # noqa: BLE001 - PyObjC ships with pywebview on macOS
        return None
    if path.suffix == ".app" and (path / "Contents" / "MacOS").is_dir():
        return path
    return None


def _bundle_executable(app: Path) -> Optional[Path]:
    """The executable declared by an app bundle's ``Info.plist``."""
    import plistlib

    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, ValueError):
        return None
    exe = app / "Contents" / "MacOS" / (info.get("CFBundleExecutable") or "Python")
    return exe if exe.is_file() else None


def _make_icns(icon: Path, dest: Path) -> bool:
    """Bake a PNG into ``dest`` (.icns) with ``iconutil``; best effort."""
    import subprocess
    import tempfile

    try:
        from PIL import Image
    except Exception:  # noqa: BLE001 - only needed to bake the bundle icon
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "icon.iconset"
            iconset.mkdir()
            with Image.open(icon) as source:
                source = source.convert("RGBA")
                for size in (16, 32, 128, 256, 512):
                    source.resize((size, size)).save(iconset / f"icon_{size}x{size}.png")
                    source.resize((size * 2, size * 2)).save(
                        iconset / f"icon_{size}x{size}@2x.png"
                    )
            done = subprocess.run(
                ["iconutil", "-c", "icns", str(iconset), "-o", str(dest)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            return done.returncode == 0 and dest.is_file()
    except Exception:  # noqa: BLE001 - a missing icon must never break playback
        return False


def _build_app_bundle(src: Path, target: Path) -> None:
    """Copy ``src`` (the hosting Python.app) to ``target`` and rebrand it."""
    import plistlib
    import shutil

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp, symlinks=True)

    info_path = tmp / "Contents" / "Info.plist"
    info = plistlib.loads(info_path.read_bytes())
    info["CFBundleName"] = APP_NAME
    info["CFBundleDisplayName"] = APP_NAME
    info["CFBundleIdentifier"] = _BUNDLE_ID
    info.setdefault("CFBundleExecutable", "Python")

    icon = _icon_path()
    if icon is not None:
        resources = tmp / "Contents" / "Resources"
        resources.mkdir(parents=True, exist_ok=True)
        if _make_icns(icon, resources / "radio.icns"):
            info["CFBundleIconFile"] = "radio.icns"

    info_path.write_bytes(plistlib.dumps(info))
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)


def _ensure_macos_app() -> None:
    """Re-exec inside a real "Freeda Radio.app" so the Dock shows our name.

    macOS labels a process by its on-disk bundle, and a plain script inherits
    the shared Homebrew ``Python.app`` ("Python"). Copy that bundle under a
    Freeda name and ``exec`` into it; ``exec`` keeps the PID and process group,
    so the CLI's running-process tracking is unaffected.
    """
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle
        current = Path(NSBundle.mainBundle().bundlePath())
    except Exception:  # noqa: BLE001
        return
    target = _freeda_app_path()
    try:
        if current.resolve() == target.resolve():
            return  # already running as the Freeda app
    except Exception:  # noqa: BLE001
        pass

    src = _host_python_app()
    if src is None:
        return

    marker = _app_support_dir() / ".radio-app-source"
    try:
        stamp = f"{src}|{(src / 'Contents' / 'Info.plist').stat().st_mtime}"
    except OSError:
        stamp = str(src)
    try:
        fresh = marker.read_text().strip() == stamp
    except OSError:
        fresh = False

    exe = _bundle_executable(target) if target.exists() else None
    if exe is None or not fresh:
        try:
            _build_app_bundle(src, target)
            marker.write_text(stamp)
        except Exception:  # noqa: BLE001 - fall back to running in place
            return
        exe = _bundle_executable(target)
        if exe is None:
            return

    env = dict(os.environ)
    site = next((p for p in sys.path if p.endswith("site-packages")), None)
    if site:
        parts = [site] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
    script = str(Path(__file__).resolve())
    try:
        os.execve(str(exe), [str(exe), script, *sys.argv[1:]], env)
    except OSError:
        return  # running in place still gets the runtime icon


def _icon_path() -> Optional[Path]:
    """The Dock icon next to this script (falls back to the Freeda avatar)."""
    here = Path(__file__).resolve().parent
    for name in _ICON_NAMES:
        candidate = here / name
        if candidate.is_file():
            return candidate
    return None


def _macos_set_icon() -> None:
    icon = _icon_path()
    if icon is None:
        return
    try:
        from AppKit import NSApplication, NSImage
    except Exception:  # noqa: BLE001 - PyObjC ships with pywebview on macOS
        return
    image = NSImage.alloc().initWithContentsOfFile_(str(icon))
    if image is None:
        return
    image.setSize_((128.0, 128.0))
    NSApplication.sharedApplication().setApplicationIconImage_(image)


def _macos_retitle_app_menu() -> None:
    """Point the application menu at the name from the docstring."""
    try:
        from AppKit import NSApplication
    except Exception:  # noqa: BLE001
        return
    menu = NSApplication.sharedApplication().mainMenu()
    if menu is not None and menu.numberOfItems() > 0:
        item = menu.itemAtIndex_(0)
        if item is not None:
            item.setTitle_(APP_NAME)


def _prepare_macos_app() -> None:
    """Finish the Dock identity before pywebview builds its ``NSApplication``.

    ``_ensure_macos_app`` normally re-execs into the Freeda app bundle, so this
    is mostly a fallback for when that could not be built (or for the brief
    window before the GUI starts): rename the in-memory bundle and set the icon.
    The rename must land before anything touches AppKit, because macOS freezes
    the name when the ``NSApplication`` is created.
    """
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle
        bundle = NSBundle.mainBundle()
        for info in (bundle.localizedInfoDictionary(), bundle.infoDictionary()):
            if info is not None:
                info["CFBundleName"] = APP_NAME
                info["CFBundleDisplayName"] = APP_NAME
    except Exception:  # noqa: BLE001 - a cosmetic rename, never fatal
        pass
    _macos_set_icon()


def _on_gui_ready() -> None:
    """pywebview start callback; runs off-thread, so hop back to the main one."""
    if sys.platform != "darwin":
        return

    def _apply() -> None:
        _macos_set_icon()
        _macos_retitle_app_menu()

    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(_apply)
    except Exception:  # noqa: BLE001
        _apply()


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="radio_player.py", description="Freeda radio mini player.")
    parser.add_argument("station", nargs="?", help="Station key (e.g. kiss). Omit for the default.")
    parser.add_argument("--full", action="store_true", help="Open the expanded station list.")
    parser.add_argument("--debug", "-d", action="store_true", help="Stream WebKit diagnostics.")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv[1:])

    # Dock identity first: _ensure_macos_app may exec into the Freeda app
    # bundle, and the rename must land before anything touches AppKit (reading
    # ``webview.screens`` below initialises cocoa, freezing the app name).
    _ensure_macos_app()
    _prepare_macos_app()

    table = _load_table()
    stations = _station_payload(table)
    if not stations:
        print("No stations found. Expected freeda-tv/radio_local.py.", file=sys.stderr)
        raise SystemExit(1)

    default = table.get("default") or stations[0]["key"]
    wanted = (args.station or default).strip().lower()
    index = next((i for i, s in enumerate(stations) if s["key"] == wanted), 0)

    data = json.dumps({"stations": stations, "index": index}).replace("<", "\\u003c")
    page = RADIO_PAGE.replace("__RADIO__", data)
    mini = not args.full
    if mini:
        page = page.replace("<body>", '<body class="mini">', 1)

    api = RadioApi()
    x, y, w, h = api._mini_geometry() if mini else api._full_geometry()
    win = webview.create_window(
        APP_NAME, html=page, js_api=api,
        x=x, y=y, width=w, height=h, min_size=(300, 90),
        frameless=True, easy_drag=False, resizable=True, on_top=True, transparent=True,
    )
    api.win = win
    api.mini = mini
    if not mini:
        api._full = (x, y, w, h)
    webview.start(_on_gui_ready, debug=args.debug)


if __name__ == "__main__":
    main()
