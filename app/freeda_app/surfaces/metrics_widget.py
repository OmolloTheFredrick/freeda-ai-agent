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
from freeda_app.paths import assets_dir, repo_root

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
PAGE = (assets_dir() / "metrics_widget.html").read_text(encoding="utf-8")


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
