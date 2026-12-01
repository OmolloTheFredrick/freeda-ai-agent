"""Mac system diagnostics: one collector for the panel and the model.

The System panel in ``freeda.py`` and the ``system_diagnostics`` tool both read
through here, so there is a single source of truth for CPU, memory, disk,
network, GPU, thermal, battery, fan and top-process figures. Before this module
the readers existed three times: privately in ``freeda.py`` and twice more in the
standalone ``system_widget.py`` / ``metrics_widget.py`` (see
``docs/REPOCLEANUP.md``).

Everything is best-effort: a missing tool or an unsupported host yields ``None``
or an ``"Unknown"`` string rather than an error, exactly as the panel already
degraded. Sources are :mod:`psutil` plus a few sudo-free shell commands
(``sysctl``, ``vm_stat``, ``ioreg``, ``pmset``, and the optional ``iSMC``).

The readers are shared unconditionally; only the tool is gated behind
``FREEDA_SYSTEM_TOOL`` (default off), so the panel is unaffected by the flag.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Sequence

import psutil

#: The writable data volume on macOS. The system volume is mounted read-only at
#: ``/``, so a plain ``/`` would under-report free space.
DATA_VOLUME = "/System/Volumes/Data"

#: Flag that registers the model-facing tool. Default off; see ``enabled``.
ENV_FLAG = "FREEDA_SYSTEM_TOOL"
_TRUE = {"1", "true", "yes", "on"}

#: How many top processes per ranking ``snapshot`` returns by default.
DEFAULT_TOP_PROCESSES = 5

#: The metric blocks a caller may request, in report order.
SECTIONS: tuple[str, ...] = (
    "cpu", "memory", "disk", "network", "gpu", "thermal", "battery",
    "fan", "processes",
)

#: How long ``snapshot`` samples net/disk counters to turn them into rates.
SAMPLE_SECONDS = 0.3


def enabled() -> bool:
    """True when the system tool is on (``FREEDA_SYSTEM_TOOL``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


# ---------------------------------------------------------------------------
# Shell helpers
# ---------------------------------------------------------------------------
def run(cmd: List[str], timeout: float = 3.0) -> str:
    """Run ``cmd`` and return stdout, or "" on any failure. Never raises."""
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


def _core_groups(total_logical: int) -> List[Dict[str, Any]]:
    """Split the logical cores into P/E groups when the CPU reports them."""
    try:
        p = int(sysctl("hw.perflevel0.logicalcpu"))
        e = int(sysctl("hw.perflevel1.logicalcpu"))
        if p + e == total_logical and p > 0 and e > 0:
            return [{"label": "E", "n": e}, {"label": "P", "n": p}]
    except ValueError:
        pass
    return [{"label": "CPU", "n": total_logical}]


# These are resolved once at import, as the panel already did: the chip string,
# host name and core split do not change while the process runs.
CHIP = sysctl("machdep.cpu.brand_string") or platform.processor() or "Mac"
HOST = platform.node().split(".")[0]
LOGICAL = psutil.cpu_count(logical=True) or 1
GROUPS = _core_groups(LOGICAL)
HAS_ISMC = shutil.which("iSMC") is not None

_PRESSURE_LABELS = {"1": "Normal", "2": "Warning", "4": "Critical"}
_GPU_RE = re.compile(r'"Device Utilization %"\s*=\s*(\d+)')


# ---------------------------------------------------------------------------
# Metric readers
# ---------------------------------------------------------------------------
def read_pressure() -> str:
    """Memory pressure from ``kern.memorystatus_vm_pressure_level``."""
    return _PRESSURE_LABELS.get(sysctl("kern.memorystatus_vm_pressure_level"), "Unknown")


def read_compressed_bytes() -> int:
    """Bytes held by the memory compressor, from ``vm_stat``."""
    out = run(["vm_stat"])
    size_m = re.search(r"page size of (\d+) bytes", out)
    comp_m = re.search(r"Pages occupied by compressor:\s+(\d+)", out)
    if not size_m or not comp_m:
        return 0
    return int(size_m.group(1)) * int(comp_m.group(1))


def read_gpu() -> Optional[float]:
    """Peak GPU utilisation percent, or None when the host does not report it."""
    out = run(["ioreg", "-r", "-d", "1", "-w0", "-c", "IOAccelerator"], timeout=2.0)
    vals = _GPU_RE.findall(out)
    return float(max(int(v) for v in vals)) if vals else None


def read_thermal() -> Dict[str, str]:
    """Thermal state: a nominal/unknown chip state or an active throttle."""
    out = run(["pmset", "-g", "therm"])
    m = re.search(r"CPU_Scheduler_Limit\s*=\s*(\d+)", out)
    if m and int(m.group(1)) < 100:
        return {"text": f"Throttled ({m.group(1)}%)", "level": "bad"}
    if "No thermal warning level" in out or m:
        return {"text": "Nominal", "level": "ok"}
    return {"text": "Unknown", "level": "none"}


def read_battery() -> Optional[Dict[str, Any]]:
    """Battery percent, plug state and minutes left, or None on a desktop."""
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
    """Fan RPM from ``iSMC`` when it is installed, else None."""
    if not HAS_ISMC:
        return None
    out = run(["iSMC", "fan"], timeout=2.5)
    m = re.search(r"(\d{3,5})\s*(?:RPM|rpm)", out)
    return int(m.group(1)) if m else None


def read_disk_usage() -> Dict[str, float]:
    """Disk fill on the data volume: percent, free GB, total GB."""
    try:
        u = psutil.disk_usage(DATA_VOLUME)
    except OSError:
        u = psutil.disk_usage("/")
    return {"pct": u.percent, "free_gb": u.free / 1e9, "total_gb": u.total / 1e9}


def read_top_processes(n: int = DEFAULT_TOP_PROCESSES) -> Dict[str, List[Dict[str, Any]]]:
    """The ``n`` busiest processes by CPU and by resident memory."""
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
# One-shot snapshot (the tool reads this; the panel keeps its 1 s loop)
# ---------------------------------------------------------------------------
def _round(value: float, digits: int = 1) -> float:
    return round(float(value), digits)


def snapshot(
    sections: Optional[Sequence[str]] = None,
    top_processes: int = DEFAULT_TOP_PROCESSES,
) -> Dict[str, Any]:
    """A one-shot, JSON-friendly snapshot of the machine's current figures.

    ``sections`` names the blocks to include (see :data:`SECTIONS`); ``None``
    means all of them. ``top_processes`` caps each process ranking. The result
    carries the same metrics the System panel renders, minus the rolling
    histories — a tool call cannot wait for 60 one-second samples, so CPU and the
    network/disk rates are measured over :data:`SAMPLE_SECONDS`.

    Raises ``ValueError`` for an unknown section name.
    """
    want = set(SECTIONS) if sections is None else {
        str(s).strip().lower() for s in sections if str(s).strip()
    }
    unknown = want - set(SECTIONS)
    if unknown:
        raise ValueError(f"unknown sections: {', '.join(sorted(unknown))}")

    data: Dict[str, Any] = {
        "chip": CHIP,
        "host": HOST,
        "logical_cpus": LOGICAL,
        "uptime": fmt_uptime(time.time() - psutil.boot_time()),
    }

    sampled = bool(want & {"cpu", "network", "disk"})
    cores: List[float] = []
    dt = 0.0
    net0 = net1 = io0 = io1 = None
    if sampled:
        net0 = psutil.net_io_counters()
        io0 = psutil.disk_io_counters()
        psutil.cpu_percent(percpu=True, interval=None)  # prime the first read
        t0 = time.monotonic()
        time.sleep(SAMPLE_SECONDS)
        cores = psutil.cpu_percent(percpu=True, interval=None)
        dt = max(0.001, time.monotonic() - t0)
        net1 = psutil.net_io_counters()
        io1 = psutil.disk_io_counters()

    if "cpu" in want:
        total = sum(cores) / len(cores) if cores else 0.0
        try:
            load = [round(x, 2) for x in psutil.getloadavg()]
        except (AttributeError, OSError):
            load = [0.0, 0.0, 0.0]
        data["cpu"] = {
            "total_pct": _round(total),
            "per_core_pct": [_round(c) for c in cores],
            "load_avg": load,
            "groups": GROUPS,
        }

    if "memory" in want:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        total_b = float(vm.total)
        used = total_b - float(vm.available)
        wired = float(getattr(vm, "wired", 0))
        comp = float(read_compressed_bytes())
        app = max(0.0, used - wired - comp)
        data["memory"] = {
            "pct": _round(100.0 * used / total_b if total_b else 0.0),
            "used_gb": _round(used / 1e9, 2),
            "total_gb": _round(total_b / 1e9, 2),
            "wired_gb": _round(wired / 1e9, 2),
            "compressed_gb": _round(comp / 1e9, 2),
            "app_gb": _round(app / 1e9, 2),
            "swap_used_gb": _round(sw.used / 1e9, 2),
            "pressure": read_pressure(),
        }

    if "disk" in want:
        usage = read_disk_usage()
        disk = {
            "pct": _round(usage["pct"]),
            "free_gb": _round(usage["free_gb"], 2),
            "total_gb": _round(usage["total_gb"], 2),
        }
        if io0 is not None and io1 is not None:
            disk["read_bps"] = _round((io1.read_bytes - io0.read_bytes) / dt, 0)
            disk["write_bps"] = _round((io1.write_bytes - io0.write_bytes) / dt, 0)
        data["disk"] = disk

    if "network" in want and net0 is not None and net1 is not None:
        data["network"] = {
            "down_bps": _round((net1.bytes_recv - net0.bytes_recv) / dt, 0),
            "up_bps": _round((net1.bytes_sent - net0.bytes_sent) / dt, 0),
        }

    if "gpu" in want:
        gpu = read_gpu()
        data["gpu"] = None if gpu is None else _round(gpu)

    if "thermal" in want:
        data["thermal"] = read_thermal()

    if "battery" in want:
        data["battery"] = read_battery()

    if "fan" in want:
        data["fan"] = read_fan()

    if "processes" in want:
        procs = read_top_processes(top_processes)
        for rows in procs.values():
            for row in rows:
                row["cpu"] = _round(row["cpu"])
                row["mem_mb"] = _round(row["mem_mb"])
        data["processes"] = procs

    return data
