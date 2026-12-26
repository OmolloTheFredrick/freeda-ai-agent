"""Shared HTML/CSS/JS shell for the Freeda media widgets.

``_page`` wraps a widget's CSS, body markup, and JS into one inline HTML
document. The music player (``music_player.py``) and the video / dock
widgets (``media_player.py``) all build their pages through here so they
share the same look and the same helper script.
"""
from __future__ import annotations

import threading


#: How long to wait before a player window is really destroyed after a JS
#: "close". pywebview runs a JS-API method on a non-daemon worker thread and then
#: delivers its return value with ``evaluate_js``. Destroying the window *inside*
#: that method stops the Cocoa run loop first, so the worker blocks in
#: ``evaluate_js`` forever and the process can never exit - the "close button
#: crashes / needs Force stop" report (decision 0134). A short deferral lets the
#: bridge return before the window goes away.
CLOSE_DELAY = 0.2


def destroy_soon(win) -> None:
    """Destroy ``win`` just after the current JS-API call has returned."""
    def _do() -> None:
        try:
            win.destroy()
        except Exception:  # noqa: BLE001 - already closed, nothing to do
            pass

    threading.Timer(CLOSE_DELAY, _do).start()


BASE_CSS = r"""
:root{--card:rgba(255,255,255,.045);--line:rgba(90,140,230,.22);--line-hi:rgba(120,180,255,.5);
--text:#eaf1ff;--dim:#8ea0c4;--accent:#8ab4ff;--glow:#8b6bff;--bad:#f87171}
*{box-sizing:border-box}
html,body{margin:0;padding:0;width:100%;height:100%;background:transparent;color:var(--text);
font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;font-size:12.5px;
overflow:hidden;user-select:none;-webkit-user-select:none}
#wrap{height:100vh;display:flex;flex-direction:column;position:relative;
background:radial-gradient(120% 90% at 20% 0%,rgba(16,26,54,.92) 0%,rgba(7,11,24,.94) 60%);
border-radius:18px;border:1px solid rgba(80,130,220,.36);
box-shadow:0 0 24px rgba(30,90,200,.22),inset 0 0 0 1px rgba(255,255,255,.02);
-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);overflow:hidden}
.pywebview-drag-region *{pointer-events:none}
#head{display:flex;align-items:center;gap:10px;padding:12px 14px 10px 14px;flex:none}
.drag{display:flex;align-items:center;gap:10px;cursor:grab}
.grow{flex:1;align-self:stretch;min-height:28px}
.hicon{width:30px;height:30px;border-radius:9px;background:rgba(138,180,255,.1);border:1px solid var(--line-hi);
display:grid;place-items:center;color:var(--accent)}
.hicon svg{width:17px;height:17px}
.ttl{font-size:13.5px;letter-spacing:.02em}
.btns{display:flex;gap:8px}
.cbtn{width:26px;height:26px;border-radius:50%;border:1px solid var(--line-hi);background:rgba(8,16,36,.6);
color:var(--text);cursor:pointer;display:grid;place-items:center;padding:0;transition:background .15s}
.cbtn svg{width:13px;height:13px}
.cbtn:hover{background:rgba(138,180,255,.22)}
.cbtn.on{background:rgba(138,180,255,.25);border-color:var(--accent)}
svg{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ibtn{background:none;border:none;color:var(--text);cursor:pointer;padding:6px;display:grid;place-items:center;
opacity:.8;transition:opacity .15s,color .15s}
.ibtn svg{width:20px;height:20px}
.ibtn:hover{opacity:1}
.ibtn.on{color:var(--accent);opacity:1}
.ibtn.heart.on svg{fill:currentColor}
input[type=range]{-webkit-appearance:none;appearance:none;height:4px;border-radius:2px;outline:none;cursor:pointer;
margin:0;width:100%;background:linear-gradient(to right,var(--accent) var(--p,0%),rgba(255,255,255,.18) var(--p,0%))}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:11px;height:11px;border-radius:50%;
background:#fff;box-shadow:0 0 6px rgba(138,180,255,.9);border:none}
.bar{display:flex;gap:10px;padding:2px 14px 10px 14px;flex:none}
.bar[hidden]{display:none}
.bar input[type=text]{flex:1;min-width:0;background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:9px;
padding:9px 12px;color:var(--text);font-family:inherit;font-size:12.5px;outline:none;
user-select:text;-webkit-user-select:text}
.bar input[type=text]::placeholder{color:var(--dim)}
.bar input[type=text]:focus{border-color:var(--line-hi)}
.bar button{background:rgba(138,180,255,.12);color:var(--text);border:1px solid var(--line-hi);border-radius:9px;
padding:0 14px;font-family:inherit;font-size:12px;cursor:pointer}
.bar button:hover:not(:disabled){background:rgba(138,180,255,.24)}
.bar button:disabled{opacity:.5;cursor:default}
.menu{position:absolute;z-index:30;min-width:170px;background:rgba(10,16,36,.96);border:1px solid var(--line-hi);
border-radius:10px;padding:5px;box-shadow:0 8px 28px rgba(0,0,0,.5)}
.menu[hidden]{display:none}
.menu div{padding:7px 10px;border-radius:6px;cursor:pointer;font-size:12px;white-space:nowrap}
.menu div:hover{background:rgba(138,180,255,.16)}
.menu .sep{height:1px;padding:0;margin:4px 2px;background:var(--line);cursor:default}
.menu .sep:hover{background:var(--line)}
#toast{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);z-index:40;max-width:86%;
background:rgba(10,16,36,.96);border:1px solid var(--line-hi);border-radius:999px;padding:7px 14px;font-size:11.5px;
opacity:0;pointer-events:none;transition:opacity .2s;text-align:center}
#toast.on{opacity:1}
::-webkit-scrollbar{width:5px}
::-webkit-scrollbar-thumb{background:#2a3146;border-radius:3px}
.dim{color:var(--dim)}

/* ---- mini mode (the page switches between #wrap and #mini) ---- */
#mini{display:none;position:absolute;inset:6px;align-items:center;gap:14px;padding:0 16px 0 14px;border-radius:30px;
background:linear-gradient(90deg,rgba(9,20,46,.84),rgba(14,30,70,.8));border:1px solid rgba(100,170,255,.55);
box-shadow:0 0 22px rgba(50,120,255,.32),inset 0 0 26px rgba(60,130,255,.08);
-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px)}
body.mini #mini{display:flex}
body.mini #wrap{visibility:hidden;position:absolute;inset:0;height:auto;pointer-events:none}
.mart{width:72px;height:72px;border-radius:14px;object-fit:cover;flex:none;cursor:pointer;border:1px solid var(--line-hi);
background:linear-gradient(135deg,#3b2a7a,#143a7a)}
.mart.wide{width:128px;height:72px}
.mmid{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
.mdrag{cursor:grab;display:block}
.mtt{font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mar{font-size:11.5px;color:var(--dim);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:14px}
.mrow{display:flex;align-items:center;gap:12px;font-size:11.5px;color:#cfe0ff;font-variant-numeric:tabular-nums;min-height:24px}
.mrow.between{justify-content:space-between;min-height:14px}
.mrow .mtm{flex:none}
.mctl{display:flex;align-items:center;gap:8px;flex:none}
.mctl .ibtn svg{width:19px;height:19px}
.mpp{width:50px;height:50px;border-radius:50%;border:2px solid #7d6bff;color:var(--text);cursor:pointer;padding:0;
background:rgba(40,36,110,.38);box-shadow:0 0 14px rgba(125,107,255,.55),inset 0 0 10px rgba(125,107,255,.25);
display:grid;place-items:center}
.mpp svg{width:22px;height:22px}
.mx{width:34px;height:34px;border-radius:50%;border:1px solid var(--line-hi);background:rgba(8,16,36,.6);color:var(--text);
cursor:pointer;padding:0;display:grid;place-items:center;margin-left:4px}
.mx svg{width:15px;height:15px}
.mx:hover{background:rgba(248,113,113,.35)}
#wave{flex:1;min-width:0;height:24px;display:block}
.mmid input[type=range]{height:4px}
"""

BASE_JS = r"""
const $ = (id) => document.getElementById(id);
const P_ = (d, extra) => '<svg viewBox="0 0 24 24"' + (extra || '') + '>' + d + '</svg>';
const ICONS = {
  play: P_('<polygon points="7,4 20,12 7,20" fill="currentColor"/>'),
  pause: P_('<rect x="6" y="4" width="4.5" height="16" rx="1" fill="currentColor"/><rect x="13.5" y="4" width="4.5" height="16" rx="1" fill="currentColor"/>'),
  next: P_('<polygon points="5,4 16,12 5,20" fill="currentColor"/><line x1="19" y1="4" x2="19" y2="20"/>'),
  prev: P_('<polygon points="19,4 8,12 19,20" fill="currentColor"/><line x1="5" y1="4" x2="5" y2="20"/>'),
  shuffle: P_('<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>'),
  repeat: P_('<path d="M17 2l4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/>'),
  repeat1: P_('<path d="M17 2l4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/><text x="12" y="15.2" font-size="8" fill="currentColor" stroke="none" text-anchor="middle">1</text>'),
  heart: P_('<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21l7.8-7.6 1-1a5.5 5.5 0 0 0 0-7.8z"/>'),
  dots: P_('<circle cx="12" cy="5" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/>'),
  vol: P_('<polygon points="3,9 7,9 12,5 12,19 7,15 3,15"/><path d="M16 8.5a5 5 0 0 1 0 7M19 5.5a9 9 0 0 1 0 13"/>'),
  mute: P_('<polygon points="3,9 7,9 12,5 12,19 7,15 3,15"/><path d="M16 9l6 6M22 9l-6 6"/>'),
  plus: P_('<path d="M12 5v14M5 12h14"/>'),
  min: P_('<path d="M5 12h14"/>'),
  close: P_('<path d="M6 6l12 12M18 6 6 18"/>'),
  music: P_('<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>'),
  video: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><polygon points="10,9 16,12 10,15" fill="currentColor"/>'),
  cc: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10.5 10a2 2 0 1 0 0 4M17 10a2 2 0 1 0 0 4"/>'),
  sliders: P_('<path d="M4 6h8M18 6h2M4 12h2M12 12h8M4 18h10M20 18h0"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>'),
  expand: P_('<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'),
  shrink: P_('<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>'),
  full: P_('<path d="M8 3H3v5M16 3h5v5M8 21H3v-5M16 21h5v-5"/><path d="M3 8l5-5M21 8l-5-5M3 16l5 5M21 16l-5 5"/>'),
  like: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>'),
  dislike: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>', ' style="transform:rotate(180deg)"'),
  share: P_('<path d="M14 4l7 7-7 7v-4c-6 0-9 2-11 6 1-7 4-11 11-12z"/>'),
  pip: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><rect x="12" y="11" width="6" height="5" rx="1.2" fill="currentColor"/>'),
  chev: P_('<path d="M6 15l6-6 6 6"/>'),
  search: P_('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
  info: P_('<circle cx="12" cy="12" r="9"/><path d="M12 11v6"/><circle cx="12" cy="7.6" r="1.1" fill="currentColor" stroke="none"/>'),
  spark: P_('<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>'),
};
function setIcon(el, name) { if (typeof el === 'string') el = $(el); if (el) el.innerHTML = ICONS[name] || ''; }
function bindIcons() { document.querySelectorAll('[data-i]').forEach(e => { e.innerHTML = ICONS[e.dataset.i] || ''; }); }
function fmt(s, pad) {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  const two = (n) => String(n).padStart(2, '0');
  if (h) return h + ':' + two(m) + ':' + two(r);
  return (pad ? two(m) : String(m)) + ':' + two(r);
}
function esc(s) { return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
function fillRange(el, p, b) { el.style.setProperty('--p', p + '%'); if (b !== undefined) el.style.setProperty('--b', b + '%'); }
let toastT;
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), 2200); }
function typing(ev) { const t = ev.target; return t && (t.tagName === 'INPUT' && t.type === 'text'); }
function api() { return window.pywebview && window.pywebview.api; }
"""


def _page(title: str, css: str, body: str, js: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{BASE_CSS}{css}</style></head><body>{body}<script>{BASE_JS}{js}</script></body></html>")
