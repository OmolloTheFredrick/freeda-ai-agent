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

from freeda_app.shared import macos_app
from freeda_app.integrations.media_core import _page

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
.trk{display:grid;grid-template-columns:28px 1fr auto 20px 20px;gap:8px;align-items:center;padding:9px 8px;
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
.trk .more{background:none;border:none;color:var(--dim);cursor:pointer;padding:0;width:20px;height:20px;opacity:.5}
.trk:hover .more,.trk .more:hover{opacity:1;color:var(--text)}
.trk .more svg{width:15px;height:15px}
#tabs{display:flex;gap:16px;align-items:center;min-width:0}
#tabs span{cursor:pointer;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-bottom:2px;
border-bottom:2px solid transparent}
#tabs span.on{color:var(--text);border-bottom-color:var(--accent)}
#tabs span.back{color:var(--text)}
#lhead .r{flex:none}
#lhead .act{color:var(--accent);cursor:pointer}
#lhead .act.bad{color:#fca5a5}
#lhead .act:hover{text-decoration:underline}
.menu{max-height:72vh;overflow-y:auto}
.menu .hd{color:var(--dim);font-size:10.5px;cursor:default;padding:6px 10px 3px;text-transform:uppercase;letter-spacing:.04em}
.menu .hd:hover{background:none}
#askout{margin:0 14px 10px;padding:10px 26px 10px 12px;border:1px solid rgba(139,107,255,.45);border-radius:12px;
background:rgba(139,107,255,.1);font-size:12.5px;line-height:1.5;flex:none;max-height:160px;overflow-y:auto;position:relative;
user-select:text;-webkit-user-select:text;white-space:pre-wrap}
#askout[hidden]{display:none}
#askout .done{color:var(--accent);margin-top:6px;font-size:11.5px}
#askout .x{position:absolute;top:6px;right:9px;cursor:pointer;color:var(--dim)}
#askbar input{border-color:rgba(139,107,255,.5)}
#info{position:absolute;inset:0;z-index:35;background:radial-gradient(120% 90% at 20% 0%,rgba(20,24,60,.99),rgba(7,11,24,.99));
border-radius:18px;display:flex;flex-direction:column}
#info[hidden]{display:none}
#ihead{display:flex;align-items:center;gap:10px;padding:12px 14px 8px;flex:none}
#ihead .drag{flex:1;min-width:0}
#ititle{font-size:13px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#ibody{flex:1;overflow-y:auto;padding:2px 20px 18px;user-select:text;-webkit-user-select:text;line-height:1.55}
.ih{padding:6px 0 10px;border-bottom:1px solid var(--line)}
.ih .it{font-size:19px;font-weight:600;line-height:1.25}
.ih .ia{font-size:14px;color:var(--accent);margin-top:3px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.chip{font-size:11px;padding:3px 9px;border-radius:999px;border:1px solid var(--line-hi);background:rgba(138,180,255,.08)}
.warn{margin-top:8px;font-size:11.5px;color:#fcd34d}
.chip.g{cursor:pointer;border-color:rgba(139,107,255,.55);background:rgba(139,107,255,.12)}
.chip.g:hover,.chip.g.on{background:rgba(139,107,255,.35);color:#fff}
.chip.g.on{border-color:#b8a6ff}
#igen{margin-top:10px}
#igen[hidden]{display:none}
#igen .gh{display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--dim);margin:4px 0 5px}
#igen .gh .act{color:var(--accent);cursor:pointer;margin-left:10px}
#igen .gr{display:flex;gap:9px;align-items:center;padding:6px 8px;border-radius:8px;cursor:pointer}
#igen .gr:hover{background:rgba(138,180,255,.08)}
#igen .gr img,#igen .gr .ph{width:34px;height:34px;border-radius:6px;object-fit:cover;flex:none;background:rgba(138,180,255,.1)}
#igen .gr .tm{flex:1;min-width:0}
#igen .gr .t1{font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#igen .gr .t2{font-size:11px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#igen .gr b{color:var(--accent);font-weight:400;font-size:15px;padding:0 4px}
#fbar{display:flex;gap:6px;align-items:center;padding:0 16px 8px;flex:none;overflow-x:auto;scrollbar-width:none}
#fbar::-webkit-scrollbar{display:none}
#fbar[hidden]{display:none}
#flt{flex:none;width:130px;height:24px;padding:0 9px;border-radius:999px;border:1px solid var(--line);background:rgba(0,0,0,.25);
color:var(--text);font-size:11.5px;outline:none}
#flt:focus{border-color:var(--line-hi);width:170px}
#fbar .chip{flex:none;white-space:nowrap;margin:0}
#fbar .chip i{font-style:normal;color:var(--dim);margin-left:4px;font-size:10px}
#fbar .chip.on i{color:#e9e3ff}
.trk .tg{color:#b8a6ff;cursor:pointer}
.trk .tg:hover{text-decoration:underline}
.sec{padding:12px 0 2px}
.sec .sh{font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;color:var(--dim);margin-bottom:5px}
.sec p{margin:0;font-size:13px}
.sec ul{margin:0;padding-left:18px;font-size:13px}
.sec li{margin:3px 0}
.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;font-size:13px}
.kv .k{color:var(--dim)}
.simr{display:flex;gap:8px;align-items:center;padding:7px 10px;border:1px solid var(--line);border-radius:9px;margin:5px 0}
.simr:hover{background:rgba(138,180,255,.08)}
.simr .simmeta{flex:1;min-width:0;display:flex;gap:8px;align-items:center;overflow:hidden}
.simr .simtitle{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.simr .dim{color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.simr .simact{flex:none;border:1px solid var(--line);border-radius:7px;background:rgba(138,180,255,.06);color:var(--accent);padding:4px 8px;cursor:pointer}
.simr .simact:hover{background:rgba(138,180,255,.18);color:var(--text)}
.ifoot{margin-top:18px;display:flex;justify-content:center}
.rbtn{font:inherit;font-size:12px;color:var(--accent);background:rgba(138,180,255,.06);border:1px solid var(--line-hi);
border-radius:999px;padding:5px 16px;cursor:pointer}
.rbtn:hover{background:rgba(138,180,255,.16);color:#fff}
.fl{cursor:pointer;border-bottom:1px dotted rgba(184,166,255,.6)}
.fl:hover,.fl.on{color:#fff;border-bottom-color:#b8a6ff}
.ia .fl{border-bottom-color:transparent}.ia .fl:hover{text-decoration:underline}
.chip.g i,.chip.x i{font-style:normal;opacity:.6;margin-right:3px}
.chip.g b{font-weight:600;font-size:10px;opacity:.65;margin-left:5px}
.chip.x{opacity:.55;border-style:dashed;cursor:default}
.chips.who{margin-top:10px}
.alb{display:flex;flex-direction:column;gap:4px}
.alb .an{font-size:14px;font-weight:600}
.alb .am{font-size:11.5px;color:var(--dim)}
.lnks{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 6px}
.lnk{font-size:11.5px;padding:4px 10px;border-radius:8px;border:1px solid var(--line);color:var(--text);cursor:pointer;
background:rgba(138,180,255,.05)}
.lnk:hover{border-color:var(--line-hi);background:rgba(138,180,255,.14)}
.lyrics{white-space:pre-wrap;overflow-wrap:anywhere;margin:0 0 14px;font:inherit;font-size:12.5px;line-height:1.55;max-height:60vh;overflow:auto}
.lnk::after{content:" ↗";color:var(--dim)}
#fkind{flex:none;height:24px;border-radius:999px;border:1px solid var(--line);background:rgba(0,0,0,.25);color:var(--text);
font-size:11.5px;padding:0 6px;outline:none}
.iload{text-align:center;color:var(--text);padding:60px 16px;line-height:1.7}
.iload .dim{font-size:11.5px}
.spin{width:26px;height:26px;margin:0 auto 14px;border-radius:50%;border:2px solid rgba(138,180,255,.25);border-top-color:var(--accent);
animation:spin 0.9s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.pbtn{margin-top:12px;background:rgba(138,180,255,.12);color:var(--text);border:1px solid var(--line-hi);border-radius:9px;padding:6px 14px;cursor:pointer}
#dlg{position:absolute;inset:0;z-index:45;background:rgba(0,0,0,.5);display:grid;place-items:center;border-radius:18px}
#dlg[hidden]{display:none}
#dlg .box{width:min(300px,86%);background:rgba(12,18,40,.98);border:1px solid var(--line-hi);border-radius:14px;padding:16px}
#dlg .dt{font-size:14px}
#dlg .ds{font-size:11.5px;color:var(--dim);margin-top:4px}
#dlg input{width:100%;margin-top:12px;background:rgba(0,0,0,.3);border:1px solid var(--line-hi);border-radius:9px;color:var(--text);
padding:8px 10px;font:inherit;outline:none}
#dlg .db{display:flex;justify-content:flex-end;gap:8px;margin-top:14px}
#dlg button{background:rgba(138,180,255,.12);color:var(--text);border:1px solid var(--line-hi);border-radius:9px;padding:6px 14px;cursor:pointer;font:inherit}
#dlg button[type=submit]{background:rgba(125,107,255,.35)}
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
      <button class="cbtn" id="askbtn" title="Ask Freeda about the music (Cmd+K)" data-i="spark"></button>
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
  <form class="bar" id="askbar" hidden>
    <input type="text" id="askq" placeholder="Ask about this song, or say “queue 5 more like this”…" autocomplete="off">
    <button id="askgo" type="submit">Ask</button>
  </form>
  <div id="askout" hidden></div>
  <div id="card">
    <img id="art" alt="">
    <div id="meta">
      <div class="r1"><div id="tt">Nothing playing</div>
        <button class="ibtn heart" id="heart" title="Like" data-i="heart"></button>
        <button class="ibtn" id="infob" title="Song info (I)" data-i="info"></button>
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
  <div id="lhead"><div id="tabs"></div><span class="r" id="lright"></span></div>
  <div id="fbar" hidden></div>
  <div id="list"></div>
  <div id="info" hidden>
    <div id="ihead"><div class="drag pywebview-drag-region"><div class="hicon" data-i="info"></div><span id="ititle">Song info</span></div>
      <button class="cbtn" id="iask" title="Ask about this song" data-i="spark"></button>
      <button class="cbtn" id="iclose" title="Close (Esc)" data-i="close"></button></div>
    <div id="ibody"></div>
  </div>
  <div id="dlg" hidden></div>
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
// Playlists are shared with every Freeda device (media_store): `lib` lists them, `plEntries` is the open one.
let lib = [], plName = '', plEntries = [], menuFor = null, pollTick = 0;
// Groups come from the AI song notes (song_info): `songGroups` maps url -> {kind: [values]}, `groups` kind -> [{tag, count}].
// `songTags` is the genre slice (row pills). The list filter is `tagOn` within kind `onKind`, plus `fltText`.
let songTags = {}, songGroups = {}, groups = {}, kinds = [], tagKind = 'genre', tagOn = '', onKind = 'genre', fltText = '';
const KIND_WORD = {genre: (v) => 'more ' + v, mood: (v) => 'more ' + v, artist: (v) => 'more by ' + v,
  album: (v) => 'more from ' + v, label: (v) => 'more on ' + v, producer: (v) => 'more produced by ' + v,
  decade: (v) => 'more from the ' + v, year: (v) => 'more from ' + v, country: (v) => 'more from ' + v,
  language: (v) => 'more in ' + v};
const fkey = (x) => String(x || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const slim = (t) => ({id: t.id, url: t.url, title: t.title, artist: t.artist, album: t.album, duration: t.duration, thumb: t.thumb});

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

// ---- play history / resume (shared store, keyed by the track's page URL)
let progAt = 0;
function reportProgress(force) {
  const t = cur(); if (!t || !t.url || !a.src) return;
  const now = Date.now(); if (!force && now - progAt < 4000) return;
  progAt = now;
  const d = a.duration || t.duration || 0, sec = a.currentTime || 0;
  try { api().progress(t.url, sec, d, 'music', playing(), !!a.ended, t.title || '', t.artist || '', t.thumb || ''); } catch (e) {}
}
window.addEventListener('pagehide', () => reportProgress(true));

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

// kind: 'queue' (the shared queue), 'results' (search) or 'pl' (an open playlist).
// "R&B" covers "Contemporary R&B" (same rule as song_info.tag_matches).
function tagHit(want, have) {
  const w = String(want || '').toLowerCase().replace(/[\s_-]+/g, ' ').trim(); if (!w) return false;
  const re = new RegExp('(^|[^\\w&])' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w&])');
  return (have || []).some(h => re.test(h.toLowerCase().replace(/-/g, ' ')) || re.test(h.toLowerCase()));
}
const tagsOf = (t) => songTags[t && t.url] || [];
const groupsOf = (t, k) => (songGroups[t && t.url] || {})[k] || [];
// Genres and moods nest ("Soul" covers "Neo Soul"); other groups are exact names (same as song_info.facet_matches).
function groupHit(kind, want, have) {
  return kind === 'genre' || kind === 'mood' ? tagHit(want, have) : (have || []).some(h => fkey(h) === fkey(want));
}
function passes(t) {
  if (tagOn && !groupHit(onKind, tagOn, groupsOf(t, onKind))) return false;
  if (!fltText) return true;
  const all = Object.values(songGroups[t.url] || {}).flat().join(' ');
  return fkey(t.title + ' ' + t.artist + ' ' + all).includes(fkey(fltText));
}
const filtering = () => !!(tagOn || fltText) && (mode === 'queue' || mode === 'pl');
function renderFilterBar() {
  const bar = $('fbar'), show = listOpen && (mode === 'queue' || mode === 'pl') && !isMini;
  bar.hidden = !show; if (!show) return;
  if (!$('flt')) {
    bar.innerHTML = '<input id="flt" type="text" placeholder="Name, genre, artist…" autocomplete="off">' +
      '<select id="fkind" title="Group songs by"></select><span id="fchips" style="display:contents"></span>';
    $('flt').addEventListener('input', (e) => { fltText = e.target.value.trim().toLowerCase(); renderList(); });
    $('fkind').addEventListener('change', (e) => { tagKind = e.target.value; renderFilterBar(); });
  }
  const opts = (kinds.length ? kinds : [{kind: 'genre', label: 'Genre'}]);
  const sel = $('fkind'), html = opts.map(k => '<option value="' + k.kind + '">' + esc(k.label) + '</option>').join('');
  if (sel.dataset.h !== html) { sel.innerHTML = html; sel.dataset.h = html; }
  sel.value = tagKind;
  const list = groups[tagKind] || [];
  const top = list.slice(0, 40);
  if (tagOn && (onKind !== tagKind || !top.some(x => x.tag === tagOn))) top.unshift({tag: tagOn, count: 0, kind: onKind});
  $('fchips').innerHTML = top.map(x => {
    const k = x.kind || tagKind, on = tagOn === x.tag && onKind === k;
    return '<span class="chip g' + (on ? ' on' : '') + '" data-ftag="' + esc(x.tag) + '" data-fkind="' + k + '">' +
      esc(x.tag) + (x.count ? '<i>' + x.count + '</i>' : '') + '</span>';
  }).join('') +
    (!list.length ? '<span class="dim" style="font-size:11px;white-space:nowrap">Groups appear as Freeda writes song notes…</span>' : '');
}
$('fbar').addEventListener('click', (ev) => {
  const c = ev.target.closest('[data-ftag]'); if (!c) return;
  const k = c.dataset.fkind || tagKind;
  if (tagOn === c.dataset.ftag && onKind === k) tagOn = ''; else { tagOn = c.dataset.ftag; onKind = k; }
  render();
});
async function loadTags() {
  try {
    const r = await api().tags(); if (!r || r.error) return;
    const next = JSON.stringify([r.songsBy || {}, r.groups || {}]);
    if (next === JSON.stringify([songGroups, groups])) return;
    songGroups = r.songsBy || {}; groups = r.groups || {}; kinds = r.kinds || []; songTags = r.songs || {};
    if ($('menu').hidden && $('dlg').hidden) render();
  } catch (e) {}
}
function setTagFilter(t, kind) { tagOn = t; onKind = tagKind = kind || 'genre'; fltText = ''; if ($('flt')) $('flt').value = ''; if (mode !== 'pl') mode = 'queue'; listOpen = true; render(); }

function row(t, i, kind) {
  const act = kind === 'queue' && i === S.index;
  const tg = tagsOf(t).slice(0, 2).map(x => '<span class="tg" data-tag="' + esc(x) + '">' + esc(x) + '</span>').join(', ');
  const ix = act ? '<span class="eq' + (playing() ? ' on' : '') + '"><i></i><i></i><i></i></span>' : (kind === 'results' ? '' : (i + 1));
  const tail = kind === 'results' ? '<button class="add" data-add="' + i + '" title="Add to queue">+</button>'
                                  : '<button class="rm" data-rm="' + i + '" title="Remove">✕</button>';
  return '<div class="trk' + (act ? ' act' : '') + '" data-i="' + i + '"><div class="ix">' + ix + '</div>' +
    '<div class="tm"><div class="t1">' + esc(t.title) + '</div><div class="t2">' + esc(t.artist) + (tg ? (t.artist ? ' · ' : '') + tg : '') + '</div></div>' +
    '<div class="d">' + (t.duration ? fmt(t.duration) : '') + '</div>' + tail +
    '<button class="more" data-more="' + i + '" title="More">' + ICONS.dots + '</button></div>';
}
function plRow(p, i) {
  return '<div class="trk" data-pl="' + i + '"><div class="ix">' + (p.name === 'Liked' ? '♥' : '♪') + '</div>' +
    '<div class="tm"><div class="t1">' + esc(p.name) + '</div><div class="t2">' + p.count + (p.count === 1 ? ' song' : ' songs') + '</div></div>' +
    '<div class="d"></div><button class="add" data-plplay="' + i + '" title="Add all to the queue and play">▶</button><span></span></div>';
}
const entryAt = (i) => mode === 'results' ? results[i] : mode === 'pl' ? plEntries[i] : S.queue[i];
const tabs = (on) => '<span data-tab="queue"' + (on === 'queue' ? ' class="on"' : '') + '>Now Playing</span>' +
  '<span data-tab="lists"' + (on === 'lists' ? ' class="on"' : '') + '>Playlists</span>';

// Rows for the queue / an open playlist, honouring the genre/text filter (indices stay the real ones).
function filteredRows(items, kind, empty) {
  const rows = items.map((t, i) => [t, i]).filter(([t]) => !filtering() || passes(t));
  if (!rows.length) return items.length ? '<div class="empty">No songs match' + (tagOn ? ' “' + esc(tagOn) + '”' : '') +
    '.<br><span class="act" data-clearflt="1" style="color:var(--accent);cursor:pointer">Clear filter</span></div>' : empty;
  return rows.map(([t, i]) => row(t, i, kind)).join('');
}
function renderList() {
  const list = $('list');
  if (mode === 'pl') list.innerHTML = filteredRows(plEntries, 'pl',
    '<div class="empty">No songs here yet.<br>Use ⋯ on any song to add it to ' + esc(plName) + '.</div>');
  else if (mode === 'queue') list.innerHTML = filteredRows(S.queue, 'queue',
    '<div class="empty">Your queue is empty.<br>Press + to search or paste a link.</div>');
}
function render() {
  const list = $('list'), head = $('lhead');
  if (mode !== 'queue') listOpen = true;
  list.hidden = !listOpen; head.classList.toggle('closed', !listOpen);
  renderFilterBar();
  if (mode === 'results') {
    $('tabs').innerHTML = '<span class="back" data-back="1">‹ Results for “' + esc(resultsFor) + '”</span>';
    $('lright').innerHTML = '<span class="act" data-back="1">Back to queue</span>';
    list.innerHTML = results.length ? results.map((t, i) => row(t, i, 'results')).join('') : '<div class="empty">No results.</div>';
  } else if (mode === 'lists') {
    $('tabs').innerHTML = tabs('lists');
    $('lright').innerHTML = '<span class="act" data-new="1">+ New playlist</span>';
    list.innerHTML = lib.length ? lib.map(plRow).join('') : '<div class="empty">Loading playlists…</div>';
  } else if (mode === 'pl') {
    const n = plEntries.length;
    $('tabs').innerHTML = '<span class="back" data-back="1">‹ ' + esc(plName) + '</span>';
    $('lright').innerHTML = '<span>' + n + (n === 1 ? ' song' : ' songs') + '</span>' +
      (n ? '<span class="act" data-plall="1">Play all</span>' : '') +
      (plName !== 'Liked' ? '<span class="act bad" data-pldel="1">Delete</span>' : '');
    renderList();
  } else {
    $('tabs').innerHTML = tabs('queue');
    const shown = filtering() ? S.queue.filter(passes).length + ' of ' : '';
    $('lright').innerHTML = (tagOn ? '<span class="act" data-playtag="1">Play ' + esc(tagOn) + '</span>' : '') +
      '<span data-toggle="1">' + shown + S.queue.length + (S.queue.length === 1 ? ' track' : ' tracks') +
      '</span><span data-toggle="1">' + ICONS.chev + '</span>';
    renderList();
    const act = list.querySelector('.trk.act'); if (act && act.scrollIntoView) act.scrollIntoView({block: 'nearest'});
  }
  renderTransport();
}

// ---- playlists
async function loadLibrary() {
  try { const r = await api().library(); if (r && r.playlists) lib = r.playlists; } catch (e) {}
}
async function showLists() { mode = 'lists'; render(); await loadLibrary(); if (mode === 'lists') render(); }
async function openPlaylist(name) {
  plName = name; plEntries = []; mode = 'pl'; render();
  try { const r = await api().playlist(name); if (mode === 'pl' && plName === name) { plEntries = r.entries || []; render(); } } catch (e) {}
}
async function refreshLists() {
  if (!$('menu').hidden || !$('dlg').hidden) return;
  if (mode === 'lists') {
    const before = JSON.stringify(lib); await loadLibrary();
    if (mode === 'lists' && JSON.stringify(lib) !== before) render();
  } else if (mode === 'pl') {
    try {
      const r = await api().playlist(plName), next = r.entries || [];
      if (mode === 'pl' && JSON.stringify(next.map(e => e.url)) !== JSON.stringify(plEntries.map(e => e.url))) { plEntries = next; render(); }
    } catch (e) {}
  }
}
async function addToPlaylist(name, e) {
  const r = await api().playlist_add(name, slim(e));
  if (r.error) { toast('⚠ ' + r.error); return; }
  lib = r.playlists || lib;
  if (name === 'Liked' && !S.liked.includes(e.url)) { S.liked = S.liked.concat([e.url]); setHeart(); }
  toast('Saved to ' + name);
  if (mode === 'lists') render();
}
async function newPlaylist(e) {
  const name = await dialog('New playlist', 'Shared with Freeda on every device.', true, 'Create');
  if (!name) return;
  const r = await api().playlist_create(name);
  if (r.error) { toast('⚠ ' + r.error); return; }
  lib = r.playlists || lib;
  if (e) await addToPlaylist(name, e); else toast('Created ' + name);
  if (mode === 'lists') render();
}

// A small in-window dialog (pywebview has no prompt()). Resolves to the text, true, or null.
function dialog(title, sub, input, ok) {
  return new Promise((res) => {
    const d = $('dlg');
    d.innerHTML = '<form class="box"><div class="dt">' + esc(title) + '</div>' + (sub ? '<div class="ds">' + esc(sub) + '</div>' : '') +
      (input ? '<input type="text" id="dlgin" maxlength="60" placeholder="Name">' : '') +
      '<div class="db"><button type="button" data-no="1">Cancel</button><button type="submit">' + esc(ok || 'OK') + '</button></div></form>';
    d.hidden = false;
    const done = (v) => { d.hidden = true; d.innerHTML = ''; res(v); };
    d.querySelector('form').onsubmit = (ev) => {
      ev.preventDefault();
      if (!input) return done(true);
      const v = $('dlgin').value.trim(); if (v) done(v);
    };
    d.querySelector('[data-no]').onclick = () => done(null);
    d.onclick = (ev) => { if (ev.target === d) done(null); };
    if (input) setTimeout(() => $('dlgin').focus(), 0);
  });
}

// ---- song menu (rows' ⋯ and the card's ⋯)
async function openSongMenu(e, from, x, y, extra) {
  const m = $('menu');
  menuFor = e ? {e, from} : null;
  let h = '';
  if (e) {
    if (!lib.length) await loadLibrary();
    h += '<div data-m="info">✨ Song info</div>';
    if (from !== 'queue') h += '<div data-m="playnow">Play now</div><div data-m="queue">Add to queue</div>';
    h += '<div class="sep"></div><div class="hd">Add to playlist</div>';
    lib.forEach((p, k) => { if (!(from === 'pl' && p.name === plName)) h += '<div data-m="pl" data-k="' + k + '">' + (p.name === 'Liked' ? '♥ ' : '♪ ') + esc(p.name) + '</div>'; });
    h += '<div data-m="newpl">+ New playlist…</div>';
    if (from === 'queue') h += '<div class="sep"></div><div data-m="remove">Remove from queue</div>';
    if (from === 'pl') h += '<div class="sep"></div><div data-m="unsave">Remove from ' + esc(plName) + '</div>';
  }
  if (extra) h += (h ? '<div class="sep"></div>' : '') + extra;
  m.innerHTML = h; m.style.right = 'auto'; m.hidden = false;
  const W = window.innerWidth, H = window.innerHeight, mw = m.offsetWidth, mh = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(x - mw, W - mw - 8)) + 'px';
  m.style.top = Math.max(8, Math.min(y, H - mh - 8)) + 'px';
}

// ---- AI song notes
let infoFor = null, simList = [];
async function showInfo(e, refresh) {
  if (!e) { toast('Nothing playing'); return; }
  infoFor = e; genreFor = ''; $('menu').hidden = true;
  $('info').hidden = false; $('ititle').textContent = e.title || 'Song info';
  $('ibody').innerHTML = '<div class="iload"><div class="spin"></div>Looking up “' + esc(e.title) + '”…<br>' +
    '<span class="dim">The first lookup takes a few seconds. After that the notes are saved and open instantly on every device.</span></div>';
  let r;
  try { r = await api().info(slim(e), !!refresh); } catch (er) { r = {error: String(er)}; }
  if (infoFor !== e || $('info').hidden) return;
  if (!r || r.error) {
    $('ibody').innerHTML = '<div class="iload">⚠ ' + esc((r && r.error) || 'No answer') + '<br><button class="pbtn" data-iretry="1">Try again</button></div>';
    return;
  }
  $('ibody').innerHTML = infoHtml(r.info, r);
  if (!r.cached) loadTags();
}
function infoHtml(i, r) {
  const f = r.facets || {};
  // How many other saved songs share a value; values with none aren't links. (No counts from an older app: allow.)
  const rel = (k, v) => {
    if (!r.related) return -1;
    const m = r.related[k] || {}, key = Object.keys(m).find(x => fkey(x) === fkey(v));
    return key === undefined ? 0 : m[key];
  };
  // A value that opens "more of this group in your library" when there is more.
  const fl = (k, v) => rel(k, v) ? '<span class="fl" data-fk="' + k + '" data-fv="' + esc(v) + '" title="' + esc(KIND_WORD[k](v)) +
    ' in your library">' + esc(v) + '</span>' : esc(v);
  const fls = (k, vals) => (vals || []).map(v => fl(k, v)).join(', ');
  const chip = (k, v, icon) => {
    const n = rel(k, v), body = (icon ? '<i>' + icon + '</i>' : '') + esc(v);
    return n ? '<span class="chip g" data-fk="' + k + '" data-fv="' + esc(v) + '" title="' + esc(KIND_WORD[k](v)) + ' in your library">' +
      body + (n > 0 ? '<b>' + n + '</b>' : '') + '</span>' : '<span class="chip x" title="No other saved songs yet">' + body + '</span>';
  };
  const main = (f.artist || [])[0], feat = (f.artist || []).slice(1);
  const who = (main ? chip('artist', main) : '') + feat.map(v => chip('artist', v)).join('') +
    (f.producer || []).map(v => chip('producer', v)).join('') + (f.album || []).map(v => chip('album', v)).join('') +
    (f.year || []).map(v => chip('year', v)).join('');
  const chips = (f.decade || []).map(v => chip('decade', v)).join('') +
    (f.genre || []).map(v => chip('genre', v)).join('') + (f.mood || []).map(v => chip('mood', v, '☾')).join('') +
    (f.country || []).map(v => chip('country', v, '⌖')).join('') + (f.language || []).map(v => chip('language', v, '“')).join('');
  const sec = (t, body) => body ? '<div class="sec"><div class="sh">' + t + '</div>' + body + '</div>' : '';
  const para = (x) => x ? '<p>' + esc(x) + '</p>' : '';
  const a = i.album_info || {}, aName = i.album || (f.album || [])[0] || '';
  const ag = (f.album || [])[0];
  const album = aName ? '<div class="alb"><div class="an">' + (ag && rel('album', ag) ? '<span class="fl" data-fk="album" data-fv="' +
    esc(ag) + '" title="' + esc(KIND_WORD.album(ag)) + ' in your library">' + esc(aName) + '</span>' : esc(aName)) + '</div>' +
    ([a.type, a.year, a.tracks ? a.tracks + (a.tracks === 1 ? ' track' : ' tracks') : ''].filter(Boolean).length ?
      '<div class="am">' + esc([a.type, a.year, a.tracks ? a.tracks + (a.tracks === 1 ? ' track' : ' tracks') : ''].filter(Boolean).join(' · ')) + '</div>' : '') +
    (a.about ? '<p>' + esc(a.about) + '</p>' : '') + '</div>' : '';
  const kv = [['Album', (f.album || []).length ? fl('album', f.album[0]) : ''], ['Released', (f.year || []).length && i.released ?
              esc(i.released).replace(esc(f.year[0]), fl('year', f.year[0])) : esc(i.released || '')],
              ['Label', fls('label', f.label)], ['Producers', fls('producer', f.producer)],
              ['Writers', esc((i.writers || []).join(', '))], ['Featuring', fls('artist', i.featuring)],
              ['Origin', fls('country', f.country)]].filter(x => x[1]);
  const credits = kv.length ? '<div class="kv">' + kv.map(x => '<div class="k">' + x[0] + '</div><div class="v">' + x[1] + '</div>').join('') + '</div>' : '';
  const facts = (i.facts || []).length ? '<ul>' + i.facts.map(f => '<li>' + esc(f) + '</li>').join('') + '</ul>' : '';
  simList = i.similar || [];
  const sim = simList.map((x, k) => '<div class="simr"><div class="simmeta"><span class="simtitle">' + esc(x.title) +
    '</span><span class="dim">' + esc(x.artist) + '</span></div><button class="simact" data-sim-play="' + k + '" title="Play now">▶</button>' +
    '<button class="simact" data-sim-add="' + k + '" title="Add to queue">+</button></div>').join('');
  const lk = (g) => (r.links || []).filter(l => l.group === g && !/lyrics/i.test(l.label)).map(l => '<span class="lnk" data-href="' + esc(l.url) + '" title="' +
    esc(l.url) + '">' + esc(l.label) + '</span>').join('');
  const lyrics = (r.links || []).filter(l => /lyrics/i.test(l.label)).map(l => '<span class="lnk" data-href="' + esc(l.url) + '" title="' +
    esc(l.url) + '">' + esc(l.label) + '</span>').join('');
  const lyricsBody = i.lyrics ? '<pre class="lyrics">' + esc(i.lyrics) + '</pre>' + lyrics : lyrics;
  const links = (lk('listen') ? '<div class="lnks">' + lk('listen') + '</div>' : '') + (lk('read') ? '<div class="lnks">' + lk('read') + '</div>' : '');
  const sources = (r.sources || []).map(s => '<span class="lnk" data-href="' + esc(s.url) + '" title="' + esc(s.url) + '">' +
    esc(s.title || s.url) + '</span>').join('');
  return '<div class="ih"><div class="it">' + esc(i.title) + '</div><div class="ia">' + (i.artist ? (main ? fl('artist', main) : esc(i.artist)) : '') + '</div>' +
    (who ? '<div class="chips who">' + who + '</div>' : '') + (chips ? '<div class="chips">' + chips + '</div>' : '') +
    '<div id="igen" hidden></div>' +
    (i.confidence === 'low' ? '<div class="warn">Freeda isn’t sure she identified this track correctly.</div>' : '') + '</div>' +
    sec('Overview', para(i.summary)) + sec('Album', album) + sec('Credits', credits) + sec('About the song', para(i.story)) +
    sec('The artist', para(i.artist_bio)) + sec('Charts &amp; awards', para(i.charts)) + sec('Facts', facts) +
    sec('If you like this', sim) + sec('Lyrics', lyricsBody) + sec('Listen &amp; read more', links) + sec('Research sources', sources) +
    '<div class="ifoot"><button class="rbtn" data-irefresh="1" title="Write these notes again">↻ Refresh</button></div>';
}
$('iclose').addEventListener('click', () => { $('info').hidden = true; infoFor = null; });
$('iask').addEventListener('click', () => { $('info').hidden = true; showAskBar(true); });
// Group chips and links in the notes: the user's other saved songs in that genre, mood, label, decade...
let genreFor = '', genreKind = 'genre', genreEntries = [];
async function showGenre(tag, kind) {
  kind = kind || 'genre';
  const box = $('igen'); if (!box) return;
  const again = genreFor === tag && genreKind === kind;
  document.querySelectorAll('#ibody [data-fk]').forEach(c => c.classList.toggle('on', !again && c.dataset.fk === kind && c.dataset.fv === tag));
  if (again) { genreFor = ''; box.hidden = true; return; }
  genreFor = tag; genreKind = kind; box.hidden = false; box.innerHTML = '<div class="gh">Looking through your library…</div>';
  box.scrollIntoView({block: 'nearest'});
  let r; try { r = await api().genre(tag, infoFor ? infoFor.url : '', kind); } catch (e) { r = {error: String(e)}; }
  if (genreFor !== tag || genreKind !== kind || !$('igen')) return;
  if (!r || r.error) { box.innerHTML = '<div class="gh">⚠ ' + esc((r && r.error) || 'No answer') + '</div>'; return; }
  genreEntries = r.entries || [];
  const n = genreEntries.length, what = KIND_WORD[kind] ? KIND_WORD[kind](r.tag) : 'more ' + r.tag;
  box.innerHTML = '<div class="gh"><span>' + (n ? n + ' ' + esc(what) + ' in your library' : 'Nothing else ' +
    esc(what.replace(/^more /, '')) + ' saved yet') + '</span>' + (n ? '<span><span class="act" data-gall="1">Play all</span><span class="act" data-gflt="1">Filter list</span></span>' : '') + '</div>' +
    genreEntries.slice(0, 30).map((e, k) => '<div class="gr" data-gk="' + k + '" title="Play">' +
      (e.thumb ? '<img src="' + esc(e.thumb) + '" alt="">' : '<span class="ph"></span>') +
      '<div class="tm"><div class="t1">' + esc(e.title) + '</div><div class="t2">' + esc(e.artist || '') +
      ((e.in || []).length ? ' · in ' + esc(e.in.join(', ')) : '') + '</div></div><b data-gq="' + k + '" title="Add to queue">+</b></div>').join('') +
    (n > 30 ? '<div class="gh">+ ' + (n - 30) + ' more · use Filter list</div>' : '');
}
async function playGenre(tag, kind) {
  if (!tag) return;
  const r = await api().genre(tag, '', kind || 'genre');
  if (!r || r.error || !(r.entries || []).length) { toast('No saved ' + tag + ' songs yet'); return; }
  addEntries(r.entries.map(slim), true); toast('Playing your ' + r.tag + ' songs');
}
$('ibody').addEventListener('click', async (ev) => {
  const g = ev.target.closest('[data-fk]'); if (g) { showGenre(g.dataset.fv, g.dataset.fk); return; }
  const gq = ev.target.closest('[data-gq]');
  if (gq) { ev.stopPropagation(); const e = genreEntries[+gq.dataset.gq]; addEntries([slim(e)], false); toast('Queued ' + e.title); return; }
  const gk = ev.target.closest('[data-gk]'); if (gk) { addEntries([slim(genreEntries[+gk.dataset.gk])], true); return; }
  if (ev.target.closest('[data-gall]')) { addEntries(genreEntries.map(slim), true); toast('Playing your ' + genreFor + ' songs'); return; }
  if (ev.target.closest('[data-gflt]')) { const t = genreFor, k = genreKind; $('info').hidden = true; infoFor = null; setTagFilter(t, k); return; }
  const ln = ev.target.closest('[data-href]'); if (ln) { api().open_external(ln.dataset.href); return; }
  if (ev.target.closest('[data-iretry]')) { showInfo(infoFor); return; }
  if (ev.target.closest('[data-irefresh]')) { showInfo(infoFor, true); return; }
  const sm = ev.target.closest('[data-sim-play],[data-sim-add]'); if (!sm) return;
  const x = simList[+(sm.dataset.simPlay ?? sm.dataset.simAdd)]; if (!x) return;
  const playNow = sm.hasAttribute('data-sim-play');
  toast('Finding ' + x.title + '…');
  try {
    const r = await api().search(x.title + ' ' + x.artist);
    if (r.error || !r.entries.length) throw new Error(r.error || 'Not found');
    addEntries([r.entries[0]], playNow); toast((playNow ? 'Playing ' : 'Queued ') + r.entries[0].title);
  } catch (e) { toast('⚠ ' + (e.message || e)); }
});
$('infob').addEventListener('click', () => showInfo(cur()));
$('art').addEventListener('click', () => showInfo(cur()));

// ---- ask Freeda about the music
function showAskBar(show) {
  const bar = $('askbar'); bar.hidden = show === undefined ? !bar.hidden : !show;
  $('askbtn').classList.toggle('on', !bar.hidden);
  if (!bar.hidden) $('askq').focus(); else $('askout').hidden = true;
}
$('askbtn').addEventListener('click', () => showAskBar());
$('askbar').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const q = $('askq').value.trim(); if (!q) return;
  const out = $('askout'), go = $('askgo');
  out.hidden = false; out.innerHTML = '<span class="dim">Thinking…</span>'; go.disabled = true;
  const x = '<span class="x" data-askx="1">✕</span>';
  try {
    const t = cur();
    const r = await api().ask(q, t ? slim(t) : null);
    if (!r || r.error) throw new Error((r && r.error) || 'No answer');
    out.innerHTML = x + esc(r.answer || 'Done.') + ((r.done || []).length ? '<div class="done">' + r.done.map(esc).join('<br>') + '</div>' : '');
    $('askq').value = '';
    if ((r.actions || []).length) await pollShared();
    if (r.play) { const i = S.queue.findIndex(e => e.url === r.play.url); if (i >= 0) playIndex(i); else addEntries([r.play], true); }
    if (mode === 'lists' || mode === 'pl') refreshLists();
  } catch (e) { out.innerHTML = x + '⚠ ' + esc(e.message || e); }
  go.disabled = false;
});
$('askout').addEventListener('click', (ev) => { if (ev.target.closest('[data-askx]')) $('askout').hidden = true; });

function applyVolume() {
  a.volume = Math.max(0, Math.min(1, S.volume * duck));
  a.muted = !!S.muted;
  const p = Math.round(S.volume * 100);
  $('vol').value = p; fillRange($('vol'), S.muted ? 0 : p);
  $('vpct').textContent = String(p).padStart(2, '0') + '%';
  setIcon('mutebtn', (S.muted || p === 0) ? 'mute' : 'vol');
}

// The queue is shared with the phone and Freeda's tools: `seenFp` is the queue this
// window last agreed on with the store, so a change made elsewhere is adopted, not overwritten.
const fp = (q) => q.map(t => t.url).join('|');
let seenFp = '';
function sync() {
  clearTimeout(syncT);
  syncT = setTimeout(async () => {
    const q = S.queue.map(slim);
    try {
      const r = await api().sync({queue: q, index: S.index, volume: S.volume, shuffle: S.shuffle, repeat: S.repeat, base: seenFp});
      if (r && r.external) pollShared(); else seenFp = fp(q);
    } catch (e) {}
  }, 400);
}
function adoptShared(r) {
  const playing = cur();
  S.queue = r.queue || [];
  let idx = playing ? S.queue.findIndex(t => t.url === playing.url) : (r.index >= 0 ? Math.min(r.index, S.queue.length - 1) : -1);
  // The song still playing was dropped from the new queue: let it finish, the queue carries on after it.
  S.index = idx; hist = [];
  if (typeof r.shuffle === 'boolean') S.shuffle = r.shuffle;
  if (r.repeat) S.repeat = r.repeat;
  seenFp = fp(r.queue || []);
  if (!playing && cur()) showTrack(cur());
  render(); renderTransport();
}
async function pollShared() {
  if (++pollTick % 3 === 0 && (mode === 'lists' || mode === 'pl')) refreshLists();
  if (pollTick % 10 === 1) loadTags();
  try {
    const r = await api().poll(seenFp);
    if (!r) return;
    if (r.liked) { S.liked = r.liked; setHeart(); }
    if (r.changed) adoptShared(r);
  } catch (e) {}
}
setInterval(pollShared, 2000);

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
    // Pick up where this track (or video) was left off last time, unless the
    // caller asked for a specific point or we are stepping back through history.
    if (!o.at && !o.fromHistory) {
      try {
        const p = await api().resume(tr.url);
        if (t !== token) return;
        if (p && !p.completed && p.sec > 5) { pendingSeek = p.sec; toast('Resuming where you left off'); }
      } catch (e) {}
    }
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
$('list').addEventListener('click', async (ev) => {
  const tg = ev.target.closest('[data-tag]');
  if (tg) { ev.stopPropagation(); setTagFilter(tg.dataset.tag); return; }
  if (ev.target.closest('[data-clearflt]')) { setTagFilter(''); return; }
  const more = ev.target.closest('[data-more]');
  if (more) {
    ev.stopPropagation();
    const r = more.getBoundingClientRect();
    openSongMenu(entryAt(+more.dataset.more), mode, r.right, r.bottom + 2);
    return;
  }
  const plp = ev.target.closest('[data-plplay]');
  if (plp) {
    const name = lib[+plp.dataset.plplay].name, r = await api().playlist(name);
    if (!(r.entries || []).length) { toast(name + ' is empty'); return; }
    addEntries(r.entries, true); toast('Playing ' + name); return;
  }
  const pl = ev.target.closest('[data-pl]'); if (pl) { openPlaylist(lib[+pl.dataset.pl].name); return; }
  const rm = ev.target.closest('[data-rm]'), ad = ev.target.closest('[data-add]'), tr = ev.target.closest('.trk');
  if (rm && mode === 'pl') {
    const e = plEntries[+rm.dataset.rm], r = await api().playlist_remove(plName, e.url);
    plEntries = r.entries || []; render(); toast('Removed from ' + plName); return;
  }
  if (rm) { removeAt(+rm.dataset.rm); return; }
  if (ad) { addEntries([results[+ad.dataset.add]], false); toast('Added to queue'); return; }
  if (!tr) return;
  const i = +tr.dataset.i;
  if (mode === 'results' || mode === 'pl') addEntries([entryAt(i)], true);
  else if (i === S.index && a.src) toggle(); else playIndex(i);
});
$('list').addEventListener('contextmenu', (ev) => {
  const tr = ev.target.closest('.trk[data-i]'); if (!tr) return;
  ev.preventDefault(); openSongMenu(entryAt(+tr.dataset.i), mode, ev.clientX + 180, ev.clientY);
});
$('lhead').addEventListener('click', async (ev) => {
  const el = ev.target.closest('[data-tab],[data-back],[data-new],[data-plall],[data-pldel],[data-toggle],[data-playtag]'); if (!el) return;
  const d = el.dataset;
  if (d.playtag) { playGenre(tagOn, onKind); return; }
  if (d.tab === 'queue') { mode = 'queue'; listOpen = true; render(); }
  else if (d.tab === 'lists') showLists();
  else if (d.back) { if (mode === 'pl') showLists(); else { mode = 'queue'; render(); } }
  else if (d.new) newPlaylist(null);
  else if (d.plall) { const sel = filtering() ? plEntries.filter(passes) : plEntries; addEntries(sel, true); toast('Playing ' + plName); }
  else if (d.pldel) {
    if (!await dialog('Delete “' + plName + '”?', 'It disappears from Freeda on every device. Songs stay in your queue.', false, 'Delete')) return;
    lib = (await api().playlist_delete(plName)).playlists || lib; toast('Deleted ' + plName); showLists();
  }
  else if (d.toggle) { listOpen = !listOpen; render(); }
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
  if (mode === 'lists' || mode === 'pl') refreshLists();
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
  reportProgress(false);
});
a.addEventListener('loadedmetadata', () => {
  $('dur').textContent = fmt(a.duration); $('mdur').textContent = $('dur').textContent;
  const t = cur(); if (t && isFinite(a.duration)) t.duration = a.duration;
  if (pendingSeek) { a.currentTime = pendingSeek; pendingSeek = 0; }
});
a.addEventListener('play', () => { renderTransport(); try { api().notify_playing(true); } catch (e) {} reportProgress(true); });
a.addEventListener('playing', () => { retried = null; renderTransport(); setStatus(''); });
a.addEventListener('pause', () => { renderTransport(); try { api().notify_playing(false); } catch (e) {} reportProgress(true); });
a.addEventListener('ended', () => {
  if (S.repeat === 'one') { a.currentTime = 0; a.play().catch(() => {}); return; }
  reportProgress(true);
  const j = pickNext(true); if (j >= 0) playIndex(j); else renderTransport();
});
a.addEventListener('seeked', () => reportProgress(true));
a.addEventListener('error', () => {
  const t = cur(); if (!t || !a.getAttribute('src')) return;
  if (retried !== t.url) { retried = t.url; setStatus('Refreshing stream…'); playIndex(S.index, {fresh: true, at: a.currentTime, fromHistory: true}); }
  else setStatus('⚠ Could not play this track', true);
});

// ---- menu
$('dots').addEventListener('click', (ev) => {
  ev.stopPropagation();
  if (!$('menu').hidden) { $('menu').hidden = true; return; }
  const t = cur(), r = $('dots').getBoundingClientRect();
  openSongMenu(t, 'queue', r.right, r.bottom + 2,
    (t ? '<div data-m="open">Open in browser</div><div data-m="copy">Copy link</div>' : '') + '<div data-m="clear">Clear queue</div>');
});
$('menu').addEventListener('click', async (ev) => {
  const it = ev.target.closest('[data-m]'); if (!it) return;
  const k = it.dataset.m; $('menu').hidden = true;
  const e = menuFor ? menuFor.e : cur();
  if (k === 'open' && e) api().open_external(e.url);
  else if (k === 'copy' && e) { await api().copy(e.url); toast('Link copied'); }
  else if (k === 'clear') { if (await dialog('Clear the queue?', 'The queue is shared, so it empties on every device.', false, 'Clear')) clearQueue(); }
  else if (!e) return;
  else if (k === 'info') showInfo(e);
  else if (k === 'playnow') addEntries([e], true);
  else if (k === 'queue') { addEntries([e], false); toast('Added to queue'); }
  else if (k === 'pl') addToPlaylist(lib[+it.dataset.k].name, e);
  else if (k === 'newpl') newPlaylist(e);
  else if (k === 'remove') { const i = S.queue.findIndex(q => q.url === e.url); if (i >= 0) removeAt(i); }
  else if (k === 'unsave') {
    const r = await api().playlist_remove(plName, e.url);
    plEntries = r.entries || []; render(); toast('Removed from ' + plName);
  }
});
document.addEventListener('click', (e) => { if (!e.target.closest('#menu,#dots,.more')) $('menu').hidden = true; });

// ---- keyboard
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); showAddBar(true); return; }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); showAskBar(true); return; }
  if (e.key === 'Escape') {
    if (!$('dlg').hidden) { $('dlg').querySelector('[data-no]').click(); return; }
    if (!$('menu').hidden) { $('menu').hidden = true; return; }
    if (!$('info').hidden) { $('info').hidden = true; infoFor = null; return; }
    if (!$('askout').hidden) { $('askout').hidden = true; return; }
    if (filtering()) { setTagFilter(''); return; }
    if (mode === 'results') { mode = 'queue'; render(); } else if (mode === 'pl') showLists();
    return;
  }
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
  else if (k === 'i' || k === 'I') showInfo(cur());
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
  seenFp = fp(S.queue);
  S.muted = false;
  applyVolume();
  if (S.index >= S.queue.length) S.index = S.queue.length - 1;
  showTrack(cur()); render(); loadTags();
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

    from freeda_app.surfaces import media_player          # local import keeps this module a thin shell
    import webview

    mini = bool(flags & {"mini", "--mini", "-m"})
    debug = bool(flags & {"--debug", "-d"})

    hub = media_player.HUB
    hub.standalone = True         # no dock window, no mini_orb level juggling
    hub.state["mini"]["music"] = mini
    media_player.open_music()

    # An in-place restart (SIGHUP from `freeda music restart`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    # ``mode`` keys the remembered geometry by full/mini so the two layouts can
    # never restore each other's rectangle.
    from freeda_app.runtime import inplace_restart
    inplace_restart.track(lambda: media_player.window_rect(hub.music))
    inplace_restart.install(
        "music",
        mode=lambda: "mini" if hub.state["mini"].get("music") else "full",
    )

    webview.start(debug=debug)


if __name__ == "__main__":
    main()
