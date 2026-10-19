"""The large Freeda AI Orb widget (page). Its JS bridge and the turn logic live in assistant.py."""
from __future__ import annotations

from assistant import OrbApi, set_close_callback  # noqa: F401  (re-exported for freeda.py)

ORB_PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root { --h: 214; --R: 120px; }
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: #e8f0ff;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
  font-size: 13px; overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap { display: flex; flex-direction: column; height: 100vh; padding: 0 14px 14px 14px; }
#top {
  position: absolute; top: 0; left: 0; right: 0; height: 32px; z-index: 5;
  display: flex; align-items: center; justify-content: flex-end; gap: 8px;
  padding: 6px 12px; opacity: 0; transition: opacity .25s;
}
body:hover #top { opacity: 1; }
#top .grow { flex: 1; height: 100%; }
.mode {
  width: 11px; height: 11px; border-radius: 50%; border: 1px solid rgba(255,255,255,.35);
  cursor: pointer; padding: 0; background: var(--c); opacity: .55; transition: all .2s;
}
.mode:hover { opacity: 1; }
.mode.on { opacity: 1; box-shadow: 0 0 8px var(--c), 0 0 0 2px rgba(255,255,255,.25); }
#close {
  width: 22px; height: 22px; border-radius: 6px; cursor: pointer; font-size: 10px;
  color: #9fb4d8; background: rgba(8,16,36,.7); border: 1px solid rgba(120,170,255,.3);
}
#close:hover { color: #fff; background: rgba(248,113,113,.4); }
#stage { flex: 1; position: relative; min-height: 0; }
#c { position: absolute; inset: 0; display: block; }
#core {
  position: absolute; transform: translate(-50%, -50%); text-align: center;
  width: calc(var(--R) * 1.5); pointer-events: none;
}
#name {
  font-size: calc(var(--R) * .27); font-weight: 500; letter-spacing: .01em;
  color: hsl(var(--h), 100%, 82%);
  text-shadow: 0 0 18px hsla(var(--h), 100%, 62%, .7);
  transition: color .5s;
}
#w1 { display: block; margin: 0 auto; width: calc(var(--R) * 1.05); height: calc(var(--R) * .2); }
#bar {
  display: flex; align-items: center; gap: 10px;
  height: 56px; padding: 0 10px 0 8px; border-radius: 18px;
  background: linear-gradient(180deg, rgba(14,32,72,.82), rgba(7,16,40,.86));
  border: 1px solid rgba(90,160,255,.5);
  box-shadow: 0 0 22px rgba(40,110,255,.22), inset 0 0 18px rgba(60,130,255,.1);
}
#mic {
  flex: none; width: 38px; height: 38px; border-radius: 50%; cursor: pointer;
  background: rgba(20,60,130,.45); border: 1px solid rgba(110,175,255,.65);
  display: flex; align-items: center; justify-content: center; padding: 0;
  transition: all .2s;
}
#mic:hover { background: rgba(40,100,200,.55); }
#mic.on { background: hsla(190,90%,50%,.35); border-color: hsl(190,95%,65%); box-shadow: 0 0 14px hsla(190,95%,60%,.6); }
#mic svg { width: 17px; height: 17px; fill: none; stroke: #bfe0ff; stroke-width: 1.8; stroke-linecap: round; }
#q {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: #eaf2ff; font-size: 14px; font-family: inherit;
  user-select: text; -webkit-user-select: text;
}
#q::placeholder { color: #8fa6cc; }
#w2 { flex: none; width: 128px; height: 30px; }
#send {
  flex: none; width: 34px; height: 34px; border-radius: 50%; cursor: pointer; padding: 0;
  background: rgba(30,70,150,.5); border: 1px solid rgba(110,175,255,.45);
  display: flex; align-items: center; justify-content: center; transition: all .2s;
}
#send:hover { background: rgba(60,120,230,.65); }
#send svg { width: 16px; height: 16px; fill: #cfe6ff; }
#chips {
  display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; padding: 11px 12px;
  border-radius: 16px;
  background: linear-gradient(180deg, rgba(9,20,46,.8), rgba(6,13,32,.84));
  border: 1px solid rgba(80,140,230,.28);
}
.chip {
  padding: 7px 13px; border-radius: 999px; cursor: pointer; font-size: 12.5px;
  color: #d3e5ff; font-family: inherit;
  background: rgba(24,56,120,.38); border: 1px solid rgba(100,160,255,.34);
  transition: all .18s;
}
.chip:hover { background: rgba(50,110,220,.5); border-color: rgba(140,195,255,.7); color: #fff; }

#modes { display: flex; justify-content: center; gap: 14px; margin-top: 10px; }
.modebtn {
  display: inline-flex; align-items: center; gap: 10px; height: 44px; padding: 0 20px 0 5px;
  border-radius: 999px; cursor: pointer; font-family: inherit; font-size: 12.5px; color: #d3e5ff;
  background: linear-gradient(180deg, rgba(14,32,72,.78), rgba(7,16,40,.84));
  border: 1px solid rgba(90,160,255,.45); box-shadow: 0 0 14px rgba(40,110,255,.16);
  transition: all .2s;
}
.modebtn .mi {
  width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  background: rgba(20,60,130,.45); border: 1px solid rgba(110,175,255,.55); transition: all .2s;
}
.modebtn .mi svg { width: 18px; height: 18px; fill: none; stroke: #cfe6ff; stroke-width: 1.7;
                   stroke-linecap: round; stroke-linejoin: round; }
.modebtn:hover { border-color: rgba(140,195,255,.75); color: #fff; }
.modebtn.brain.on {
  color: #fff; border-color: hsla(268,100%,72%,.85);
  box-shadow: 0 0 18px hsla(268,100%,62%,.45), inset 0 0 14px hsla(268,100%,62%,.18);
}
.modebtn.brain.on .mi { background: hsla(268,90%,55%,.35); border-color: hsla(268,100%,78%,.9); box-shadow: 0 0 12px hsla(268,100%,65%,.55); }
.modebtn.work.on {
  color: #fff; border-color: hsla(200,100%,70%,.85);
  box-shadow: 0 0 18px hsla(200,100%,58%,.40), inset 0 0 14px hsla(200,100%,58%,.16);
}
.modebtn.work.on .mi { background: hsla(200,90%,52%,.32); border-color: hsla(200,100%,76%,.9); box-shadow: 0 0 12px hsla(200,100%,62%,.5); }
#route { margin-top: 7px; text-align: center; font-size: 10.5px; letter-spacing: .04em; color: #8fa6cc; min-height: 13px; }
</style></head>
<body>
<div id="top">
  <div class="grow pywebview-drag-region"></div>
  <button class="mode" data-s="idle"      style="--c:#5b9dff" title="Idle (1)"      onclick="pick('idle')"></button>
  <button class="mode" data-s="listening" style="--c:#35d6e8" title="Listening (2)" onclick="pick('listening')"></button>
  <button class="mode" data-s="thinking"  style="--c:#a56bff" title="Thinking (3)"  onclick="pick('thinking')"></button>
  <button class="mode" data-s="speaking"  style="--c:#3fe0c4" title="Speaking (4)"  onclick="pick('speaking')"></button>
  <button id="close" onclick="pywebview.api.close_all()" title="Close">✕</button>
</div>

<div id="wrap">
  <div id="stage" class="pywebview-drag-region">
    <canvas id="c"></canvas>
    <div id="core">
      <div id="name">Freeda</div>
      <canvas id="w1"></canvas>
    </div>
  </div>

  <div id="bar">
    <button id="mic" title="Listening mode (visual only)" onclick="toggleMic()">
      <svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>
    </button>
    <input id="q" type="text" placeholder="Ask Freeda anything…" autocomplete="off" spellcheck="false">
    <canvas id="w2"></canvas>
    <button id="send" onclick="submit($('q').value)" title="Send">
      <svg viewBox="0 0 24 24"><path d="M4 6l7 6-7 6V6zm9 0l7 6-7 6V6z"/></svg>
    </button>
  </div>

  <div id="modes">
    <button id="mBrain" class="modebtn brain" onclick="toggleMode('brain')"
      title="Brain Mode: Freeda reasons through PyClaw (no tools). With Work Mode too, she uses TokenHarbor.">
      <span class="mi"><svg viewBox="0 0 24 24"><path d="M9.5 3A2.5 2.5 0 0 0 7 5.5v.2A3 3 0 0 0 5 8.5a3 3 0 0 0 .8 2A3 3 0 0 0 5 13a3 3 0 0 0 1.6 2.6A2.8 2.8 0 0 0 9.5 19 2.5 2.5 0 0 0 12 16.5v-12A2.5 2.5 0 0 0 9.5 3z"/><path d="M14.5 3A2.5 2.5 0 0 1 17 5.5v.2a3 3 0 0 1 2 2.8 3 3 0 0 1-.8 2A3 3 0 0 1 19 13a3 3 0 0 1-1.6 2.6 2.8 2.8 0 0 1-2.9 3.4 2.5 2.5 0 0 1-2.5-2.5"/><path d="M9 9h1.5M13.5 12H15"/></svg></span>
      <span>Brain Mode</span>
    </button>
    <button id="mWork" class="modebtn work" onclick="toggleMode('work')"
      title="Work Mode: Freeda can use tools (files, web, ...). With Brain Mode too, she uses TokenHarbor.">
      <span class="mi"><svg viewBox="0 0 24 24"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg></span>
      <span>Work Mode</span>
    </button>
  </div>
  <div id="route"></div>

  <div id="chips">
    <button class="chip">Summarize my inbox</button>
    <button class="chip">What's on my calendar?</button>
    <button class="chip">Check Jira updates</button>
    <button class="chip">Draft a response</button>
  </div>
</div>

<script>
const $ = (id) => document.getElementById(id);
const TAU = Math.PI * 2;
const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const hsla = (h, s, l, a) => 'hsla(' + h.toFixed(1) + ',' + s + '%,' + l + '%,' + clamp(a, 0, 1).toFixed(3) + ')';

const stage = $('stage'), cv = $('c'), ctx = cv.getContext('2d');
const w1 = $('w1'), w2 = $('w2');
let W = 0, H = 0, DPR = 1, CX = 0, CY = 0, R = 100;

function sizeCanvas(c) {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  c._dpr = dpr;
  c.width = Math.max(1, Math.floor(c.clientWidth * dpr));
  c.height = Math.max(1, Math.floor(c.clientHeight * dpr));
}
function resize() {
  DPR = Math.min(2, window.devicePixelRatio || 1);
  W = stage.clientWidth; H = stage.clientHeight;
  cv.width = Math.max(1, Math.floor(W * DPR));
  cv.height = Math.max(1, Math.floor(H * DPR));
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  CX = W / 2; CY = H * 0.42;
  R = Math.min(W / 3.7, H * 0.29);
  document.documentElement.style.setProperty('--R', R.toFixed(1) + 'px');
  $('core').style.left = CX + 'px';
  $('core').style.top = CY + 'px';
  sizeCanvas(w1); sizeCanvas(w2);
}
window.addEventListener('resize', resize);
resize();

const STATES = {
  idle:      { hue: 214, light: 62, amp: 0.10, spin: 0.16, arc: 0.35, web: 0.55, ring: 0.50, glow: 0.75, rim: 0.80, shrink: 0.00, twist: 0, wave: 0.10, plat: 0.55 },
  listening: { hue: 192, light: 64, amp: 0.18, spin: 0.28, arc: 0.60, web: 0.70, ring: 0.65, glow: 0.90, rim: 1.00, shrink: 0.04, twist: 0, wave: 0.55, plat: 0.80 },
  thinking:  { hue: 268, light: 66, amp: 0.30, spin: 1.00, arc: 1.60, web: 1.00, ring: 1.40, glow: 1.00, rim: 0.95, shrink: 0.02, twist: 1, wave: 0.20, plat: 0.90 },
  speaking:  { hue: 200, light: 62, amp: 0.20, spin: 0.42, arc: 0.80, web: 0.85, ring: 0.85, glow: 1.00, rim: 1.00, shrink: 0.00, twist: 0, wave: 1.00, plat: 1.00 },
};
const cur = Object.assign({}, STATES.idle);
let target = 'idle';

const N_P = 420, GA = Math.PI * (3 - Math.sqrt(5));
const pts = [];
for (let i = 0; i < N_P; i++) {
  const y = 1 - 2 * i / (N_P - 1), r = Math.sqrt(1 - y * y), th = GA * i;
  pts.push({ x: Math.cos(th) * r, y: y, z: Math.sin(th) * r,
             rad: 0.8 + 0.2 * Math.random(), ph: Math.random() * TAU, s: 0.6 + Math.random() * 0.9 });
}
const SEG = 72;
const COS = new Float32Array(SEG + 1), SIN = new Float32Array(SEG + 1);
for (let i = 0; i <= SEG; i++) { COS[i] = Math.cos(i / SEG * TAU); SIN[i] = Math.sin(i / SEG * TAU); }
const ARCS = [];
for (let k = 0; k < 16; k++) {
  ARCS.push({ tx: Math.random() * Math.PI, tz: Math.random() * Math.PI, ry: Math.random() * TAU,
              sp: (Math.random() < 0.5 ? -1 : 1) * (0.3 + Math.random() * 0.9),
              rad: 0.9 + Math.random() * 0.09 });
}
const RINGS = [
  { r: 1.72, tx: 0.42, rz: -0.30, ph: 0.0, sp: 0.60 },
  { r: 1.50, tx: 0.78, rz:  0.38, ph: 2.1, sp: -0.45 },
  { r: 1.90, tx: 0.20, rz:  0.06, ph: 4.2, sp: 0.30 },
];
const BAND = [-0.022, -0.008, 0.008, 0.022];
const BAND_A = [0.45, 0.9, 0.9, 0.45];
const RING_PTS = 100;
const SPARKS = [];
for (let i = 0; i < 38; i++) {
  SPARKS.push({ a: Math.random() * TAU, r: 1.05 + Math.random() * 1.15, sp: (Math.random() - 0.5) * 0.12,
                ph: Math.random() * TAU, s: 0.5 + Math.random() * 1.2, sq: 0.7 + Math.random() * 0.3 });
}
const bx = new Float32Array(SEG + 2), by = new Float32Array(SEG + 2), bz = new Float32Array(SEG + 2);
const ringPts = RINGS.map(() => BAND.map(() => ({ x: new Float32Array(RING_PTS + 1), y: new Float32Array(RING_PTS + 1), z: new Float32Array(RING_PTS + 1) })));

const spriteCache = new Map();
function getSprite(h) {
  const key = Math.round(h / 2);
  let c = spriteCache.get(key);
  if (c) return c;
  c = document.createElement('canvas');
  c.width = c.height = 40;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(20, 20, 0, 20, 20, 20);
  grad.addColorStop(0.00, 'hsla(' + (key * 2) + ',70%,94%,1)');
  grad.addColorStop(0.22, 'hsla(' + (key * 2) + ',95%,68%,0.95)');
  grad.addColorStop(0.50, 'hsla(' + (key * 2) + ',95%,56%,0.22)');
  grad.addColorStop(1.00, 'hsla(' + (key * 2) + ',95%,50%,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 40, 40);
  spriteCache.set(key, c);
  return c;
}

let voice = 0, voiceTarget = 0, nextBurst = 0;
function updateVoice(t, dt, mode) {
  if (mode === 'speaking' || mode === 'listening') {
    if (t > nextBurst) {
      const peak = mode === 'speaking' ? 1.0 : 0.6;
      voiceTarget = Math.random() < 0.18 ? 0.05 : (0.3 + Math.random() * 0.7) * peak;
      nextBurst = t + (mode === 'speaking' ? 0.07 : 0.12) + Math.random() * 0.2;
    }
    voice += (voiceTarget - voice) * (1 - Math.exp(-dt * 14));
  } else {
    voice += (0 - voice) * (1 - Math.exp(-dt * 6));
  }
}

const PR = [];
for (let i = 0; i < 64; i++) PR.push(Math.random());
function drawWave(c, t, level, hue, bars) {
  const g = c.getContext('2d');
  g.setTransform(c._dpr, 0, 0, c._dpr, 0, 0);
  const w = c.clientWidth, h = c.clientHeight;
  g.clearRect(0, 0, w, h);
  g.lineCap = 'round';
  g.lineWidth = 1.5;
  for (let i = 0; i < bars; i++) {
    const u = (i / (bars - 1)) * 2 - 1;
    const env = Math.exp(-u * u * 3.0);
    const anim = 0.5 + 0.5 * Math.sin(t * (5 + level * 12) + i * 1.3) * Math.sin(t * 2.3 + i * 0.7);
    const mix = PR[i % 64] * (1 - level) + anim * level;
    const a = env * (0.1 + 0.9 * mix) * (0.35 + 0.65 * Math.max(level, 0.25));
    const x = (i + 0.5) * w / bars, half = Math.max(1, a * h * 0.5);
    g.strokeStyle = hsla(hue, 100, 72, 0.35 + 0.65 * env);
    g.beginPath(); g.moveTo(x, h / 2 - half); g.lineTo(x, h / 2 + half); g.stroke();
  }
}

function strokeSide(xs, ys, zs, n, front) {
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i < n - 1; i++) {
    const on = ((zs[i] + zs[i + 1]) * 0.5 > 0) === front;
    if (on) {
      if (!pen) { ctx.moveTo(xs[i], ys[i]); pen = true; }
      ctx.lineTo(xs[i + 1], ys[i + 1]);
    } else { pen = false; }
  }
  ctx.stroke();
}

function computeRings(t, Rr) {
  for (let k = 0; k < RINGS.length; k++) {
    const rg = RINGS[k];
    const tx = rg.tx + 0.06 * Math.sin(t * 0.5 + rg.ph);
    const rz = rg.rz + 0.14 * Math.sin(t * 0.33 + rg.ph * 1.3);
    const cxr = Math.cos(tx), sxr = Math.sin(tx), crz = Math.cos(rz), srz = Math.sin(rz);
    for (let b = 0; b < BAND.length; b++) {
      const P = ringPts[k][b], rr = rg.r * (1 + BAND[b]);
      for (let i = 0; i <= RING_PTS; i++) {
        const a = i / RING_PTS * TAU;
        const x0 = Math.cos(a) * rr, z0 = Math.sin(a) * rr;
        const y1 = -z0 * sxr, z1 = z0 * cxr;
        const x2 = x0 * crz - y1 * srz, y2 = x0 * srz + y1 * crz;
        const persp = 1 / (1 - z1 * 0.16);
        P.x[i] = CX + x2 * Rr * persp; P.y[i] = CY + y2 * Rr * persp; P.z[i] = z1;
      }
    }
  }
}

function drawRings(front, h) {
  ctx.lineCap = 'round';
  for (let k = 0; k < RINGS.length; k++) {
    const kBright = k === 2 ? 0.45 : 1;
    for (let b = 0; b < BAND.length; b++) {
      const P = ringPts[k][b];
      ctx.lineWidth = b === 1 || b === 2 ? 1.2 : 0.8;
      const base = front ? 0.62 : 0.24;
      ctx.strokeStyle = hsla(k === 1 ? h + 45 : h, 100, k === 1 ? 70 : 72, base * BAND_A[b] * kBright * Math.min(1, cur.ring));
      strokeSide(P.x, P.y, P.z, RING_PTS + 1, front);
    }
  }
}

function drawComets(t, sprite, scale) {
  for (let k = 0; k < RINGS.length; k++) {
    const rg = RINGS[k], P = ringPts[k][1];
    const head = (t * Math.abs(rg.sp) * (0.25 + cur.ring * 0.35) + k * 0.31) % 1;
    for (let i = 0; i < RING_PTS; i++) {
      const u = i / RING_PTS;
      const behind = ((head - u) % 1 + 1) % 1;
      const comet = Math.exp(-behind * 10);
      if (comet < 0.25) continue;
      const sz = (2.5 + comet * 6) * scale * 1.5;
      ctx.globalAlpha = clamp(comet * Math.min(1, cur.ring) * (P.z[i] > 0 ? 1 : 0.5), 0, 1);
      ctx.drawImage(sprite, P.x[i] - sz / 2, P.y[i] - sz / 2, sz, sz);
    }
  }
  ctx.globalAlpha = 1;
}

function drawPlatform(t, Rr, h) {
  const py = CY + Rr * 1.55, rx = Rr * 1.3;
  ctx.save();
  ctx.translate(CX, py); ctx.scale(1, 0.2);
  const g = ctx.createRadialGradient(0, 0, 0, 0, 0, rx * 1.15);
  g.addColorStop(0, hsla(h, 100, 62, 0.40 * cur.plat));
  g.addColorStop(0.5, hsla(h, 100, 55, 0.14 * cur.plat));
  g.addColorStop(1, hsla(h, 100, 50, 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(0, 0, rx * 1.15, 0, TAU); ctx.fill();
  ctx.restore();
  const radii = [1, 0.84, 0.68, 0.5, 0.33, 0.17];
  for (let i = 0; i < radii.length; i++) {
    ctx.lineWidth = i === 0 ? 1.8 : 1.1;
    ctx.strokeStyle = hsla(h, 100, i < 2 ? 76 : 66, (0.85 - i * 0.1) * cur.plat);
    ctx.beginPath(); ctx.ellipse(CX, py, rx * radii[i], rx * radii[i] * 0.2, 0, 0, TAU); ctx.stroke();
  }
  ctx.fillStyle = hsla(h, 90, 88, (0.35 + voice * 0.3) * cur.plat);
  ctx.beginPath(); ctx.ellipse(CX, py, rx * 0.12, rx * 0.025, 0, 0, TAU); ctx.fill();
  const p = (t * 0.55) % 1;
  ctx.lineWidth = 1.2;
  ctx.strokeStyle = hsla(h, 100, 78, (1 - p) * (0.22 + voice * 0.6) * cur.plat);
  ctx.beginPath(); ctx.ellipse(CX, py, rx * (0.3 + p * 0.95), rx * (0.3 + p * 0.95) * 0.2, 0, 0, TAU); ctx.stroke();
  return py;
}

function drawAxes(py, h) {
  let g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0.0, hsla(h, 100, 75, 0));
  g.addColorStop(0.12, hsla(h, 100, 75, 0.30));
  g.addColorStop(0.85, hsla(h, 100, 75, 0.18));
  g.addColorStop(1.0, hsla(h, 100, 75, 0));
  ctx.fillStyle = g; ctx.fillRect(CX - 0.5, 0, 1, H);
  g = ctx.createLinearGradient(0, 0, W, 0);
  g.addColorStop(0, hsla(h, 100, 75, 0));
  g.addColorStop(0.5, hsla(h, 100, 75, 0.28));
  g.addColorStop(1, hsla(h, 100, 75, 0));
  ctx.fillStyle = g; ctx.fillRect(0, py - 0.5, W, 1);
  ctx.fillStyle = hsla(h, 100, 82, 0.9);
  ctx.beginPath(); ctx.moveTo(CX, 6); ctx.lineTo(CX + 3, 10); ctx.lineTo(CX, 14); ctx.lineTo(CX - 3, 10); ctx.closePath(); ctx.fill();
}

function drawSphere(t, rot, Rr, h, energy, sprite) {
  const scale = Rr / 110;
  let g = ctx.createRadialGradient(CX, CY, 0, CX, CY, Rr);
  g.addColorStop(0.00, 'rgba(4,10,28,0.66)');
  g.addColorStop(0.62, 'rgba(6,16,44,0.55)');
  g.addColorStop(0.88, hsla(h, 100, 42, 0.30));
  g.addColorStop(1.00, hsla(h, 100, 58, 0.50));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.fill();
  ctx.globalCompositeOperation = 'lighter';
  ctx.save();
  ctx.beginPath(); ctx.arc(CX, CY, Rr * 0.99, 0, TAU); ctx.clip();
  const blobs = [
    [CX + Rr * 0.38 * Math.cos(t * 0.30), CY - Rr * 0.32 * Math.sin(t * 0.26), 0.75, h + 55, 0.17],
    [CX - Rr * 0.40 * Math.cos(t * 0.22 + 1), CY + Rr * 0.30 * Math.sin(t * 0.31), 0.70, h, 0.15],
    [CX + Rr * 0.10 * Math.sin(t * 0.4), CY + Rr * 0.45, 0.55, h - 12, 0.10],
  ];
  for (const b of blobs) {
    g = ctx.createRadialGradient(b[0], b[1], 0, b[0], b[1], Rr * b[2]);
    g.addColorStop(0, hsla(b[3], 95, 60, b[4] * cur.glow + voice * 0.05));
    g.addColorStop(1, hsla(b[3], 95, 55, 0));
    ctx.fillStyle = g; ctx.fillRect(CX - Rr, CY - Rr, Rr * 2, Rr * 2);
  }
  ctx.restore();
  const tilt = 0.30 + 0.10 * Math.sin(t * 0.37), cosT = Math.cos(tilt), sinT = Math.sin(tilt);
  ctx.lineCap = 'round';
  for (let k = 0; k < ARCS.length; k++) {
    const a = ARCS[k];
    const ryk = a.ry + rot * a.sp * (0.5 + cur.arc);
    const cxk = Math.cos(a.tx), sxk = Math.sin(a.tx), czk = Math.cos(a.tz), szk = Math.sin(a.tz);
    const cyk = Math.cos(ryk), syk = Math.sin(ryk);
    for (let i = 0; i <= SEG; i++) {
      const x = COS[i], y = SIN[i];
      const y1 = y * cxk, z1 = y * sxk;
      const x2 = x * czk - y1 * szk, y2 = x * szk + y1 * czk;
      const d = a.rad * (1 + energy * 0.05 * Math.sin(i * 0.35 + t * 1.3 + k));
      const X = (x2 * cyk + z1 * syk) * d, Z = (-x2 * syk + z1 * cyk) * d, Y = y2 * d;
      const Y3 = Y * cosT - Z * sinT, Z3 = Y * sinT + Z * cosT;
      const persp = 1 / (1 - Z3 * 0.16);
      bx[i] = CX + X * Rr * persp; by[i] = CY + Y3 * Rr * persp; bz[i] = Z3;
    }
    const hh = k % 3 === 0 ? h + 50 : h;
    ctx.lineWidth = 0.8;
    ctx.strokeStyle = hsla(hh, 95, 70, 0.12 * cur.web);
    strokeSide(bx, by, bz, SEG + 1, false);
    ctx.strokeStyle = hsla(hh, 100, 76, 0.34 * cur.web);
    strokeSide(bx, by, bz, SEG + 1, true);
  }
  const cosA = Math.cos(rot), sinA = Math.sin(rot);
  const twistAmt = cur.twist * Math.sin(t * 0.7) * 1.6;
  for (let i = 0; i < N_P; i++) {
    const p = pts[i];
    const tw = twistAmt * p.y, ct = Math.cos(tw), st = Math.sin(tw);
    let x = p.x * ct - p.z * st, z = p.x * st + p.z * ct, y = p.y;
    const n = Math.sin(x * 3.1 + t * 1.7 + p.ph * 0.15) * Math.sin(y * 2.7 - t * 1.3) * Math.sin(z * 3.3 + t * 1.1);
    const d = p.rad * (1 + energy * 0.22 * n + voice * 0.08 * Math.sin(y * 9 - t * 10 + p.ph * 0.1));
    x *= d; y *= d; z *= d;
    const X = x * cosA + z * sinA, Z = -x * sinA + z * cosA;
    const Y2 = y * cosT - Z * sinT, Z2 = y * sinT + Z * cosT;
    const persp = 1 / (1 - Z2 * 0.16);
    const depth = clamp((Z2 + 1) / 2, 0, 1);
    const sz = (2 + p.s * 2.6) * persp * scale * (1 + voice * 0.35) * 1.5;
    ctx.globalAlpha = clamp((0.2 + 0.8 * depth) * (0.4 + 0.6 * p.rad) * (0.6 + cur.glow * 0.4), 0, 1);
    ctx.drawImage(sprite, CX + X * Rr * persp - sz / 2, CY + Y2 * Rr * persp - sz / 2, sz, sz);
  }
  ctx.globalAlpha = 1;
  const pulse = (0.88 + 0.12 * Math.sin(t * 2.0) + voice * 0.3) * cur.rim;
  g = ctx.createRadialGradient(CX, CY, Rr * 0.96, CX, CY, Rr * 1.38);
  g.addColorStop(0, hsla(h, 100, 60, 0.26 * pulse));
  g.addColorStop(1, hsla(h, 100, 55, 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr * 1.38, 0, TAU); ctx.fill();
  const passes = [[13, 0.07], [7, 0.15], [3.6, 0.34]];
  for (const ps of passes) {
    ctx.lineWidth = ps[0];
    ctx.strokeStyle = hsla(h, 100, 58, ps[1] * pulse);
    ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.stroke();
  }
  g = ctx.createLinearGradient(CX - Rr, CY - Rr, CX + Rr, CY + Rr);
  g.addColorStop(0.00, hsla(h - 8, 100, 90, 1));
  g.addColorStop(0.35, hsla(h, 100, 70, 0.95));
  g.addColorStop(0.62, hsla(h + 48, 100, 68, 0.9));
  g.addColorStop(1.00, hsla(h, 100, 62, 0.85));
  ctx.lineWidth = 2.2;
  ctx.globalAlpha = clamp(0.7 + 0.3 * pulse, 0, 1);
  ctx.strokeStyle = g;
  ctx.beginPath(); ctx.arc(CX, CY, Rr, 0, TAU); ctx.stroke();
  ctx.globalAlpha = 1;
}

function drawSparkles(t, Rr, sprite) {
  const scale = Rr / 110;
  for (const s of SPARKS) {
    const a = s.a + t * s.sp;
    const x = CX + Math.cos(a) * s.r * Rr, y = CY + Math.sin(a) * s.r * Rr * s.sq * 0.85;
    const tw = 0.5 + 0.5 * Math.sin(t * 1.7 + s.ph);
    const sz = (3 + s.s * 4) * scale * 1.5;
    ctx.globalAlpha = clamp(tw * 0.8 * cur.glow, 0, 1);
    ctx.drawImage(sprite, x - sz / 2, y - sz / 2, sz, sz);
  }
  ctx.globalAlpha = 1;
}

function draw(t, rot) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  ctx.globalCompositeOperation = 'source-over';
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, W, H);
  const h = cur.hue;
  const Rr = R * (1 - cur.shrink + voice * 0.035 + 0.012 * Math.sin(t * 1.5));
  const energy = cur.amp + voice * 0.5;
  const sprite = getSprite(h);
  ctx.globalCompositeOperation = 'lighter';
  const py = drawPlatform(t, Rr, h);
  drawAxes(py, h);
  computeRings(t, Rr);
  drawRings(false, h);
  ctx.globalCompositeOperation = 'source-over';
  drawSphere(t, rot, Rr, h, energy, sprite);
  ctx.globalCompositeOperation = 'lighter';
  drawRings(true, h);
  drawComets(t, sprite, Rr / 110);
  drawSparkles(t, Rr, sprite);
  ctx.globalCompositeOperation = 'source-over';
}

let demo = false, demoI = 0, demoT = 0;
const DEMO_SEQ = [['idle', 3], ['listening', 3.5], ['thinking', 4.5], ['speaking', 5.5]];
let lastSent = null;
function notifyState(name) {
  if (name === lastSent) return;
  if (window.pywebview && pywebview.api && pywebview.api.state_changed) {
    lastSent = name;
    pywebview.api.state_changed(name);
  }
}
function applyState(name) {
  if (!STATES[name]) return;
  target = name;
  notifyState(name);
  const labels = { idle: 'Freeda', listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking' };
  $('name').textContent = labels[name];
  document.querySelectorAll('.mode').forEach(b => b.classList.toggle('on', b.dataset.s === name));
  $('mic').classList.toggle('on', name === 'listening');
}
function pick(name) { demo = false; applyState(name); }
function setState(name) { pick(name); }
function toggleMic() { pick(target === 'listening' ? 'idle' : 'listening'); }
// Replies and status text are shown in the mini orb's reasoning card instead.
function setSub(text, isErr) {}

let busy = false;
async function submit(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; demo = false;
  $('q').value = '';
  let res;
  try { res = await pywebview.api.ask(text); }
  catch (e) { res = { reply: '', error: String(e) }; }
  if (res && res.busy) {                   // another request (e.g. from the launcher orb) is running
    busy = true;
    return;
  }
  if (!res || res.error || !res.reply) {
    applyState('idle');
    busy = false;
    return;
  }
  // Python drives speaking -> idle (it knows when the voice finishes) and clears `busy`.
}

// ---- called from Python (assistant.py) so the launcher orb and this orb stay in step
function remoteState(name) { demo = false; applyState(name); if (name === 'idle') busy = false; }
function remoteBusy(on) { busy = !!on; }
function remoteSub(text, isErr) {
  setSub(text, isErr);
}
function setActivity(text) { if (busy && target === 'thinking') setSub(text, false); }

// ---- Brain / Work modes (Python keeps and persists them; they decide how Freeda answers)
const MODES = { brain: false, work: false };
function renderModes(info) {
  if (!info) return;
  MODES.brain = !!info.brain; MODES.work = !!info.work;
  $('mBrain').classList.toggle('on', MODES.brain);
  $('mWork').classList.toggle('on', MODES.work);
  $('mBrain').setAttribute('aria-pressed', MODES.brain);
  $('mWork').setAttribute('aria-pressed', MODES.work);
  if (info.label) $('route').textContent = info.label;
}
async function toggleMode(which) {
  MODES[which] = !MODES[which];
  renderModes({ brain: MODES.brain, work: MODES.work });
  try { renderModes(await pywebview.api.set_modes(MODES.brain, MODES.work)); } catch (e) {}
}
window.addEventListener('pywebviewready', async () => {
  try { renderModes(await pywebview.api.get_modes()); } catch (e) {}
});
$('q').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') submit($('q').value);
  if (e.key === 'Escape') $('q').blur();
});
document.querySelectorAll('.chip').forEach(c =>
  c.addEventListener('click', () => submit(c.textContent)));
document.addEventListener('keydown', (e) => {
  if (document.activeElement === $('q')) return;
  const map = { '1': 'idle', '2': 'listening', '3': 'thinking', '4': 'speaking' };
  if (map[e.key]) pick(map[e.key]);
  if (e.key === '0') { demo = !demo; demoT = 0; }
  if (e.key === 'l' || e.key === 'L') pywebview.api.relayout();
});

let last = performance.now(), t = 0, rot = 0;
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now; t += dt;
  if (demo) {
    demoT += dt;
    if (demoT >= DEMO_SEQ[demoI][1]) { demoI = (demoI + 1) % DEMO_SEQ.length; demoT = 0; }
    applyState(DEMO_SEQ[demoI][0]);
  }
  const k = 1 - Math.exp(-dt * 2.5);
  const S = STATES[target];
  for (const key in S) cur[key] += (S[key] - cur[key]) * k;
  updateVoice(t, dt, target);
  rot += dt * cur.spin;
  document.documentElement.style.setProperty('--h', cur.hue.toFixed(1));
  draw(t, rot);
  const level = clamp(cur.wave * 0.3 + voice * 0.8, 0, 1);
  drawWave(w1, t, level, cur.hue, 40);
  drawWave(w2, t, level, cur.hue, 34);
  requestAnimationFrame(frame);
}
applyState('idle');
requestAnimationFrame(frame);
</script>
</body></html>
"""
