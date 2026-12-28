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
  like: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>'),
  dislike: P_('<path d="M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>', ' style="transform:rotate(180deg)"'),
  share: P_('<path d="M14 4l7 7-7 7v-4c-6 0-9 2-11 6 1-7 4-11 11-12z"/>'),
  pip: P_('<rect x="3" y="5" width="18" height="14" rx="3"/><rect x="12" y="11" width="6" height="5" rx="1.2" fill="currentColor"/>'),
  chev: P_('<path d="M6 15l6-6 6 6"/>'),
  search: P_('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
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
function toast(msg, icon) { const t = $('toast'); t.textContent = ''; if (icon) { const sp = document.createElement('span'); sp.innerHTML = icon + ' '; t.appendChild(sp); } t.appendChild(document.createTextNode(msg)); t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), 2200); }
function typing(ev) { const t = ev.target; return t && (t.tagName === 'INPUT' && t.type === 'text'); }
function api() { return window.pywebview && window.pywebview.api; }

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

function setStatus(msg, err, icon) { const s = $('st'); s.textContent = ''; if (icon) { const sp = document.createElement('span'); sp.innerHTML = icon + ' '; s.appendChild(sp); } s.appendChild(document.createTextNode(msg || '')); s.className = err ? 'err' : ''; }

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
  const ma = $('mart'); if (t && t.thumb) { ma.src = t.thumb; ma.style.visibility = 'visible'; } else { ma.removeAttribute('src'); ma.style.visibility = t ? 'visible' : 'hidden'; }
  seedTrack(t);
  setHeart();
}
$('art').addEventListener('error', () => { $('art').style.visibility = 'hidden'; });
$('mart').addEventListener('error', () => { $('mart').style.visibility = 'hidden'; });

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
                        : '<button class="rm" data-rm="' + i + '" title="Remove"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>';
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
    fails++; setStatus((e.message || e), true, ICON);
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
  } catch (e) { toast((e.message || e), ICON); }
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
  else setStatus('Could not play this track', true, ICON);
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
