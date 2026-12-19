"""System metrics widget — frameless, always-on-top macOS dashboard (pywebview).

The page is built once; Python then pushes a JSON snapshot into it every second
via evaluate_js, so there is no reload flicker and scroll position is kept.
Everything comes from psutil or a direct, sudo-free command (sysctl, vm_stat,
pmset, ioreg) — no TUIs are shelled out to.
"""
from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional

import psutil
import webview

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 380
WINDOW_HEIGHT = 800
TICK_SECONDS = 1.0
HISTORY = 60  # samples kept for sparklines


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def run(cmd: List[str], timeout: float = 3.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return (r.stdout or "").strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return ""


def sysctl(name: str) -> str:
    return run(["sysctl", "-n", name], timeout=1.5)


def fmt_uptime(seconds: float) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


# ---------------------------------------------------------------------------
# Static info (read once)
# ---------------------------------------------------------------------------
def core_groups(total_logical: int) -> List[Dict[str, Any]]:
    """Apple Silicon: split logical CPUs into efficiency / performance groups.

    Assumes macOS lists efficiency cores first, then performance cores.
    Falls back to a single group on Intel Macs.
    """
    try:
        p = int(sysctl("hw.perflevel0.logicalcpu"))
        e = int(sysctl("hw.perflevel1.logicalcpu"))
        if p + e == total_logical and p > 0 and e > 0:
            return [{"label": "E", "n": e}, {"label": "P", "n": p}]
    except ValueError:
        pass
    return [{"label": "CPU", "n": total_logical}]


CHIP = sysctl("machdep.cpu.brand_string") or platform.processor() or "Mac"
HOST = platform.node().split(".")[0]
LOGICAL = psutil.cpu_count(logical=True) or 1
GROUPS = core_groups(LOGICAL)
HAS_ISMC = shutil.which("iSMC") is not None
DATA_VOLUME = "/System/Volumes/Data"

# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------
PRESSURE_LABELS = {"1": "Normal", "2": "Warning", "4": "Critical"}


def read_pressure() -> str:
    return PRESSURE_LABELS.get(sysctl("kern.memorystatus_vm_pressure_level"), "Unknown")


def read_compressed_bytes() -> int:
    out = run(["vm_stat"])
    size_m = re.search(r"page size of (\d+) bytes", out)
    comp_m = re.search(r"Pages occupied by compressor:\s+(\d+)", out)
    if not size_m or not comp_m:
        return 0
    return int(size_m.group(1)) * int(comp_m.group(1))


def read_gpu() -> Optional[float]:
    out = run(["ioreg", "-r", "-d", "1", "-w0", "-c", "IOAccelerator"], timeout=2.0)
    vals = re.findall(r'"Device Utilization %"\s*=\s*(\d+)', out)
    if not vals:
        return None
    return float(max(int(v) for v in vals))


def read_thermal() -> Dict[str, str]:
    out = run(["pmset", "-g", "therm"])
    m = re.search(r"CPU_Scheduler_Limit\s*=\s*(\d+)", out)
    if m and int(m.group(1)) < 100:
        return {"text": f"Throttled ({m.group(1)}%)", "level": "bad"}
    if "No thermal warning level" in out or m:
        return {"text": "Nominal", "level": "ok"}
    return {"text": "Unknown", "level": "none"}


def read_battery() -> Optional[Dict[str, Any]]:
    try:
        b = psutil.sensors_battery()
    except (AttributeError, OSError):
        return None
    if b is None:
        return None
    mins: Optional[int] = None
    if isinstance(b.secsleft, (int, float)) and b.secsleft > 0:
        mins = int(b.secsleft // 60)
    return {"pct": round(b.percent), "plugged": bool(b.power_plugged), "mins": mins}


def read_fan() -> Optional[int]:
    if not HAS_ISMC:
        return None
    out = run(["iSMC", "fan"], timeout=2.5)
    m = re.search(r"(\d{3,5})\s*(?:RPM|rpm)", out)
    return int(m.group(1)) if m else None


def read_disk_usage() -> Dict[str, float]:
    try:
        u = psutil.disk_usage(DATA_VOLUME)
    except OSError:
        u = psutil.disk_usage("/")
    return {
        "pct": u.percent,
        "free_gb": u.free / 1e9,
        "total_gb": u.total / 1e9,
    }


def read_top_processes(n: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    for p in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
        info = p.info
        mem = info.get("memory_info")
        if mem is None or not info.get("name"):
            continue
        rows.append(
            {
                "name": info["name"],
                "cpu": float(info.get("cpu_percent") or 0.0),
                "mem_mb": mem.rss / 1e6,
            }
        )
    by_cpu = sorted(rows, key=lambda r: r["cpu"], reverse=True)[:n]
    by_mem = sorted(rows, key=lambda r: r["mem_mb"], reverse=True)[:n]
    return {"cpu": by_cpu, "mem": by_mem}


# ---------------------------------------------------------------------------
# HTML (built once). Plain string — not an f-string — so JS braces are safe.
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root {
  --bg: #090b10; --card: rgba(255,255,255,.045); --line: rgba(255,255,255,.08);
  --text: #e8eaf0; --dim: #7c849a; --accent: #8ab4ff;
  --ok: #34d399; --warn: #fbbf24; --bad: #f87171;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: radial-gradient(120% 80% at 0% 0%, #131a2b 0%, var(--bg) 55%);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12px; overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap { display: flex; flex-direction: column; height: 100vh; }
#top {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 14px 10px 16px; border-bottom: 1px solid var(--line);
}
#top h1 { margin: 0; font-size: 12px; font-weight: 700; letter-spacing: .14em; color: var(--accent); }
#sub { margin-top: 2px; font-size: 10.5px; color: var(--dim); }
#close {
  background: var(--card); color: var(--dim); border: 1px solid var(--line);
  border-radius: 6px; width: 24px; height: 24px; cursor: pointer; font-size: 11px;
}
#close:hover { color: #fff; background: rgba(248,113,113,.25); }
#scroll { flex: 1; overflow-y: auto; padding: 12px 12px 16px 12px; }
#scroll::-webkit-scrollbar { width: 5px; }
#scroll::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }

.rings { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 10px; }
.tile {
  background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 12px 8px 10px 8px; text-align: center;
}
.tile .ttl { font-size: 10px; letter-spacing: .12em; color: var(--dim); font-weight: 600; }
.ring { position: relative; width: 86px; height: 86px; margin: 6px auto 4px auto; }
.ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
.ring .track { fill: none; stroke: rgba(255,255,255,.08); stroke-width: 7; }
.ring .arc {
  fill: none; stroke-width: 7; stroke-linecap: round;
  transition: stroke-dasharray .6s ease, stroke .6s ease;
}
.ring .num {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  font-size: 19px; font-weight: 700; font-variant-numeric: tabular-nums;
}
.tile .sub { font-size: 10.5px; color: var(--dim); font-variant-numeric: tabular-nums; }

.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 11px 12px 12px 12px; margin-bottom: 10px;
}
.card h2 {
  margin: 0 0 9px 0; font-size: 10px; letter-spacing: .12em; color: var(--dim);
  font-weight: 600; display: flex; justify-content: space-between; align-items: center;
}
.card h2 .r { letter-spacing: 0; font-weight: 500; color: var(--text); font-variant-numeric: tabular-nums; }

.crow { display: flex; align-items: flex-end; gap: 8px; margin-bottom: 6px; }
.crow:last-child { margin-bottom: 0; }
.crow .gl { width: 12px; font-size: 10px; font-weight: 700; color: var(--dim); padding-bottom: 1px; }
.bars { display: flex; gap: 4px; flex: 1; }
.bar { flex: 1; height: 38px; background: rgba(255,255,255,.06); border-radius: 4px; position: relative; overflow: hidden; }
.bar .fill { position: absolute; left: 0; right: 0; bottom: 0; height: 3%; border-radius: 4px; transition: height .5s ease, background .5s ease; }

.stack { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: rgba(255,255,255,.07); margin-bottom: 8px; }
.stack div { height: 100%; transition: width .6s ease; }
.legend { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 10px; font-size: 10.5px; color: var(--dim); }
.legend i { display: inline-block; width: 7px; height: 7px; border-radius: 2px; margin-right: 5px; }
.legend b { color: var(--text); font-weight: 500; font-variant-numeric: tabular-nums; }

.pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 600; }
.pill.ok   { background: rgba(52,211,153,.15);  color: var(--ok); }
.pill.warn { background: rgba(251,191,36,.15);  color: var(--warn); }
.pill.bad  { background: rgba(248,113,113,.18); color: var(--bad); }
.pill.none { background: rgba(255,255,255,.08); color: var(--dim); }

svg.spark { width: 100%; height: 46px; display: block; }
.netrow { display: flex; justify-content: space-between; margin-top: 6px; font-size: 11px; font-variant-numeric: tabular-nums; }
.netrow span { color: var(--dim); } .netrow b { color: var(--text); font-weight: 600; }

.two { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.two h3 { margin: 0 0 6px 0; font-size: 9.5px; letter-spacing: .1em; color: var(--dim); font-weight: 600; }
.prow { margin-bottom: 7px; }
.prow .l { display: flex; justify-content: space-between; gap: 6px; font-size: 11px; }
.prow .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 92px; }
.prow .v { color: var(--dim); font-variant-numeric: tabular-nums; }
.prow .m { height: 3px; border-radius: 2px; background: rgba(255,255,255,.07); margin-top: 3px; overflow: hidden; }
.prow .m div { height: 100%; border-radius: 2px; background: var(--accent); transition: width .5s ease; }

.chips { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.chip { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 9px 11px; }
.chip .k { font-size: 9.5px; letter-spacing: .1em; color: var(--dim); font-weight: 600; margin-bottom: 4px; }
.chip .v { font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }
.chip .s { font-size: 10px; color: var(--dim); margin-top: 1px; }
</style></head>
<body>
<div id="wrap">
  <div id="top">
    <div class="pywebview-drag-region" style="flex:1"><h1>SYSTEM</h1><div id="sub">starting…</div></div>
    <button id="close" onclick="pywebview.api.close()" title="Close">✕</button>
  </div>
  <div id="scroll">

    <div class="rings">
      <div class="tile" id="r-cpu"><div class="ttl">CPU</div>
        <div class="ring"><svg viewBox="0 0 80 80"><circle class="track" cx="40" cy="40" r="32"/><circle class="arc" cx="40" cy="40" r="32"/></svg><div class="num">–</div></div>
        <div class="sub">–</div></div>
      <div class="tile" id="r-mem"><div class="ttl">MEMORY</div>
        <div class="ring"><svg viewBox="0 0 80 80"><circle class="track" cx="40" cy="40" r="32"/><circle class="arc" cx="40" cy="40" r="32"/></svg><div class="num">–</div></div>
        <div class="sub">–</div></div>
      <div class="tile" id="r-gpu"><div class="ttl">GPU</div>
        <div class="ring"><svg viewBox="0 0 80 80"><circle class="track" cx="40" cy="40" r="32"/><circle class="arc" cx="40" cy="40" r="32"/></svg><div class="num">–</div></div>
        <div class="sub">–</div></div>
      <div class="tile" id="r-disk"><div class="ttl">STORAGE</div>
        <div class="ring"><svg viewBox="0 0 80 80"><circle class="track" cx="40" cy="40" r="32"/><circle class="arc" cx="40" cy="40" r="32"/></svg><div class="num">–</div></div>
        <div class="sub">–</div></div>
    </div>

    <div class="card">
      <h2>CPU HISTORY <span class="r" id="cpu-now">–</span></h2>
      <svg class="spark" id="sp-cpu" viewBox="0 0 100 30" preserveAspectRatio="none"></svg>
    </div>

    <div class="card">
      <h2>CORES <span class="r" id="load">–</span></h2>
      <div id="cores"></div>
    </div>

    <div class="card">
      <h2>MEMORY <span id="pressure" class="pill none">–</span></h2>
      <div class="stack">
        <div id="s-wired" style="background:#818cf8"></div>
        <div id="s-comp"  style="background:#c084fc"></div>
        <div id="s-app"   style="background:#38bdf8"></div>
      </div>
      <div class="legend">
        <div><i style="background:#818cf8"></i>Wired <b id="l-wired">–</b></div>
        <div><i style="background:#c084fc"></i>Compressed <b id="l-comp">–</b></div>
        <div><i style="background:#38bdf8"></i>Apps &amp; cache <b id="l-app">–</b></div>
        <div><i style="background:#4b5268"></i>Swap <b id="l-swap">–</b></div>
      </div>
    </div>

    <div class="card">
      <h2>NETWORK</h2>
      <svg class="spark" id="sp-net" viewBox="0 0 100 30" preserveAspectRatio="none"></svg>
      <div class="netrow"><div><span>↓ </span><b id="n-down">–</b></div><div><span>↑ </span><b id="n-up">–</b></div></div>
    </div>

    <div class="card">
      <h2>DISK I/O</h2>
      <svg class="spark" id="sp-disk" viewBox="0 0 100 30" preserveAspectRatio="none"></svg>
      <div class="netrow"><div><span>Read </span><b id="d-read">–</b></div><div><span>Write </span><b id="d-write">–</b></div></div>
    </div>

    <div class="card">
      <h2>TOP PROCESSES</h2>
      <div class="two">
        <div><h3>CPU</h3><div id="p-cpu"></div></div>
        <div><h3>MEMORY</h3><div id="p-mem"></div></div>
      </div>
    </div>

    <div class="chips">
      <div class="chip"><div class="k">THERMAL</div><div class="v"><span id="th" class="pill none">–</span></div></div>
      <div class="chip"><div class="k">BATTERY</div><div class="v" id="bat">–</div><div class="s" id="bat-s"></div></div>
      <div class="chip" id="fan-chip" style="display:none"><div class="k">FAN</div><div class="v" id="fan">–</div></div>
    </div>

  </div>
</div>
<script>
const COL = { ok: '#34d399', warn: '#fbbf24', bad: '#f87171', accent: '#8ab4ff' };
const CIRC = 2 * Math.PI * 32;
const $ = (id) => document.getElementById(id);
const pick = (p, w, b) => (p < w ? COL.ok : p < b ? COL.warn : COL.bad);

function ring(id, pct, num, sub, color) {
  const el = $(id);
  const arc = el.querySelector('.arc');
  const clamped = Math.max(0, Math.min(100, pct));
  arc.style.strokeDasharray = (CIRC * clamped / 100) + ' ' + CIRC;
  arc.style.stroke = color;
  el.querySelector('.num').textContent = num;
  el.querySelector('.sub').textContent = sub;
}

function spark(svgId, series, floor) {
  const w = 100, h = 30;
  let max = floor || 1;
  series.forEach(s => s.data.forEach(v => { if (v > max) max = v; }));
  const html = series.map(s => {
    const n = s.data.length;
    if (n < 2) return '';
    const pts = s.data.map((v, i) =>
      [(i * w / (n - 1)).toFixed(2), (h - 1 - Math.min(1, v / max) * (h - 3)).toFixed(2)]);
    const line = 'M' + pts.map(p => p[0] + ',' + p[1]).join(' L');
    const area = line + ' L' + w + ',' + h + ' L0,' + h + ' Z';
    return '<path d="' + area + '" fill="' + s.color + '" fill-opacity=".14"/>' +
           '<path d="' + line + '" fill="none" stroke="' + s.color +
           '" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>';
  }).join('');
  $(svgId).innerHTML = html;
}

function rate(bytes) {
  if (bytes < 1024) return bytes.toFixed(0) + ' B/s';
  if (bytes < 1048576) return (bytes / 1024).toFixed(0) + ' KB/s';
  return (bytes / 1048576).toFixed(1) + ' MB/s';
}
function gb(v) { return v >= 10 ? v.toFixed(0) : v.toFixed(1); }

let coreKey = '';
function buildCores(groups) {
  const box = $('cores');
  box.innerHTML = '';
  groups.forEach(g => {
    const row = document.createElement('div');
    row.className = 'crow';
    const label = document.createElement('div');
    label.className = 'gl';
    label.textContent = g.label;
    const bars = document.createElement('div');
    bars.className = 'bars';
    for (let i = 0; i < g.n; i++) {
      const b = document.createElement('div');
      b.className = 'bar';
      b.innerHTML = '<div class="fill"></div>';
      bars.appendChild(b);
    }
    row.appendChild(label);
    row.appendChild(bars);
    box.appendChild(row);
  });
}

function procList(id, rows, kind) {
  const maxv = Math.max(1, ...rows.map(r => kind === 'cpu' ? r.cpu : r.mem_mb));
  $(id).innerHTML = rows.map(r => {
    const v = kind === 'cpu' ? r.cpu : r.mem_mb;
    const label = kind === 'cpu' ? r.cpu.toFixed(0) + '%'
                : (r.mem_mb >= 1024 ? (r.mem_mb / 1024).toFixed(1) + ' GB' : r.mem_mb.toFixed(0) + ' MB');
    const name = r.name.replace(/&/g, '&amp;').replace(/</g, '&lt;');
    return '<div class="prow"><div class="l"><span class="n" title="' + name + '">' + name +
           '</span><span class="v">' + label + '</span></div>' +
           '<div class="m"><div style="width:' + (100 * v / maxv).toFixed(0) + '%"></div></div></div>';
  }).join('');
}

function pill(id, text, level) {
  const el = $(id);
  el.textContent = text;
  el.className = 'pill ' + level;
}

function update(d) {
  $('sub').textContent = d.chip + ' · ' + d.host + ' · up ' + d.uptime + ' · ' + d.time;

  // Rings
  ring('r-cpu', d.cpu.total, Math.round(d.cpu.total) + '%',
       'load ' + d.cpu.load.map(x => x.toFixed(1)).join(' '), pick(d.cpu.total, 60, 85));
  ring('r-mem', d.mem.pct, Math.round(d.mem.pct) + '%',
       gb(d.mem.used_gb) + ' / ' + d.mem.total_gb.toFixed(0) + ' GB', pick(d.mem.pct, 75, 90));
  if (d.gpu !== null) {
    ring('r-gpu', d.gpu, Math.round(d.gpu) + '%', 'graphics', pick(d.gpu, 60, 85));
  } else {
    ring('r-gpu', 0, 'n/a', 'unavailable', COL.accent);
  }
  ring('r-disk', d.disk.pct, Math.round(d.disk.pct) + '%',
       d.disk.free_gb.toFixed(0) + ' GB free', pick(d.disk.pct, 75, 90));

  // CPU history + cores
  spark('sp-cpu', [{ data: d.cpu.hist, color: COL.accent }], 100);
  $('cpu-now').textContent = d.cpu.total.toFixed(0) + '% now · ' + (d.cpu.hist.length) + 's';
  const key = JSON.stringify(d.cpu.groups);
  if (key !== coreKey) { coreKey = key; buildCores(d.cpu.groups); }
  const fills = document.querySelectorAll('#cores .fill');
  d.cpu.cores.forEach((p, i) => {
    const f = fills[i];
    if (f) { f.style.height = Math.max(3, p) + '%'; f.style.background = pick(p, 45, 75); }
  });
  $('load').textContent = 'load ' + d.cpu.load.map(x => x.toFixed(2)).join('  ');

  // Memory
  const total = d.mem.total_gb;
  $('s-wired').style.width = (100 * d.mem.wired_gb / total) + '%';
  $('s-comp').style.width = (100 * d.mem.compressed_gb / total) + '%';
  $('s-app').style.width = (100 * d.mem.app_gb / total) + '%';
  $('l-wired').textContent = gb(d.mem.wired_gb) + ' GB';
  $('l-comp').textContent = gb(d.mem.compressed_gb) + ' GB';
  $('l-app').textContent = gb(d.mem.app_gb) + ' GB';
  $('l-swap').textContent = d.mem.swap_used_gb.toFixed(2) + ' GB';
  const pl = d.mem.pressure;
  pill('pressure', pl + ' pressure', pl === 'Normal' ? 'ok' : pl === 'Warning' ? 'warn' : pl === 'Critical' ? 'bad' : 'none');

  // Network + disk I/O
  spark('sp-net', [
    { data: d.net.down_hist, color: COL.ok },
    { data: d.net.up_hist, color: '#c084fc' }], 100000);
  $('n-down').textContent = rate(d.net.down);
  $('n-up').textContent = rate(d.net.up);
  spark('sp-disk', [
    { data: d.disk.read_hist, color: '#38bdf8' },
    { data: d.disk.write_hist, color: COL.warn }], 1000000);
  $('d-read').textContent = rate(d.disk.read);
  $('d-write').textContent = rate(d.disk.write);

  // Processes
  procList('p-cpu', d.procs.cpu, 'cpu');
  procList('p-mem', d.procs.mem, 'mem');

  // Chips
  pill('th', d.thermal.text, d.thermal.level);
  if (d.battery) {
    $('bat').textContent = d.battery.pct + '%';
    const t = d.battery.mins ? Math.floor(d.battery.mins / 60) + 'h ' + (d.battery.mins % 60) + 'm left' : '';
    $('bat-s').textContent = d.battery.plugged ? 'plugged in' : (t || 'on battery');
  } else {
    $('bat').textContent = 'n/a';
    $('bat-s').textContent = 'no battery';
  }
  if (d.fan !== null) {
    $('fan-chip').style.display = '';
    $('fan').textContent = d.fan + ' RPM';
  }
}
</script>
</body></html>
"""


# ---------------------------------------------------------------------------
# API exposed to the page
# ---------------------------------------------------------------------------
class Api:
    def close(self) -> None:
        stop_event.set()
        if window is not None:
            window.destroy()


window: Optional[webview.Window] = None
stop_event = threading.Event()


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------
def poll_loop() -> None:
    psutil.cpu_percent(percpu=True, interval=None)  # prime the CPU sampler

    cpu_hist: Deque[float] = deque(maxlen=HISTORY)
    down_hist: Deque[float] = deque(maxlen=HISTORY)
    up_hist: Deque[float] = deque(maxlen=HISTORY)
    read_hist: Deque[float] = deque(maxlen=HISTORY)
    write_hist: Deque[float] = deque(maxlen=HISTORY)

    last_net = psutil.net_io_counters()
    last_io = psutil.disk_io_counters()
    last_t = time.monotonic()

    # Slow-changing values, refreshed every N ticks and cached in between.
    cache: Dict[str, Any] = {
        "pressure": "Unknown",
        "compressed": 0,
        "gpu": None,
        "procs": {"cpu": [], "mem": []},
        "battery": None,
        "thermal": {"text": "Unknown", "level": "none"},
        "fan": None,
        "disk": read_disk_usage(),
    }
    tick = 0

    while not stop_event.is_set():
        started = time.monotonic()
        try:
            if tick % 2 == 0:
                cache["gpu"] = read_gpu()
            if tick % 3 == 0:
                cache["procs"] = read_top_processes()
            if tick % 5 == 0:
                cache["pressure"] = read_pressure()
                cache["compressed"] = read_compressed_bytes()
            if tick % 15 == 0:
                cache["battery"] = read_battery()
                cache["thermal"] = read_thermal()
                cache["fan"] = read_fan()
                cache["disk"] = read_disk_usage()

            now = time.monotonic()
            dt = max(0.001, now - last_t)
            last_t = now

            # CPU
            cores = psutil.cpu_percent(percpu=True, interval=None)
            total_cpu = sum(cores) / len(cores) if cores else 0.0
            cpu_hist.append(total_cpu)
            try:
                load = list(psutil.getloadavg())
            except (AttributeError, OSError):
                load = [0.0, 0.0, 0.0]

            # Memory
            vm = psutil.virtual_memory()
            sw = psutil.swap_memory()
            total = float(vm.total)
            used = total - float(vm.available)
            wired = float(getattr(vm, "wired", 0))
            comp = float(cache["compressed"])
            app = max(0.0, used - wired - comp)

            # Network / disk rates
            net = psutil.net_io_counters()
            down = (net.bytes_recv - last_net.bytes_recv) / dt
            up = (net.bytes_sent - last_net.bytes_sent) / dt
            last_net = net
            down_hist.append(down)
            up_hist.append(up)

            io = psutil.disk_io_counters()
            if io is not None and last_io is not None:
                rd = (io.read_bytes - last_io.read_bytes) / dt
                wr = (io.write_bytes - last_io.write_bytes) / dt
                last_io = io
            else:
                rd = wr = 0.0
            read_hist.append(rd)
            write_hist.append(wr)

            disk = dict(cache["disk"])
            disk.update(
                {
                    "read": rd,
                    "write": wr,
                    "read_hist": list(read_hist),
                    "write_hist": list(write_hist),
                }
            )

            data = {
                "chip": CHIP,
                "host": HOST,
                "uptime": fmt_uptime(time.time() - psutil.boot_time()),
                "time": time.strftime("%H:%M:%S"),
                "cpu": {
                    "total": total_cpu,
                    "cores": cores,
                    "groups": GROUPS,
                    "load": load,
                    "hist": list(cpu_hist),
                },
                "mem": {
                    "pct": 100.0 * used / total,
                    "used_gb": used / 1e9,
                    "total_gb": total / 1e9,
                    "wired_gb": wired / 1e9,
                    "compressed_gb": comp / 1e9,
                    "app_gb": app / 1e9,
                    "swap_used_gb": sw.used / 1e9,
                    "pressure": cache["pressure"],
                },
                "gpu": cache["gpu"],
                "disk": disk,
                "net": {
                    "down": down,
                    "up": up,
                    "down_hist": list(down_hist),
                    "up_hist": list(up_hist),
                },
                "procs": cache["procs"],
                "battery": cache["battery"],
                "thermal": cache["thermal"],
                "fan": cache["fan"],
            }

            if window is not None:
                window.evaluate_js(f"update({json.dumps(data)})")
        except Exception as exc:  # noqa: BLE001
            # The window being closed raises here; just stop quietly.
            print(f"[metrics] {type(exc).__name__}: {exc}", flush=True)
            if window is None:
                break

        tick += 1
        elapsed = time.monotonic() - started
        stop_event.wait(max(0.05, TICK_SECONDS - elapsed))


def main() -> None:
    global window
    window = webview.create_window(
        "System Metrics",
        html=PAGE,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,  # drag via the .pywebview-drag-region header instead
        on_top=True,
        resizable=False,
        background_color="#090b10",
        js_api=Api(),
    )

    started = {"done": False}

    def on_loaded() -> None:
        if started["done"]:
            return
        started["done"] = True
        threading.Thread(target=poll_loop, daemon=True).start()

    window.events.loaded += on_loaded
    webview.start(debug=False)
    stop_event.set()


if __name__ == "__main__":
    main()
