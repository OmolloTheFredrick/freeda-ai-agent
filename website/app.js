(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const sleep = ms => new Promise(r => setTimeout(r, reduce ? Math.min(ms, 30) : ms));
const esc = t => t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

/* ---------- Nav, progress, active section ---------- */
const nav = $('#nav'), bar = $('#progressBar');
const onScroll = () => {
  const h = document.documentElement;
  bar.style.transform = `scaleX(${h.scrollTop / (h.scrollHeight - h.clientHeight || 1)})`;
  nav.classList.toggle('scrolled', h.scrollTop > 30);
};
addEventListener('scroll', onScroll, { passive: true }); onScroll();
$('.nav-toggle').addEventListener('click', e => {
  const open = nav.classList.toggle('open'); e.currentTarget.setAttribute('aria-expanded', open);
});
$$('.nav-links a').forEach(a => a.addEventListener('click', () => nav.classList.remove('open')));
const links = new Map($$('.nav-links a').map(a => [a.getAttribute('href').slice(1), a]));
const sectionObs = new IntersectionObserver(es => es.forEach(e => {
  if (e.isIntersecting && links.has(e.target.id)) { links.forEach(l => l.classList.remove('on')); links.get(e.target.id).classList.add('on'); }
}), { rootMargin: '-45% 0px -50% 0px' });
$$('section[id]').forEach(s => sectionObs.observe(s));

/* ---------- Reveal + counters ---------- */
const revealObs = new IntersectionObserver(es => es.forEach(e => {
  if (!e.isIntersecting) return;
  e.target.classList.add('in'); revealObs.unobserve(e.target);
  if (e.target.id === 'stats') countUp();
  if (e.target.classList.contains('demo-wrap')) demo.start();
}), { threshold: .14 });
$$('.reveal').forEach(el => revealObs.observe(el));
function countUp() {
  $$('#stats dt').forEach(dt => {
    const end = +dt.dataset.count, t0 = performance.now(), dur = reduce ? 1 : 1600;
    const tick = now => { const p = Math.min(1, (now - t0) / dur); dt.textContent = Math.round(end * (1 - Math.pow(1 - p, 3))).toLocaleString(); if (p < 1) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
}

/* ---------- Neural canvas ---------- */
(() => {
  const c = $('#neural'), ctx = c.getContext('2d'); let w, h, pts = [], mx = -999, my = -999;
  const resize = () => {
    const r = devicePixelRatio || 1; w = c.offsetWidth; h = c.offsetHeight; c.width = w * r; c.height = h * r; ctx.setTransform(r, 0, 0, r, 0, 0);
    pts = Array.from({ length: Math.min(90, Math.round(w * h / 16000)) }, () => ({ x: Math.random() * w, y: Math.random() * h, vx: (Math.random() - .5) * .25, vy: (Math.random() - .5) * .25 }));
  };
  resize(); addEventListener('resize', resize);
  c.parentElement.addEventListener('pointermove', e => { const b = c.getBoundingClientRect(); mx = e.clientX - b.left; my = e.clientY - b.top; });
  const draw = () => {
    ctx.clearRect(0, 0, w, h);
    for (const p of pts) {
      p.x += p.vx; p.y += p.vy; if (p.x < 0 || p.x > w) p.vx *= -1; if (p.y < 0 || p.y > h) p.vy *= -1;
      const dm = Math.hypot(p.x - mx, p.y - my); if (dm < 140) { p.x += (p.x - mx) / dm * .6; p.y += (p.y - my) / dm * .6; }
    }
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
      const a = pts[i], b = pts[j], d = Math.hypot(a.x - b.x, a.y - b.y);
      if (d < 130) { ctx.strokeStyle = `rgba(106,150,255,${(1 - d / 130) * .22})`; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
    }
    ctx.fillStyle = 'rgba(188,208,255,.75)'; for (const p of pts) { ctx.beginPath(); ctx.arc(p.x, p.y, 1.3, 0, 7); ctx.fill(); }
    if (!reduce) requestAnimationFrame(draw);
  };
  draw();
})();

/* ---------- Orb mode fan (mirrors the desktop orb) ---------- */
const ICONS = {
  chat: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  plan: '<path d="m3 17 2 2 4-4M3 7l2 2 4-4M13 6h8M13 12h8M13 18h8"/>',
  work: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
  research: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3M11 8v6M8 11h6"/>',
  tasks: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M9 14l2 2 4-4"/>',
  voice: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/>',
  invite: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>'
};
const svg = (k, col) => `<svg viewBox="0 0 24 24" width="44%" height="44%" fill="none" stroke="${col}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${ICONS[k]}</svg>`;
const MODES = [
  ['chat', 'Chat', '#ffffff', 'Local · chat mode'],
  ['plan', 'Plan', '#c3a4ff', 'Work brain · plan mode'],
  ['work', 'Work', '#fda4af', 'Work brain · work mode'],
  ['code', 'Code', '#86efac', 'OpenCode · code mode'],
  ['research', 'Research', '#f9a8d4', 'Research engine · 3 wonders a day'],
  ['tasks', 'Tasks', '#fcd34d', 'Jira · your tasks'],
  ['voice', 'Voice', '#fb7185', 'Listening · say “Hey Cora”'],
  ['invite', 'Invite', '#e7edff', 'Principals · add family or a partner']
];
(() => {
  const fan = $('#modesFan'), cap = $('#orbCap'), orb = $('#orb');
  const n = MODES.length, a0 = 168, a1 = 12;
  MODES.forEach(([k, label, col, caption], i) => {
    const th = (a0 + (a1 - a0) * i / (n - 1)) * Math.PI / 180;
    const b = document.createElement('button');
    b.className = 'mode' + (i === 0 ? ' on' : ''); b.dataset.m = k; b.setAttribute('aria-label', label);
    b.style.left = (50 + 46 * Math.cos(th)) + '%';
    b.style.top = (46 - 42.5 * Math.sin(th)) + '%';
    b.style.transitionDelay = (i * 70) + 'ms';
    b.innerHTML = svg(k, col) + `<span class="tip">${label}</span>`;
    b.addEventListener('click', () => {
      $$('.mode', fan).forEach(m => m.classList.remove('on')); b.classList.add('on');
      cap.textContent = caption; cap.style.color = k === 'code' ? '#c3a4ff' : '';
    });
    fan.appendChild(b);
  });
  setTimeout(() => orb.classList.add('orb-on'), reduce ? 0 : 700);
  $('#orbSend').addEventListener('click', () => $('#demo').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' }));
})();

/* ---------- Is / is not ---------- */
(() => {
  const tg = $('.isnot-toggle'), grid = $('.isnot-grid');
  $$('button', tg).forEach(b => b.addEventListener('click', async () => {
    const side = b.dataset.side; if (grid.dataset.side === side) return;
    $$('button', tg).forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-selected', x === b); });
    tg.dataset.side = side; grid.classList.add('flip'); await sleep(420);
    grid.dataset.side = side; grid.classList.remove('flip');
  }));
})();

/* ---------- Workspace demo engine ---------- */
const AV = 'assets/cora-avatar.webp';
const USER_SVG = '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>';
const demo = (() => {
  const app = $('#app'), stream = $('#stream'), ph = $('#phStream'), input = $('#composerInput');
  let run = 0, started = false, current = 'briefing';
  class Cancel extends Error {}
  const chk = id => { if (id !== run) throw new Cancel(); };
  const scroll = () => { stream.scrollTop = stream.scrollHeight; ph.scrollTop = ph.scrollHeight; };
  const add = (html, cls, into = stream) => { const d = document.createElement('div'); if (cls) d.className = cls; d.innerHTML = html; into.appendChild(d); scroll(); return d; };
  const wait = async (id, ms) => { await sleep(ms); chk(id); };

  const info = o => {
    if (o.mode) { $('#infoMode').textContent = o.mode; $('#toolsChip').textContent = `${o.tools || 0} tools · ${o.mode} ⌄`; app.classList.toggle('code', o.mode === 'Code'); }
    if (o.model) $('#infoModel').textContent = o.model;
    if (o.tools != null) $('#infoTools').textContent = `${o.tools} active ›`;
    if (o.ctx != null) $('#ctxBar').style.width = o.ctx + '%';
    if (o.related) $('#related').innerHTML = o.related.map(t => `<span>${esc(t)}</span>`).join('');
  };

  async function user(id, text) {
    input.classList.add('typing'); input.textContent = '';
    for (const ch of text) { input.textContent += ch; await wait(id, 14); }
    await wait(id, 260); input.textContent = 'Message Cora, or type / to see tools…'; input.classList.remove('typing');
    add(`<div class="bubble">${esc(text)}</div><span class="u-av">${USER_SVG}</span>`, 'turn-u');
    add(esc(text), 'ph-u', ph);
  }
  function head(status = 'Working…') {
    const t = add(`<div class="a-head"><img src="${AV}" alt=""><b>Cora</b><span class="st">${status}</span></div><div class="a-body"></div>`, 'turn-a');
    const p = add(`<div class="who2"><img src="${AV}" alt="">Cora <span>${status}</span></div><div class="pb"></div>`, 'ph-a', ph);
    return { body: $('.a-body', t), st: $('.st', t), pst: $('.who2 span', p), pb: $('.pb', p),
      set(s, fail) { this.st.textContent = s; this.pst.textContent = s; this.st.classList.toggle('fail', !!fail); this.pst.classList.toggle('fail', !!fail); } };
  }
  function fold(into, icon, label, n, bodyHtml, open = false) {
    const f = document.createElement('div'); f.className = 'fold' + (open ? ' open' : '');
    f.innerHTML = `<span class="ico">${icon}</span>${label}${n != null ? ` <span class="n">• <i>${n}</i></span>` : ''} <span class="chev">›</span>`;
    const b = document.createElement('div'); b.className = 'fold-body'; b.innerHTML = bodyHtml || '';
    f.addEventListener('click', () => f.classList.toggle('open'));
    into.append(f, b); scroll(); return { f, b };
  }
  async function think(id, h, steps) {
    const { f, b } = fold(h.body, '<span class="spin"></span>', 'Thought process', '0 steps', '', true);
    for (let i = 0; i < steps.length; i++) { b.innerHTML += `<div>› ${esc(steps[i])}</div>`; $('i', f).textContent = `${i + 1} steps`; scroll(); await wait(id, 420); }
    $('.ico', f).innerHTML = '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg>'; f.classList.remove('open');
  }
  async function tools(id, h, calls) {
    const { f, b } = fold(h.body, '<span class="spin"></span>', 'Tool calls', '0', '', true);
    info({ tools: calls.length });
    for (let i = 0; i < calls.length; i++) {
      const [name, res, bad] = calls[i];
      const row = document.createElement('div'); row.innerHTML = `<span class="t-run">●</span> ${esc(name)}`; b.appendChild(row); scroll();
      await wait(id, 520);
      row.innerHTML = `<span class="${bad ? 't-run' : 't-ok'}">${bad ? '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>' : '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg>'}</span> ${esc(name)} <span style="color:#66739a">→ ${esc(res)}</span>`;
      $('i', f).textContent = i + 1;
    }
    $('.ico', f).innerHTML = '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg>'; $('.ico', f).classList.add('ok'); await wait(id, 300); f.classList.remove('open');
  }
  async function say(id, h, html, phone) {
    const md = document.createElement('div'); md.className = 'md'; h.body.appendChild(md);
    const toks = html.match(/<[^>]+>|[^<\s]+\s*|\s+/g) || []; let out = '';
    for (const t of toks) { out += t; if (t[0] !== '<') { md.innerHTML = out + '<span class="caret"></span>'; scroll(); await wait(id, 18); } }
    md.innerHTML = out; if (phone) { h.pb.innerHTML += `<p>${phone}</p>`; } scroll();
  }
  function meta(h, model, tps) {
    add(`<span class="acts"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88z"/></svg> <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88z"/></svg> <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg> <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6"/><path d="M10 14 21 3"/></svg></span><span class="m">${esc(model)}</span><span>${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span><span><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></svg> ${tps} tok/s</span>`, 'meta', h.body);
  }
  function ask(id, h, tag, title, desc, choices) {
    return new Promise((resolve, reject) => {
      const c = add(`<p class="tag">${tag}</p><h6>${title}</h6><p>${desc}</p><div class="actions">${choices.map(x => `<button class="chip">${x}</button>`).join('')}</div><p class="res"></p>`, 'card-ask', h.body);
      const pc = add(`<b>${title}</b><div class="ab">${choices.slice(0, 2).map(x => `<button>${x}</button>`).join('')}</div>`, 'ph-card', h.pb);
      h.set('Waiting for you'); app.classList.remove('busy'); $('#orbState').textContent = 'Waiting for approval…';
      const done = (x, where) => {
        if (id !== run) return reject(new Cancel());
        c.classList.add('done'); pc.classList.add('done'); $('.res', c).innerHTML = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> ${x} — ${where}`;
        pc.innerHTML += `<small style="color:#4ade80"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> ${x}</small>`;
        h.set('Working…'); app.classList.add('busy'); $('#orbState').textContent = 'Working…'; resolve(x);
      };
      $$('button', c).forEach(b => b.addEventListener('click', () => done(b.textContent, 'approved on Mac')));
      $$('button', pc).forEach(b => b.addEventListener('click', () => done(b.textContent, 'approved on phone')));
      const poll = setInterval(() => { if (id !== run) { clearInterval(poll); reject(new Cancel()); } }, 200);
    });
  }

  const S = {
    async briefing(id) {
      info({ mode: 'Chat', model: 'Local · mlx/qwen3-8b', tools: 0, ctx: 8, related: [] });
      const h = head(); fold(h.body, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>', 'System &amp; injected prompts', null, 'identity.md · self digest (612 tok)<br>working memory · Goal / Decisions / Open items<br>situation · Tue 09:00 Nairobi', false);
      await think(id, h, ['Read the situation block', 'Collect overnight job results', 'Summarise Jira, email and M-Pesa', 'Check yesterday’s reflection']);
      await tools(id, h, [['career.shortlist()', '4 matches, 2 ≥ 80'], ['jira.mine()', '6 open · 1 blocked'], ['gmail.unread()', '3 need replies'], ['mpesa.summary(since="yesterday")', 'KES 12,400'], ['calendar.today()', '3 events']]);
      info({ ctx: 24, related: ['Calendar · 3 events', 'DUKA-142', 'career/shortlist.md'] });
      await say(id, h, `<h5>Good morning, Amani <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg></h5><ul><li><b>Career</b> — 4 new roles overnight; 2 score above 80. Top: <i>Senior Backend Engineer, Kilimo Data (remote)</i>.</li><li><b>Jira</b> — <code>DUKA-142</code> is blocked on review; standup at 10:00.</li><li><b>Email</b> — 3 need replies; the Kisumu distributor is urgent.</li><li><b>M-Pesa</b> — 3 transactions since yesterday, <code>KES 12,400</code> total.</li><li><b>Research</b> — I looked into USSD gateway pricing; notes are in the Duka project.</li><li><b>Reflection</b> — I misread a deadline yesterday, so I added a lesson.</li><li><b>Goals</b> — Ship Duka v1.2 by Friday: 2 of 5 done.</li></ul><p>Shall I start the two strong applications?</p>`, 'Morning briefing ready · 2 strong job leads');
      meta(h, 'mlx/qwen3-8b · local', '38.2');
    },
    async plate(id) {
      info({ mode: 'Work', model: 'No-train · claude-sonnet', ctx: 14, related: [] });
      await user(id, 'What’s on my plate today?');
      const h = head();
      await think(id, h, ['Merge calendar, Jira and open items', 'Rank by deadline and energy']);
      await tools(id, h, [['situation.now()', 'Tue 09:12'], ['calendar.today()', '3 events'], ['jira.mine(status="open")', '6 issues'], ['recall.search("Duka release")', '2 decisions']]);
      info({ ctx: 31, related: ['Duka v1.2 milestone', 'Decision · 28 Nov', 'Standup notes'] });
      await say(id, h, `<table><tr><th>When</th><th>What</th><th>Note</th></tr><tr><td>10:00</td><td>Standup</td><td>Raise the <code>DUKA-142</code> blocker</td></tr><tr><td>11:30</td><td>Kisumu distributor call</td><td>They want the price list. Drafted.</td></tr><tr><td>14:00</td><td>Focus block</td><td>Finish checkout VAT fix</td></tr><tr><td>17:00</td><td>Reply to 3 emails</td><td>Drafts waiting for you</td></tr></table><p>You decided on 28 Nov to ship v1.2 before adding USSD. <span class="src">↳ recall: decision · 28 Nov</span></p><p>I’ll hold notifications from 14:00 to 16:00.</p>`, '4 things today · focus block at 14:00');
      meta(h, 'claude-sonnet · no-train', '61.7');
    },
    async apply(id) {
      info({ mode: 'Work', model: 'No-train · claude-sonnet', ctx: 12, related: [] });
      await user(id, 'Apply to the Kilimo Data role.');
      const h = head();
      await think(id, h, ['Score the role against your profile', 'Tailor the CV without inventing anything']);
      await tools(id, h, [['career.score("kilimo-data/sr-backend")', '86 / 100'], ['career.tailor_cv(v3)', '1 page, 6 edits'], ['guard.fabrication()', '23 claims · 0 invented']]);
      info({ ctx: 27, related: ['CV v3 (tailored)', 'kilimodata.co.ke/careers', 'Career tracker'] });
      await say(id, h, `<p>I tailored your CV to lead with the M-Pesa reconciliation service and Python/FastAPI work. The fabrication guard checked all 23 claims against your profile; I added nothing you haven’t done.</p>`);
      const a = await ask(id, h, 'Approval · 1 of 2', 'Open the application form?', 'Opens kilimodata.co.ke in your “career” browser profile, fills 9 fields and attaches CV v3.', ['Open and fill', 'Open only', 'Skip']);
      if (a === 'Skip') { await say(id, h, '<p>Skipped. I’ll keep it on the shortlist until Friday.</p>', 'Skipped'); return meta(h, 'claude-sonnet · no-train', '58.0'); }
      await tools(id, h, a === 'Open only' ? [['browser.open(profile="career")', 'form loaded']] : [['browser.open(profile="career")', 'form loaded'], ['form.fill()', '9 / 9 fields'], ['form.attach("cv_v3.pdf")', 'uploaded']]);
      const b = await ask(id, h, 'Approval · 2 of 2', 'Submit the application?', 'The form is ready and a screenshot is saved. Nothing is sent until you say so.', ['Submit now', 'Leave open', 'Cancel']);
      const msg = { 'Submit now': '<p>Submitted at 09:07 and logged in your career tracker. I’ll check for a reply on Monday.</p>', 'Leave open': '<p>The form is still open in the career window for you to review.</p>', 'Cancel': '<p>Cancelled. Nothing was sent.</p>' }[b];
      await say(id, h, msg, b === 'Submit now' ? 'Application submitted <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg>' : b);
      h.set('Done'); meta(h, 'claude-sonnet · no-train', '58.0');
    },
    async remember(id) {
      info({ mode: 'Chat', model: 'Local · mlx/qwen3-8b', ctx: 9, related: [] });
      await user(id, 'By the way, don’t show me jobs in Nairobi CBD. The commute kills me.');
      let h = head();
      await tools(id, h, [['memory.write(kind="preference")', 'mem_8f21 saved']]);
      info({ related: ['Preference · mem_8f21'] });
      await say(id, h, `<p>Noted. I’ll filter CBD roles out of the 06:00 career run.</p><table><tr><th>Kind</th><td>preference</td></tr><tr><th>Origin</th><td>stated by you</td></tr><tr><th>Source</th><td>this chat · 09:12</td></tr><tr><th>Applies to</th><td>career agent, briefings</td></tr></table>`, 'Remembered: no CBD roles');
      meta(h, 'mlx/qwen3-8b · local', '41.0'); await wait(id, 900);
      await user(id, 'Why did you hide the Upper Hill job?');
      h = head();
      await tools(id, h, [['recall.why("upper-hill-role")', 'filtered by mem_8f21']]);
      await say(id, h, `<p>Your preference from today hid it: <i>“no Nairobi CBD roles”</i> <span class="src">↳ stated · this chat · 09:12</span>. Upper Hill is borderline. Shall I allow it?</p>`, 'Hidden by your CBD preference');
      h.set('Done'); meta(h, 'mlx/qwen3-8b · local', '40.3');
    },
    async forget(id) {
      info({ mode: 'Chat', model: 'Local · mlx/qwen3-8b', ctx: 10, related: [] });
      await user(id, 'Forget everything about the Nakuru supplier.');
      const h = head();
      await tools(id, h, [['memory.find(entity="Nakuru supplier")', '6 linked items']]);
      const a = await ask(id, h, 'Approval · deletion', 'Delete 6 memories?', '3 facts, plus 2 lessons and 1 event derived from them. This can’t be undone.', ['Forget them', 'Cancel']);
      if (a === 'Cancel') { await say(id, h, '<p>Kept everything.</p>', 'Kept'); return; }
      await tools(id, h, [['memory.forget(cascade=true)', '6 retired'], ['audit.log()', 'entry written']]);
      await say(id, h, '<p>Removed 3 items, 2 lessons and 1 event. Nothing else depended on them, and I logged the deletion in the audit trail.</p>', 'Forgotten · 6 items');
      h.set('Done'); meta(h, 'mlx/qwen3-8b · local', '42.6');
    },
    async code(id) {
      info({ mode: 'Code', model: 'OpenCode · deepseek-v4.1-flash', ctx: 18, related: [] });
      await user(id, 'tests/test_cart.py is failing. Fix it.');
      const h = head(); fold(h.body, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>', 'System &amp; injected prompts', null, 'code grant: duka/ (read, edit) · shell: pytest only<br>taint: none');
      await think(id, h, ['Run the failing test', 'Find the VAT rounding path', 'Propose a minimal fix']);
      await tools(id, h, [['shell: pytest tests/test_cart.py', '1 failed', true], ['read duka/cart.py', '142 lines']]);
      await ask(id, h, 'Permission · OpenCode', 'Allow an edit to duka/cart.py?', '+3 −1 · switch VAT maths to Decimal with ROUND_HALF_UP', ['Allow once', 'Allow for session', 'Deny'])
        .then(async a => {
          if (a === 'Deny') { await say(id, h, '<p>Left the file untouched. The failing case is <code>test_vat_rounds_half_up</code>.</p>', 'Edit denied'); throw new Cancel(); }
        });
      await tools(id, h, [['edit duka/cart.py', '+3 −1'], ['shell: pytest tests/test_cart.py', '12 passed']]);
      info({ ctx: 36, related: ['duka/cart.py', 'tests/test_cart.py'] });
      await say(id, h, `<p>Fixed. VAT used float maths, so <code>KES 115.005</code> rounded down. It now uses <code>Decimal</code> with <code>ROUND_HALF_UP</code>.</p><p><b>12 passed</b> · the change is on <code>fix/vat-rounding</code>, not committed.</p>`, 'Fixed · 12 tests pass');
      h.set('Done'); meta(h, 'opencode · deepseek-v4.1-flash', '21.4');
    },
    async recover(id) {
      info({ mode: 'Work', model: 'No-train · claude-sonnet', ctx: 20, related: [] });
      await user(id, 'How far has the Duka release gone?');
      const h = head();
      await think(id, h, ['Gather the milestone state', 'Check CI', 'Compare with the plan']);
      await tools(id, h, [['jira.milestone("v1.2")', '2 of 5 done'], ['github.ci("duka")', 'green'], ['docs.read("RELEASE.md")', 'network lost', true]]);
      h.set('Failed', true); app.classList.remove('busy');
      const e = add('<span>ⓘ Error Details</span><span>⌄</span>', 'err-fold', h.body); add('APIError: the request was stopped (network dropped at 14:32)', 'err-body', h.body);
      e.addEventListener('click', () => e.classList.toggle('open'));
      h.pb.innerHTML += '<p style="color:#fda4af">ⓘ Error details · network dropped</p>';
      const r = add(`<p class="tag">● Turn recovery</p><h6>Cora couldn’t finish this turn</h6><p>The network dropped mid-turn. Cora kept the partial progress and didn’t repeat the request. 2 of 3 lookups finished; nothing was sent or changed.</p><button class="chip">↻ Retry and continue</button>`, 'recover', h.body);
      await new Promise((res, rej) => { $('button', r).onclick = res; const p = setInterval(() => { if (id !== run) { clearInterval(p); rej(new Cancel()); } }, 200); });
      $('button', r).remove(); app.classList.add('busy');
      const h2 = head('Recovering…');
      await tools(id, h2, [['docs.read("RELEASE.md")', 'ok']]);
      await say(id, h2, '<p>Picking up where I stopped. I didn’t re-run the two lookups that had finished.</p><p><b>v1.2 is 40% done</b>: 2 of 5 issues closed and CI is green. The release notes still list USSD, which you deferred on 28 Nov, so I’ve drafted a correction.</p>', 'Recovered · v1.2 40% done');
      h2.set('Done'); meta(h2, 'claude-sonnet · no-train', '57.2');
    },
    async diagnose(id) {
      info({ mode: 'Chat', model: 'Local · mlx/qwen3-8b', ctx: 11, related: [] });
      await user(id, 'Diagnose yourself.');
      const h = head();
      await tools(id, h, [['self_inspect()', '14 checks'], ['self_debug(last="24h")', '1 warning'], ['self_config(read=true)', 'ok']]);
      info({ ctx: 22, related: ['logs/freeda.log', 'budget.json'] });
      await say(id, h, `<table><tr><th>Component</th><th>Status</th></tr><tr><td>Memory DB</td><td><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> 2,431 items · FTS5 healthy</td></tr><tr><td>Model router</td><td><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> 5 brains · 1 fallback today</td></tr><tr><td>Scheduler</td><td><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> 7 jobs · last run 06:00</td></tr><tr><td>Telegram bridge</td><td><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 3 2.5 20h19L12 3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".5" fill="currentColor"/></svg> reconnecting (2 retries)</td></tr><tr><td>Budget</td><td><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> $0.18 of $0.50 today</td></tr></table><p>One thing to fix: the Telegram token expires in 3 days. Shall I draft the renewal steps?</p>`, '13 <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> · 1 warning (Telegram)');
      h.set('Done'); meta(h, 'mlx/qwen3-8b · local', '39.9');
    }
  };

  async function play(name) {
    const id = ++run; current = name;
    stream.innerHTML = ''; ph.innerHTML = ''; app.classList.add('busy'); $('#orbState').textContent = 'Working…'; $('#phone').dataset.view = 'chat';
    $('#sessTitle').textContent = $('#infoName').textContent = $('#phRecent').textContent = $(`.scene[data-scene="${name}"] b`).textContent;
    try { await S[name](id); } catch (e) { if (!(e instanceof Cancel)) console.error(e); }
    if (id === run) { app.classList.remove('busy'); $('#orbState').textContent = 'Idle'; }
  }
  $$('.scene').forEach(b => b.addEventListener('click', () => {
    $$('.scene').forEach(x => x.classList.toggle('on', x === b)); play(b.dataset.scene);
  }));
  $('#replay').addEventListener('click', () => play(current));
  return { start() { if (!started) { started = true; play(current); } }, play(n) { started = true; $$('.scene').forEach(x => x.classList.toggle('on', x.dataset.scene === n)); play(n); } };
})();

/* ---------- Day timeline ---------- */
(() => {
  const D = [
    ['03:00', 3, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><circle cx="12" cy="12" r="9"/><path d="M14.83 9.17A3 3 0 0 0 12 8H11a2.5 2.5 0 0 0 0 5h2a2.5 2.5 0 0 1 0 5h-1a3 3 0 0 1-2.83-2.17"/><path d="M12 6v1m0 10v1"/></svg>', 'Budget check', 'Cora checks yesterday’s spend against your caps and resets today’s research budget.', ['scheduler', 'budget'], 'Budget check'],
    ['06:00', 6, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>', 'Career agent', 'She searches overnight listings with Exa, scores each against your profile and preferences, and shortlists the best.', ['career', 'exa', 'memory'], 'Career agent'],
    ['07:00', 7, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M3 12a9 9 0 1 0 2.64-6.36L3 8"/><path d="M3 3v5h5"/></svg>', 'Reflection', 'She reviews yesterday’s turns: what went well, what you corrected, and which lessons to propose.', ['reflection', 'lessons'], 'Reflection'],
    ['08:00', 8, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14"/><path d="M15 6v14"/></svg>', 'Planner', 'Calendar, Jira, email and goals become a ranked plan for the day.', ['planner', 'jira', 'gmail'], 'Planner'],
    ['08:05', 8.1, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><circle cx="12" cy="12" r="9"/><path d="m16 8-2.5 5.5L8 16l2.5-5.5L16 8z"/></svg>', 'Situation block', 'Now, Today and Related are refreshed, so every surface starts the day with the same context.', ['situation'], 'Situation block'],
    ['09:00', 9, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>', '“Good morning, Amani…”', 'The briefing arrives on your Mac, phone or Telegram, wherever you are first.', ['briefing', 'all surfaces'], 'Greeting'],
    ['09:05', 9.1, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.5 2.5 2.5 5-5.5"/></svg>', 'Apply, with two cards', 'You tap “Open and fill”, review, then “Submit now”. Nothing is sent without both.', ['approvals'], 'Apply'],
    ['13:00', 13, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M13.73 21a2 2 0 0 1-3.46 0"/><path d="M18.63 13A17.89 17.89 0 0 1 18 8"/><path d="M6.26 6.26A5.86 5.86 0 0 0 6 8c0 7-3 9-3 9h14"/><path d="M18 8a6 6 0 0 0-9.33-5"/><path d="m2 2 20 20"/></svg>', 'Mostly quiet', 'From 10 to 17 she works only when asked, keeps the thread, and holds non-urgent pings during focus blocks.', ['listening'], 'Idle hours'],
    ['23:00', 23, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>', 'Lessons sweep', 'Lessons older than 30 days expire unless they were verified three times.', ['lessons', 'memory'], 'Lessons sweep'],
    ['Sun', 18, '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m8 12 2.5 2.5L16 9"/></svg>', 'Weekly retrospective', '“Here’s what I learned about you this week.” You choose Ratify, Skip or Edit for each proposed principle.', ['self-model', 'user model'], 'Retrospective']
  ];
  const r = $('#dayRange'), card = $('#dayCard'), ticks = $('#ticks'), sky = $('#sky'), sun = $('#sun');
  ticks.innerHTML = D.map((d, i) => `<li><button data-i="${i}">${d[0]}</button></li>`).join('');
  const set = i => {
    const [t, h, ic, title, body, tags, label] = D[i];
    r.value = i; r.style.setProperty('--p', (i / (D.length - 1) * 100) + '%');
    $('#clockTime').textContent = t; $('#clockLabel').textContent = label;
    $$('button', ticks).forEach((b, j) => b.classList.toggle('on', j === i));
    card.innerHTML = `<div class="icon">${ic}</div><div><h4>${title}</h4><p>${body}</p><div class="who-runs">${tags.map(x => `<span class="chip xs">${x}</span>`).join('')}</div></div>`;
    const day = h >= 6 && h <= 19, f = Math.max(0, Math.min(1, (h - 5) / 15));
    sun.style.left = (8 + f * 84) + '%'; sun.style.top = (day ? 90 - Math.sin(f * Math.PI) * 70 : 70) + '%';
    sun.style.background = day ? 'radial-gradient(circle,#fff6d6,#ffb547 60%,transparent 70%)' : 'radial-gradient(circle,#e7edff,#93b4ff 55%,transparent 70%)';
    sun.style.boxShadow = day ? '0 0 80px 20px rgba(255,181,71,.45)' : '0 0 50px 10px rgba(147,180,255,.35)';
    sky.classList.toggle('lit', day);
    sky.style.background = !day ? 'linear-gradient(180deg,#050a18,#0b1636)' : h < 8 ? 'linear-gradient(180deg,#1f3068,#c26a4a)' : h > 17 ? 'linear-gradient(180deg,#273e8a,#a45a8a)' : 'linear-gradient(180deg,#2f4bb0,#6a96ff)';
  };
  r.addEventListener('input', () => set(+r.value));
  ticks.addEventListener('click', e => { const b = e.target.closest('button'); if (b) set(+b.dataset.i); });
  set(1);
})();

/* ---------- Memory tiers ---------- */
(() => {
  const T = [
    ['Short-term context', 'Everything in the current conversation. When it fills, Cora trims in a fixed order: tool output first, then old turns. Pinned messages are never trimmed.',
      [['pinned', '“Duka ships Friday”', 'kept'], ['turn', 'Last 12 messages', 'live'], ['tool', 'pytest output (trimmed)', 'first out']],
      [['System', 14, '#4a78f5'], ['Working', 6, '#a56bff'], ['Recall', 10, '#93b4ff'], ['Conversation', 52, '#2f4bb0'], ['Free', 18, '#1a2140']]],
    ['Working memory', 'A scratchpad for the task at hand, kept to 6% of the context window. It has six sections, and it survives compaction and restarts.',
      [['goal', 'Ship Duka v1.2 by Friday', 'task'], ['decision', 'USSD deferred to v1.3', '28 Nov'], ['constraint', 'No new dependencies', 'stated'], ['open', 'DUKA-142 review', 'jira'], ['finding', 'VAT float bug', 'tests'], ['ref', 'RELEASE.md', 'file']], null],
    ['Long-term memory', 'Local SQLite with full-text search. There are six kinds of memory, and each one records where it came from, how sure Cora is, and when it expires.',
      [['preference', 'No Nairobi CBD roles', 'stated · 1 Dec'], ['fact', 'Accountant is Wanjiku', 'stated · Oct'], ['lesson', 'Confirm deadlines in the user’s timezone', 'correction · 3/3 <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg>'], ['event', 'Duka v1.1 shipped', '14 Nov'], ['intent', 'Wants to learn Rust', 'observed'], ['project_note', 'Duka uses FastAPI', 'repo']], null],
    ['Procedural skills', 'How-to knowledge that Cora reuses: recipes she was taught or learned to do reliably.',
      [['skill', 'Reconcile M-Pesa statements', 'used 14×'], ['skill', 'Release a Duka build', 'used 6×'], ['skill', 'Draft a client email in your tone', 'used 31×']], null],
    ['Episodic archive', 'The full record underneath it all. Ask “When did we decide that, and why?” and she answers with the source turn.',
      [['episode', '28 Nov · “Let’s push USSD to 1.3”', 'session 412'], ['episode', '14 Nov · v1.1 release checklist', 'session 388'], ['episode', '2 Oct · first M-Pesa import', 'session 201']], null]
  ];
  const det = $('#memDetail');
  const show = i => {
    $$('.tier').forEach((b, j) => b.classList.toggle('on', j === i));
    const [t, p, items, bud] = T[i];
    det.innerHTML = `<h4>${t}</h4><p>${p}</p><div class="mem-items">${items.map(([k, v, s], j) => `<div class="mem-item" style="animation-delay:${j * 70}ms"><span class="k">${k}</span><span>${v}</span><span class="s">${s}</span></div>`).join('')}</div>` +
      (bud ? `<div class="budget"><p class="tag" style="margin-bottom:6px">Context budget</p><div class="bar">${bud.map(([, w, c]) => `<i style="width:0;background:${c}" data-w="${w}"></i>`).join('')}</div><div class="lg">${bud.map(([n, w, c]) => `<span><b style="background:${c}"></b>${n} ${w}%</span>`).join('')}</div></div>` : '');
    requestAnimationFrame(() => setTimeout(() => $$('.bar i', det).forEach(x => x.style.width = x.dataset.w + '%'), 50));
  };
  $$('.tier').forEach(b => b.addEventListener('click', () => show(+b.dataset.tier)));
  show(0);

  // Forget cascade graph
  const N = [['s', 200, 130, 'Nakuru supplier', 1], ['f1', 90, 60, 'Price list', 1], ['f2', 80, 190, 'Contact: Otieno', 1], ['f3', 200, 30, 'Delivers Tuesdays', 1],
    ['l1', 320, 60, 'Lesson: check stock', 1], ['l2', 330, 200, 'Lesson: confirm first', 1], ['e1', 200, 235, 'Event: Oct order', 1], ['k', 40, 120, 'Kisumu distributor', 0], ['d', 360, 130, 'Duka app', 0]];
  const E = [['s', 'f1'], ['s', 'f2'], ['s', 'f3'], ['f1', 'l1'], ['f3', 'l1'], ['f2', 'l2'], ['s', 'e1'], ['k', 'f1'], ['d', 'l1']];
  const g = $('#graphSvg'), pos = Object.fromEntries(N.map(n => [n[0], n]));
  const draw = () => {
    g.innerHTML = E.map(([a, b]) => `<line class="edge" data-a="${a}" data-b="${b}" x1="${pos[a][1]}" y1="${pos[a][2]}" x2="${pos[b][1]}" y2="${pos[b][2]}"/>`).join('') +
      N.map(([id, x, y, t, burn]) => `<g class="node${id === 's' ? ' target' : ''}" data-id="${id}" data-burn="${burn}"><circle cx="${x}" cy="${y}" r="${id === 's' ? 16 : 10}"/><text x="${x}" y="${y + (id === 's' ? 30 : 22)}">${t}</text></g>`).join('');
    $('#graphOut').textContent = '';
  };
  draw();
  const btn = $('#forgetBtn'); let doneF = false;
  btn.addEventListener('click', async () => {
    if (doneF) { draw(); doneF = false; btn.textContent = '“Forget everything about the Nakuru supplier”'; return; }
    btn.disabled = true;
    for (const id of ['s', 'f1', 'f2', 'f3', 'l1', 'l2', 'e1']) {
      $(`.node[data-id="${id}"]`, g).classList.add('burn');
      $$(`.edge`, g).filter(e => e.dataset.a === id || e.dataset.b === id).forEach(e => e.classList.add('burn'));
      await sleep(260);
    }
    $('#graphOut').innerHTML = '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> Removed 3 items, 2 lessons, 1 event · Kisumu and Duka untouched';
    btn.disabled = false; btn.textContent = 'Reset'; doneF = true;
  });
})();

/* ---------- Self-model ---------- */
(() => {
  const L = [
    ['Core', 'immutable', 'Who Cora is: honest, on your side, asks before she acts. It is hash-checked at runtime, and no conversation, web page or email can rewrite it.'],
    ['Principles', '24 h cooldown', 'Rules she lives by. You ratify each new one with a diff, it takes effect after 24 hours, and you can roll it back in one step.'],
    ['Style', '≤ 3 changes / week', 'Tone, length and formatting. It adapts slowly, so she doesn’t lurch week to week.'],
    ['Goals', 'yours, tracked', 'What you’re working towards. They shape her plans and briefings.'],
    ['Lessons', '30-day expiry', 'Learned from tools that fail twice, denied approvals and your corrections. A lesson is verified after 3 good applications; otherwise it expires.']
  ];
  const info = $('#layerInfo');
  const show = i => { $$('#onion button').forEach(b => b.classList.toggle('on', +b.dataset.l === i)); const [t, s, p] = L[i]; info.innerHTML = `<h4>${t}<small>${s}</small></h4><p>${p}</p>`; };
  $$('#onion button').forEach(b => b.addEventListener('click', e => { e.stopPropagation(); show(+b.dataset.l); }));
  show(0);
  const out = $('#ratifyOut');
  $$('#ratify [data-r]').forEach(b => b.addEventListener('click', () => {
    out.innerHTML = { ok: '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M4.5 12.5 10 18 19.5 6.5"/></svg> Ratified · takes effect tomorrow 09:00 · principle v14 · rollback available', skip: '↷ Skipped · I won’t ask again for 4 weeks', edit: '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></svg> Opened for editing · nothing changes until you ratify' }[b.dataset.r];
    if (b.dataset.r === 'ok') show(1);
  }));
})();

/* ---------- Router + redaction ---------- */
(() => {
  const B = [
    ['Base', 'chat', [['mlx/qwen3-8b', 'local'], ['gpt-6-luna', 'notrain'], ['open-free/llama-4', 'any']]],
    ['Work', 'plan · work', [['claude-sonnet', 'notrain'], ['mlx/qwen3-32b', 'local'], ['deepseek-v4.1', 'any']]],
    ['Code', 'OpenCode · Codex · Copilot', [['deepseek-v4.1-flash', 'any'], ['gpt-5.3-codex', 'notrain'], ['mlx/qwen-coder', 'local']]],
    ['Utility', 'titles · summaries', [['mlx/qwen3-1.7b', 'local'], ['gemini-flash', 'any']]],
    ['Vision', 'screens · photos', [['mlx/qwen-vl', 'local'], ['claude-sonnet', 'notrain']]]
  ];
  const rank = { local: 0, notrain: 1, any: 2 }, el = $('#brains');
  const render = pol => {
    el.innerHTML = B.map(([n, d, ms]) => {
      const allowed = ms.filter(m => rank[m[1]] <= rank[pol]);
      const pick = allowed.sort((a, b) => rank[b[1]] - rank[a[1]])[0];
      return `<div class="brain"><div><b>${n}</b><small>${d}</small></div><div class="models">${ms.map(([m, p]) => `<span class="model${rank[p] > rank[pol] ? ' off' : ''}${pick && pick[0] === m ? ' pick' : ''}" data-p="${p}">${m}</span>`).join('')}</div></div>`;
    }).join('') + '<div class="legend"><span style="color:#bbf7d0">● local</span><span style="color:#bcd0ff">● no-train</span><span style="color:#fde68a">● may-train</span><span>glow = chosen</span></div>';
  };
  $$('#policySeg button').forEach(b => b.addEventListener('click', () => {
    $$('#policySeg button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-checked', x === b); }); render(b.dataset.p);
  }));
  render('notrain');
  const inp = $('#redactIn'), out = $('#redactOut');
  const R = [[/\b(sk|pk|ghp|xox[bp])[-_][A-Za-z0-9-_]{6,}/g, 'KEY'], [/(\+?254|0)\s?7\d{2}\s?\d{3}\s?\d{3}\b/g, 'PHONE'], [/\b[\w.+-]+@[\w-]+\.[\w.]+\b/g, 'EMAIL'],
    [/\bID\s?\d{7,8}\b/gi, 'NATIONAL_ID'], [/\b(KES|Ksh)\s?[\d,]+(\.\d+)?/gi, 'AMOUNT']];
  const red = () => { let t = esc(inp.value); R.forEach(([re, k]) => { t = t.replace(re, `<mark>[${k}]</mark>`); }); out.innerHTML = t; };
  inp.addEventListener('input', red); red();
})();

/* ---------- M-Pesa parsing ---------- */
(() => {
  const btn = $('#parseBtn'), out = $('#parsed'), sms = $('.sms-in').textContent;
  btn.addEventListener('click', async () => {
    if (out.childElementCount) { out.innerHTML = ''; btn.textContent = 'Parse with Cora'; return; }
    const m = { code: sms.match(/^(\w{10})/)[1], amt: sms.match(/Ksh([\d,.]+) paid/)[1], to: sms.match(/paid to (.+?)\. on/)[1], bal: sms.match(/balance is Ksh([\d,.]+)/)[1] };
    const rows = [['Code', m.code], ['Paid', 'KES ' + m.amt], ['To', m.to], ['Category', 'Groceries'], ['Balance', 'KES ' + m.bal]];
    for (const [k, v] of rows) { out.insertAdjacentHTML('beforeend', `<div><span>${k}</span><b>${esc(v)}</b></div>`); await sleep(180); }
    out.insertAdjacentHTML('beforeend', '<div class="say">Groceries this week: KES 6,180, which is 12% under your usual. Nzuri!</div>');
    btn.textContent = 'Reset';
  });
})();


/* ---------- Phone views + speech toggle ---------- */
(() => {
  const phone = $('#phone');
  phone.addEventListener('click', e => { const b = e.target.closest('[data-view]'); if (b && b !== phone) phone.dataset.view = b.dataset.view; });
  const sb = $('#speechBtn');
  sb.addEventListener('click', () => {
    const on = sb.getAttribute('aria-pressed') !== 'true';
    sb.setAttribute('aria-pressed', on); sb.innerHTML = on ? '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>' : '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="m23 9-6 6"/><path d="m17 9 6 6"/></svg>'; sb.parentElement.firstChild.textContent = on ? 'Speech on ' : 'Speech off ';
  });
})();

/* ---------- Constellation globes (mini orb face) ---------- */
function globe(c) {
  const ctx = c.getContext('2d'), N = 70;
  const P = Array.from({ length: N }, () => { const u = Math.random() * 2 - 1, t = Math.random() * 6.283, r = Math.sqrt(1 - u * u); return [r * Math.cos(t), u, r * Math.sin(t)]; });
  const E = []; for (let i = 0; i < N; i++) for (let j = i + 1; j < N; j++) { const d = Math.hypot(P[i][0] - P[j][0], P[i][1] - P[j][1], P[i][2] - P[j][2]); if (d < .42) E.push([i, j]); }
  let a = 0, W = 0;
  const frame = () => {
    const s = c.clientWidth; if (!s) return requestAnimationFrame(frame);
    if (s !== W) { W = s; const r = devicePixelRatio || 1; c.width = c.height = s * r; ctx.setTransform(r, 0, 0, r, 0, 0); }
    const R = s * .44, cx = s / 2, ca = Math.cos(a), sa = Math.sin(a), tilt = .35, ct = Math.cos(tilt), st = Math.sin(tilt);
    const Q = P.map(([x, y, z]) => { const x1 = x * ca + z * sa, z1 = -x * sa + z * ca, y1 = y * ct - z1 * st, z2 = y * st + z1 * ct; return [cx + x1 * R, cx + y1 * R, z2]; });
    ctx.clearRect(0, 0, s, s);
    for (const [i, j] of E) { const z = (Q[i][2] + Q[j][2]) / 2; ctx.strokeStyle = `rgba(147,197,253,${.12 + (z + 1) * .2})`; ctx.lineWidth = .7; ctx.beginPath(); ctx.moveTo(Q[i][0], Q[i][1]); ctx.lineTo(Q[j][0], Q[j][1]); ctx.stroke(); }
    for (const [x, y, z] of Q) { ctx.fillStyle = `rgba(231,240,255,${.3 + (z + 1) * .35})`; ctx.beginPath(); ctx.arc(x, y, z > 0 ? 1.6 : 1, 0, 7); ctx.fill(); }
    const g = ctx.createRadialGradient(cx, cx, R * .7, cx, cx, R * 1.12); g.addColorStop(0, 'rgba(74,120,245,0)'); g.addColorStop(.85, 'rgba(147,197,253,.55)'); g.addColorStop(1, 'rgba(74,120,245,0)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cx, R * 1.12, 0, 7); ctx.fill();
    a += .004; if (!reduce) requestAnimationFrame(frame);
  };
  frame();
}
$$('canvas.globe').forEach(globe);

/* ---------- Mini orb: radial app fan + command bar (mirrors mini_orb.py) ---------- */
(() => {
  const mo = $('#mo'), fan = $('#moFan'), body = $('#moBody'), inp = $('#moIn'), gl = $('#moGlobe');
  const I = {
    ask: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    terminal: '<path d="m5 6.5 5 5.5-5 5.5"/><path d="M13 18h6"/>',
    radio: '<circle cx="12" cy="12.6" r="2.3"/><path d="M8.7 9.3a4.7 4.7 0 0 0 0 6.6M15.3 9.3a4.7 4.7 0 0 1 0 6.6"/><path d="M5.8 6.4a8.8 8.8 0 0 0 0 12.4M18.2 6.4a8.8 8.8 0 0 1 0 12.4"/>',
    music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    video: '<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="m10.5 9.4 4.8 2.6-4.8 2.6z"/>',
    movie: '<rect x="3" y="5" width="18" height="14" rx="2.6"/><path d="M8 5v14M16 5v14"/><path d="M3 9h5M3 15h5M16 9h5M16 15h5"/>',
    workspace: '<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="M3 9.4h18M9.6 9.4v10.1"/>',
    ide: '<path d="m9 8-4.5 4L9 16"/><path d="m15 8 4.5 4L15 16"/><path d="m13 6.5-2 11"/>',
    github: '<circle cx="6.5" cy="6" r="2.4"/><circle cx="6.5" cy="18" r="2.4"/><circle cx="17.5" cy="9" r="2.4"/><path d="M6.5 8.4v7.2"/><path d="M17.5 11.4c0 3.2-3.4 4.1-6.6 4.4"/>'
  };
  const APPS = [['ask', 'Ask', '#bcd0ff'], ['terminal', 'Terminal', '#e7edff'], ['radio', 'Radio', '#fb923c'], ['music', 'Music', '#93c5fd'], ['video', 'Video', '#c4b5fd'],
    ['movie', 'Movie', '#fda4af'], ['workspace', 'Workspace', '#7dd3fc'], ['ide', 'IDE', '#a5b4fc'], ['github', 'GitHub', '#6ee7b7'], ['orb', 'Cora', '']];
  const small = matchMedia('(max-width: 760px)').matches, R = small ? 150 : 210;
  APPS.forEach(([k, name, col], i) => {
    const th = (178 - 88 * i / (APPS.length - 1)) * Math.PI / 180;
    const b = document.createElement('button'); b.type = 'button'; b.className = 'mo-app'; b.dataset.app = k;
    b.style.setProperty('--x', Math.cos(th) * R + 'px'); b.style.setProperty('--y', -Math.sin(th) * R + 'px');
    b.style.setProperty('--g', col ? col + '55' : 'rgba(56,189,248,.42)'); b.style.transitionDelay = i * 35 + 'ms';
    b.setAttribute('aria-label', name);
    b.innerHTML = (k === 'orb' ? '<img src="assets/cora-avatar.webp" alt="">' : `<svg viewBox="0 0 24 24" stroke="${col}">${I[k]}</svg>`) + `<span class="lb">${name}</span>`;
    fan.appendChild(b);
  });
  const setFan = on => { mo.classList.toggle('fan', on); gl.setAttribute('aria-expanded', on || mo.classList.contains('open')); };
  const setOpen = on => { mo.classList.toggle('open', on); if (on) { setFan(false); setTimeout(() => inp.focus({ preventScroll: true }), 200); } gl.setAttribute('aria-expanded', on || mo.classList.contains('fan')); };
  gl.addEventListener('click', () => { if (mo.classList.contains('open')) return setOpen(false); setFan(!mo.classList.contains('fan')); });
  gl.addEventListener('dblclick', () => setOpen(true));
  $('#moClose').addEventListener('click', () => setOpen(false));
  $('#moLook').addEventListener('click', () => mo.classList.toggle('face'));
  addEventListener('keydown', e => { if (e.key === 'Escape') { setFan(false); setOpen(false); } });
  $('.try-orb').addEventListener('click', e => { e.preventDefault(); setFan(true); });
  const go = id => $(id).scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' });

  let job = 0;
  async function reply(q, html) {
    const id = ++job; setOpen(true); mo.classList.add('busy'); $('#moState').textContent = 'Thinking…';
    body.innerHTML = q ? `<p class="q">› ${esc(q)}</p>` : ''; const p = document.createElement('p'); body.appendChild(p);
    await sleep(450); if (id !== job) return; $('#moState').textContent = 'Speaking';
    const toks = html.match(/<[^>]+>|[^<\s]+\s*|\s+/g) || []; let out = '';
    for (const t of toks) { out += t; if (t[0] !== '<') { p.innerHTML = out; body.scrollTop = body.scrollHeight; await sleep(22); if (id !== job) return; } }
    p.innerHTML = out; mo.classList.remove('busy'); $('#moState').textContent = 'Ready';
  }
  const ACT = {
    ask: () => { setOpen(true); },
    terminal: () => reply('', 'Opening a terminal… On your Mac this is a real shell with stacked tabs. Try <code>freeda brain</code> or <code>freeda radio capital</code>.'),
    radio: () => reply('', '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="2" y="8" width="20" height="12" rx="2"/><circle cx="8" cy="14" r="2"/><path d="M8 12v4m10-4h4m-4 4h4"/><path d="m4 8 12-5"/></svg> Tuning <b>Capital FM</b>… Cora Radio streams Kenyan stations live: Capital, Ghetto Radio, Radio Jambo, Classic 105 and more.'),
    music: () => reply('', '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg> Cora Music picks up where you left off. Ask “play something for focus” and she queues it.'),
    video: () => reply('', '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="m22 8-6 4 6 4V8z"/><rect x="2" y="6" width="14" height="12" rx="2"/></svg> Cora Video opens in a mini player that floats above your work.'),
    movie: () => reply('', '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="2" y="2" width="20" height="20" rx="2.18"/><path d="M7 2v20"/><path d="M17 2v20"/><path d="M2 12h20"/><path d="M2 7h5"/><path d="M2 17h5"/><path d="M17 17h5"/><path d="M17 7h5"/></svg> Movie night: she finds it, checks the runtime against your calendar, and dims the orb.'),
    workspace: () => { setFan(false); go('#demo'); },
    ide: () => { setFan(false); go('#demo'); demo.play('code'); },
    github: () => reply('', 'Your repos, PRs and CI at a glance. Code mode can open a branch, fix a failing test and leave the commit to you.'),
    orb: () => { setFan(false); go('#top'); }
  };
  fan.addEventListener('click', e => { const b = e.target.closest('.mo-app'); if (b) ACT[b.dataset.app](); });

  const A = [
    [/^\/mode\s+(\w+)/i, m => { const md = m[1][0].toUpperCase() + m[1].slice(1).toLowerCase(); $('#moMode').textContent = md + ' Mode'; return `Switched to <b>${esc(md)}</b> mode. In code mode I hand the turn to OpenCode, Codex or Copilot.`; }],
    [/radio|capital|jambo/i, () => '<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><rect x="2" y="8" width="20" height="12" rx="2"/><circle cx="8" cy="14" r="2"/><path d="M8 12v4m10-4h4m-4 4h4"/><path d="m4 8 12-5"/></svg> Tuning <b>Capital FM</b>… (on your Mac this opens Cora Radio.)'],
    [/plate|today|schedule/i, () => '10:00 standup · 11:30 Kisumu distributor call · 14:00 focus block · 3 email drafts waiting. Want the full plan in the workspace?'],
    [/price|cost|plan|pay/i, () => 'Basic, Pro and Enterprise, a flat monthly price in KES with no per-token surprises. <a href="#plans">See the plans ↓</a>'],
    [/privacy|private|data|local|train/i, () => 'Your memory lives on your Mac. You pick the policy per model: <b>local</b>, <b>no-train</b>, or <b>any</b>, and secrets are redacted first. <a href="#router">See the router ↓</a>'],
    [/forget|memory|remember/i, () => 'I remember with sources, and you can make me forget with one sentence, including everything derived from it. <a href="#memory">Try it ↓</a>'],
    [/m-?pesa|money|spend/i, () => '3 transactions since yesterday, KES 12,400 total. Groceries are 12% under your usual. <a href="#kenya">See parsing ↓</a>'],
    [/who|what are you|hello|hi\b|habari/i, () => 'Habari! I’m Cora, a personal AI that lives on your Mac, remembers what matters, and asks before acting.'],
    [/code|test|bug/i, () => { setTimeout(() => { go('#demo'); demo.play('code'); }, 1800); return 'Handing this to code mode. Watch the workspace…'; }]
  ];
  $('#moForm').addEventListener('submit', e => {
    e.preventDefault(); const q = inp.value.trim(); if (!q) return; inp.value = '';
    for (const [re, f] of A) { const m = q.match(re); if (m) return reply(q, f(m)); }
    reply(q, 'On your Mac I’d answer that with your memory and tools. In this demo, try “what’s on my plate?”, <code>/radio</code>, <code>/mode work</code>, or ask about privacy.');
  });
  body.addEventListener('click', e => { if (e.target.closest('a')) setOpen(false); });
})();

/* ---------- Join ---------- */
$('#joinForm').addEventListener('submit', e => {
  e.preventDefault();
  const v = $('#email').value.trim();
  try { localStorage.setItem('cora-early-access', v); } catch (_) {}
  $('#joinOut').textContent = `Thanks. ${v} is saved on this device; the waitlist goes live at launch.`;
  e.target.reset();
});
})();
