"""Standalone Freeda music player (pywebview).

A single frameless glass window: queue ("Now Playing"), search / paste a
link or playlist, shuffle, repeat, volume, like, media keys, and
self-healing expired streams. It shares its shell with the video / dock
widgets through ``media_core`` and reuses the media hub's bridge and the
yt-dlp resolver from ``media_player`` - but it opens the music window on
its own, without the dock or the mini_orb window-level juggling, so it
starts as quickly as possible.

Run it directly::

    python music_player.py          # full player
    python music_player.py mini     # compact bar

It needs neither the inference backend nor any model.
"""
from __future__ import annotations

import sys
from typing import List, Optional

import macos_app
from media_core import _page

# Dock identity (macOS): re-exec into a real "Freeda Music.app" so the tile is
# named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Music",
    bundle_id="ai.freeda.music",
    icons=("music-icon.png", "freeda-avatar.png"),
    script=__file__,
)


MUSIC_CSS = r"""
#card{margin:0 14px;padding:12px;display:flex;gap:14px;border:1px solid var(--line);border-radius:14px;background:var(--card);flex:none}
#art{width:104px;height:104px;border-radius:10px;object-fit:cover;flex:none;border:1px solid var(--line);
background:linear-gradient(135deg,#3b2a7a,#143a7a)}
#meta{flex:1;min-width:0;display:flex;flex-direction:column}
.r1{display:flex;align-items:flex-start;gap:2px}
#tt{flex:1;min-width:0;font-size:15px;line-height:1.25;padding-top:3px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#ar{margin-top:2px;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#al{margin-top:3px;font-size:12px;color:var(--accent);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-height:15px}
#st{font-size:10.5px;color:var(--dim);min-height:13px;margin-top:2px}
#st.err{color:#fca5a5}
#seekrow{margin-top:auto}
#times{margin-top:7px;font-size:12px;color:#cfe0ff;font-variant-numeric:tabular-nums}
#ctrls{display:flex;justify-content:center;align-items:center;gap:26px;padding:14px 0 6px;flex:none}
#pp{width:60px;height:60px;border-radius:50%;border:2px solid #7d6bff;color:var(--text);cursor:pointer;
background:rgba(40,36,110,.38);box-shadow:0 0 16px rgba(125,107,255,.55),inset 0 0 12px rgba(125,107,255,.25);
display:grid;place-items:center;padding:0;transition:transform .12s}
#pp:active{transform:scale(.95)}
#pp svg{width:26px;height:26px}
#volrow{display:flex;align-items:center;gap:12px;padding:4px 18px 10px;flex:none}
#vpct{width:34px;text-align:right;font-size:12px;color:var(--dim);font-variant-numeric:tabular-nums}
#lhead{display:flex;justify-content:space-between;align-items:center;padding:11px 18px 8px;border-top:1px solid var(--line);
font-size:14px;flex:none}
#lhead .r{display:flex;align-items:center;gap:6px;color:var(--dim);font-size:12px;cursor:pointer}
#lhead .r svg{width:15px;height:15px;transition:transform .2s}
#lhead.closed .r svg{transform:rotate(180deg)}
#list{flex:1;overflow-y:auto;padding:0 10px 12px;min-height:0}
#list[hidden]{display:none}
.trk{display:grid;grid-template-columns:28px 1fr auto 20px;gap:8px;align-items:center;padding:9px 8px;
border-bottom:1px solid rgba(90,140,230,.12);cursor:pointer;border-radius:8px}
.trk:hover{background:rgba(138,180,255,.07)}
.trk.act{background:rgba(70,110,230,.24);border:1px solid var(--line-hi)}
.trk .ix{text-align:center;color:var(--dim);font-size:12px}
.trk .tm{min-width:0}
.trk .t1{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.trk .t2{font-size:11px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px}
.trk .d{font-size:12px;color:#cfe0ff;font-variant-numeric:tabular-nums}
.trk .rm{background:none;border:none;color:var(--dim);cursor:pointer;font-size:11px;opacity:0;padding:0}
.trk:hover .rm{opacity:1}
.trk .rm:hover{color:var(--bad)}
.trk .add{background:none;border:1px solid var(--line);border-radius:6px;color:var(--accent);cursor:pointer;
width:20px;height:20px;padding:0;font-size:14px;line-height:1}
.eq{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
.eq i{display:block;width:3px;background:#8ab4ff;border-radius:1px;height:4px}
.eq.on i{animation:eq 0.9s ease-in-out infinite}
.eq.on i:nth-child(2){animation-delay:.2s}.eq.on i:nth-child(3){animation-delay:.4s}
@keyframes eq{0%,100%{height:3px}50%{height:14px}}
.empty{text-align:center;color:var(--dim);padding:34px 20px;line-height:1.6}
#seek{height:4px}
/* In mini mode nothing from the full player may paint behind the bar: showTrack()
   sets an inline visibility on #art, which would otherwise override the shared
   body.mini #wrap{visibility:hidden} and leak the artwork under the pill. */
body.mini #wrap,body.mini #wrap *{visibility:hidden !important}
"""

MUSIC_BODY = r"""
<div id="wrap">
  <div id="head">
    <div class="drag pywebview-drag-region"><div class="hicon" data-i="music"></div><span class="ttl">Music Player</span></div>
    <div class="grow pywebview-drag-region"></div>
    <div class="btns">
      <button class="cbtn" id="addbtn" title="Search or add (Cmd+L)" data-i="plus"></button>
      <button class="cbtn" id="minimode" title="Mini player" data-i="pip"></button>
      <button class="cbtn" id="minbtn" title="Minimise" data-i="min"></button>
      <button class="cbtn" id="closebtn" title="Close" data-i="close"></button>
    </div>
  </div>
  <form class="bar" id="addbar" hidden>
    <input type="text" id="q" placeholder="Search songs, or paste a YouTube link or playlist…" autocomplete="off">
    <button id="go" type="submit">Go</button>
  </form>
  <div id="card">
    <img id="art" alt="">
    <div id="meta">
      <div class="r1"><div id="tt">Nothing playing</div>
        <button class="ibtn heart" id="heart" title="Like" data-i="heart"></button>
        <button class="ibtn" id="dots" title="More" data-i="dots"></button></div>
      <div id="ar" class="dim">Search or paste a link to start</div>
      <div id="al"></div>
      <div id="st"></div>
      <div id="seekrow"><input type="range" id="seek" min="0" max="1000" value="0" step="1">
        <div id="times"><span id="cur">0:00</span> / <span id="dur">0:00</span></div></div>
    </div>
  </div>
  <div id="ctrls">
    <button class="ibtn" id="shuf" title="Shuffle (S)" data-i="shuffle"></button>
    <button class="ibtn" id="prev" title="Previous (P)" data-i="prev"></button>
    <button id="pp" title="Play / pause (Space)"></button>
    <button class="ibtn" id="nxt" title="Next (N)" data-i="next"></button>
    <button class="ibtn" id="rep" title="Repeat (R)" data-i="repeat"></button>
  </div>
  <div id="volrow"><button class="ibtn" id="mutebtn" title="Mute (Up/Down adjusts)"></button>
    <input type="range" id="vol" min="0" max="100" value="80"><span id="vpct">80%</span></div>
  <div id="lhead"><span id="ltitle">Now Playing</span>
    <span class="r" id="lright"><span id="lcount">0 tracks</span><span data-i="chev"></span></span></div>
  <div id="list"></div>
  <div class="menu" id="menu" hidden></div>
  <div id="toast"></div>
  <audio id="a" preload="auto"></audio>
</div>
<div id="mini">
  <img class="mart" id="mart" title="Expand" alt="">
  <div class="mmid">
    <div class="mdrag pywebview-drag-region"><div class="mtt" id="mtt">Nothing playing</div><div class="mar" id="mar"></div></div>
    <input type="range" id="mseek" min="0" max="1000" value="0" step="1">
    <div class="mrow"><span class="mtm"><span id="mcur">0:00</span> / <span id="mdur">0:00</span></span><canvas id="wave"></canvas></div>
  </div>
  <div class="mctl">
    <button class="ibtn" id="mprev" title="Previous" data-i="prev"></button>
    <button class="mpp" id="mpp" title="Play / pause"></button>
    <button class="ibtn" id="mnext" title="Next" data-i="next"></button>
    <button class="mx" id="mx" title="Close" data-i="close"></button>
  </div>
</div>
"""


MUSIC_JS = r"""
const a = $('a');
let S = {queue: [], index: -1, volume: 0.8, shuffle: false, repeat: 'off', liked: [], muted: false};
let results = [], mode = 'queue', duck = 1, token = 0, fails = 0, hist = [], seeking = false;
let retried = null, pendingSeek = 0, listOpen = true, syncT, inited = false, resultsFor = '';

const cur = () => S.queue[S.index] || null;
const playing = () => !!a.src && !a.paused && !a.ended;

// ---- synth-wave (simulated on purpose: the stream is cross-origin, so tapping it with Web Audio would mute it)
let isMini = false;
const wv = {lvl: [], phase: 0, last: 0, on: false, bpm: 110, seed: 1};
function seedTrack(t) {
  let h = 2166136261; const str = (t && (t.url || t.title)) || '';
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  h = h >>> 0; wv.seed = (h % 1000) / 10; wv.bpm = 86 + (h % 46);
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
  if (active || peak > 0.02) requestAnimationFrame(waveFrame); else wv.on = false;   // settles, then stops drawing
}

function setTimes(c, d) { $('cur').textContent = fmt(c); $('dur').textContent = fmt(d); $('mcur').textContent = fmt(c); $('mdur').textContent = fmt(d); }
const seeks = [$('seek'), $('mseek')];
function syncSeek(val, p) { for (const el of seeks) { el.value = val; fillRange(el, p); } }

function setStatus(msg, err) { const s = $('st'); s.textContent = msg || ''; s.className = err ? 'err' : ''; }

function showTrack(t) {
  $('tt').textContent = t ? (t.title || 'Untitled') : 'Nothing playing';
  $('ar').textContent = t ? (t.artist || '') : 'Search or paste a link to start';
  $('al').textContent = t ? (t.album || '') : '';
  const art = $('art');
  if (t && t.thumb) { art.src = t.thumb; art.style.visibility = 'visible'; }
  else { art.removeAttribute('src'); art.style.visibility = t ? 'visible' : 'hidden'; }
  setTimes(0, t && t.duration || 0); syncSeek(0, 0);
  $('mtt').textContent = t ? (t.title || 'Untitled') : 'Nothing playing';
  $('mar').textContent = t ? (t.artist || '') : 'Open the full player to add music';
  setMiniArt(t);
  seedTrack(t);
  setHeart();
}
$('art').addEventListener('error', () => { $('art').style.visibility = 'hidden'; });

// The mini thumbnail matches the artwork's aspect ratio, so `object-fit:cover`
// never crops it: square album art stays 72x72, YouTube's 16:9 thumbnails widen
// to 128x72.
function applyMiniArtWidth() {
  const ma = $('mart'), nw = ma.naturalWidth || 0, nh = ma.naturalHeight || 0;
  if (nw && nh) ma.style.width = Math.round(Math.min(128, Math.max(72, 72 * nw / nh))) + 'px';
}
function setMiniArt(t) {
  const ma = $('mart');
  if (t && t.thumb) {
    // Re-setting an unchanged src would not fire `load`, so only reset the
    // square default when the artwork actually changes, and apply the cached
    // image's aspect ratio immediately.
    if (ma.getAttribute('src') !== t.thumb) { ma.style.width = ''; ma.src = t.thumb; }
    ma.style.visibility = 'visible';
    applyMiniArtWidth();
  } else {
    ma.removeAttribute('src'); ma.style.width = '';
    ma.style.visibility = t ? 'visible' : 'hidden';
  }
}
$('mart').addEventListener('load', applyMiniArtWidth);
$('mart').addEventListener('error', () => { $('mart').style.visibility = 'hidden'; $('mart').style.width = ''; });

function setHeart() { const t = cur(); $('heart').classList.toggle('on', !!t && S.liked.includes(t.url)); }

function renderTransport() {
  setIcon('pp', playing() ? 'pause' : 'play'); setIcon('mpp', playing() ? 'pause' : 'play'); waveKick();
  $('shuf').classList.toggle('on', S.shuffle);
  $('rep').classList.toggle('on', S.repeat !== 'off');
  setIcon('rep', S.repeat === 'one' ? 'repeat1' : 'repeat');
  const eq = document.querySelector('.trk.act .eq'); if (eq) eq.classList.toggle('on', playing());
}

function row(t, i, isResult) {
  const act = !isResult && i === S.index;
  const ix = act ? '<span class="eq' + (playing() ? ' on' : '') + '"><i></i><i></i><i></i></span>' : (isResult ? '' : (i + 1));
  const tail = isResult ? '<button class="add" data-add="' + i + '" title="Add to queue">+</button>'
                        : '<button class="rm" data-rm="' + i + '" title="Remove">✕</button>';
  return '<div class="trk' + (act ? ' act' : '') + '" data-i="' + i + '"><div class="ix">' + ix + '</div>' +
    '<div class="tm"><div class="t1">' + esc(t.title) + '</div><div class="t2">' + esc(t.artist) + '</div></div>' +
    '<div class="d">' + (t.duration ? fmt(t.duration) : '') + '</div>' + tail + '</div>';
}

function render() {
  const list = $('list'), head = $('lhead');
  list.hidden = !listOpen; head.classList.toggle('closed', !listOpen);
  if (mode === 'results') {
    $('ltitle').textContent = 'Results for “' + resultsFor + '”';
    $('lcount').textContent = 'Back to queue';
    list.innerHTML = results.length ? results.map((t, i) => row(t, i, true)).join('') : '<div class="empty">No results.</div>';
  } else {
    $('ltitle').textContent = 'Now Playing';
    $('lcount').textContent = S.queue.length + (S.queue.length === 1 ? ' track' : ' tracks');
    list.innerHTML = S.queue.length ? S.queue.map((t, i) => row(t, i, false)).join('')
      : '<div class="empty">Your queue is empty.<br>Press + to search or paste a link.</div>';
    const act = list.querySelector('.trk.act'); if (act && act.scrollIntoView) act.scrollIntoView({block: 'nearest'});
  }
  renderTransport();
}

function applyVolume() {
  a.volume = Math.max(0, Math.min(1, S.volume * duck));
  a.muted = !!S.muted;
  const p = Math.round(S.volume * 100);
  $('vol').value = p; fillRange($('vol'), S.muted ? 0 : p);
  $('vpct').textContent = String(p).padStart(2, '0') + '%';
  setIcon('mutebtn', (S.muted || p === 0) ? 'mute' : 'vol');
}

function sync() {
  clearTimeout(syncT);
  syncT = setTimeout(() => {
    const slim = S.queue.map(t => ({id: t.id, url: t.url, title: t.title, artist: t.artist, album: t.album, duration: t.duration, thumb: t.thumb}));
    try { api().sync({queue: slim, index: S.index, volume: S.volume, shuffle: S.shuffle, repeat: S.repeat}); } catch (e) {}
  }, 400);
}

async function playIndex(i, o) {
  o = o || {};
  if (i < 0 || i >= S.queue.length) return;
  const t = ++token, tr = S.queue[i];
  if (S.index !== i && S.index >= 0 && !o.fromHistory) { hist.push(S.index); if (hist.length > 50) hist.shift(); }
  S.index = i; pendingSeek = o.at || 0;
  showTrack(tr); render(); setStatus('Loading…');
  try {
    const r = await api().resolve(tr.url, !!o.fresh);
    if (t !== token) return;
    if (r.error) throw new Error(r.error);
    Object.assign(tr, {title: r.title || tr.title, artist: r.artist || tr.artist, album: r.album || tr.album,
                       duration: r.duration || tr.duration, thumb: r.thumb || tr.thumb});
    showTrack(tr); render();
    a.src = r.url; a.load(); applyVolume();
    await a.play();
    fails = 0; setStatus('');
    mediaMeta(tr);
  } catch (e) {
    if (t !== token) return;
    if (e && e.name === 'AbortError') return;
    if (e && e.name === 'NotAllowedError') { setStatus('Press play to start'); renderTransport(); return; }
    fails++; setStatus('⚠ ' + (e.message || e), true);
    if (fails <= 3 && S.index < S.queue.length - 1) setTimeout(() => { if (t === token) next(true); }, 1400);
  }
  sync();
}

function pickNext(auto) {
  const n = S.queue.length; if (!n) return -1;
  if (S.shuffle && n > 1) { let j; do { j = Math.floor(Math.random() * n); } while (j === S.index); return j; }
  const j = S.index + 1;
  if (j < n) return j;
  return S.repeat === 'all' ? 0 : -1;
}
function next(auto) { const j = pickNext(auto); if (j >= 0) playIndex(j); else if (!auto) toast('End of queue'); }
function prev() {
  if (a.currentTime > 3 || (!hist.length && S.index <= 0)) { a.currentTime = 0; return; }
  let j = hist.length ? hist.pop() : S.index - 1;
  if (j < 0 || j >= S.queue.length) j = Math.max(0, S.index - 1);
  playIndex(j, {fromHistory: true});
}
function toggle() {
  if (!a.src) { if (S.queue.length) playIndex(S.index >= 0 ? S.index : 0); return; }
  if (a.paused) a.play().catch(() => {}); else a.pause();
}

function removeAt(i) {
  const wasCur = i === S.index;
  S.queue.splice(i, 1);
  if (i < S.index) S.index--;
  if (wasCur) {
    token++; a.pause(); a.removeAttribute('src'); a.load();
    if (S.queue.length) { S.index = Math.min(i, S.queue.length - 1); playIndex(S.index, {fromHistory: true}); }
    else { S.index = -1; showTrack(null); }
  }
  render(); sync();
}
function clearQueue() { token++; a.pause(); a.removeAttribute('src'); a.load(); S.queue = []; S.index = -1; hist = []; showTrack(null); render(); sync(); }

function addEntries(entries, playFirst) {
  const start = S.queue.length; let firstIdx = -1;
  entries.forEach(e => {
    const dup = S.queue.findIndex(q => q.url === e.url);
    if (dup >= 0) { if (firstIdx < 0) firstIdx = dup; return; }
    S.queue.push(e); if (firstIdx < 0) firstIdx = S.queue.length - 1;
  });
  render(); sync();
  if (playFirst && firstIdx >= 0) playIndex(firstIdx);
  return firstIdx;
}
window.enqueue = (entries, play) => { mode = 'queue'; addEntries(entries || [], !!play); };

// ---- add / search
$('addbar').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const q = $('q').value.trim(); if (!q) return;
  const go = $('go'); go.disabled = true; go.textContent = '…';
  try {
    if (/^https?:\/\//i.test(q)) {
      const r = await api().add(q); if (r.error) throw new Error(r.error);
      mode = 'queue'; addEntries(r.entries, true); $('q').value = '';
      if (r.entries.length > 1) toast('Added ' + r.entries.length + ' tracks');
    } else {
      const r = await api().search(q); if (r.error) throw new Error(r.error);
      results = r.entries; resultsFor = q; mode = 'results'; listOpen = true; render();
    }
  } catch (e) { toast('⚠ ' + (e.message || e)); }
  go.disabled = false; go.textContent = 'Go';
});
function showAddBar(show) {
  const bar = $('addbar'); bar.hidden = show === undefined ? !bar.hidden : !show;
  $('addbtn').classList.toggle('on', !bar.hidden);
  if (!bar.hidden) $('q').focus();
}

// ---- list interactions
$('list').addEventListener('click', (ev) => {
  const rm = ev.target.closest('[data-rm]'), ad = ev.target.closest('[data-add]'), tr = ev.target.closest('.trk');
  if (rm) { removeAt(+rm.dataset.rm); return; }
  if (ad) { addEntries([results[+ad.dataset.add]], false); toast('Added to queue'); return; }
  if (!tr) return;
  const i = +tr.dataset.i;
  if (mode === 'results') addEntries([results[i]], true);
  else if (i === S.index && a.src) toggle(); else playIndex(i);
});
$('lright').addEventListener('click', () => {
  if (mode === 'results') { mode = 'queue'; render(); return; }
  listOpen = !listOpen; render();
});

// ---- transport
$('pp').addEventListener('click', toggle);
$('nxt').addEventListener('click', () => next(false));
$('prev').addEventListener('click', prev);
$('shuf').addEventListener('click', () => { S.shuffle = !S.shuffle; renderTransport(); sync(); });
$('rep').addEventListener('click', () => { S.repeat = {off: 'all', all: 'one', one: 'off'}[S.repeat]; renderTransport(); sync(); toast('Repeat: ' + S.repeat); });
$('heart').addEventListener('click', async () => {
  const t = cur(); if (!t) return;
  const on = await api().like(t.url);
  S.liked = on ? S.liked.concat([t.url]) : S.liked.filter(u => u !== t.url); setHeart();
});
$('vol').addEventListener('input', (e) => { S.volume = e.target.value / 100; S.muted = false; applyVolume(); sync(); });
$('mutebtn').addEventListener('click', () => { S.muted = !S.muted; applyVolume(); });
$('addbtn').addEventListener('click', () => showAddBar());
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());

function bindSeek(el) {
  el.addEventListener('input', () => {
    seeking = true; const d = a.duration || 0;
    syncSeek(el.value, el.value / 10); $('cur').textContent = fmt(d * el.value / 1000); $('mcur').textContent = $('cur').textContent;
  });
  el.addEventListener('change', () => { if (a.duration) a.currentTime = a.duration * el.value / 1000; seeking = false; });
}
seeks.forEach(bindSeek);

// ---- audio events
a.addEventListener('timeupdate', () => {
  if (seeking) return;
  const d = a.duration || 0, p = d ? a.currentTime / d * 100 : 0;
  syncSeek(p * 10, p); $('cur').textContent = fmt(a.currentTime); $('mcur').textContent = $('cur').textContent;
});
a.addEventListener('loadedmetadata', () => {
  $('dur').textContent = fmt(a.duration); $('mdur').textContent = $('dur').textContent;
  const t = cur(); if (t && isFinite(a.duration)) t.duration = a.duration;
  if (pendingSeek) { a.currentTime = pendingSeek; pendingSeek = 0; }
});
a.addEventListener('play', () => { renderTransport(); try { api().notify_playing(true); } catch (e) {} });
a.addEventListener('playing', () => { retried = null; renderTransport(); setStatus(''); });
a.addEventListener('pause', () => { renderTransport(); try { api().notify_playing(false); } catch (e) {} });
a.addEventListener('ended', () => {
  if (S.repeat === 'one') { a.currentTime = 0; a.play().catch(() => {}); return; }
  const j = pickNext(true); if (j >= 0) playIndex(j); else renderTransport();
});
a.addEventListener('error', () => {
  const t = cur(); if (!t || !a.getAttribute('src')) return;
  if (retried !== t.url) { retried = t.url; setStatus('Refreshing stream…'); playIndex(S.index, {fresh: true, at: a.currentTime, fromHistory: true}); }
  else setStatus('⚠ Could not play this track', true);
});

// ---- menu
$('dots').addEventListener('click', (ev) => {
  ev.stopPropagation();
  const m = $('menu'); const t = cur();
  m.innerHTML = (t ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div><div data-m="remove">Remove from queue</div><div class="sep"></div>' : '') +
    '<div data-m="clear">Clear queue</div>';
  m.style.right = '16px'; m.style.top = '112px'; m.hidden = !m.hidden;
});
$('menu').addEventListener('click', async (ev) => {
  const k = ev.target.dataset.m; $('menu').hidden = true; const t = cur();
  if (k === 'open' && t) api().open_external(t.url);
  else if (k === 'copy' && t) { await api().copy(t.url); toast('Link copied'); }
  else if (k === 'remove') removeAt(S.index);
  else if (k === 'clear') clearQueue();
});
document.addEventListener('click', (e) => { if (!e.target.closest('#menu,#dots')) $('menu').hidden = true; });

// ---- keyboard
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); showAddBar(true); return; }
  if (e.key === 'Escape') { $('menu').hidden = true; if (mode === 'results') { mode = 'queue'; render(); } return; }
  if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); toggle(); }
  else if (k === 'ArrowRight') { if (a.duration) a.currentTime = Math.min(a.duration, a.currentTime + 5); }
  else if (k === 'ArrowLeft') a.currentTime = Math.max(0, a.currentTime - 5);
  else if (k === 'ArrowUp') { e.preventDefault(); S.volume = Math.min(1, S.volume + .05); S.muted = false; applyVolume(); sync(); }
  else if (k === 'ArrowDown') { e.preventDefault(); S.volume = Math.max(0, S.volume - .05); applyVolume(); sync(); }
  else if (k === 'n' || k === 'N') next(false);
  else if (k === 'p' || k === 'P') prev();
  else if (k === 's' || k === 'S') $('shuf').click();
  else if (k === 'r' || k === 'R') $('rep').click();
});

// ---- remote hooks (called from Python) and OS media keys
window.remoteControl = (cmd) => {
  if (cmd === 'pause') a.pause();
  else if (cmd === 'play') toggle_play_only();
  else if (cmd === 'toggle') toggle();
  else if (cmd === 'next') next(false);
  else if (cmd === 'prev') prev();
};
function toggle_play_only() { if (!a.src) toggle(); else a.play().catch(() => {}); }
window.pauseExternal = () => a.pause();
window.setDuck = (on) => { duck = on ? 0.25 : 1; applyVolume(); };

function mediaMeta(t) {
  try {
    if (!('mediaSession' in navigator)) return;
    navigator.mediaSession.metadata = new MediaMetadata({title: t.title || '', artist: t.artist || '', album: t.album || '',
      artwork: t.thumb ? [{src: t.thumb}] : []});
    const ms = navigator.mediaSession;
    ms.setActionHandler('play', () => a.play());
    ms.setActionHandler('pause', () => a.pause());
    ms.setActionHandler('nexttrack', () => next(false));
    ms.setActionHandler('previoustrack', () => prev());
    ms.setActionHandler('seekto', (d) => { if (d.seekTime != null) a.currentTime = d.seekTime; });
  } catch (e) {}
}

// ---- mini mode
async function setMini(on) {
  on = !!on; if (on === isMini) return;
  if (on) {
    isMini = true; document.body.classList.add('mini'); $('menu').hidden = true;
    try { await api().set_mini(true); } catch (e) {}
    waveKick();
  } else {
    try { await api().set_mini(false); } catch (e) {}
    isMini = false; document.body.classList.remove('mini'); render();
  }
}
window.setMini = setMini; window.toggleMini = () => setMini(!isMini);
$('minimode').addEventListener('click', () => setMini(true));
$('mart').addEventListener('click', () => setMini(false));
$('mpp').addEventListener('click', toggle);
$('mprev').addEventListener('click', prev);
$('mnext').addEventListener('click', () => next(false));
$('mx').addEventListener('click', () => api().close());
$('mini').addEventListener('wheel', (e) => {
  e.preventDefault(); S.volume = Math.max(0, Math.min(1, S.volume + (e.deltaY < 0 ? 0.03 : -0.03))); S.muted = false; applyVolume(); sync();
}, {passive: false});

async function init() {
  if (inited) return; inited = true;
  bindIcons();
  const b = await api().boot();
  if (b.mini) { isMini = true; document.body.classList.add('mini'); }
  Object.assign(S, b.state);
  S.muted = false;
  applyVolume();
  if (S.index >= S.queue.length) S.index = S.queue.length - 1;
  showTrack(cur()); render();
  if (!S.queue.length && !isMini) showAddBar(true);
  if (b.autoplay && cur()) playIndex(S.index);
}
window.addEventListener('pywebviewready', init);
if (window.pywebview && window.pywebview.api) init();
setIcon('pp', 'play'); setIcon('mpp', 'play'); setIcon('mutebtn', 'vol');
"""


MUSIC_PAGE = _page("Freeda Music", MUSIC_CSS, MUSIC_BODY, MUSIC_JS)


def main(argv: Optional[List[str]] = None) -> None:
    """Open the music player. ``mini``/``--mini`` opens the compact bar."""
    raw = list(sys.argv if argv is None else argv)
    args = [a.strip().lower() for a in raw[1:]]
    flags = set(args)
    if flags & {"-h", "--help", "help"}:
        print(__doc__)
        return

    # Dock identity before touching the hub (which reads the screens and so
    # starts AppKit): adopt() may re-exec into a real "Freeda Music.app".
    IDENTITY.adopt(raw[1:])
    IDENTITY.prepare()

    import media_player          # local import keeps this module a thin shell
    import webview

    mini = bool(flags & {"mini", "--mini", "-m"})
    debug = bool(flags & {"--debug", "-d"})

    hub = media_player.HUB
    hub.standalone = True         # no dock window, no mini_orb level juggling
    hub.state["mini"]["music"] = mini
    media_player.open_music()
    webview.start(debug=debug)


if __name__ == "__main__":
    main()
