"""The large Freeda AI Orb widget (page). Its JS bridge and the turn logic live in assistant.py.

The stage is a stack of five layers, back to front:
  ring   the circuit rings, sliced into plates that orbit the centre (clockwise / anticlockwise)
  dots   a contained, rotating cloud of particles with a live network between them
  orb    the glass globe (with its platform and orbit lines)
  face   Freeda's silhouette, lit by the state (tint, glows, scan, ripples, node waves)
  orbit  tilted 3D particle belts around Freeda's head, drawn ON TOP of everything,
         with a bright comet head and a long fading tail — same vocabulary as the
         mini face's ORBITS, but scaled to the orb's particle rotation radius.

Turn layers on/off with the Ring / Dots / Orb / Face / Orbit buttons in the top bar,
the keys R D O F B, or cycle presets with V. Needs freeda-face.png and freeda-rings.png
next to this file.
"""
from __future__ import annotations

from assistant import OrbApi, set_close_callback  # noqa: F401  (re-exported for freeda.py)

ORB_PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<script>if (location.search.indexOf('mobile') !== -1) window.__freedaMobile = true;</script>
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
#lyrs { display: flex; gap: 4px; margin: 0 2px; }
.lyr {
  height: 22px; padding: 0 8px; border-radius: 6px; cursor: pointer;
  font-size: 10px; font-family: inherit; letter-spacing: .02em;
  color: #6f86ad; background: rgba(8,16,36,.7); border: 1px solid rgba(120,170,255,.2);
  transition: all .2s;
}
.lyr:hover { color: #fff; background: rgba(40,100,200,.45); }
.lyr.on { color: #dff0ff; border-color: hsla(var(--h), 100%, 72%, .75); background: rgba(30,80,170,.45);
          box-shadow: 0 0 10px hsla(var(--h), 100%, 62%, .35); }
#close {
  width: 22px; height: 22px; border-radius: 6px; cursor: pointer; font-size: 10px;
  color: #9fb4d8; background: rgba(8,16,36,.7); border: 1px solid rgba(120,170,255,.3);
}
#close:hover { color: #fff; background: rgba(248,113,113,.4); }
#stage { flex: 1; position: relative; min-height: 0; }
#c { position: absolute; inset: 0; display: block; z-index: 2; pointer-events: none; }
#core {
  position: absolute; transform: translate(-50%, -50%); text-align: center;
  width: calc(var(--R) * 1.5); pointer-events: none; z-index: 3;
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
#dictate {
  flex: none; width: 38px; height: 38px; border-radius: 50%; cursor: pointer;
  background: rgba(20,60,130,.45); border: 1px solid rgba(110,175,255,.65);
  display: flex; align-items: center; justify-content: center; padding: 0;
  transition: all .2s;
}
#dictate:hover { background: rgba(40,100,200,.55); }
#dictate.on { background: hsla(280,90%,50%,.35); border-color: hsl(280,95%,65%); box-shadow: 0 0 14px hsla(280,95%,60%,.6); }
#dictate svg { width: 17px; height: 17px; fill: none; stroke: #bfe0ff; stroke-width: 1.8; stroke-linecap: round; }
#q {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: #eaf2ff; font-size: 14px; font-family: inherit;
  user-select: text; -webkit-user-select: text;
}
#q::placeholder { color: #8fa6cc; }
#w2 { flex: none; width: 84px; height: 30px; }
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
  <div id="lyrs">
    <button class="lyr" data-l="ring"  onclick="toggleLayer('ring')"  title="Circuit rings (R)">Ring</button>
    <button class="lyr" data-l="dots"  onclick="toggleLayer('dots')"  title="Particle cloud (D)">Dots</button>
    <button class="lyr" data-l="orb"   onclick="toggleLayer('orb')"   title="Orb (O)">Orb</button>
    <button class="lyr" data-l="face"  onclick="toggleLayer('face')"  title="Freeda (F)">Face</button>
    <button class="lyr" data-l="orbit" onclick="toggleLayer('orbit')" title="Orbit belt (B)">Orbit</button>
  </div>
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
    <button id="dictate" title="Dictate query (records 5s)" onclick="startDictation()">
      <svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg>
    </button>
    <input id="q" type="text" placeholder="Ask Freeda anything…" autocomplete="off" spellcheck="false">
    <canvas id="w2"></canvas>
    <button id="send" onclick="submit($('q').value)" title="Send">
      <svg viewBox="0 0 24 24"><path d="M4 6l7 6-7 6V6zm9 0l7 6-7 6V6z"/></svg>
    </button>
  </div>

  <div id="modes">
    <button id="mBrain" class="modebtn brain" onclick="toggleMode('brain')"
      title="Brain: Freeda reasons through PyClaw (no tools). With Work too, she uses TokenHarbor.">
      <span class="mi"><svg viewBox="0 0 24 24"><path d="M9.5 3A2.5 2.5 0 0 0 7 5.5v.2A3 3 0 0 0 5 8.5a3 3 0 0 0 .8 2A3 3 0 0 0 5 13a3 3 0 0 0 1.6 2.6A2.8 2.8 0 0 0 9.5 19 2.5 2.5 0 0 0 12 16.5v-12A2.5 2.5 0 0 0 9.5 3z"/><path d="M14.5 3A2.5 2.5 0 0 1 17 5.5v.2a3 3 0 0 1 2 2.8 3 3 0 0 1-.8 2A3 3 0 0 1 19 13a3 3 0 0 1-1.6 2.6 2.8 2.8 0 0 1-2.9 3.4 2.5 2.5 0 0 1-2.5-2.5"/><path d="M9 9h1.5M13.5 12H15"/></svg></span>
      <span>Brain</span>
    </button>
    <button id="mWork" class="modebtn work" onclick="toggleMode('work')"
      title="Work: Freeda can use tools (files, web, ...).">
      <span class="mi"><svg viewBox="0 0 24 24"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg></span>
      <span>Work</span>
    </button>
    <button id="mCode" class="modebtn code" onclick="toggleMode('code')"
      title="Code: Freeda uses OpenCode for coding tasks.">
      <span class="mi"><svg viewBox="0 0 24 24"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg></span>
      <span>Code</span>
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
const lerp = (a, b, t) => a + (b - a) * t;
const hsla = (h, s, l, a) => 'hsla(' + h.toFixed(1) + ',' + s + '%,' + l + '%,' + clamp(a, 0, 1).toFixed(3) + ')';
function mulberry32(a) {
  return function () {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

const stage = $('stage'), cv = $('c'), mainCtx = cv.getContext('2d');
let ctx = mainCtx;
const w1 = $('w1'), w2 = $('w2');
let W = 0, H = 0, DPR = 1, CX = 0, CY = 0, R = 100;

// ---------------------------------------------------------------------------
// Layers (back to front): ring, dots, orb, face, orbit. Orbit composites LAST
// so the belt sits in front of her face and the globe; the back half of each
// ring is dimmed so it still reads as passing behind her.
// ---------------------------------------------------------------------------
const LKEYS = ['ring', 'dots', 'orb', 'face', 'orbit'];
// The phone app supplies its own background, so it hides the glass globe
// layer and keeps Freeda, the particles and the orbit belt.
const MOBILE_ORB_HIDDEN = !!window.__freedaMobile;
// The orb is hosted in a small view and upscaled by the compositor anyway, so a
// 2x backing store buys little and costs every layer four times the pixel work.
// That pixel work is the dominant frame cost on a TV-class GPU.
const MAX_DPR = MOBILE_ORB_HIDDEN ? 1 : 2;
// On the phone/TV build every layer is fully on, so the per-layer buffers only
// exist to be composited straight away; see the layer loop in frame().
const SINGLE_CANVAS = MOBILE_ORB_HIDDEN;
const LAYERS = {};
for (const k of LKEYS) {
  const c = document.createElement('canvas');
  const hidden = MOBILE_ORB_HIDDEN && k === 'orb';
  LAYERS[k] = { on: !hidden, a: hidden ? 0 : 1, cv: c, ctx: c.getContext('2d') };
}
try {
  const saved = JSON.parse(localStorage.getItem('freeda.layers') || 'null');
  if (saved) for (const k of LKEYS) if (typeof saved[k] === 'boolean') { LAYERS[k].on = saved[k]; LAYERS[k].a = saved[k] ? 1 : 0; }
  if (MOBILE_ORB_HIDDEN) { LAYERS.orb.on = false; LAYERS.orb.a = 0; }
  else if (!LKEYS.some((k) => LAYERS[k].on)) LAYERS.orb.on = true;
} catch (e) { /* storage unavailable */ }
const PRESETS = [
  ['ring', 'dots', 'orb', 'face', 'orbit'],
  ['orbit'],
  ['ring'],
  ['dots'],
  ['orb'],
  ['face'],
];
function applyLayers() {
  document.querySelectorAll('.lyr').forEach((b) => b.classList.toggle('on', LAYERS[b.dataset.l].on));
  try { localStorage.setItem('freeda.layers', JSON.stringify(Object.fromEntries(LKEYS.map((k) => [k, LAYERS[k].on])))); } catch (e) { /* ignore */ }
}
function toggleLayer(k) {
  if (MOBILE_ORB_HIDDEN && k === 'orb') return;
  LAYERS[k].on = !LAYERS[k].on;
  if (MOBILE_ORB_HIDDEN) LAYERS.orb.on = false;
  else if (!LKEYS.some((x) => LAYERS[x].on)) LAYERS.orb.on = true;
  applyLayers();
}
function cycleView() {
  const cur = PRESETS.findIndex((p) => LKEYS.every((k) => LAYERS[k].on === p.includes(k)));
  const next = PRESETS[(cur + 1) % PRESETS.length];
  for (const k of LKEYS) LAYERS[k].on = next.includes(k) && !(MOBILE_ORB_HIDDEN && k === 'orb');
  applyLayers();
}

// The art (face + rings) shares one 1108 x 960 space; everything is mapped from it.
const ART_W = 1108, ART_H = 960, ART_CX = 543, ART_CY = 459;
let S = 0.4, OX = 0, OY = 0;
function artMap() {
  S = Math.min(W / ART_W, H / ART_H) * 0.98;
  OX = W / 2 - ART_CX * S; OY = H * 0.5 - ART_CY * S;
}

const faceTmp = document.createElement('canvas'), ftx = faceTmp.getContext('2d');
const bloomCv = document.createElement('canvas'), bctx = bloomCv.getContext('2d');

function sizeCanvas(c) {
  const dpr = Math.min(MAX_DPR, window.devicePixelRatio || 1);
  c._dpr = dpr;
  c.width = Math.max(1, Math.floor(c.clientWidth * dpr));
  c.height = Math.max(1, Math.floor(c.clientHeight * dpr));
}
function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h) return;
  DPR = Math.min(MAX_DPR, window.devicePixelRatio || 1);
  W = w; H = h;
  cv.width = Math.max(1, Math.floor(W * DPR));
  cv.height = Math.max(1, Math.floor(H * DPR));
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  for (const k of LKEYS) { LAYERS[k].cv.width = cv.width; LAYERS[k].cv.height = cv.height; }
  faceTmp.width = cv.width; faceTmp.height = cv.height;
  bloomCv.width = Math.max(1, Math.ceil(W / 5)); bloomCv.height = Math.max(1, Math.ceil(H / 5));
  CX = W / 2; CY = H * 0.42;
  R = Math.min(W / 3.7, H * 0.29);
  document.documentElement.style.setProperty('--R', R.toFixed(1) + 'px');
  $('core').style.left = CX + 'px';
  $('core').style.top = CY + 'px';
  sizeCanvas(w1); sizeCanvas(w2);
  artMap();
}
let resizeTries = 0;
function ensureResize() {
  resize();
  if ((!W || !H) && resizeTries++ < 60) setTimeout(ensureResize, 50);
}
window.__freedaResize = ensureResize;
window.addEventListener('resize', resize);
window.addEventListener('load', ensureResize);
if ('ResizeObserver' in window) new ResizeObserver(resize).observe(stage);
requestAnimationFrame(ensureResize);

const faceImg = new Image(), ringImg = new Image();
let faceReady = false, ringReady = false;
faceImg.onload = () => { faceReady = true; };
ringImg.onload = () => { ringReady = true; retint(cur.hue, true); };
faceImg.src = 'freeda-face.png';
ringImg.src = 'freeda-rings.png';

const STATES = {
  idle:      { hue: 214, light: 62, amp: 0.10, spin: 0.16, arc: 0.35, web: 0.55, ring: 0.50, glow: 0.75, rim: 0.80, shrink: 0.00, twist: 0, wave: 0.10, plat: 0.55, lit: 0.10, fw: 0.30, fs: 110, spark: 0.00 },
  listening: { hue: 192, light: 64, amp: 0.18, spin: 0.28, arc: 0.60, web: 0.70, ring: 0.65, glow: 0.90, rim: 1.00, shrink: 0.04, twist: 0, wave: 0.55, plat: 0.80, lit: 0.24, fw: 0.60, fs: 230, spark: 0.00 },
  thinking:  { hue: 268, light: 66, amp: 0.30, spin: 1.00, arc: 1.60, web: 1.00, ring: 1.40, glow: 1.00, rim: 0.95, shrink: 0.02, twist: 1, wave: 0.20, plat: 0.90, lit: 0.30, fw: 0.85, fs: 380, spark: 0.55 },
  speaking:  { hue: 200, light: 62, amp: 0.20, spin: 0.42, arc: 0.80, web: 0.85, ring: 0.85, glow: 1.00, rim: 1.00, shrink: 0.00, twist: 0, wave: 1.00, plat: 1.00, lit: 0.26, fw: 0.70, fs: 300, spark: 0.00 },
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

// ---------------------------------------------------------------------------
// ORBIT layer: tilted 3D belts around Freeda's head. Sized to the orb's
// particle-rotation radius (GR * 1.30) and grown to frame her head when the
// face/ring layers are on. Drawn ON TOP of everything, with the back arc
// dimmed and the front arc + comet head blown out bright.
// ---------------------------------------------------------------------------
const ORBIT_CFG = [
  // R is the *stacked* radius in art px; solo radius comes from GR. hueOff tints per ring.
  { R: 540, roll: -0.42, pitch: 0.30, a0: 0.40, sp:  0.55, len: 2.3, hueOff:   0 },
  { R: 500, roll:  0.34, pitch: 0.36, a0: 2.60, sp: -0.42, len: 2.0, hueOff:  30 },
  { R: 460, roll: -0.12, pitch: 0.52, a0: 4.40, sp:  0.33, len: 1.7, hueOff: -20 },
];
const ORBIT_SEG = 56;                       // samples per ring arc
const ORBIT_TAIL = 10;                      // tail particles behind each head
// Drawing a tail segment per stroke means ~560 strokes a frame, which is the
// single biggest cost on a TV-class GPU. Segments are instead grouped into this
// many brightness/width levels and each level is stroked as one path.
// Buckets are per ring as well as per level: each ring carries its own hueOff
// tint, so rings cannot share a path.
const ORBIT_LEVELS = 12;
const ORBIT_BUCKETS = ORBIT_CFG.map(() => Array.from({ length: ORBIT_LEVELS }, () => []));
// Same trick for the particle web: one path per brightness level.
const WEB_LEVELS = 16;
const WEB_MAX_ALPHA = 0.52;                 // (1 - d/lim) * 0.4 * (0.3 + q) at d = 0, q = 1
const WEB_BUCKETS = Array.from({ length: WEB_LEVELS }, () => []);
// A stroked segment is the expensive primitive on TV-class GPUs: cost tracks the
// number of segments (and their total length), not the number of stroke() calls.
// An all-pairs radius test emits well over a thousand of them, so the web is a
// k-nearest-neighbour graph instead — the shortest links carry the texture.
const WEB_LINKS = 5;                        // neighbours kept per particle
const ORBIT_HEAD = [535, 384];              // art px anchor (lifted 16px up to centre on her face)
const ORBIT_Y_OFFSET = 0;                   // extra lift if you want to nudge further
const SOLO_RADIUS_FACTOR = 1.30;            // solo orbit radius = GR * this (~= particle rotation radius)
const orbitPts = ORBIT_CFG.map(() => new Float32Array((ORBIT_SEG + 1) * 3));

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
// A hotter, tighter core sprite just for comet heads.
const hotCache = new Map();
function getHotSprite(h) {
  const key = Math.round(h / 2);
  let c = hotCache.get(key);
  if (c) return c;
  c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0.00, 'rgba(255,255,255,1)');
  grad.addColorStop(0.10, 'hsla(' + (key * 2) + ',100%,88%,1)');
  grad.addColorStop(0.30, 'hsla(' + (key * 2) + ',100%,72%,0.9)');
  grad.addColorStop(0.62, 'hsla(' + (key * 2) + ',100%,60%,0.25)');
  grad.addColorStop(1.00, 'hsla(' + (key * 2) + ',100%,55%,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  hotCache.set(key, c);
  return c;
}

// Soft additive glows: the particle halo and the mobile bloom stand-in are both
// large radial gradients. Rebuilding and rasterising one of those every frame is
// expensive on a TV-class GPU (together they were ~10 ms a frame), while a
// stretched sprite blit is close to free. The falloff is cached as a small
// sprite and stretched to whatever radius is needed.
const glowCache = new Map();
function getGlowSprite(h, light, inner) {
  const key = Math.round(h / 4) + '|' + Math.round(light) + '|' + Math.round(inner * 6);
  let c = glowCache.get(key);
  if (c) return c;
  c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  const hue = Math.round(h / 4) * 4;
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  const i0 = Math.min(0.9, Math.round(inner * 6) / 6);
  grad.addColorStop(0, hsla(hue, 100, light, 1));
  if (i0 > 0.02) grad.addColorStop(i0, hsla(hue, 100, light, 1));
  grad.addColorStop(1, hsla(hue, 100, light - 8, 0));
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  glowCache.set(key, c);
  return c;
}
// Additive blit of a cached glow, centred on (cx, cy) with the given radius.
function drawGlow(cx, cy, radius, h, light, inner, alpha) {
  if (radius <= 1 || alpha <= 0.004) return;
  const prev = ctx.globalCompositeOperation, prevA = ctx.globalAlpha;
  ctx.globalCompositeOperation = 'lighter';
  ctx.globalAlpha = clamp(alpha, 0, 1);
  ctx.drawImage(getGlowSprite(h, light, inner), cx - radius, cy - radius, radius * 2, radius * 2);
  ctx.globalAlpha = prevA; ctx.globalCompositeOperation = prev;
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

let GX = 0, GY = 0, GR = 100, stackT = 0, faceA = 0, ringA = 0;
let ringGain = 1, ringScale = 1;
function updateGeo() {
  GX = lerp(W / 2, OX + ART_CX * S, stackT);
  GY = lerp(H * 0.42, OY + 440 * S, stackT);
  GR = lerp(R, 372 * S, stackT);
}

function updatePending(nodes, t) {
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    if (n.pending && t >= n.wake) {
      n.pending = false; n.f = 1;
      if (n.hop > 0) for (const b of n.nb) if (b.f < 0.25 && !b.pending) { b.pending = true; b.wake = t + 0.05 + Math.random() * 0.06; b.hop = n.hop - 1; }
    }
  }
}
function igniteRandom(nodes, t, dt, rate, hop) {
  if (rate > 0.02 && Math.random() < rate * dt * 12) {
    const n = nodes[(Math.random() * nodes.length) | 0];
    if (!n.pending) { n.pending = true; n.wake = t; n.hop = hop; }
  }
}

const SEAMS = [[139,141,143,143,144,144,144,144,144,145,145,145,144,145,146,148,148,149,149,149,149,149,147,146,144,143,142,141,141,141,140,137,134,134,136,138,138,138,138,138,138,138,138,138,138,138,139,140,141,141,141,143,143,142,138,136,133,133,134,135,134,133,134,137,140,140,140,140,140,139,139,139,139,138,138,138,138,137,137,136,136,136,136,136,137,137,136,136,136,136,136,136,136,136,134,133,132,132,132,132,132,133,133,133,134,136,141,145,147,149,150,151,149,146,143,140,137,134,133,136],[221,221,221,221,221,221,221,221,221,221,221,221,221,221,221,221,220,218,216,215,215,215,215,215,215,215,215,216,216,216,216,216,216,216,216,216,216,216,216,216,216,216,216,216,216,217,218,220,220,220,220,220,221,221,222,222,222,222,222,222,221,219,218,218,218,218,215,211,209,209,209,209,209,209,209,209,209,209,209,209,209,209,209,209,209,208,208,208,208,208,208,208,208,208,208,208,209,209,209,209,209,209,209,209,209,209,210,212,215,217,217,217,216,216,215,215,216,218,220,221],[260,260,260,260,260,260,260,260,260,260,260,258,257,256,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,257,256,254,253,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,252,251,251,251,251,251,251,251,251,251,251,251,251,251,251,253,255,258,260,261,261,261,260,260,260,260],[299,299,299,299,299,299,299,300,302,302,298,295,294,295,294,292,292,291,291,292,292,292,292,292,292,292,292,292,293,296,298,298,299,301,302,302,299,296,294,294,294,294,294,294,294,294,294,293,291,292,294,293,292,294,295,295,295,295,295,295,295,295,295,295,295,295,295,295,295,293,290,288,288,287,288,292,295,296,296,297,300,305,307,307,307,307,307,307,307,307,307,307,307,307,307,307,306,305,304,304,304,304,304,302,297,292,289,290,291,292,292,294,296,297,299,300,300,299,299,299],[348,347,345,344,345,346,349,351,354,355,356,356,356,356,356,356,355,353,348,345,342,340,339,339,339,339,339,339,339,339,339,339,339,339,339,339,339,339,339,340,344,348,350,353,356,358,358,358,358,359,360,362,361,358,352,348,346,346,345,345,346,346,346,346,346,347,349,352,354,356,357,357,357,357,357,357,357,354,351,349,348,348,347,347,347,347,347,347,347,347,347,347,347,347,347,347,347,347,347,347,347,348,350,353,354,354,354,354,354,354,354,354,354,353,352,351,349,349,349,349],[418,418,419,418,418,417,417,416,414,413,415,417,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,418,417,416,416,417,418,419,419,419,419,419,419,419,419,419,419,419,419,419,419,419,419,419,419,418,418,418,418,418,418,418,418,418,417,416,414,413,413,413,413,413,413,413,413,413,413,413,413,413,413,413,413,414,414,413,412,412,412,412,414,415,416,416,417,417,417,417,417,417,417,417,417,418,418,419,419,419],[444,444,445,446,446,446,446,446,447,447,448,448,449,449,449,449,449,450,450,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,451,450,448,448,448,448,447,446,446,445,444,442,441,440,439,439,438,437,437,437,436,435,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,434,435,436,437,437,438,439,439,440,440,442,443,444,444]];
const BAND_SPEED = [0.50, -0.30, 0.22, -0.17, 0.12, -0.09, 0.07, -0.045];
const bandAng = new Float32Array(BAND_SPEED.length);
const bandPaths = [];
(function buildBandPaths() {
  const n = SEAMS[0].length;
  for (let b = 0; b <= SEAMS.length; b++) {
    const p = new Path2D();
    const outer = b < SEAMS.length ? SEAMS[b] : null, inner = b > 0 ? SEAMS[b - 1] : null;
    for (let i = 0; i <= n; i++) {
      const a = (i % n) / n * TAU, r = outer ? outer[i % n] : 760;
      const x = ART_CX + Math.cos(a) * r, y = ART_CY + Math.sin(a) * r;
      if (i) p.lineTo(x, y); else p.moveTo(x, y);
    }
    p.closePath();
    if (inner) {
      for (let i = n; i >= 0; i--) {
        const a = (i % n) / n * TAU, r = inner[i % n];
        const x = ART_CX + Math.cos(a) * r, y = ART_CY + Math.sin(a) * r;
        if (i === n) p.moveTo(x, y); else p.lineTo(x, y);
      }
      p.closePath();
    }
    bandPaths.push(p);
  }
})();
const ringTint = document.createElement('canvas');
let tintHue = -999;
function retint(h, force) {
  if (!ringReady || (!force && Math.abs(h - tintHue) < 1.5)) return;
  tintHue = h;
  ringTint.width = ringImg.naturalWidth; ringTint.height = ringImg.naturalHeight;
  const g = ringTint.getContext('2d');
  g.globalCompositeOperation = 'source-over';
  g.drawImage(ringImg, 0, 0);
  g.globalCompositeOperation = 'source-in';
  g.fillStyle = hsla(h, 100, 68, 1);
  g.fillRect(0, 0, ringTint.width, ringTint.height);
}
function drawRingLayer(t, dt, h) {
  if (!ringReady) return;
  retint(h);
  const gain = clamp(0.5 + 0.3 * Math.min(1, cur.ring) + voice * 0.25, 0, 1);
  ctx.globalAlpha = gain;
  for (let b = 0; b < bandPaths.length; b++) {
    bandAng[b] += dt * BAND_SPEED[b] * (0.35 + 0.65 * cur.ring);
    ctx.save();
    ctx.translate(OX, OY); ctx.scale(S, S);
    ctx.translate(ART_CX, ART_CY); ctx.rotate(bandAng[b]); ctx.translate(-ART_CX, -ART_CY);
    ctx.clip(bandPaths[b], 'evenodd');
    ctx.drawImage(ringTint, 0, 0, ART_W, ART_H);
    ctx.restore();
  }
  ctx.globalAlpha = 1;
  const cx = OX + ART_CX * S, cy = OY + ART_CY * S, sp = getSprite(h);
  const sz = 150 * S * (1 + voice * 0.35 + 0.05 * Math.sin(t * 2));
  ctx.globalCompositeOperation = 'lighter';
  ctx.globalAlpha = clamp(0.8 + voice * 0.2, 0, 1);
  ctx.drawImage(sp, cx - sz / 2, cy - sz / 2, sz, sz);
  const len = 120 * S * (1 + voice * 0.5);
  for (const v of [[1, 0], [0, 1]]) {
    const g = ctx.createLinearGradient(cx - v[0] * len, cy - v[1] * len, cx + v[0] * len, cy + v[1] * len);
    g.addColorStop(0, hsla(h, 100, 80, 0)); g.addColorStop(0.5, hsla(h, 100, 86, 0.7)); g.addColorStop(1, hsla(h, 100, 80, 0));
    ctx.strokeStyle = g; ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.moveTo(cx - v[0] * len, cy - v[1] * len); ctx.lineTo(cx + v[0] * len, cy + v[1] * len); ctx.stroke();
  }
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
}

// Particle cloud ported from the workspace left panel (its `drawDots`): a sparse,
// slowly turning spherical shell of points joined by proximity lines, instead of
// the old gaussian-blob cluster. Motion and energy follow the orb state so it
// stays in step with the rest of the widget; the signature matches the layer
// contract draw(t, dt, h).
const DOTS_STATE = { idle: [0.50, 0.15], listening: [0.80, 0.28], thinking: [1.50, 0.55], speaking: [0.90, 0.70] };
const Dots = (function () {
  const P = Array.from({ length: 140 }, () => {
    const u = Math.random() * 2 - 1, th = Math.random() * TAU;
    const r = Math.cbrt(Math.random()) * 0.9 + 0.1, s = Math.sqrt(1 - u * u);
    return [Math.cos(th) * s * r, u * r, Math.sin(th) * s * r];
  });
  let rot = 0, spin = DOTS_STATE.idle[0], glow = DOTS_STATE.idle[1];
  // Reusable scratch for the neighbour search: per-particle nearest indices and a
  // pair "seen" matrix so a mutual choice is only stroked once.
  const NP = P.length;
  const NB = new Int16Array(NP * WEB_LINKS);
  const SEEN = new Uint8Array(NP * NP);

  function draw(t, dt, h) {
    const goal = DOTS_STATE[target] || DOTS_STATE.idle, k = 1 - Math.exp(-dt * 5);
    spin += (goal[0] - spin) * k; glow += (goal[1] - glow) * k;
    rot += dt * spin * 0.9;
    const v = clamp(Math.max(voice, cur.wave * 0.35), 0, 1);
    const Rr = GR * 1.08, c = Math.cos(rot), s = Math.sin(rot), ct = Math.cos(0.3), sn = Math.sin(0.3);
    const scale = clamp(GR / 150, 0.8, 1.6);
    const pr = [];
    for (let i = 0; i < P.length; i++) {
      const p = P[i];
      const x = p[0] * c + p[2] * s, z = -p[0] * s + p[2] * c;
      const y = p[1] * ct - z * sn, z2 = p[1] * sn + z * ct;
      const grow = 1 + v * 0.07 * Math.sin(p[1] * 9 - t * 11);
      pr.push([GX + x * Rr * grow, GY + y * Rr * grow, (z2 + 1) / 2]);
    }
    ctx.globalCompositeOperation = 'lighter';
    // An additive radial glow whose radius reaches past the canvas edge is cut
    // off by the rectangular canvas, which reads as a bright square around the
    // orb. Clamp the radius so it fades out inside the view, and blit a cached
    // falloff sprite rather than rasterising the gradient every frame.
    const haloR = Math.max(Rr * 0.4 + 1, Math.min(Rr * 2, Math.min(GX, GY, W - GX, H - GY) * 0.98));
    drawGlow(GX, GY, haloR, h, 55, (Rr * 0.4) / haloR, 0.20 + glow * 0.30);
    const lim = Rr * 0.42, lim2 = lim * lim;
    ctx.lineWidth = 0.8 * scale;
    // Nearest WEB_LINKS neighbours per particle (O(n^2) in JS, which is far
    // cheaper than the strokes it saves), then one link per unique pair.
    const np = pr.length;
    for (let i = 0; i < np; i++) {
      const ax = pr[i][0], ay = pr[i][1];
      let d1 = lim2, j1 = -1, d2 = lim2, j2 = -1, d3 = lim2, j3 = -1, d4 = lim2, j4 = -1, d5 = lim2, j5 = -1;
      for (let j = 0; j < np; j++) {
        if (j === i) continue;
        const dx = ax - pr[j][0], dy = ay - pr[j][1], dd = dx * dx + dy * dy;
        if (dd >= d5) continue;
        if (dd < d1) { d5 = d4; j5 = j4; d4 = d3; j4 = j3; d3 = d2; j3 = j2; d2 = d1; j2 = j1; d1 = dd; j1 = j; }
        else if (dd < d2) { d5 = d4; j5 = j4; d4 = d3; j4 = j3; d3 = d2; j3 = j2; d2 = dd; j2 = j; }
        else if (dd < d3) { d5 = d4; j5 = j4; d4 = d3; j4 = j3; d3 = dd; j3 = j; }
        else if (dd < d4) { d5 = d4; j5 = j4; d4 = dd; j4 = j; }
        else { d5 = dd; j5 = j; }
      }
      NB[i * 5] = j1; NB[i * 5 + 1] = j2; NB[i * 5 + 2] = j3; NB[i * 5 + 3] = j4; NB[i * 5 + 4] = j5;
    }
    for (let b = 0; b < WEB_LEVELS; b++) WEB_BUCKETS[b].length = 0;
    SEEN.fill(0);
    for (let i = 0; i < np; i++) {
      const ax = pr[i][0], ay = pr[i][1], az = pr[i][2];
      for (let n = 0; n < WEB_LINKS; n++) {
        const j = NB[i * WEB_LINKS + n];
        if (j < 0) continue;
        const key = i < j ? i * np + j : j * np + i;
        if (SEEN[key]) continue;
        SEEN[key] = 1;
        const q = pr[j];
        const dx = ax - q[0], dy = ay - q[1], d2 = dx * dx + dy * dy;
        const a = (1 - Math.sqrt(d2) / lim) * 0.4 * (0.3 + (az + q[2]) / 2);
        WEB_BUCKETS[Math.min(WEB_LEVELS - 1, (a / WEB_MAX_ALPHA * WEB_LEVELS) | 0)].push(ax, ay, q[0], q[1]);
      }
    }
    for (let b = 0; b < WEB_LEVELS; b++) {
      const bk = WEB_BUCKETS[b];
      if (!bk.length) continue;
      ctx.strokeStyle = hsla(h, 100, 70, (b + 0.5) / WEB_LEVELS * WEB_MAX_ALPHA);
      ctx.beginPath();
      for (let i = 0; i < bk.length; i += 4) { ctx.moveTo(bk[i], bk[i + 1]); ctx.lineTo(bk[i + 2], bk[i + 3]); }
      ctx.stroke();
    }
    for (let i = 0; i < pr.length; i++) {
      const q = pr[i];
      ctx.fillStyle = hsla(h, 100, 78, 0.2 + 0.8 * q[2]);
      ctx.beginPath(); ctx.arc(q[0], q[1], (0.6 + 1.7 * q[2]) * scale, 0, TAU); ctx.fill();
    }
    ctx.globalCompositeOperation = 'source-over';
  }
  return { draw: draw };
})();

function computeRings(t, Rr) {
  for (let k = 0; k < RINGS.length; k++) {
    const rg = RINGS[k];
    const tx = rg.tx + 0.06 * Math.sin(t * 0.5 + rg.ph);
    const rz = rg.rz + 0.14 * Math.sin(t * 0.33 + rg.ph * 1.3);
    const cxr = Math.cos(tx), sxr = Math.sin(tx), crz = Math.cos(rz), srz = Math.sin(rz);
    for (let b = 0; b < BAND.length; b++) {
      const P = ringPts[k][b], rr = rg.r * ringScale * (1 + BAND[b]);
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
      ctx.strokeStyle = hsla(k === 1 ? h + 45 : h, 100, k === 1 ? 70 : 72, base * BAND_A[b] * kBright * Math.min(1, cur.ring) * ringGain);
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
      ctx.globalAlpha = clamp(comet * Math.min(1, cur.ring) * ringGain * (P.z[i] > 0 ? 1 : 0.5), 0, 1);
      ctx.drawImage(sprite, P.x[i] - sz / 2, P.y[i] - sz / 2, sz, sz);
    }
  }
  ctx.globalAlpha = 1;
}

function drawPlatform(t, h, py, rx, pa) {
  const pl = cur.plat * pa;
  ctx.save();
  ctx.translate(CX, py); ctx.scale(1, 0.2);
  const g = ctx.createRadialGradient(0, 0, 0, 0, 0, rx * 1.15);
  g.addColorStop(0, hsla(h, 100, 62, 0.40 * pl));
  g.addColorStop(0.5, hsla(h, 100, 55, 0.14 * pl));
  g.addColorStop(1, hsla(h, 100, 50, 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(0, 0, rx * 1.15, 0, TAU); ctx.fill();
  ctx.restore();
  const radii = [1, 0.84, 0.68, 0.5, 0.33, 0.17];
  for (let i = 0; i < radii.length; i++) {
    ctx.lineWidth = i === 0 ? 1.8 : 1.1;
    ctx.strokeStyle = hsla(h, 100, i < 2 ? 76 : 66, (0.85 - i * 0.1) * pl);
    ctx.beginPath(); ctx.ellipse(CX, py, rx * radii[i], rx * radii[i] * 0.2, 0, 0, TAU); ctx.stroke();
  }
  ctx.fillStyle = hsla(h, 90, 88, (0.35 + voice * 0.3) * pl);
  ctx.beginPath(); ctx.ellipse(CX, py, rx * 0.12, rx * 0.025, 0, 0, TAU); ctx.fill();
  const p = (t * 0.55) % 1;
  ctx.lineWidth = 1.2;
  ctx.strokeStyle = hsla(h, 100, 78, (1 - p) * (0.22 + voice * 0.6) * pl);
  ctx.beginPath(); ctx.ellipse(CX, py, rx * (0.3 + p * 0.95), rx * (0.3 + p * 0.95) * 0.2, 0, 0, TAU); ctx.stroke();
}

function drawAxes(py, h, pa) {
  let g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0.0, hsla(h, 100, 75, 0));
  g.addColorStop(0.12, hsla(h, 100, 75, 0.30 * pa));
  g.addColorStop(0.85, hsla(h, 100, 75, 0.18 * pa));
  g.addColorStop(1.0, hsla(h, 100, 75, 0));
  ctx.fillStyle = g; ctx.fillRect(CX - 0.5, 0, 1, H);
  g = ctx.createLinearGradient(0, 0, W, 0);
  g.addColorStop(0, hsla(h, 100, 75, 0));
  g.addColorStop(0.5, hsla(h, 100, 75, 0.28 * pa));
  g.addColorStop(1, hsla(h, 100, 75, 0));
  ctx.fillStyle = g; ctx.fillRect(0, py - 0.5, W, 1);
  ctx.fillStyle = hsla(h, 100, 82, 0.9 * pa);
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
    ctx.lineWidth = ps[0] * clamp(Rr / 150, 0.8, 1.2);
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

function drawSparkles(t, Rr, sprite, spread) {
  const scale = Rr / 110;
  for (const s of SPARKS) {
    const a = s.a + t * s.sp;
    const x = CX + Math.cos(a) * s.r * spread * Rr, y = CY + Math.sin(a) * s.r * spread * Rr * s.sq * 0.85;
    const tw = 0.5 + 0.5 * Math.sin(t * 1.7 + s.ph);
    const sz = (3 + s.s * 4) * scale * 1.5;
    ctx.globalAlpha = clamp(tw * 0.8 * cur.glow, 0, 1);
    ctx.drawImage(sprite, x - sz / 2, y - sz / 2, sz, sz);
  }
  ctx.globalAlpha = 1;
}

function drawOrbLayer(t, rot) {
  const h = cur.hue;
  const Rr = GR * (1 - cur.shrink + voice * 0.035 + 0.012 * Math.sin(t * 1.5));
  const energy = cur.amp + voice * 0.5, sprite = getSprite(h);
  const pa = 1 - faceA * 0.97;
  const sCX = CX, sCY = CY;
  CX = GX; CY = GY;
  ringGain = 1 - 0.7 * ringA; ringScale = lerp(1, 0.62, stackT);
  const py = lerp(GY + GR * 1.55, OY + 853 * S, stackT), rx = lerp(GR * 1.3, 355 * S, stackT);
  ctx.globalCompositeOperation = 'lighter';
  if (pa > 0.02) { drawPlatform(t, h, py, rx, pa); drawAxes(py, h, pa); }
  computeRings(t, Rr);
  drawRings(false, h);
  ctx.globalCompositeOperation = 'source-over';
  drawSphere(t, rot, Rr, h, energy, sprite);
  ctx.globalCompositeOperation = 'lighter';
  drawRings(true, h);
  drawComets(t, sprite, Rr / 110);
  drawSparkles(t, Rr, sprite, lerp(1, 0.62, stackT));
  ctx.globalCompositeOperation = 'source-over';
  CX = sCX; CY = sCY;
}

// ---------------------------------------------------------------------------
// ORBIT layer: drawn last so it sits in front of everything. Radius glides
// between the orb's particle-rotation radius (solo) and an art-anchored ring
// that frames her head (stacked). Comet head + long bright tail per ring.
// ---------------------------------------------------------------------------
function computeOrbits(t) {
  for (let k = 0; k < ORBIT_CFG.length; k++) {
    const A = ORBIT_CFG[k];
    // Solo: ring centered on the globe, radius ~= the cloud's particle shell.
    // Stacked: ring centered on her face in art space, radius = A.R * S.
    const soloCx = GX, soloCy = GY;
    const soloR  = GR * SOLO_RADIUS_FACTOR;
    const faceCx = OX + ORBIT_HEAD[0] * S;
    const faceCy = OY + (ORBIT_HEAD[1] + ORBIT_Y_OFFSET) * S;
    const faceR  = A.R * S;
    const cx = lerp(soloCx, faceCx, stackT);
    const cy = lerp(soloCy, faceCy, stackT);
    const ringR = lerp(soloR, faceR, stackT);
    const cr = Math.cos(A.roll), sr = Math.sin(A.roll);
    const cp = Math.cos(A.pitch), sp = Math.sin(A.pitch);
    const head = A.a0 + t * A.sp * (0.35 + cur.arc * 0.9);
    const dir = A.sp > 0 ? 1 : -1;
    const buf = orbitPts[k];
    const perspDiv = ringR * 5 + 1e-3;
    for (let i = 0; i <= ORBIT_SEG; i++) {
      const a = head - dir * i * (A.len / ORBIT_SEG);
      const x0 = ringR * Math.cos(a), z0 = ringR * Math.sin(a);
      const x1 = x0 * cr, y1 = x0 * sr;
      const y2 = y1 * cp - z0 * sp, z2 = y1 * sp + z0 * cp;
      const persp = clamp(1 / (1 - z2 / perspDiv), 0.5, 2.0);
      buf[i * 3 + 0] = cx + x1 * persp;
      buf[i * 3 + 1] = cy + y2 * persp;
      buf[i * 3 + 2] = z2;
    }
  }
}

function drawOrbitArcs(t, h, front) {
  const sprite = getSprite(h);
  const hot = getHotSprite(h);
  const pulse = (0.90 + 0.10 * Math.sin(t * 2.0) + voice * 0.25) * cur.rim;
  const gain = clamp(0.65 + 0.35 * Math.min(1.4, cur.arc), 0, 1.6);
  const scale = clamp(S / 0.42, 0.75, 1.6);
  // Back half is deliberately dim so it reads as "behind her" even though the
  // whole orbit layer composites on top.
  const backDim = front ? 1.0 : 0.28;
  ctx.lineCap = 'round';
  // Brightness, width and tint all vary along an arc. Segments are gathered into
  // ORBIT_LEVELS bands and each band is stroked as one path, so an arc costs a
  // handful of strokes instead of one per sample.
  for (let k = 0; k < ORBIT_BUCKETS.length; k++)
    for (let b = 0; b < ORBIT_LEVELS; b++) ORBIT_BUCKETS[k][b].length = 0;
  for (let k = 0; k < ORBIT_CFG.length; k++) {
    const buf = orbitPts[k];
    let px = 0, py = 0;
    for (let i = 0; i <= ORBIT_SEG; i++) {
      const x = buf[i * 3], y = buf[i * 3 + 1], z = buf[i * 3 + 2];
      if ((z > 0) === front && i > 0) {
        const u = 1 - i / ORBIT_SEG;                       // 1 at head, 0 at tail end
        ORBIT_BUCKETS[k][Math.min(ORBIT_LEVELS - 1, (u * ORBIT_LEVELS) | 0)].push(px, py, x, y);
      }
      px = x; py = y;
    }
  }
  for (let k = 0; k < ORBIT_CFG.length; k++) {
    const buf = orbitPts[k], hh = h + ORBIT_CFG[k].hueOff;
    for (let b = 0; b < ORBIT_LEVELS; b++) {
      const bk = ORBIT_BUCKETS[k][b];
      if (!bk.length) continue;
      const u = (b + 0.5) / ORBIT_LEVELS;
      // Extra kick near the head so the comet compression reads.
      const kick = 1 + 0.6 * Math.max(0, u - 0.7) / 0.3;
      ctx.strokeStyle = hsla(hh, 100, 66 + 26 * u, (0.10 + 0.85 * u * u) * gain * pulse * backDim * kick);
      ctx.lineWidth = (0.7 + 2.4 * u) * scale;
      ctx.beginPath();
      for (let i = 0; i < bk.length; i += 4) { ctx.moveTo(bk[i], bk[i + 1]); ctx.lineTo(bk[i + 2], bk[i + 3]); }
      ctx.stroke();
    }
    // Comet head: bright hot core + outer glow halo. Only on the front half,
    // and only when the layer is in front, so it never floats behind her.
    const headZ = buf[2];
    if ((headZ > 0) === front) {
      const hx = buf[0], hy = buf[1];
      const headAlpha = front ? 1.0 : 0.18;
      // outer glow
      const glowSz = (26 + 14 * pulse) * scale;
      ctx.globalAlpha = clamp(headAlpha * (0.55 + 0.45 * pulse), 0, 1);
      ctx.drawImage(hot, hx - glowSz / 2, hy - glowSz / 2, glowSz, glowSz);
      // hot core
      const coreSz = (10 + 6 * pulse) * scale;
      ctx.globalAlpha = headAlpha;
      ctx.drawImage(hot, hx - coreSz / 2, hy - coreSz / 2, coreSz, coreSz);
      // standard sprite for a wider halo
      const wideSz = (18 + 10 * pulse) * scale;
      ctx.globalAlpha = clamp(headAlpha * 0.8, 0, 1);
      ctx.drawImage(sprite, hx - wideSz / 2, hy - wideSz / 2, wideSz, wideSz);
      // tail: distributed evenly across the arc so it reads as a continuous trail
      const tailStep = ORBIT_SEG / (ORBIT_TAIL + 1);
      for (let j = 1; j <= ORBIT_TAIL; j++) {
        const idx = Math.min(ORBIT_SEG, Math.round(j * tailStep));
        const tx = buf[idx * 3], ty = buf[idx * 3 + 1], tz = buf[idx * 3 + 2];
        if ((tz > 0) !== front) continue;
        const u = 1 - j / (ORBIT_TAIL + 1);
        const tsz = (4.5 + 3.5 * u) * scale;
        ctx.globalAlpha = clamp(headAlpha * (0.35 + 0.65 * u) * gain, 0, 1);
        ctx.drawImage(sprite, tx - tsz / 2, ty - tsz / 2, tsz, tsz);
      }
      ctx.globalAlpha = 1;
    }
  }
}

function drawOrbitLayer(t, dt, h) {
  computeOrbits(t);
  ctx.globalCompositeOperation = 'lighter';
  drawOrbitArcs(t, h, false);     // dim back half
  drawOrbitArcs(t, h, true);      // bright front half + comet head
  ctx.globalCompositeOperation = 'source-over';
}

const FACE_NODES = [534,92,9,614,102,9,429,103,9,653,124,9,401,127,9,536,144,9,355,171,9,414,175,9,677,176,9,313,189,9,329,203,9,292,244,9,725,254,9,247,275,9,804,286,9,256,299,9,535,309,9,607,335,9,820,359,9,818,393,9,285,461,9,780,505,9,646,538,9,756,539,9,302,551,9,610,617,9,447,688,9,535,117,9,792,313,9,656,490,9,639,560,9,763,260,9,649,524,9,718,562,9,743,195,9,626,127,8,235,355,8,263,328,8,344,258,8,810,453,8,288,219,8,248,438,8,281,338,8,401,487,8,274,515,8,394,231,8,454,211,8,752,462,8,401,441,8,636,572,8,642,188,8,295,297,8,508,312,8,347,568,8,678,221,8,762,272,8,447,341,8,711,431,8,272,384,8,632,582,8,344,161,8,655,470,8,253,396,8,447,616,8,566,652,8,608,661,8,467,250,8,329,332,8,233,407,8,654,441,8,481,140,8,700,156,8,673,590,8,627,592,8,401,470,8,409,535,8,320,239,8,758,326,8,655,462,8,790,403,8,396,304,8,795,231,8,326,289,7,682,339,7,365,225,7,458,124,7,367,628,7,291,272,7,421,575,7,418,564,7,265,511,7,480,323,7,433,597,7,754,291,7,710,179,7,702,302,7,406,146,7,656,792,7,416,272,7,742,367,7,428,362,7,247,476,7,833,411,7,407,525,7,404,511,7,528,261,7,639,434,7,628,362,7,680,152,7,502,192,7,743,521,7,426,205,7,645,388,7,448,632,7,569,113,7,609,642,7,393,543,6,322,531,6,225,310,6,755,194,6,575,109,6,447,626,6,457,303,6,718,376,6,589,711,6,463,169,6,385,167,6,785,341,6,412,546,6,330,374,6,756,407,6,430,419,6,774,206,6,668,533,6,588,634,6,535,351,6,388,531,6,641,340,6,340,511,6,466,401,6,493,653,6,641,446,6,460,627,6,630,211,6,426,125,6,451,778,6,406,347,6,405,419,6,262,366,6,498,98,6,685,586,6,650,414,6,686,626,6,663,543,5,595,240,5,485,108,5,669,398,5,386,517,5,405,433,5,736,155,5,412,397,5,380,265,5,672,526,5,354,201,5,378,584,5,365,422,5,414,435,5,338,434,5,850,373,5,604,158,5,300,382,5,358,382,5,449,661,5,295,429,5,559,191,5,597,792,5,469,753,5,230,322,5,574,325,5,815,322,5,654,449,5,647,403,5,204,425,5,288,262,5,428,311,5,448,112,5,476,640,5,455,333,5,475,707,5,785,243,4,299,489,4,384,372,4,578,755,4,705,545,4,395,580,4,369,443,4,263,532,4,479,101,4,533,664,4,720,205,4,816,428,4,734,585,4,362,296,4,381,523,4,382,809,4,775,431,4,622,313,4,773,493,4,654,544,4,651,425,4,611,592,4,615,739,4,392,143,4,478,287,4,721,496,4,285,205,4,736,499,4,372,795,4,458,356,4,648,110,4,516,118,4,467,810,4,578,584,4,589,302,4,317,466,4,364,542,4,666,522,4,333,182,3,686,446,3,260,473,3,631,159,3,626,418,3,452,543,3,366,328,3,362,159,3,554,732,3,492,791,3,312,216,3,418,462,3,805,433,3,809,478,3,829,418,3,261,374,3,610,291,3,612,768,3,560,315,3,223,376,3,671,370,3,476,419,3,762,170,3,644,464,3,648,581,3,433,536,3,581,97,3,636,530,3,805,364,3,386,470,3,555,659,3,251,462,3,271,266,3,674,456,3,232,486,3,522,725,3,468,109,3,449,588,3,311,430,3,524,633,3,267,430,3,767,484,3,574,145,3,417,480,2,378,457,2,604,574,2,573,375,2,660,417,2,461,496,2,435,154,2,664,471,2,483,587,2,662,374,2,624,563,2,354,160,2,477,727,2,669,303,2,243,289,2,240,508,2,398,399,2,396,376,2,470,101,2,554,706,2,270,254,2,533,705,2,669,572,2,522,780,2,242,307,2,562,810,2,495,679,2,622,517,2,421,368,2,673,512,2,447,730,2,628,772,2,447,755,2,784,440,2,314,346,2,420,322,2,610,548,2,247,548,2,267,496,2,579,405,2,769,220,2,395,525,2,503,341,2,406,793,2,589,183,2,220,272,2,714,527,2,468,284,2,498,233,2,787,474,2,405,371,2,813,437,2,726,172,2,692,422,2,452,135,2,666,141,2,428,504,2,363,358,2,427,795,2,522,664,2,431,561,1,421,775,1,392,567,1,412,487,1,637,395,1,766,497,1,809,267,1,581,669,1,680,478,1,435,121,1,391,561,1,561,100,1,515,291,1,796,415,1,502,136,1,789,256,1,549,97,1,629,409,1,436,468,1,334,801,1,327,161,1,552,189,1,296,527,1,759,513,1,822,405,1,781,517,1,272,563,1,689,143,1,496,158,1,758,503,1,222,429,1,372,505,1,264,481,1,369,494,1,478,119,1,533,756,1,605,720,1,604,127,1,625,537,1,729,557,1,766,237,1,712,468,1,247,345,1,788,520,1,660,395,1,513,532,1,506,248,1,379,131,1,836,393,1,227,426,1,709,799,1,278,486,1,445,578,1,498,644,1,638,118,1,233,334,1,271,375,1,389,399,1,390,152,1,251,313,1,640,480,1,558,683,1,251,352,1,242,259,1,245,374,1,805,332,1,500,467,1,258,414,1,456,573,1,551,775,0,734,175,0,601,590,0,599,746,0,302,205,0,578,794,0,578,294,0,435,570,0,202,501,0,804,311,0,427,437,0,425,510,0,305,536,0,634,270,0,461,675,0,508,410,0,376,467,0,413,815,0,274,297,0,427,628,0,536,633,0,534,811,0,522,209,0,466,327,0,789,490,0,247,323,0,548,531,0,512,508,0,549,521,0,561,643,0,799,467,0,370,148,0,532,579,0,678,466,0];
const FN = [];
(function buildFaceNodes() {
  for (let i = 0; i < FACE_NODES.length; i += 3) {
    FN.push({ x: FACE_NODES[i], y: FACE_NODES[i + 1], b: FACE_NODES[i + 2] / 9, ph: Math.random() * TAU, sp: 0.8 + Math.random() * 1.4,
              e: 0, f: 0, pending: false, wake: 0, hop: 0, nb: [], sx: 0, sy: 0 });
  }
  for (let i = 0; i < FN.length; i++) {
    const a = FN[i], c = [];
    for (let j = 0; j < FN.length; j++) {
      if (j === i) continue;
      const d = (a.x - FN[j].x) * (a.x - FN[j].x) + (a.y - FN[j].y) * (a.y - FN[j].y);
      if (d < 3600) c.push([d, j]);
    }
    c.sort((p, q) => p[0] - q[0]);
    for (let k = 0; k < Math.min(4, c.length); k++) a.nb.push(FN[c[k][1]]);
  }
})();
const FACE_ORIGINS = { idle: [[525, 855]], listening: [[402, 505], [656, 505]], thinking: [[530, 330]], speaking: [[530, 612]] };

function drawFaceLayer(t, dt, h) {
  if (!faceReady) return;
  const lc = ctx, A = (x) => OX + x * S, B = (y) => OY + y * S;
  ftx.setTransform(DPR, 0, 0, DPR, 0, 0);
  ftx.globalAlpha = 1; ftx.globalCompositeOperation = 'source-over';
  ftx.clearRect(0, 0, W, H);
  ftx.drawImage(faceImg, OX, OY, ART_W * S, ART_H * S);
  ftx.globalCompositeOperation = 'source-atop';

  const lit = cur.lit + voice * 0.35, breathe = 0.5 + 0.5 * Math.sin(t * 1.3);
  const glowAt = (x, y, r, hh, l, a) => {
    if (a < 0.005) return;
    const g = ftx.createRadialGradient(A(x), B(y), 0, A(x), B(y), r * S);
    g.addColorStop(0, hsla(hh, 100, l, a)); g.addColorStop(1, hsla(hh, 100, l, 0));
    ftx.fillStyle = g; ftx.fillRect(A(x) - r * S, B(y) - r * S, 2 * r * S, 2 * r * S);
  };
  const tintA = 0.5 * clamp(Math.abs(h - 222) / 70, 0, 1);
  if (tintA > 0.01) { ftx.fillStyle = hsla(h, 100, 50, tintA); ftx.fillRect(0, 0, W, H); }
  glowAt(530, 478, 210, h, 66, clamp((0.06 + 0.55 * lit) * (0.85 + 0.15 * breathe), 0, 0.7));
  glowAt(527, 337, 345, h, 60, clamp(0.03 + 0.30 * lit, 0, 0.5));
  glowAt(528, 740, 230, h, 60, clamp(0.03 + 0.22 * lit, 0, 0.4));
  if (cur.twist > 0.05) {
    for (let k = 0; k < 3; k++) {
      const a = t * 0.9 + k * 2.09;
      glowAt(527 + 210 * Math.cos(a), 337 + 170 * Math.sin(a), 150, h + 25 * k, 70, 0.28 * cur.twist);
    }
    const u = ((t * 0.45) % 1.5) - 0.25, x0 = ART_W * u;
    const g = ftx.createLinearGradient(A(x0 - 130), 0, A(x0 + 130), 0);
    g.addColorStop(0, hsla(h + 20, 100, 72, 0)); g.addColorStop(0.5, hsla(h + 20, 100, 72, 0.30 * cur.twist)); g.addColorStop(1, hsla(h + 20, 100, 72, 0));
    ftx.fillStyle = g; ftx.fillRect(0, 0, W, H);
  }
  const ear = clamp(cur.wave * 0.5, 0, 1) * (0.25 + voice * 0.9);
  if (target === 'listening') { glowAt(402, 505, 90, h, 72, 0.5 * ear); glowAt(656, 505, 90, h, 72, 0.5 * ear); }
  const speak = clamp(cur.wave, 0, 1);
  if (speak > 0.3) {
    glowAt(530, 612, 80, h, 78, (0.08 + 0.55 * voice) * speak);
    const p = (t * 1.2) % 1;
    for (let j = 0; j < 3; j++) {
      const pj = (p + j / 3) % 1;
      ftx.strokeStyle = hsla(h, 100, 76, (1 - pj) * (0.12 + 0.6 * voice) * speak);
      ftx.lineWidth = 5 * S * (1 - pj * 0.5);
      ftx.beginPath(); ftx.ellipse(A(530), B(612), (30 + pj * 270) * S, (30 + pj * 270) * S * 0.9, 0, 0, TAU); ftx.stroke();
    }
  }
  const pp = (t * (0.35 + 0.8 * cur.arc * 0.5)) % 1;
  ftx.strokeStyle = hsla(h, 100, 78, (1 - pp) * (0.18 + 0.4 * cur.glow * 0.5 + voice * 0.4));
  ftx.lineWidth = 2 * S * 2;
  ftx.beginPath(); ftx.ellipse(A(525), B(853), 355 * pp * S, 58 * pp * S, 0, 0, TAU); ftx.stroke();
  glowAt(525, 853, 60, h, 85, 0.25 + 0.35 * lit);

  lc.drawImage(faceTmp, 0, 0, W, H);

  const O = FACE_ORIGINS[target] || FACE_ORIGINS.idle, P = 330, WW = 70;
  igniteRandom(FN, t, dt, cur.spark, 6);
  updatePending(FN, t);
  const decay = Math.exp(-dt * 3), strength = cur.fw * (target === 'speaking' ? 0.5 + voice * 1.1 : 1);
  const sprite = getSprite(h);
  lc.globalCompositeOperation = 'lighter';
  for (let i = 0; i < FN.length; i++) {
    const n = FN[i];
    n.sx = A(n.x); n.sy = B(n.y);
    // Nearest-node distance without Math.hypot: it is very slow and the squared
    // form gives the same value.
    let d2 = 1e18;
    for (let k = 0; k < O.length; k++) {
      const ox = n.x - O[k][0], oy = n.y - O[k][1], q = ox * ox + oy * oy;
      if (q < d2) d2 = q;
    }
    const d = Math.sqrt(d2);
    const dd = ((d - t * cur.fs) % P + P) % P, m = Math.min(dd, P - dd);
    const wv = Math.exp(-(m * m) / (WW * WW)) * (1 - Math.min(0.6, d / 1100)) * strength;
    n.f *= decay;
    const tw = 0.5 + 0.5 * Math.sin(t * n.sp + n.ph);
    n.e = clamp(0.10 + n.b * 0.25 + tw * 0.16 * cur.glow + wv * 0.9 + n.f, 0, 1.4) + voice * 0.06;
    const e = Math.min(1.3, n.e), sz = (14 + n.b * 22) * S * (0.6 + 0.7 * e);
    lc.globalAlpha = clamp(0.15 + 0.85 * Math.min(1, e), 0, 1);
    lc.drawImage(sprite, n.sx - sz / 2, n.sy - sz / 2, sz, sz);
  }
  lc.globalAlpha = 1; lc.globalCompositeOperation = 'source-over';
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
}
function pick(name) { demo = false; applyState(name); }
function setState(name) { pick(name); }
function setSub(text, isErr, isHtml) {
  const el = $('sub');
  if (!el) return;
  if (isHtml) {
    el.innerHTML = text || '';
  } else {
    el.textContent = text || '';
  }
  el.classList.toggle('err', !!isErr);
}

let busy = false;
async function submit(text) {
  text = (text || '').trim();
  if (!text || busy) return;
  busy = true; demo = false;
  $('q').value = '';
  let res;
  try { res = await pywebview.api.ask(text); }
  catch (e) { res = { reply: '', error: String(e) }; }
  if (res && res.busy) { busy = true; return; }
  if (!res || res.error || !res.reply) {
    applyState('idle');
    busy = false;
    return;
  }
}

async function startDictation() {
  const btn = $('dictate');
  const q = $('q');
  if (btn.classList.contains('on')) return;
  if (busy) {
    q.placeholder = "Freeda is still working…";
    setTimeout(() => { if (!busy && q.value === "") q.placeholder = "Ask Freeda anything…"; }, 2200);
    return;
  }

  btn.classList.add('on');
  applyState('listening');
  q.placeholder = "Listening (5s)…";

  const transcribing = setTimeout(() => {
    if (btn.classList.contains('on')) q.placeholder = "Transcribing…";
  }, 5500);

  let note = "";
  try {
    const text = await pywebview.api.transcribe_audio();
    if (text) {
      q.placeholder = "Ask Freeda anything…";
      q.value = text;
      submit(text);
    } else {
      applyState('idle');
      note = "Didn't catch that. Try again.";
    }
  } catch (e) {
    console.error("Dictation failed:", e);
    applyState('idle');
    note = "Dictation error.";
  } finally {
    clearTimeout(transcribing);
    btn.classList.remove('on');
    if (q.value === "") {
      q.placeholder = note || "Ask Freeda anything…";
      if (note) setTimeout(() => {
        if (q.value === "") q.placeholder = "Ask Freeda anything…";
      }, 2200);
    }
  }
}

function remoteState(name) { demo = false; applyState(name); if (name === 'idle') busy = false; }
function remoteBusy(on) { busy = !!on; }
function remoteSub(text, isErr, isHtml) { setSub(text, isErr, isHtml); }
function setActivity(text) { if (busy && target === 'thinking') setSub(text, false, false); }

const MODES = { brain: false, work: false, code: false };
function renderModes(info) {
  if (!info) return;
  MODES.brain = !!info.brain; MODES.work = !!info.work; MODES.code = !!info.code;
  $('mBrain').classList.toggle('on', MODES.brain);
  $('mWork').classList.toggle('on', MODES.work);
  $('mCode').classList.toggle('on', MODES.code);
  $('mBrain').setAttribute('aria-pressed', MODES.brain);
  $('mWork').setAttribute('aria-pressed', MODES.work);
  $('mCode').setAttribute('aria-pressed', MODES.code);
  if (info.label) $('route').textContent = info.label;
}
async function toggleMode(which) {
  MODES[which] = !MODES[which];
  renderModes({ brain: MODES.brain, work: MODES.work, code: MODES.code });
  try { renderModes(await pywebview.api.set_modes(MODES.brain, MODES.work, MODES.code)); } catch (e) {}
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
  const k = e.key.toLowerCase();
  if (k === 'v') cycleView();
  if (k === 'r') toggleLayer('ring');
  if (k === 'd') toggleLayer('dots');
  if (k === 'o') toggleLayer('orb');
  if (k === 'f') toggleLayer('face');
  if (k === 'b') toggleLayer('orbit');
  if (k === 'l') pywebview.api.relayout();
});

const coreEl = $('core');
let coreY = -1, coreS = -1;
function placeCore() {
  const labelY = Math.min(H - 12, OY + 936 * S);
  const y = lerp(lerp(H * 0.42, OY + 440 * S, stackT), labelY, faceA), sc = lerp(1, 0.55, faceA);
  if (Math.abs(y - coreY) > 0.3 || Math.abs(sc - coreS) > 0.005) {
    coreY = y; coreS = sc;
    coreEl.style.top = y + 'px';
    coreEl.style.transform = 'translate(-50%, -50%) scale(' + sc.toFixed(3) + ')';
  }
}

function composite(L, mode) {
  mainCtx.globalAlpha = L.a; mainCtx.globalCompositeOperation = mode;
  mainCtx.drawImage(L.cv, 0, 0, W, H);
  mainCtx.globalAlpha = 1; mainCtx.globalCompositeOperation = 'source-over';
}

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
  const S_ = STATES[target];
  for (const key in S_) cur[key] += (S_[key] - cur[key]) * k;
  updateVoice(t, dt, target);
  rot += dt * cur.spin;
  document.documentElement.style.setProperty('--h', cur.hue.toFixed(1));

  for (const key of LKEYS) {
    const L = LAYERS[key], goal = L.on ? 1 : 0;
    L.a += (goal - L.a) * (1 - Math.exp(-dt * 5));
    if (Math.abs(goal - L.a) < 0.003) L.a = goal;
  }
  ringA = LAYERS.ring.a; faceA = LAYERS.face.a; stackT = Math.max(ringA, faceA);
  updateGeo(); placeCore();

  mainCtx.setTransform(DPR, 0, 0, DPR, 0, 0);
  mainCtx.globalCompositeOperation = 'source-over'; mainCtx.globalAlpha = 1;
  mainCtx.clearRect(0, 0, W, H);
  const h = cur.hue;
  for (const key of LKEYS) {
    const L = LAYERS[key];
    if (L.a < 0.01) continue;
    // The additive layers draw straight into the visible canvas when they are
    // fully faded in: ring/dots/orbit all composite with 'lighter', so adding
    // them to one buffer and then to the canvas is the same as adding them
    // directly, and it saves a full-canvas clear + composite (+ a whole buffer of
    // memory traffic) per layer. The ring keeps its own buffer because its band
    // tints are drawn with source-over inside the layer and only match when the
    // layer is composited as a whole. A layer mid-fade also stays buffered so
    // its alpha still applies.
    if (SINGLE_CANVAS && L.a === 1 && key !== 'ring') {
      ctx = mainCtx;
      mainCtx.globalCompositeOperation = 'source-over'; mainCtx.globalAlpha = 1;
      if (key === 'dots') Dots.draw(t, dt, h);
      else if (key === 'orb') drawOrbLayer(t, rot);
      else if (key === 'face') drawFaceLayer(t, dt, h);
      else if (key === 'orbit') drawOrbitLayer(t, dt, h);
      ctx = mainCtx;
      continue;
    }
    ctx = L.ctx;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, W, H);
    if (key === 'ring') drawRingLayer(t, dt, h);
    else if (key === 'dots') Dots.draw(t, dt, h);
    else if (key === 'orb') drawOrbLayer(t, rot);
    else if (key === 'face') drawFaceLayer(t, dt, h);
    else if (key === 'orbit') drawOrbitLayer(t, dt, h);
    ctx = mainCtx;
    composite(L, key === 'ring' || key === 'dots' || key === 'orbit' ? 'lighter' : 'source-over');
  }
  ctx = mainCtx;
  mainCtx.globalCompositeOperation = 'source-over'; mainCtx.globalAlpha = 1;

  if (MOBILE_ORB_HIDDEN) {
    // Stand-in glow for the phone/TV build. The real bloom below re-reads the
    // visible canvas mid-frame, which forces a full-surface flush and costs about
    // 55 ms a frame on a TV-class GPU — it was 83% of the frame. A large additive
    // radial gradient reads as the same haze without the flush, but rasterising
    // it every frame still cost ~4 ms; it is blitted from a cached sprite instead.
    const gx = CX, gy = CY;
    // Same edge rule as the particle halo: keep the glow inside the canvas so it
    // never gets cut into a bright rectangle.
    const safe = Math.min(gx, gy, W - gx, H - gy) * 0.98;
    const gOut = Math.max(R * 0.2, Math.min(R * 1.85, safe));
    drawGlow(gx, gy, gOut, h, 72, (R * 0.15) / gOut, 0.22);
    drawGlow(gx, gy, Math.min(R * 0.75, gOut), h, 80, 0, 0.16);
  } else {
    bctx.setTransform(1, 0, 0, 1, 0, 0);
    bctx.clearRect(0, 0, bloomCv.width, bloomCv.height);
    bctx.imageSmoothingQuality = 'high';
    bctx.drawImage(cv, 0, 0, bloomCv.width, bloomCv.height);
    mainCtx.globalCompositeOperation = 'lighter'; mainCtx.globalAlpha = 0.45;
    // Upscaling the glow back to full size does not need a high-quality resample.
    mainCtx.imageSmoothingQuality = 'low';
    mainCtx.drawImage(bloomCv, 0, 0, W, H);
    mainCtx.globalAlpha = 1; mainCtx.globalCompositeOperation = 'source-over';
  }

  const level = clamp(cur.wave * 0.3 + voice * 0.8, 0, 1);
  drawWave(w1, t, level, cur.hue, 40);
  drawWave(w2, t, level, cur.hue, 34);
  requestAnimationFrame(frame);
}
applyState('idle');
applyLayers();
requestAnimationFrame(frame);
</script>
</body></html>
"""


def _embed_asset(html: str, filename: str, mime: str = "image/png") -> str:
    """Inline a local image as a data URI (WKWebView blocks file:// from html strings)."""
    import base64
    from pathlib import Path

    try:
        data = base64.b64encode(Path(__file__).with_name(filename).read_bytes()).decode("ascii")
    except OSError:
        print(f"[orb] {filename} not found next to {Path(__file__).name}; that layer will stay empty", flush=True)
        return html
    return html.replace(filename, f"data:{mime};base64,{data}")


ORB_PAGE = _embed_asset(ORB_PAGE, "freeda-face.png")
ORB_PAGE = _embed_asset(ORB_PAGE, "freeda-rings.png")