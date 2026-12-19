
<script>
(function () {
  window.FREEDA_AVATAR = "__AVATAR__";
  window.$ = window.$ || function (id) { return document.getElementById(id); };
  window.log = window.log || function () {};
  window.lsGet = window.lsGet || function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } };
  window.lsSet = window.lsSet || function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} };
})();
</script>
<script>
const Orb = (() => {
  const back = $('orbBack'), front = $('orbFront'), bg = back.getContext('2d'), fg = front.getContext('2d'), faceEl = $('orbFace'), stageEl = $('stage');
  const S = { idle: [212, .5, .2], listening: [202, .8, .34], thinking: [208, 1.25, .62], speaking: [196, .9, .76] };
  const VIEWS = { face: ['face', 'orbit'], particles: ['dots'], orb: ['orb'], all: ['dots', 'orb', 'face', 'orbit'] };
  const KEYS = ['dots', 'orb', 'face', 'orbit'], ORDER = Object.keys(VIEWS);
  const L = { dots: 0, orb: 0, face: 0, orbit: 0 };
  let view = 'all'; try { view = lsGet('freeda.view') || 'all'; } catch (e) {}
  if (!VIEWS[view]) view = 'all';
  let st = 'idle', hue = 222, spin = .5, glow = .15, level = 0, kick = 0, W = 0, H = 0, D = 1, hueOverride = null, rot = 0, last = 0, tt = 0;
  let faceOk = false, faceBad = false, S_ = .25, OX = 0, OY = 0, GX = 0, GY = 0, GR = 60;
  faceEl.addEventListener('load', () => faceOk = true);
  faceEl.addEventListener('error', () => { faceBad = true; faceEl.remove(); });
  if (faceEl.complete) { if (faceEl.naturalWidth) faceOk = true; else faceBad = true; }
  const P = Array.from({ length: 140 }, () => { const u = Math.random() * 2 - 1, th = Math.random() * 6.283, r = Math.cbrt(Math.random()) * .9 + .1, s = Math.sqrt(1 - u * u); return [Math.cos(th) * s * r, u * r, Math.sin(th) * s * r]; });
  const BELTS = [[0, .42, 1, 1], [.8, -.3, 1.14, -.7], [-.6, .2, .9, .5]];
  const hs = (h, l, a) => 'hsla(' + h + ',100%,' + l + '%,' + a + ')';
  const ART_W = 1108, ART_H = 960;

  function size() {
    D = Math.min(2, devicePixelRatio || 1);
    const r = stageEl.getBoundingClientRect(); W = r.width; H = r.height; if (!W || !H) return;
    for (const c of [back, front]) { c.width = W * D; c.height = H * D; }
    S_ = Math.min(W / ART_W, H / ART_H) * .98; OX = W / 2 - 543 * S_; OY = H / 2 - 459 * S_;
    Object.assign(faceEl.style, { left: OX + 'px', top: OY + 'px', width: ART_W * S_ + 'px', height: ART_H * S_ + 'px' });
  }
  new ResizeObserver(size).observe(stageEl); size();

  function drawDots(a, h, v, t) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'lighter';
    const c = Math.cos(rot), s = Math.sin(rot), ct = Math.cos(.3), sn = Math.sin(.3), pr = [], src = (api.nodes || P).slice(0, 200);
    for (const p of src) {
      const x = p[0] * c + p[2] * s, z = -p[0] * s + p[2] * c, y = p[1] * ct - z * sn, z2 = p[1] * sn + z * ct, k = 1 + v * .07 * Math.sin(p[1] * 9 - t * 11);
      pr.push([GX + x * GR * k, GY + y * GR * k, (z2 + 1) / 2]);
    }
    const lim = GR * .42; bg.lineWidth = .8;
    for (let i = 0; i < pr.length; i++) for (let j = i + 1; j < pr.length; j++) {
      const dx = pr[i][0] - pr[j][0], dy = pr[i][1] - pr[j][1], d = Math.hypot(dx, dy);
      if (d < lim) { bg.strokeStyle = hs(h, 70, (1 - d / lim) * .4 * (.3 + (pr[i][2] + pr[j][2]) / 2)); bg.beginPath(); bg.moveTo(pr[i][0], pr[i][1]); bg.lineTo(pr[j][0], pr[j][1]); bg.stroke(); }
    }
    for (const q of pr) { bg.fillStyle = hs(h, 78, .2 + .8 * q[2]); bg.beginPath(); bg.arc(q[0], q[1], .6 + 1.7 * q[2], 0, 7); bg.fill(); }
    bg.globalCompositeOperation = 'source-over';
  }
  function drawOrb(a, h, v) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'source-over';
    const x = GX, y = GY, r = GR * (1 + v * .05);
    for (let i = 0; i < 4; i++) { bg.strokeStyle = hs(h, 70, .42 - i * .09); bg.lineWidth = 1.2; bg.beginPath(); bg.ellipse(x, y + r * 1.28, r * (1.55 - i * .3), r * (.34 - i * .07), 0, 0, 7); bg.stroke(); }
    const body = bg.createRadialGradient(x - r * .3, y - r * .35, r * .1, x, y, r);
    body.addColorStop(0, hs(h, 70, .26)); body.addColorStop(.7, 'hsla(' + h + ',90%,12%,.45)'); body.addColorStop(1, hs(h, 55, .4));
    bg.fillStyle = body; bg.beginPath(); bg.arc(x, y, r, 0, 7); bg.fill();
    bg.lineWidth = 1.4; bg.strokeStyle = hs(h, 70, .85); bg.stroke();
    bg.strokeStyle = 'rgba(255,255,255,.35)'; bg.lineWidth = 1.6; bg.beginPath(); bg.arc(x, y, r * .86, 3.6, 4.4); bg.stroke();
  }
  function drawOrbit(a, h, v) {
    fg.globalAlpha = a; fg.globalCompositeOperation = 'lighter';
    const cx = OX + 535 * S_, cy = OY + 370 * S_, R0 = 330 * S_ * (1 + v * .03);
    BELTS.forEach((b, i) => {
      const ry = Math.abs(Math.sin(.9 + b[1])) * .55 + .2, rr = R0 * b[2], head = rot * 2.2 * b[3] + i * 2.1;
      fg.save(); fg.translate(cx, cy); fg.rotate(b[0]);
      fg.strokeStyle = hs(h + i * 14, 70, .12); fg.lineWidth = 1; fg.beginPath(); fg.ellipse(0, 0, rr, rr * ry, 0, 0, 7); fg.stroke();
      for (let k = 0; k < 40; k++) {
        const ang = head - k * .075 * b[3], f = 1 - k / 40, back = Math.sin(ang) < 0;
        fg.fillStyle = hs(h + i * 14, 76, f * f * (back ? .3 : .95));
        fg.beginPath(); fg.arc(Math.cos(ang) * rr, Math.sin(ang) * rr * ry, .6 + 2.4 * f * (back ? .7 : 1), 0, 7); fg.fill();
      }
      const hx = Math.cos(head) * rr, hy = Math.sin(head) * rr * ry, gl = fg.createRadialGradient(hx, hy, 0, hx, hy, 9);
      gl.addColorStop(0, hs(h + i * 14, 88, .9)); gl.addColorStop(1, hs(h, 70, 0)); fg.fillStyle = gl; fg.beginPath(); fg.arc(hx, hy, 9, 0, 7); fg.fill();
      fg.restore();
    });
  }
  function frame(now) {
    const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; tt += dt;
    const tgt = S[st], k = 1 - Math.exp(-dt * 5);
    hue += (tgt[0] - hue) * .05; spin += (tgt[1] - spin) * .05; glow += (tgt[2] - glow) * .05; rot += dt * spin * .9; kick *= .94;
    let on = VIEWS[view].filter(x => !(x === 'face' && faceBad));
    if (!on.length || (on.length === 1 && on[0] === 'orbit')) on = ['orb'];
    for (const key of KEYS) { const g = on.includes(key) ? 1 : 0; L[key] += (g - L[key]) * k; if (Math.abs(g - L[key]) < .003) L[key] = g; }
    if (W && H) {
      const h = (hueOverride ?? hue) + api.hueBias, fa = faceOk ? L.face : 0;
      const sv = st === 'speaking' ? .35 + .3 * Math.abs(Math.sin(tt * 7) * Math.sin(tt * 2.3)) : st === 'listening' ? .15 + .15 * Math.abs(Math.sin(tt * 4)) : 0;
      const v = Math.max(level, kick, sv);
      GX = W / 2 + (OX + 535 * S_ - W / 2) * fa; GY = H * .46 + (OY + 370 * S_ - H * .46) * fa; GR = Math.min(W, H) * .3 + (338 * S_ - Math.min(W, H) * .3) * fa;
      for (const c of [bg, fg]) { c.setTransform(D, 0, 0, D, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.clearRect(0, 0, W, H); }
      bg.globalCompositeOperation = 'lighter';
      const halo = bg.createRadialGradient(GX, GY, GR * .4, GX, GY, GR * 2);
      halo.addColorStop(0, hs(h, 55, .2 + glow * .3)); halo.addColorStop(1, hs(h, 50, 0)); bg.fillStyle = halo; bg.fillRect(0, 0, W, H);
      if (L.dots > .01) drawDots(L.dots, h, v, tt);
      if (L.orb > .01) drawOrb(L.orb, h, v);
      faceEl.style.opacity = fa;
      if (L.orbit > .01 && faceOk) drawOrbit(L.orbit, h, v);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  $('avatarBox').addEventListener('click', () => { kick = 1; });
  function paint() { document.querySelectorAll('.view-btn').forEach(b => { const o = b.dataset.v === view; b.classList.toggle('on', o); b.setAttribute('aria-checked', o); }); }
  document.querySelectorAll('.view-btn').forEach(b => b.addEventListener('click', () => api.setView(b.dataset.v)));
  document.addEventListener('keydown', (e) => { if (e.key === 'v' && !e.metaKey && !e.ctrlKey && !/TEXTAREA|INPUT/.test(e.target.tagName)) api.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); });
  const api = {
    hueBias: 0, nodes: null,
    setView(v) { if (!VIEWS[v]) return; view = v; try { lsSet('freeda.view', v); } catch (e) {} paint(); log('orb view -> ' + v); },
    setState(s) {
      if (!S[s]) return; st = s;
      $('orbDock').dataset.state = s;
      $('orbLabel').textContent = s === 'idle' ? 'Idle…' : s === 'listening' ? 'Listening…' : s === 'thinking' ? 'Thinking…' : 'Speaking…';
      $('orbDots').className = s === 'thinking' ? 'dots' : '';
      const wave = $('holoEqPill');
      if (wave) wave.classList.toggle('speaking', s === 'speaking');
    },
    feed(d) { if (d.level != null) level = d.level; if (d.hue != null) hueOverride = d.hue; if (d.nodes) this.nodes = d.nodes; },
    kick() { kick = 1; },
    cycle() { this.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); },
  };
  paint();
  return api;
})();
</script>
