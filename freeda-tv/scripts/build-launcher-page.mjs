#!/usr/bin/env node
/**
 * Generates `src/launcher/launcherPage.generated.ts` — the Android TV launcher
 * page.
 *
 * The orb is Freeda's real one: this reads `ORB_PAGE` straight out of
 * `orb_widget.py` and reuses it verbatim (five canvas layers: ring, dots, orb,
 * face, orbit), so the TV can never drift from the desktop orb. The only edits
 * are:
 *   - inline `freeda-face.png` / `freeda-rings.png` as data URIs, the same trick
 *     `orb_widget.py::_embed_asset` uses (file:// is blocked from html strings);
 *   - force `window.__freedaMobile`, which hides the glass globe and turns off
 *     the desktop-only layer bar — on TV we want face + particles + rings;
 *   - hide the desktop chrome (input bar, mode buttons, layer bar, close button);
 *   - wrap the orb in the launcher layout (header, greeting, status panel,
 *     action cards, footer) and add D-pad navigation.
 *
 * Run with: npm run build:launcher
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// `new URL(...).pathname` percent-encodes spaces (this repo lives under
// "Agentic Work"), so decode through fileURLToPath.
const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(scriptDir, '..');
const repoRoot = path.resolve(appDir, '..');

const ORB_SOURCE = path.join(repoRoot, 'orb_widget.py');
const ASSETS = ['freeda-face.png', 'freeda-rings.png'];
const OUT = path.join(appDir, 'src', 'launcher', 'launcherPage.generated.ts');

// ---------------------------------------------------------------------------
// Layout: the launcher shell around the orb. Sizes are viewport-relative so a
// TV reporting a scaled CSS viewport (density 1 or 2) still looks the same.
// ---------------------------------------------------------------------------
const CSS = `
/* ===================== Freeda TV launcher ===================== */
html, body { background: #020714; }
body {
  background:
    radial-gradient(circle at 50% 36%, rgba(20,80,190,.34) 0%, rgba(5,20,50,.82) 46%, rgba(2,7,20,1) 80%),
    linear-gradient(to bottom, #030a1c 0%, #06183b 40%, #0c2b5e 62%, #030d22 100%);
  font-family: Inter, -apple-system, "SF Pro Text", "Segoe UI", Roboto, sans-serif;
  overflow: hidden;
}
/* desktop-only chrome */
#top, #bar, #modes, #chips, #route, #close { display: none !important; }
#wrap { display: block; height: 100vh; padding: 0; }

/* Focus is drawn by our own JS (.card.focused, cyan). Chromium's native
   focus ring (#e59700 gold) must never appear: it lands on whichever element
   the browser chose, not on our nav index, and stays behind when focus moves. */
*:focus, *:focus-visible { outline: none !important; }
* { -webkit-tap-highlight-color: transparent; }

/* the orb sits in the middle column */
#stage {
  position: fixed; left: 50%; top: 10vh; width: 40vw; height: 58vh;
  transform: translateX(-50%); z-index: 3;
}

/* backdrop */
#dash-bg { position: fixed; inset: 0; z-index: 1; pointer-events: none; }
#dash-bg svg { position: absolute; left: 0; bottom: 12%; width: 100%; height: 30%; }
#dash-water {
  position: absolute; left: 0; right: 0; bottom: 0; height: 15%;
  background: linear-gradient(to bottom, rgba(5,20,48,.55), rgba(2,7,20,.96));
}

/* header */
#dash-head {
  position: fixed; top: 0; left: 0; right: 0; height: 9vh; padding: 0 3.2vw;
  z-index: 6; display: flex; align-items: center; justify-content: space-between;
}
.dash-brand { display: flex; align-items: center; gap: 1.1vw; }
.dash-mark {
  width: 3.4vh; height: 3.4vh; border-radius: 50%;
  background: radial-gradient(circle at 38% 32%, #7cc4ff, #1b4fa8 55%, #0a1b3c 100%);
  box-shadow: 0 0 1.8vh rgba(56,150,255,.55), inset 0 0 1vh rgba(190,230,255,.35);
}
.dash-brand .t { font-size: 1.55vh; font-weight: 600; letter-spacing: .02em; color: #dce9ff; }
.dash-brand .s { font-size: 1.1vh; color: #6f86ad; margin-top: .2vh; }
.dash-status { display: flex; align-items: center; gap: 1.1vw; }
.dash-ic {
  width: 3.2vh; height: 3.2vh; border-radius: 1vh; display: flex; align-items: center; justify-content: center;
  color: #93a9cc; background: rgba(10,24,52,.55); border: 1px solid rgba(70,130,230,.18);
  transition: color .2s, border-color .2s, box-shadow .2s, background .2s;
}
.dash-ic svg { width: 1.7vh; height: 1.7vh; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.dash-ic.focused { color: #5cc8ff; border-color: #00b0ff; background: rgba(0,120,220,.22); box-shadow: 0 0 1.6vh rgba(0,176,255,.5); }
#dash-clock { font-size: 1.35vh; color: #cfe0ff; letter-spacing: .03em; padding-left: 1.2vw; border-left: 1px solid rgba(90,130,200,.25); }

/* left column */
#dash-left { position: fixed; left: 3.2vw; top: 50%; transform: translateY(-58%); width: 26vw; z-index: 5; }
#dash-greet { font-size: 4.4vh; font-weight: 700; color: #fff; letter-spacing: -.01em; line-height: 1.12; }
#dash-greet .wave { display: inline-block; animation: wave 2.6s ease-in-out infinite; }
@keyframes wave { 0%,60%,100%{transform:rotate(0)} 70%{transform:rotate(16deg)} 80%{transform:rotate(-8deg)} 90%{transform:rotate(10deg)} }
#dash-sub { margin-top: 1.6vh; font-size: 1.45vh; line-height: 1.65; color: rgba(210,226,250,.6); max-width: 24vw; }

/* right column */
#dash-right { position: fixed; right: 3.2vw; top: 46%; transform: translateY(-50%); width: 26vw; max-width: 30vw; z-index: 5; }
.panel {
  background: rgba(8,22,48,.62); border: 1px solid rgba(64,130,240,.22); border-radius: 1.8vh;
  padding: 2vh 1.8vh; box-shadow: 0 2.4vh 5vh -2.6vh rgba(0,0,0,.9), inset 0 0 3vh rgba(30,90,190,.12);
}
.wx-top { display: flex; align-items: flex-start; justify-content: space-between; padding-bottom: 1.6vh; border-bottom: 1px solid rgba(90,130,200,.18); }
.wx-city { font-size: 1.2vh; color: #93a9cc; letter-spacing: .05em; text-transform: uppercase; }
.wx-temp { display: flex; align-items: baseline; gap: .8vw; margin-top: .5vh; }
.wx-temp .t { font-size: 3.4vh; font-weight: 700; color: #fff; }
.wx-temp .h { font-size: 1.15vh; color: #7d90b3; }
.wx-note { font-size: 1.15vh; color: #7d90b3; margin-top: .4vh; }
.wx-ic {
  width: 5.2vh; height: 5.2vh; border-radius: 1.3vh; display: flex; align-items: center; justify-content: center;
  color: #7cc4ff; background: rgba(18,36,72,.6); border: 1px solid rgba(70,130,220,.25);
}
.wx-ic svg { width: 2.8vh; height: 2.8vh; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.rows { margin-top: 1.4vh; display: flex; flex-direction: column; gap: 1.2vh; }
.row { display: flex; align-items: flex-start; justify-content: space-between; gap: 1vw; }
.row .l { display: flex; align-items: flex-start; gap: .8vw; }
.row svg { width: 1.8vh; height: 1.8vh; margin-top: .15vh; fill: none; stroke: #59a8ff; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; flex: none; }
.row .k { font-size: 1.05vh; color: #7d90b3; }
.row .v { font-size: 1.3vh; color: #e2ecfb; font-weight: 500; margin-top: .15vh; }
.row .time { font-size: 1.05vh; color: #7d90b3; padding-top: .2vh; white-space: nowrap; }

/* action cards */
#dash-cards {
  position: fixed; left: 3.2vw; right: 3.2vw; bottom: 9vh; z-index: 6;
  display: grid; grid-template-columns: repeat(6, 1fr); gap: 1.2vw;
}
.card {
  height: 12.5vh; border-radius: 1.6vh; padding: 1.2vh 1vh;
  display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
  background: rgba(10,26,56,.55); border: 1px solid rgba(60,120,220,.2); cursor: pointer;
  transition: transform .22s cubic-bezier(.4,0,.2,1), background .22s, border-color .22s, box-shadow .22s;
}
.card .ic {
  width: 4.4vh; height: 4.4vh; border-radius: 1.2vh; display: flex; align-items: center; justify-content: center;
  background: rgba(30,52,96,.7); color: #9fb4d8; transition: background .22s, color .22s, box-shadow .22s;
}
.card svg { width: 2.2vh; height: 2.2vh; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.card .n { margin-top: 1vh; font-size: 1.5vh; font-weight: 600; color: #d8e6fb; }
.card .d { margin-top: .25vh; font-size: 1.1vh; color: #7186a8; }
.card.focused {
  background: rgba(14,38,80,.82); border-color: #00b0ff; transform: translateY(-.45vh);
  box-shadow: 0 1.4vh 3.4vh -1vh rgba(0,150,255,.5), inset 0 0 1.8vh rgba(0,176,255,.18);
}
.card.focused .ic { background: rgba(0,150,255,.18); color: #5cc8ff; box-shadow: inset 0 0 1.4vh rgba(0,176,255,.25); }
.card.focused .n { color: #fff; }

/* footer */
#dash-foot {
  position: fixed; left: 3.2vw; right: 3.2vw; bottom: 3.2vh; z-index: 6;
  display: flex; align-items: center; justify-content: space-between;
  font-size: 1.2vh; color: #7186a8;
}
.foot-l { display: flex; align-items: center; gap: .8vw; color: #a9bede; }
#mic {
  width: 3.4vh; height: 3.4vh; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  background: rgba(12,30,64,.8); border: 1px solid rgba(80,140,230,.35); color: #8fb6e8;
  transition: color .2s, border-color .2s, box-shadow .2s, background .2s;
}
#mic svg { width: 1.7vh; height: 1.7vh; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
#mic.focused { color: #5cc8ff; border-color: #00b0ff; background: rgba(0,120,220,.25); box-shadow: 0 0 1.8vh rgba(0,176,255,.55); }
.foot-r { display: flex; align-items: center; gap: 1vw; }
.dot { width: .8vh; height: .8vh; border-radius: 50%; background: #4fc3ff; box-shadow: 0 0 1vh #4fc3ff; animation: pulseDot 2.4s infinite; }
@keyframes pulseDot { 50% { opacity: .45; } }
.sep { color: #31435f; }
`;

const ICONS = {
  chat: '<path d="M20.5 11.6a7.9 7.9 0 0 1-8 7.9 8.6 8.6 0 0 1-3.5-.7L4 20.5l1.8-4.8a7.9 7.9 0 0 1-1.3-4.4 8 8 0 0 1 8-7.7 8 8 0 0 1 8 8z"/>',
  tasks: '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="m8.2 12.2 2.5 2.5 5.2-5.4"/>',
  files: '<path d="M3.5 7.2a2 2 0 0 1 2-2h3.8l1.9 2h7.3a2 2 0 0 1 2 2v7.6a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.4"/><path d="M3.5 10h17M8.3 3v4M15.7 3v4"/>',
  settings: '<circle cx="12" cy="12" r="3.1"/><path d="M19.2 14.6a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5v.2a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
  wifi: '<path d="M2.5 8.6a15 15 0 0 1 19 0"/><path d="M5.6 12a10.4 10.4 0 0 1 12.8 0"/><path d="M8.9 15.4a5.6 5.6 0 0 1 6.2 0"/><circle cx="12" cy="18.6" r=".7" fill="currentColor"/>',
  bluetooth: '<path d="m7 7 10 10-5 4V3l5 4L7 17"/>',
  cloud: '<path d="M6.4 17.5a4 4 0 0 1 .4-8 5.4 5.4 0 0 1 10.3 1.3 3.4 3.4 0 0 1-.6 6.7z"/><path d="M17 15.4a3.2 3.2 0 0 0 .3-6.4"/>',
  clock: '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.4V12l3.2 2"/>',
  message: '<path d="M20.4 11.5a7.6 7.6 0 0 1-7.7 7.6 8.3 8.3 0 0 1-3.4-.7L5 20.5l1.7-4.6a7.6 7.6 0 0 1-1.2-4.2 7.7 7.7 0 0 1 7.7-7.4 7.6 7.6 0 0 1 7.2 7.2z"/>',
  mic: '<rect x="9.2" y="3.2" width="5.6" height="10.4" rx="2.8"/><path d="M5.4 11.2a6.6 6.6 0 0 0 13.2 0M12 17.8v3M8.6 20.8h6.8"/>',
  sparkles: '<path d="m12 3 1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6z"/><path d="m18.5 15 .8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
};

const svg = (name, cls = '') =>
  `<svg viewBox="0 0 24 24"${cls ? ` class="${cls}"` : ''}>${ICONS[name]}</svg>`;

// NOTE: `.focusable` items deliberately have no `tabindex`. Chromium would
// otherwise run its own spatial focus traversal (and paint a gold native focus
// ring) on top of the JavaScript navigation below, so the two would desync.
const CARD = (id, icon, name, desc) => `
  <div class="card focusable" data-act="${id}">
    <div class="ic">${svg(icon)}</div>
    <div class="n">${name}</div>
    <div class="d">${desc}</div>
  </div>`;

const BODY = `
<div id="dash-bg">
  <div id="dash-water"></div>
  <svg viewBox="0 0 1440 320" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
    <path d="M0,220 L120,180 L280,240 L450,150 L600,210 L780,130 L950,220 L1120,160 L1280,210 L1440,170 L1440,320 L0,320 Z" fill="#061533" opacity=".6"/>
    <path d="M0,250 L180,200 L350,260 L520,180 L700,240 L880,170 L1050,230 L1220,190 L1440,240 L1440,320 L0,320 Z" fill="#040e24" opacity=".85"/>
    <path d="M0,280 L220,240 L410,290 L620,220 L810,270 L990,210 L1180,270 L1360,230 L1440,260 L1440,320 L0,320 Z" fill="#020817"/>
  </svg>
</div>

<header id="dash-head">
  <div class="dash-brand">
    <div class="dash-mark"></div>
    <div>
      <div class="t">Freeda</div>
      <div class="s">AI assistant</div>
    </div>
  </div>
  <div class="dash-status">
    <div class="dash-ic">${svg('wifi')}</div>
    <div class="dash-ic">${svg('bluetooth')}</div>
    <div class="dash-ic focusable" id="dash-settings" data-act="settings">${svg('settings')}</div>
    <div id="dash-clock"></div>
  </div>
</header>

<div id="dash-left">
  <div id="dash-greet"><span id="dash-hello">Good evening</span> <span class="wave">&#128075;</span></div>
  <div id="dash-sub">Your AI assistant, always here.<br>What would you like to do today?</div>
</div>

<div id="dash-right">
  <div class="panel">
    <div class="wx-top">
      <div>
        <div class="wx-city">Nairobi</div>
        <div class="wx-temp"><span class="t">26&deg;</span><span class="h">H 26&deg; &middot; L 16&deg;</span></div>
        <div class="wx-note">Mostly cloudy</div>
      </div>
      <div class="wx-ic">${svg('cloud')}</div>
    </div>
    <div class="rows">
      <div class="row">
        <div class="l">${svg('calendar')}<div><div class="k">Next event</div><div class="v">Team sync (Zoom)</div></div></div>
        <div class="time">4:00 PM</div>
      </div>
      <div class="row">
        <div class="l">${svg('clock')}<div><div class="k">Upcoming</div><div class="v">ACC support tickets review</div></div></div>
        <div class="time">6:00 PM</div>
      </div>
      <div class="row">
        <div class="l">${svg('message')}<div><div class="v">3 new messages</div><div class="k">From team</div></div></div>
        <div class="time">&rsaquo;</div>
      </div>
    </div>
  </div>
</div>

<div id="dash-cards">${CARD('chat', 'chat', 'Chat', 'Ask anything')}${CARD('tasks', 'tasks', 'Tasks', 'Manage your work')}${CARD('files', 'files', 'Files', 'Find &amp; open files')}${CARD('apps', 'apps', 'Apps', 'Launch tools')}${CARD('calendar', 'calendar', 'Calendar', 'View your schedule')}${CARD('settings', 'settings', 'Settings', 'Customize')}
</div>

<div id="dash-foot">
  <div class="foot-l">
    <div class="dash-ic">${svg('sparkles')}</div>
    <span>Press</span>
    <div class="focusable" id="mic" data-act="mic">${svg('mic')}</div>
    <span>to talk to Freeda</span>
  </div>
  <div class="foot-r">
    <span class="dot"></span><span>Freeda Online</span>
    <span class="sep">|</span>
    <span>Think &middot; Build &middot; Create &middot; Together</span>
  </div>
</div>
`;

const JS = `
<script>
(function () {
  var post = function (msg) {
    try { if (window.ReactNativeWebView) window.ReactNativeWebView.postMessage(JSON.stringify(msg)); } catch (e) {}
  };

  // ---- clock + greeting -------------------------------------------------
  function tick() {
    var now = new Date();
    var h = now.getHours();
    var hh = h % 12 || 12;
    var mm = String(now.getMinutes()).padStart(2, '0');
    var clock = document.getElementById('dash-clock');
    if (clock) {
      clock.textContent = now.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' }) +
        '\\u00a0\\u00a0' + hh + ':' + mm + ' ' + (h >= 12 ? 'PM' : 'AM');
    }
    var hello = document.getElementById('dash-hello');
    if (hello) hello.textContent = h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening';
  }
  tick();
  setInterval(tick, 1000);

  // ---- D-pad spatial navigation ----------------------------------------
  var items = [];
  var idx = 0;

  function refresh() {
    items = Array.prototype.slice.call(document.querySelectorAll('.focusable'));
  }

  function setFocus(i) {
    if (!items.length) return;
    idx = ((i % items.length) + items.length) % items.length;
    for (var k = 0; k < items.length; k++) items[k].classList.toggle('focused', k === idx);
    // Keep DOM focus off the cards: Chromium would otherwise paint its own
    // gold focus ring on whichever element it picked, independent of our index.
    var active = document.activeElement;
    if (active && active !== document.body && active.blur) active.blur();
  }

  function move(dir) {
    if (!items.length) return;
    var cur = items[idx];
    if (!cur) { setFocus(0); return; }
    var cr = cur.getBoundingClientRect();
    var cx = cr.left + cr.width / 2, cy = cr.top + cr.height / 2;
    var best = -1, bestScore = Infinity;
    for (var i = 0; i < items.length; i++) {
      if (i === idx) continue;
      var r = items[i].getBoundingClientRect();
      var x = r.left + r.width / 2, y = r.top + r.height / 2;
      var dx = x - cx, dy = y - cy, primary, secondary;
      if (dir === 'left') { primary = -dx; secondary = Math.abs(dy); }
      else if (dir === 'right') { primary = dx; secondary = Math.abs(dy); }
      else if (dir === 'up') { primary = -dy; secondary = Math.abs(dx); }
      else { primary = dy; secondary = Math.abs(dx); }
      if (primary <= 6) continue;               // must lie in that direction
      var score = primary + secondary * 2.2;    // prefer straight ahead
      if (score < bestScore) { bestScore = score; best = i; }
    }
    if (best >= 0) setFocus(best);
  }

  function activate() {
    var el = items[idx];
    if (!el) return;
    el.classList.add('pressed');
    setTimeout(function () { el.classList.remove('pressed'); }, 150);
    post({ action: 'open', id: el.getAttribute('data-act') || '' });
  }

  document.addEventListener('keydown', function (e) {
    var k = e.key;
    if (k === 'ArrowLeft' || k === 'ArrowRight' || k === 'ArrowUp' || k === 'ArrowDown' || k === 'Enter' || k === ' ') {
      e.preventDefault();
      e.stopPropagation();
    }
    if (k === 'ArrowLeft') move('left');
    else if (k === 'ArrowRight') move('right');
    else if (k === 'ArrowUp') move('up');
    else if (k === 'ArrowDown') move('down');
    else if (k === 'Enter' || k === ' ') activate();
  }, true);

  // Any DOM focus the browser hands out on its own (e.g. the first card after
  // load) would draw Chromium's native ring, so push it back to the body.
  document.addEventListener('focusin', function (e) {
    var t = e.target;
    if (!t || t === document.body || t === document.documentElement) return;
    if (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA') return;
    if (t.blur) t.blur();
  }, true);

  // Pointer support (dev/testing in a browser).
  document.addEventListener('click', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('.focusable') : null;
    if (!el) return;
    refresh();
    setFocus(items.indexOf(el));
  });

  function boot() {
    refresh();
    var i = 0;
    for (var k = 0; k < items.length; k++) {
      if (items[k].getAttribute('data-act') === 'chat') { i = k; break; }
    }
    setFocus(i);
  }
  window.addEventListener('load', boot);
  setTimeout(boot, 80);

  // Exposed so the native side can drive navigation if the WebView ever fails
  // to take D-pad focus (Android TV focus handling is device-specific).
  window.__freedaNav = { move: move, activate: activate, refresh: refresh, boot: boot };
})();
</script>
`;

// ---------------------------------------------------------------------------
// Extract ORB_PAGE and assemble the launcher document.
// ---------------------------------------------------------------------------
const source = fs.readFileSync(ORB_SOURCE, 'utf8');
const match = source.match(/ORB_PAGE = r"""([\s\S]*?)"""/);
if (!match) {
  throw new Error('Could not find ORB_PAGE in ' + ORB_SOURCE);
}
let html = match[1];

const replaceOnce = (needle, replacement, label) => {
  if (!html.includes(needle)) {
    throw new Error(`Anchor not found (${label}): ${needle.slice(0, 60)}`);
  }
  html = html.replace(needle, replacement);
};

// The TV variant always behaves like the phone page: no glass globe, no
// desktop chrome. `?mobile` is how the phone app asks for this at runtime.
replaceOnce(
  "<script>if (location.search.indexOf('mobile') !== -1) window.__freedaMobile = true;</script>",
  '<script>window.__freedaMobile = true;</script>',
  'mobile flag'
);
replaceOnce('</style></head>', `${CSS}</style></head>`, 'style');
replaceOnce('<body>', `<body>${BODY}`, 'body');
replaceOnce('</body></html>', `${JS}</body></html>`, 'script');

// Inline the art exactly like orb_widget._embed_asset does.
for (const file of ASSETS) {
  const abs = path.join(repoRoot, file);
  const b64 = fs.readFileSync(abs).toString('base64');
  const before = html.length;
  html = html.split(file).join(`data:image/png;base64,${b64}`);
  console.log(`${file}: ${before} -> ${html.length} bytes`);
}

fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(
  OUT,
  `// GENERATED FILE — do not edit.\n` +
    `// Source: orb_widget.py (ORB_PAGE) + freeda-face.png + freeda-rings.png\n` +
    `// Regenerate with: npm run build:launcher\n` +
    `export const LAUNCHER_HTML: string = ${JSON.stringify(html)};\n`
);

console.log(`wrote ${OUT} (${fs.statSync(OUT).size} bytes)`);