
const v = $('v'), va = $('va'), stage = $('stage'), seek = $('seek');
let cur = null, ups = [], qitems = [], qindex = -1, P = {volume: .8, autoplay: true, loop: false, rate: 1, liked: []};
let req = 0, qSel = 'auto', capLoaded = false, capOn = false, maxed = false, full = false, retried = null;
let duck = 1, idleT, seeking = false, pendingSeek = 0, pendingAudio = 0, disliked = false, inited = false, saveT, progAt = 0;
let isMini = false;
const mseek = $('mseek');
function syncSeek(val, p, b) { for (const el of [seek, mseek]) { el.value = val; fillRange(el, p, b); } }
function setTimes(c, d) { $('cur').textContent = c; $('dur').textContent = d; $('mcur').textContent = c; $('mdur').textContent = d; }
function updateMini() {
  $('mtt').textContent = cur ? (cur.title || 'Video') : 'Ready to play';
  $('mar').textContent = cur ? (cur.channel || '') : 'Open the full player to load a video';
  const m = $('mart'); if (cur && cur.thumb) { m.src = cur.thumb; m.style.visibility = 'visible'; } else { m.removeAttribute('src'); m.style.visibility = cur ? 'visible' : 'hidden'; }
}
$('mart').addEventListener('error', () => { $('mart').style.visibility = 'hidden'; });

function savePrefs() { clearTimeout(saveT); saveT = setTimeout(() => { try { api().save_prefs(P); } catch (e) {} }, 400); }
function applyVolume() { const vol = Math.max(0, Math.min(1, P.volume * duck)); v.volume = vol; va.volume = vol; }

// ---- paired audio: a video-only quality (1080p and up) plays its sound through
// this hidden <audio>, kept in step with the <video>.
va.addEventListener('loadedmetadata', () => { if (pendingAudio) { try { va.currentTime = pendingAudio; } catch (e) {} pendingAudio = 0; } });
function loadAudio(url, at) {
  va.pause();
  if (!url) { pendingAudio = 0; va.removeAttribute('src'); try { va.load(); } catch (e) {} return; }
  pendingAudio = at || 0; va.src = url; va.playbackRate = P.rate;
  va.volume = Math.max(0, Math.min(1, P.volume * duck)); try { va.load(); } catch (e) {}
}
function playAudio() { if (va.getAttribute('src')) va.play().catch(() => {}); }
// Seeking an HLS audio track rebuffers it, so nudging it back every update makes
// the sound stutter. Both elements follow the same media clock, so leave them
// alone unless they genuinely drift far apart, and then correct only rarely.
let lastAudioFix = 0;
function syncAudio(force) {
  if (!va.getAttribute('src')) return;
  if (force) { try { va.currentTime = v.currentTime; } catch (e) {} lastAudioFix = Date.now(); return; }
  if (va.paused || v.paused) return;
  if (Math.abs(va.currentTime - v.currentTime) > 1.0 && Date.now() - lastAudioFix > 5000) {
    lastAudioFix = Date.now();
    try { va.currentTime = v.currentTime; } catch (e) {}
  }
}
// ---- play history / resume (shared store, keyed by the video's page URL)
function reportProgress(force) {
  if (!cur || !cur.pageUrl || !v.getAttribute('src')) return;
  const now = Date.now(); if (!force && now - progAt < 4000) return;
  progAt = now;
  const d = v.duration || cur.duration || 0, sec = v.currentTime || 0;
  try { api().progress(cur.pageUrl, sec, d, mediaKind, !v.paused && !v.ended, !!v.ended,
                       cur.title || '', cur.channel || '', cur.thumb || ''); } catch (e) {}
}
window.addEventListener('pagehide', () => reportProgress(true));
function busy(msg) { const b = $('busy'); b.hidden = !msg; if (msg) $('busytxt').textContent = msg; }
function showError(msg) { $('empty').hidden = false; $('empty').firstElementChild.innerHTML = '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 3 2.5 20h19L12 3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".5" fill="currentColor"/></svg> ' + esc(msg); busy(''); }
function fmtN(n) { if (n == null) return ''; if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'; if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K'; return String(n); }

// ---- loading
async function loadVideo(text, o) {
  o = o || {}; const keep = !!o.keep;     // o.play: start immediately; otherwise it waits for the play button
  text = (text || '').trim(); if (!text) return;
  const t = ++req; busy('Extracting a playable stream…');
  $('url').value = text;
  try {
    const r = await api().load(text);
    if (t !== req) return;
    if (r.error) throw new Error(r.error);
    // Pick up where this video was left off, unless a point was given.
    let at = o.at || 0;
    if (!at) {
      try {
        const p = await api().resume(r.video.pageUrl || text);
        if (t !== req) return;
        if (p && !p.completed && p.sec > 5) { at = p.sec; toast('Resuming where you left off'); }
      } catch (e) {}
    }
    if (keep && Number.isInteger(o.index) && o.index >= 0) {
      qindex = o.index; await setQueue(qitems, qindex);
    }
    renderUp(); startVideo(r.video, {play: !!o.play, at});
  } catch (e) {
    if (t === req) {
      const msg = e.message || String(e);
      if (!movieFail(msg)) showError(msg);
    }
  }
}
window.loadVideo = loadVideo;

function queueHit(item) {
  return {title:item.title || 'Untitled video', subtitle:item.channel || item.artist || '',
    thumb:item.thumb || '', target:item.pageUrl || item.target || item.url || '', duration:item.duration || 0};
}
function adoptQueue(q) {
  qitems = (q && q.items) || []; qindex = Number.isInteger(q && q.index) ? q.index : -1;
  ups = qitems.slice(qindex >= 0 ? qindex + 1 : 0); renderUp();
}
async function setQueue(items, index) {
  const q = await api().video_queue_set(items, index, mediaKind);
  adoptQueue(q); return q;
}
async function addQueue(items) {
  const q = await api().video_queue_add(items, mediaKind);
  adoptQueue(q); return q;
}
async function playQueueAt(index) {
  const hit = qitems[index]; if (!hit) return;
  await setQueue(qitems, index);
  loadVideo(hit.target, {keep:true, play:true, index});
}

// ---- movies: a catalogue browser for `freeda movie`
let movieMode = false, movieEntries = [];
/** Videos and movies keep separate shared queues, playlists and Likes. */
let mediaKind = 'video';
function setMovieStatus(msg) { const el = $('mstatus'); if (el) el.textContent = msg || ''; }
function renderMovies(entries) {
  movieEntries = entries || [];
  const grid = $('mgrid');
  if (!grid) return;
  if (!movieEntries.length) { grid.innerHTML = ''; return; }
  grid.innerHTML = movieEntries.map((m, i) => {
    const poster = m.poster || m.backdrop || '';
    const rating = (typeof m.rating === 'number') ? '  '+`<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>` + m.rating.toFixed(1) : '';
    const kind = (m.type === 'tv') ? 'Series' : 'Movie';
    return '<button class="mcard" type="button" data-i="' + i + '">' +
      '<span class="p">' + (poster ? '<img src="' + esc(poster) + '" alt="" loading="lazy" onerror="this.style.display=\'none\'">' : '') +
      (m.type === 'tv' ? '<span class="k">TV</span>' : '') + '</span>' +
      '<span class="t">' + esc(m.title || '') + '</span>' +
      '<span class="y">' + esc(m.year || '') + ' · ' + kind + rating + '</span>' +
      '</button>';
  }).join('');
  setMovieStatus(movieEntries.length + ' result' + (movieEntries.length === 1 ? '' : 's') + ' — click one to play');
}
// A failed movie/series load should not strand the user on a black window:
// reopen the catalogue with the reason so another result can be chosen.
function movieFail(msg) {
  if (!movieMode) return false;
  showMovies(true);
  setMovieStatus('<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 3 2.5 20h19L12 3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".5" fill="currentColor"/></svg> ' + (msg || 'That title could not be played.') + ' — try another result');
  return true;
}
async function searchMovies(q) {
  q = (q || '').trim(); if (!q) return;
  setMovieStatus('Searching…');
  try {
    const r = await api().search_movies(q);
    if (r.error) { renderMovies([]); setMovieStatus(r.error); return; }
    const entries = r.entries || [];
    renderMovies(entries);
    if (!entries.length) setMovieStatus('No movies found for “' + q + '”.');
  } catch (e) { renderMovies([]); setMovieStatus(e && e.message ? e.message : String(e)); }
}
function showMovies(on) {
  const panel = $('movies'); if (!panel) return;
  panel.hidden = !on;
  if (on) setTimeout(() => { const q = $('mq'); q.focus(); q.select(); }, 40);
}
$('mbar').addEventListener('submit', (ev) => { ev.preventDefault(); searchMovies($('mq').value); });
$('mgrid').addEventListener('click', (ev) => {
  const card = ev.target.closest('.mcard'); if (!card) return;
  const m = movieEntries[+card.dataset.i]; if (!m) return;
  $('mq').value = m.title || '';
  showMovies(false);
  loadVideo(m.target || m.watch, { play: true });
});
$('mclose').addEventListener('click', () => showMovies(false));

function startVideo(d, o) {
  o = o || {}; cur = d; retried = null; qSel = 'auto'; clearCaps(); disliked = false;
  // A movie and a video have separate queues, playlists and Likes; follow the item.
  const k = d.kind === 'movie' ? 'movie' : 'video';
  if (k !== mediaKind) {
    mediaKind = k;
    api().video_playlist('Liked', mediaKind)
      .then((r) => { P.liked = ((r && r.items) || []).map((x) => x.target); setLikes(); })
      .catch(() => {});
  }
  $('empty').hidden = true;
  if (movieMode) showMovies(false);
  $('vt').textContent = d.title || 'Video';
  $('vc').textContent = [d.channel, d.resolution].filter(Boolean).join(' · ');
  const av = $('av'); if (d.thumb) av.src = d.thumb; else av.removeAttribute('src');
  setLikes(); 
  loadAudio(d.audio || '', o.at || 0);
  v.poster = d.thumb || ''; v.src = d.url; pendingSeek = o.at || 0; v.playbackRate = P.rate; v.loop = P.loop; va.loop = P.loop; applyVolume(); v.load();
  if (o.play) { const p = v.play(); if (p && p.catch) p.catch(() => { busy(''); renderPlay(); }); }
  else { busy(''); toast('Ready. Press play to start.'); }
  renderPlay(); updateMini();
  document.title = d.title || 'Video Player';
}
function renderUp() {
  const ul = $('ul');
  ul.innerHTML = ups.length ? ups.map((u, i) =>
    '<div class="up" data-i="' + i + '"><div class="th"><img src="' + esc(u.thumb) + '" alt="" onerror="this.style.display=\'none\'">' +
    (u.duration ? '<b>' + fmt(u.duration) + '</b>' : '') + '</div><div><div class="u1">' + esc(u.title) +
    '</div><div class="u2">' + esc(u.subtitle || u.artist || '') + '</div></div></div>').join('')
    : '<div class="none">Nothing queued. Add ' + mediaKind + 's with the ⋯ menu.</div>';
}
$('ul').addEventListener('click', (ev) => {
  const el = ev.target.closest('.up'); if (!el) return;
  playQueueAt(qindex + 1 + (+el.dataset.i));
});
$('qclear').addEventListener('click', async () => { adoptQueue(await api().video_queue_clear(mediaKind)); toast((mediaKind === 'movie' ? 'Movie' : 'Video') + ' queue cleared'); });
setInterval(async () => {
  try {
    const q = await api().video_queue(mediaKind);
    if (JSON.stringify(q.items) !== JSON.stringify(qitems) || q.index !== qindex) adoptQueue(q);
  } catch (e) {}
}, 4000);

// ---- like / share / menu
function setLikes() {
  const liked = !!cur && P.liked.includes(cur.pageUrl);
  $('like').classList.toggle('on', liked); $('dis').classList.toggle('on', disliked);
  const base = cur && cur.likes != null ? cur.likes : null;
  $('lc').textContent = base != null ? fmtN(base + (liked ? 1 : 0)) : (liked ? '1' : '');
  $('like').querySelector('svg').style.fill = liked ? 'currentColor' : 'none';
}
$('like').addEventListener('click', () => {
  if (!cur) return;
  api().video_toggle_like(queueHit(cur), mediaKind).then((on) => {
    const i = P.liked.indexOf(cur.pageUrl);
    if (on && i < 0) P.liked.push(cur.pageUrl);
    else if (!on && i >= 0) P.liked.splice(i, 1);
    if (on) disliked = false;
    setLikes();
  }).catch(() => toast('Could not update Liked videos'));
});
$('dis').addEventListener('click', () => { if (!cur) return; disliked = !disliked; if (disliked) { const i = P.liked.indexOf(cur.pageUrl); if (i >= 0) P.liked.splice(i, 1); } setLikes(); });
$('shr').addEventListener('click', async () => { if (!cur) return; await api().copy(cur.pageUrl); toast('Link copied'); });
$('more').addEventListener('click', (ev) => {
  ev.stopPropagation(); const m = $('menu');
  m.innerHTML = (cur ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div><div class="sep"></div>' : '') +
    (cur ? '<div data-m="qadd">Add to shared ' + mediaKind + ' queue</div><div data-m="padd">Add to ' + mediaKind + ' playlist…</div><div data-m="pplay">Play a ' + mediaKind + ' playlist…</div><div class="sep"></div>' : '') +
    '<div data-m="loop">' + (P.loop ? '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> ' : '') + 'Loop video</div>' +
    '<div data-m="auto">' + (P.autoplay ? '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> ' : '') + 'Autoplay next</div>' +
    '<div data-m="max">' + (maxed ? 'Leave max mode' : 'Max mode') + '</div>' +
    '<div data-m="fs">' + (full ? 'Leave full screen' : 'Full screen') + '</div>';
  m.style.right = '16px'; m.style.top = (stage.getBoundingClientRect().bottom + 46) + 'px';
  if (maxed || full) { m.style.top = 'auto'; m.style.bottom = '60px'; } else { m.style.bottom = 'auto'; }
  m.hidden = !m.hidden;
});
$('menu').addEventListener('click', async (ev) => {
  const k = ev.target.dataset.m; $('menu').hidden = true;
  if (k === 'open' && cur) api().open_external(cur.pageUrl);
  else if (k === 'copy' && cur) { await api().copy(cur.pageUrl); toast('Link copied'); }
  else if (k === 'qadd' && cur) { await addQueue([queueHit(cur)]); toast('Added to shared ' + mediaKind + ' queue'); }
  else if (k === 'padd' && cur) {
    const name = window.prompt(mediaKind === 'movie' ? 'Movie playlist name' : 'Video playlist name');
    if (name && name.trim()) { const r = name.trim().toLowerCase() === 'liked' ? {} : await api().video_playlist_create(name.trim(), mediaKind); if (r.error && !r.playlists) { toast(r.error); return; }
      await api().video_playlist_add(name.trim(), queueHit(cur), mediaKind); toast('Saved to ' + name.trim()); }
  }
  else if (k === 'pplay') {
    const lists = (await api().video_library(mediaKind)).playlists || [];
    const name = window.prompt('Play which ' + mediaKind + ' playlist?\n' + lists.map(x => x.name).join(', '));
    if (name && name.trim()) { const list = await api().video_playlist(name.trim(), mediaKind); const items = list.items || [];
      if (!items.length) toast('That playlist is empty'); else { await setQueue(items, 0); loadVideo(items[0].target, {keep:true, play:true, index:0}); } }
  }
  else if (k === 'loop') { P.loop = !P.loop; v.loop = P.loop; va.loop = P.loop; savePrefs(); toast('Loop ' + (P.loop ? 'on' : 'off')); }
  else if (k === 'auto') { P.autoplay = !P.autoplay; savePrefs(); toast('Autoplay ' + (P.autoplay ? 'on' : 'off')); }
  else if (k === 'max') setMax(!maxed);
  else if (k === 'fs') setFullscreen(!full);
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('#menu,#more')) $('menu').hidden = true;
  if (!e.target.closest('#pop,#gear')) $('pop').hidden = true;
});

// ---- captions
function clearCaps() { capLoaded = false; capOn = false; v.querySelectorAll('track').forEach(t => t.remove()); $('ccb').classList.remove('on'); }
async function toggleCaps() {
  if (!cur) return;
  if (!cur.caption) { toast('No captions available'); return; }
  if (!capLoaded) {
    try {
      const r = await api().captions(cur.caption); if (r.error || !r.text) throw new Error(r.error || 'empty');
      const tr = document.createElement('track'); tr.kind = 'subtitles'; tr.label = 'English'; tr.srclang = 'en';
      tr.src = URL.createObjectURL(new Blob([r.text], {type: 'text/vtt'})); tr.default = true; v.appendChild(tr);
      capLoaded = true; capOn = false;
    } catch (e) { toast('Could not load captions'); return; }
  }
  capOn = !capOn;
  for (const t of v.textTracks) t.mode = capOn ? 'showing' : 'hidden';
  $('ccb').classList.toggle('on', capOn);
}
$('ccb').addEventListener('click', toggleCaps);

// ---- speed / quality popup
$('gear').addEventListener('click', (ev) => {
  ev.stopPropagation(); const pop = $('pop');
  if (!pop.hidden) { pop.hidden = true; return; }
  renderPop();
});
function renderPop() {
  const pop = $('pop');
  const speeds = [0.5, 0.75, 1, 1.25, 1.5, 2];
  let h = '<h4>Speed</h4><div class="chips">' + speeds.map(s => '<span class="chip' + (P.rate === s ? ' on' : '') + '" data-rate="' + s + '">' + s + '×</span>').join('') + '</div>';
  if (cur && cur.qualities && cur.qualities.length) {
    h += '<h4>Quality</h4><div class="chips"><span class="chip' + (qSel === 'auto' ? ' on' : '') + '" data-q="auto">Auto</span>' +
      cur.qualities.map(q => '<span class="chip' + (String(qSel) === String(q.id) ? ' on' : '') + '" data-q="' + esc(q.id) + '">' + esc(q.label) + '</span>').join('') + '</div>';
  }
  pop.innerHTML = h; pop.hidden = false;
}
$('pop').addEventListener('click', (ev) => {
  const r = ev.target.dataset.rate, q = ev.target.dataset.q;
  if (r) { P.rate = parseFloat(r); v.playbackRate = P.rate; va.playbackRate = P.rate; savePrefs(); renderPop(); }
  else if (q) { setQuality(q); $('pop').hidden = true; }
});
function setQuality(id) {
  if (!cur) return;
  const at = v.currentTime, was = !v.paused;
  let url = cur.url, audio = cur.audio || '';
  if (id !== 'auto') {
    const q = cur.qualities.find(x => String(x.id) === String(id));
    if (q) { url = q.url; if (!q.muxed) audio = q.audio || ''; }
  }
  qSel = id; loadAudio(audio, at); v.src = url; pendingSeek = at; v.load(); if (was) v.play().catch(() => {});
}

// ---- playback / controls
function renderPlay() {
  const paused = v.paused || v.ended;
  const bp = $('bigplay'); bp.hidden = !cur; bp.classList.toggle('pl', !paused);
  setIcon(bp, paused ? 'play' : 'pause'); setIcon('mpp', paused ? 'play' : 'pause');
}
function togglePlay() { if (!cur) return; if (v.paused) v.play().catch(() => {}); else v.pause(); }
$('bigplay').addEventListener('click', togglePlay);
v.addEventListener('click', togglePlay);
v.addEventListener('dblclick', () => (isMini ? setMini(false) : full ? setFullscreen(false) : setMax(!maxed)));
v.addEventListener('play', () => { renderPlay(); playAudio(); wake(); try { api().notify_playing(true); } catch (e) {} reportProgress(true); });
v.addEventListener('playing', () => {
  busy(''); retried = null; renderPlay();
  // Resume the paired audio after a buffering gap; its clock was paused with
  // the picture, so there is nothing to re-seek.
  if (va.getAttribute('src') && va.paused) va.play().catch(() => {});
});
v.addEventListener('pause', () => { va.pause(); renderPlay(); wake(); try { api().notify_playing(false); } catch (e) {} reportProgress(true); });
v.addEventListener('waiting', () => { if (cur) busy('Buffering…'); if (va.getAttribute('src') && !va.paused) va.pause(); });
v.addEventListener('canplay', () => busy(''));
v.addEventListener('loadedmetadata', () => { busy(''); if (pendingSeek) { v.currentTime = pendingSeek; pendingSeek = 0; } upd(); });
v.addEventListener('ended', () => {
  va.pause();
  reportProgress(true);
  renderPlay();
  if (!P.loop && P.autoplay && qindex + 1 < qitems.length) playQueueAt(qindex + 1);
});
v.addEventListener('error', async () => {
  if (!cur || !v.getAttribute('src')) return;
  // WebKit fires a stray `error` while it recovers an HLS stream, without
  // setting `MediaError`. Only a real media failure (v.error) is worth a
  // re-resolve; reloading on the transient event resets playback.
  if (!v.error) return;
  if (retried !== cur.pageUrl) {
    retried = cur.pageUrl; const at = v.currentTime; busy('Refreshing stream…');
    try { const r = await api().refresh(cur.pageUrl); if (r.error) throw new Error(r.error); startVideo(r.video, {at, play: at > 0.5}); retried = cur.pageUrl; }
    catch (e) { const m = e.message || String(e); if (!movieFail(m)) showError(m); }
  } else { const m = 'The stream could not be played. The format may be unsupported or the link may have expired.'; if (!movieFail(m)) showError(m); }
});
function upd() {
  if (seeking) return;
  const d = v.duration || 0, p = d ? v.currentTime / d * 100 : 0;
  let b = 0; try { if (d && v.buffered.length) b = v.buffered.end(v.buffered.length - 1) / d * 100; } catch (e) {}
  syncSeek(p * 10, p, b);
  setTimes(fmt(v.currentTime, true), isFinite(d) ? fmt(d, true) : '00:00');
  syncAudio(false);
  reportProgress(false);
}
v.addEventListener('timeupdate', upd); v.addEventListener('progress', upd);
v.addEventListener('seeked', () => reportProgress(true));
function bindSeek(el) {
  el.addEventListener('input', () => { seeking = true; syncSeek(el.value, el.value / 10); const c = fmt((v.duration || 0) * el.value / 1000, true); $('cur').textContent = c; $('mcur').textContent = c; });
  el.addEventListener('change', () => { if (v.duration) v.currentTime = v.duration * el.value / 1000; seeking = false; syncAudio(true); });
}
bindSeek(seek); bindSeek(mseek);

function wake() {
  stage.classList.remove('idle'); clearTimeout(idleT);
  if (!v.paused && cur) idleT = setTimeout(() => stage.classList.add('idle'), 2600);
}
stage.addEventListener('mousemove', wake);

// ---- max mode
async function setMax(on) {
  if (full && on) return;
  if (isMini && on) return;
  maxed = !!on; document.body.classList.toggle('max', maxed);
  setIcon('maxb', maxed ? 'shrink' : 'expand'); $('maxb').title = maxed ? 'Leave max mode (M)' : 'Max mode (M)';
  try { await api().set_max(maxed); } catch (e) {}
}
$('maxb').addEventListener('click', () => setMax(!maxed));

// ---- full screen
// The window goes native fullscreen; the page then hides its chrome and lets the
// stage fill the screen. The Python side reports native changes (Esc, the green
// window button) through syncFullscreen so the class and button stay in step.
let fsBusy = false, fsT;
function applyFull(on) {
  full = !!on; document.body.classList.toggle('fs', full);
  setIcon('fsb', full ? 'shrink' : 'full');
  $('fsb').title = full ? 'Leave full screen (F)' : 'Full screen (F)';
  if (full) wake();
}
async function setFullscreen(on) {
  on = !!on;
  if (fsBusy) return;                     // one native transition at a time
  if (on) {
    if (isMini) { await setMini(false); await new Promise(r => setTimeout(r, 250)); }
    if (maxed) await setMax(false);
  }
  fsBusy = true; clearTimeout(fsT);
  fsT = setTimeout(() => { fsBusy = false; }, 1200);
  applyFull(on);
  try { const ok = await api().set_fullscreen(on); if (ok === false) applyFull(!on); }
  catch (e) { applyFull(!on); }
}
window.syncFullscreen = (on) => {
  fsBusy = false; clearTimeout(fsT);
  applyFull(on);       // only mirror the native state; never resize mid-transition
};
$('fsb').addEventListener('click', () => setFullscreen(!full));

// ---- mini mode
// The <video> element itself is positioned over the mini thumbnail (never re-parented, so playback is not interrupted).
function placeMiniVideo() {
  if (!isMini) return;
  const r = $('mart').getBoundingClientRect();
  if (r.width < 10) return;
  Object.assign(v.style, {left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px'});
}
function miniVisuals(on) {
  if (on) {
    v.classList.add('minivid'); v.title = 'Click: play / pause. Double-click: expand';
    placeMiniVideo(); requestAnimationFrame(placeMiniVideo); setTimeout(placeMiniVideo, 120); setTimeout(placeMiniVideo, 400);
  } else {
    v.classList.remove('minivid'); v.removeAttribute('title');
    ['left', 'top', 'width', 'height'].forEach(k => { v.style[k] = ''; });
  }
}
window.addEventListener('resize', placeMiniVideo);
async function setMini(on) {
  on = !!on; if (on === isMini) return;
  if (on) {
    if (full) { await setFullscreen(false); await new Promise(r => setTimeout(r, 800)); }
    if (maxed) await setMax(false);
    isMini = true; document.body.classList.add('mini'); $('menu').hidden = true; $('pop').hidden = true;
    try { await api().set_mini(true); } catch (e) {}
    miniVisuals(true);
  } else {
    miniVisuals(false);
    try { await api().set_mini(false); } catch (e) {}
    isMini = false; document.body.classList.remove('mini');
  }
}
window.setMini = setMini; window.toggleMini = () => setMini(!isMini);
$('minimode').addEventListener('click', () => setMini(true));
$('mart').addEventListener('click', () => setMini(false));
$('mpp').addEventListener('click', togglePlay);
$('mx').addEventListener('click', () => api().close());

// ---- chrome
$('bar').addEventListener('submit', (ev) => { ev.preventDefault(); const t = $('url').value.trim(); if (t) loadVideo(t); });
function showBar(show) { const b = $('bar'); b.hidden = show === undefined ? !b.hidden : !show; if (!b.hidden) { $('url').focus(); $('url').select(); } }
$('addbtn').addEventListener('click', () => { if (movieMode) { showMovies($('movies').hidden); } else { showBar(); } });
$('minbtn').addEventListener('click', () => api().minimize());
$('closebtn').addEventListener('click', () => api().close());
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); if (movieMode) { showMovies(true); $('mq').focus(); } else { showBar(true); } return; }
  if (e.key === 'Escape') { if (movieMode && !$('movies').hidden) { showMovies(false); return; } $('menu').hidden = true; $('pop').hidden = true; if (maxed) setMax(false); return; }
  if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (k === ' ') { e.preventDefault(); togglePlay(); }
  else if (k === 'ArrowRight') { if (v.duration) v.currentTime = Math.min(v.duration, v.currentTime + 5); syncAudio(true); wake(); }
  else if (k === 'ArrowLeft') { v.currentTime = Math.max(0, v.currentTime - 5); syncAudio(true); wake(); }
  else if (k === 'ArrowUp') { e.preventDefault(); P.volume = Math.min(1, P.volume + .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'ArrowDown') { e.preventDefault(); P.volume = Math.max(0, P.volume - .05); applyVolume(); savePrefs(); toast('Volume ' + Math.round(P.volume * 100) + '%'); }
  else if (k === 'm' || k === 'M') { if (isMini) setMini(false); else if (full) setFullscreen(false); else setMax(!maxed); }
  else if (k === 'f' || k === 'F') setFullscreen(!full);
  else if (k === 'c' || k === 'C') toggleCaps();
});

window.remoteControl = (cmd) => {
  if (cmd === 'pause') v.pause();
  else if (cmd === 'play') { if (cur) v.play().catch(() => {}); }
  else if (cmd === 'toggle') togglePlay();
  else if (cmd === 'next') { if (ups.length) { const n = ups.shift(); renderUp(); loadVideo(n.url, {keep: true, play: true}); } }
  else if (cmd === 'prev') { v.currentTime = 0; syncAudio(true); }
};
window.pauseExternal = () => v.pause();
window.setDuck = (on) => { duck = on ? 0.25 : 1; applyVolume(); };

async function init() {
  if (inited) return; inited = true;
  bindIcons(); setIcon('maxb', 'expand'); setIcon('fsb', 'full'); setIcon('bigplay', 'play'); setIcon('mpp', 'play');
  const b = await api().boot();
  Object.assign(P, b.prefs); applyVolume(); v.playbackRate = P.rate; v.loop = P.loop; va.loop = P.loop;
  mediaKind = b.kind === 'movie' ? 'movie' : 'video';
  adoptQueue(b.queue || {items:[], index:-1}); updateMini();
  if (b.mini) { isMini = true; document.body.classList.add('mini'); miniVisuals(true); }
  if (b.movies) {
    movieMode = true;
    document.title = 'Freeda Movies';
    const t = document.querySelector('#head .ttl'); if (t) t.textContent = 'Movies & Shows';
    $('addbtn').title = 'Search movies & shows (Cmd+L)';
    if (b.pending) loadVideo(b.pending, {play: true}); else if (!isMini) showMovies(true);
  } else if (b.pending) loadVideo(b.pending, {play: true});
  else if (!isMini) $('url').focus();
}
window.addEventListener('pywebviewready', init);
if (window.pywebview && window.pywebview.api) init();
