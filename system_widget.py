
"""System widget — compact glass panel with Simple and Advanced views.

Simple tab:  CPU, Memory, GPU, Disk, Storage, Network (compact rows + sparkline)
Advanced tab: CPU/Memory/GPU/Storage rings, CPU history, per-core bars,
              memory stack, network + disk I/O graphs, top processes,
              thermal/battery/fan chips

Frameless, translucent, always-on-top, draggable header. Tab switcher at top.
All data comes from psutil or sudo-free commands (sysctl, vm_stat, pmset, ioreg).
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
# Config
# ---------------------------------------------------------------------------
WINDOW_WIDTH = 380
WINDOW_HEIGHT = 450
TICK_SECONDS = 1.0
HISTORY = 60
DATA_VOLUME = "/System/Volumes/Data"
FALLBACK_BG = "#05070d"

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
# Static info
# ---------------------------------------------------------------------------
def core_groups(total_logical: int) -> List[Dict[str, Any]]:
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

# ---------------------------------------------------------------------------
# Readers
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


_GPU_RE = re.compile(r'"Device Utilization %"\s*=\s*(\d+)')


def read_gpu() -> Optional[float]:
    out = run(["ioreg", "-r", "-d", "1", "-w0", "-c", "IOAccelerator"], timeout=2.0)
    vals = _GPU_RE.findall(out)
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
    return {"pct": u.percent, "free_gb": u.free / 1e9, "total_gb": u.total / 1e9}


def read_top_processes(n: int = 4) -> Dict[str, List[Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    for p in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
        info = p.info
        mem = info.get("memory_info")
        if mem is None or not info.get("name"):
            continue
        rows.append({
            "name": info["name"],
            "cpu": float(info.get("cpu_percent") or 0.0),
            "mem_mb": mem.rss / 1e6,
        })
    by_cpu = sorted(rows, key=lambda r: r["cpu"], reverse=True)[:n]
    by_mem = sorted(rows, key=lambda r: r["mem_mb"], reverse=True)[:n]
    return {"cpu": by_cpu, "mem": by_mem}


# ---------------------------------------------------------------------------
# HTML / CSS
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
:root {
  --bg: #070b18;
  --card: rgba(255,255,255,.045);
  --line: rgba(90, 140, 230, .22);
  --line-hi: rgba(120, 180, 255, .5);
  --text: #eaf1ff;
  --dim: #8ea0c4;
  --net: #8ab4ff;
  --ok: #8ab4ff;
  --warn: #c8b6ff;
  --bad:  #f87171;
  --accent: #8ab4ff;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif;
  font-size: 12.5px; font-weight: 400;
  overflow: hidden;
  user-select: none; -webkit-user-select: none;
}
#wrap {
  height: 100vh;
  display: flex; flex-direction: column;
  background: radial-gradient(120% 90% at 20% 0%, rgba(16,26,54,.85) 0%, rgba(7,11,24,.88) 60%);
  border-radius: 18px;
  border: 1px solid rgba(80,130,220,.28);
  box-shadow: 0 0 24px rgba(30,90,200,.18), inset 0 0 0 1px rgba(255,255,255,.02);
  backdrop-filter: blur(14px);
  overflow: hidden;
}

/* Header + tabs */
#head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 16px 6px 16px;
  -webkit-app-region: drag;
  cursor: grab;
}
#head:active { cursor: grabbing; }
#head h1 {
  margin: 0; font-size: 13px; font-weight: 400; letter-spacing: .02em;
  color: var(--text);
}
#close {
  -webkit-app-region: no-drag;
  background: transparent; border: none; color: var(--dim);
  cursor: pointer; font-size: 13px; padding: 2px 4px;
}
#close:hover { color: #fff; }

#tabs {
  display: flex; gap: 6px;
  padding: 4px 16px 10px 16px;
  border-bottom: 1px solid var(--line);
}
.tab {
  -webkit-app-region: no-drag;
  background: transparent; border: 1px solid transparent;
  color: var(--dim); font-family: inherit; font-size: 11.5px; font-weight: 400;
  padding: 4px 12px; border-radius: 999px; cursor: pointer;
  transition: all .15s;
}
.tab:hover { color: var(--text); }
.tab.on {
  color: var(--text);
  background: rgba(138,180,255,.1);
  border-color: rgba(138,180,255,.35);
  box-shadow: 0 0 10px rgba(90,150,255,.15);
}

/* Panels */
.panel { flex: 1; overflow-y: auto; padding: 12px 16px 16px 16px; }
.panel::-webkit-scrollbar { width: 5px; }
.panel::-webkit-scrollbar-thumb { background: #2a3146; border-radius: 3px; }
.panel[hidden] { display: none; }

/* ---- Simple tab ---- */
.metric { margin-bottom: 10px; }
.metric .row {
  display: flex; align-items: baseline; justify-content: space-between;
  margin-bottom: 5px;
}
.metric .label {
  font-size: 12.5px; font-weight: 400; letter-spacing: .01em;
  color: var(--text);
}
.metric .val {
  font-size: 12.5px; font-weight: 400; color: var(--text);
  font-variant-numeric: tabular-nums; text-align: right;
}
.metric .val .detail {
  color: var(--dim); margin-left: 4px; font-size: 11.5px;
}
.bar {
  position: relative; height: 5px; width: 100%;
  background: rgba(255,255,255,.06);
  border-radius: 3px; overflow: hidden;
}
.bar .fill {
  position: absolute; left: 0; top: 0; bottom: 0;
  border-radius: 3px; transition: width .5s ease;
  background: #ffffff;
  box-shadow: 0 0 6px rgba(255, 255, 255, .35);
}
.divider { height: 1px; background: var(--line); margin: 12px 0 10px 0; }

#net .row {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 8px;
}
#net .label { font-size: 12.5px; color: var(--text); }
#net .arrows {
  display: flex; gap: 12px; font-size: 11.5px;
  color: var(--dim); font-variant-numeric: tabular-nums;
}
#net .arrows b { color: var(--text); font-weight: 400; }
#net .arrows .up::before { content: "↑ "; color: var(--net); }
#net .arrows .dn::before { content: "↓ "; color: var(--net); }

/* ---- Advanced tab ---- */
.rings { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 10px; }
.tile {
  background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 12px 8px 10px 8px; text-align: center;
}
.tile .ttl { font-size: 10px; letter-spacing: .12em; color: var(--dim); }
.ring { position: relative; width: 86px; height: 86px; margin: 6px auto 4px auto; }
.ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
.ring .track { fill: none; stroke: rgba(255,255,255,.08); stroke-width: 7; }
.ring .arc {
  fill: none; stroke-width: 7; stroke-linecap: round;
  transition: stroke-dasharray .6s ease, stroke .6s ease;
}
.ring .num {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  font-size: 19px; color: var(--text); font-variant-numeric: tabular-nums;
}
.tile .sub { font-size: 10.5px; color: var(--dim); font-variant-numeric: tabular-nums; }

.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 14px;
  padding: 11px 12px 12px 12px; margin-bottom: 10px;
}
.card h2 {
  margin: 0 0 9px 0; font-size: 10px; letter-spacing: .12em; color: var(--dim);
  display: flex; justify-content: space-between; align-items: center;
}
.card h2 .r { letter-spacing: 0; color: var(--text); font-variant-numeric: tabular-nums; }

.crow { display: flex; align-items: flex-end; gap: 8px; margin-bottom: 6px; }
.crow:last-child { margin-bottom: 0; }
.crow .gl { width: 12px; font-size: 10px; color: var(--dim); padding-bottom: 1px; }
.bars { display: flex; gap: 4px; flex: 1; }
.bar2 { flex: 1; height: 38px; background: rgba(255,255,255,.06); border-radius: 4px; position: relative; overflow: hidden; }
.bar2 .fill { position: absolute; left: 0; right: 0; bottom: 0; height: 3%; border-radius: 4px; transition: height .5s ease, background .5s ease; }

.stack { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: rgba(255,255,255,.07); margin-bottom: 8px; }
.stack div { height: 100%; transition: width .6s ease; }
.legend { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 10px; font-size: 10.5px; color: var(--dim); }
.legend i { display: inline-block; width: 7px; height: 7px; border-radius: 2px; margin-right: 5px; }
.legend b { color: var(--text); font-variant-numeric: tabular-nums; }

.pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10px; }
.pill.ok   { background: rgba(138,180,255,.15); color: var(--ok); }
.pill.warn { background: rgba(200,182,255,.15); color: var(--warn); }
.pill.bad  { background: rgba(248,113,113,.18); color: var(--bad); }
.pill.none { background: rgba(255,255,255,.08); color: var(--dim); }

svg.spark { width: 100%; height: 46px; display: block; }
.netrow { display: flex; justify-content: space-between; margin-top: 6px; font-size: 11px; font-variant-numeric: tabular-nums; }
.netrow span { color: var(--dim); } .netrow b { color: var(--text); }

.two { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.two h3 { margin: 0 0 6px 0; font-size: 9.5px; letter-spacing: .1em; color: var(--dim); }
.prow { margin-bottom: 7px; }
.prow .l { display: flex; justify-content: space-between; gap: 6px; font-size: 11px; }
.prow .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 92px; }
.prow .v { color: var(--dim); font-variant-numeric: tabular-nums; }
.prow .m { height: 3px; border-radius: 2px; background: rgba(255,255,255,.07); margin-top: 3px; overflow: hidden; }
.prow .m div { height: 100%; border-radius: 2px; background: var(--accent); transition: width .5s ease; }

.chips { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.chip { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 9px 11px; }
.chip .k { font-size: 9.5px; letter-spacing: .1em; color: var(--dim); margin-bottom: 4px; }
.chip .v { font-size: 13px; font-variant-numeric: tabular-nums; }
.chip .s { font-size: 10px; color: var(--dim); margin-top: 1px; }
</style></head>
<body>
<div id="wrap">
  <div id="head">
    <h1>System</h1>
    <button id="close" onclick="pywebview.api.close()" title="Close">✕</button>
  </div>

  <div id="tabs">
    <button class="tab on" data-tab="simple" onclick="showTab('simple')">Simple</button>
    <button class="tab" data-tab="advanced" onclick="showTab('advanced')">Advanced</button>
    <button class="tab" data-tab="about" onclick="showTab('about')">About</button>
  </div>

  <!-- ------------------------------- SIMPLE ------------------------------- -->
  <div class="panel" id="panel-simple">
    <div class="metric">
      <div class="row">
        <span class="label">CPU</span>
        <span class="val" id="v-cpu">—<span class="detail"></span></span>
      </div>
      <div class="bar"><div class="fill" id="f-cpu" style="width:0%"></div></div>
    </div>
    <div class="metric">
      <div class="row">
        <span class="label">Memory</span>
        <span class="val" id="v-mem">—<span class="detail"></span></span>
      </div>
      <div class="bar"><div class="fill" id="f-mem" style="width:0%"></div></div>
    </div>
    <div class="metric">
      <div class="row">
        <span class="label">GPU</span>
        <span class="val" id="v-gpu">—<span class="detail"></span></span>
      </div>
      <div class="bar"><div class="fill" id="f-gpu" style="width:0%"></div></div>
    </div>
    <div class="metric">
      <div class="row">
        <span class="label">Disk</span>
        <span class="val" id="v-dsk">—<span class="detail"></span></span>
      </div>
      <div class="bar"><div class="fill" id="f-dsk" style="width:0%"></div></div>
    </div>
    <div class="metric">
      <div class="row">
        <span class="label">Storage</span>
        <span class="val" id="v-sto">—<span class="detail"></span></span>
      </div>
      <div class="bar"><div class="fill" id="f-sto" style="width:0%"></div></div>
    </div>

    <div class="divider"></div>

    <div id="net">
      <div class="row">
        <span class="label">Network</span>
        <div class="arrows">
          <span class="up" id="v-up">0 B/s</span>
          <span class="dn" id="v-down">0 B/s</span>
        </div>
      </div>
      <svg id="spark-simple" class="spark" viewBox="0 0 100 30" preserveAspectRatio="none"></svg>
    </div>
  </div>

  <!-- ----------------------------- ADVANCED ------------------------------- -->
  <div class="panel" id="panel-advanced" hidden>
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
        <div id="s-wired" style="background:#8ab4ff"></div>
        <div id="s-comp"  style="background:#c8b6ff"></div>
        <div id="s-app"   style="background:#5b9dff"></div>
      </div>
      <div class="legend">
        <div><i style="background:#8ab4ff"></i>Wired <b id="l-wired">–</b></div>
        <div><i style="background:#c8b6ff"></i>Compressed <b id="l-comp">–</b></div>
        <div><i style="background:#5b9dff"></i>Apps &amp; cache <b id="l-app">–</b></div>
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

  <!-- ------------------------------- ABOUT -------------------------------- -->
  <div class="panel" id="panel-about" hidden>
    <div class="card">
      <h2>SYSTEM INFO</h2>
      <div style="font-size:11.5px; line-height:1.7;">
        <div><span style="color:var(--dim)">Chip </span><span id="a-chip">–</span></div>
        <div><span style="color:var(--dim)">Host </span><span id="a-host">–</span></div>
        <div><span style="color:var(--dim)">Logical CPUs </span><span id="a-cores">–</span></div>
        <div><span style="color:var(--dim)">Uptime </span><span id="a-uptime">–</span></div>
      </div>
    </div>
  </div>
</div>

<script>
const COL = { ok: '#8ab4ff', warn: '#c8b6ff', bad: '#f87171', accent: '#8ab4ff' };
const CIRC = 2 * Math.PI * 32;
const $ = (id) => document.getElementById(id);
const pick = (p, w, b) => (p < w ? COL.ok : p < b ? COL.warn : COL.bad);

function showTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('on', t.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.hidden = (p.id !== 'panel-' + name));
}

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
    return '<path d="' + area + '" fill="' + s.color + '" fill-opacity=".18"/>' +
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

function setVal(id, pct, detail) {
  const el = $(id);
  const d = el.querySelector('.detail');
  el.firstChild.nodeValue = pct.toFixed(0) + '%';
  if (d) d.textContent = detail ? '· ' + detail : '';
}
function setBar(id, pct) {
  $(id).style.width = Math.max(0, Math.min(100, pct)).toFixed(1) + '%';
}

// ------------------- Simple tab ---------------------------------------------
function updateSimple(d) {
  setVal('v-cpu', d.cpu.total, '');
  setBar('f-cpu', d.cpu.total);
  setVal('v-mem', d.mem.pct, gb(d.mem.used_gb) + ' / ' + d.mem.total_gb.toFixed(0) + ' GB');
  setBar('f-mem', d.mem.pct);
  if (d.gpu === null) {
    setVal('v-gpu', 0, 'n/a');
    setBar('f-gpu', 0);
  } else {
    setVal('v-gpu', d.gpu, '');
    setBar('f-gpu', d.gpu);
  }
  const diskPct = Math.min(100, (d.disk.read + d.disk.write) / 5.0);
  setVal('v-dsk', diskPct, rate(d.disk.read + d.disk.write));
  setBar('f-dsk', diskPct);
  setVal('v-sto', d.disk.pct, d.disk.free_gb.toFixed(0) + ' GB free');
  setBar('f-sto', d.disk.pct);

  $('v-up').textContent = rate(d.net.up);
  $('v-down').textContent = rate(d.net.down);
  spark('spark-simple', [{ data: d.net.down_hist, color: COL.accent }], 100000);
}

// ------------------- Advanced tab -------------------------------------------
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
      b.className = 'bar2';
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

function updateAdvanced(d) {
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

  spark('sp-cpu', [{ data: d.cpu.hist, color: COL.accent }], 100);
  $('cpu-now').textContent = d.cpu.total.toFixed(0) + '% now · ' + d.cpu.hist.length + 's';
  const key = JSON.stringify(d.cpu.groups);
  if (key !== coreKey) { coreKey = key; buildCores(d.cpu.groups); }
  const fills = document.querySelectorAll('#cores .fill');
  d.cpu.cores.forEach((p, i) => {
    const f = fills[i];
    if (f) { f.style.height = Math.max(3, p) + '%'; f.style.background = pick(p, 45, 75); }
  });
  $('load').textContent = 'load ' + d.cpu.load.map(x => x.toFixed(2)).join('  ');

  const total = d.mem.total_gb;
  $('s-wired').style.width = (100 * d.mem.wired_gb / total) + '%';
  $('s-comp').style.width = (100 * d.mem.compressed_gb / total) + '%';
  $('s-app').style.width = (100 * d.mem.app_gb / total) + '%';
  $('l-wired').textContent = gb(d.mem.wired_gb) + ' GB';
  $('l-comp').textContent = gb(d.mem.compressed_gb) + ' GB';
  $('l-app').textContent = gb(d.mem.app_gb) + ' GB';
  $('l-swap').textContent = d.mem.swap_used_gb.toFixed(2) + ' GB';
  const pl = d.mem.pressure;
  pill('pressure', pl + ' pressure',
       pl === 'Normal' ? 'ok' : pl === 'Warning' ? 'warn' : pl === 'Critical' ? 'bad' : 'none');

  spark('sp-net', [
    { data: d.net.down_hist, color: COL.ok },
    { data: d.net.up_hist, color: COL.warn }], 100000);
  $('n-down').textContent = rate(d.net.down);
  $('n-up').textContent = rate(d.net.up);
  spark('sp-disk', [
    { data: d.disk.read_hist, color: '#5b9dff' },
    { data: d.disk.write_hist, color: COL.warn }], 1000000);
  $('d-read').textContent = rate(d.disk.read);
  $('d-write').textContent = rate(d.disk.write);

  procList('p-cpu', d.procs.cpu, 'cpu');
  procList('p-mem', d.procs.mem, 'mem');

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

// ------------------- About tab ----------------------------------------------
function updateAbout(d) {
  $('a-chip').textContent = d.chip;
  $('a-host').textContent = d.host;
  $('a-cores').textContent = d.cpu.cores.length;
  $('a-uptime').textContent = d.uptime;
  $('a-ismc').textContent = d.fan !== null ? 'yes' : 'no';
}

// ------------------- dispatcher --------------------------------------------
function update(d) {
  updateSimple(d);
  updateAdvanced(d);
  updateAbout(d);
}
</script>
</body></html>
"""


# ---------------------------------------------------------------------------
# API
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
    psutil.cpu_percent(percpu=True, interval=None)

    cpu_hist: Deque[float] = deque(maxlen=HISTORY)
    down_hist: Deque[float] = deque(maxlen=HISTORY)
    up_hist: Deque[float] = deque(maxlen=HISTORY)
    read_hist: Deque[float] = deque(maxlen=HISTORY)
    write_hist: Deque[float] = deque(maxlen=HISTORY)

    last_net = psutil.net_io_counters()
    last_io = psutil.disk_io_counters()
    last_t = time.monotonic()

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

            cores = psutil.cpu_percent(percpu=True, interval=None)
            total_cpu = sum(cores) / len(cores) if cores else 0.0
            cpu_hist.append(total_cpu)
            try:
                load = list(psutil.getloadavg())
            except (AttributeError, OSError):
                load = [0.0, 0.0, 0.0]

            vm = psutil.virtual_memory()
            sw = psutil.swap_memory()
            total = float(vm.total)
            used = total - float(vm.available)
            wired = float(getattr(vm, "wired", 0))
            comp = float(cache["compressed"])
            app = max(0.0, used - wired - comp)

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
            disk.update({
                "read": rd, "write": wr,
                "read_hist": list(read_hist),
                "write_hist": list(write_hist),
            })

            data = {
                "chip": CHIP,
                "host": HOST,
                "uptime": fmt_uptime(time.time() - psutil.boot_time()),
                "time": time.strftime("%H:%M:%S"),
                "cpu": {
                    "total": total_cpu, "cores": cores,
                    "groups": GROUPS, "load": load, "hist": list(cpu_hist),
                },
                "mem": {
                    "pct": 100.0 * used / total,
                    "used_gb": used / 1e9, "total_gb": total / 1e9,
                    "wired_gb": wired / 1e9, "compressed_gb": comp / 1e9,
                    "app_gb": app / 1e9,
                    "swap_used_gb": sw.used / 1e9,
                    "pressure": cache["pressure"],
                },
                "gpu": cache["gpu"],
                "disk": disk,
                "net": {
                    "down": down, "up": up,
                    "down_hist": list(down_hist), "up_hist": list(up_hist),
                },
                "procs": cache["procs"],
                "battery": cache["battery"],
                "thermal": cache["thermal"],
                "fan": cache["fan"],
            }
            if window is not None:
                window.evaluate_js(f"update({json.dumps(data)})")
        except Exception as exc:  # noqa: BLE001
            print(f"[metrics] {type(exc).__name__}: {exc}", flush=True)
            if window is None:
                break

        tick += 1
        elapsed = time.monotonic() - started
        stop_event.wait(max(0.05, TICK_SECONDS - elapsed))


def main() -> None:
    global window
    window = webview.create_window(
        "System",
        html=PAGE,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,
        on_top=True,
        transparent=True,
        resizable=True,
        background_color=FALLBACK_BG,
        js_api=Api(),
    )

    started = {"done": False}

    def on_loaded() -> None:
        if started["done"]:
            return
        started["done"] = True
        threading.Thread(target=poll_loop, daemon=True).start()

    window.events.loaded += on_loaded
    window.events.closed += lambda: stop_event.set()

    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
