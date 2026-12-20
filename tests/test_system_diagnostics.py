"""The ``system_diagnostics`` tool and the shared collector behind it.

The tool is a thin read-only adapter over :mod:`freeda_core.sysinfo`, the same
collector the desktop System panel renders (`freeda.py` aliases the readers).
It ships behind ``FREEDA_SYSTEM_TOOL`` (default off), so the flag-off toolset is
unchanged. Every shell call is scripted here — no live ``sysctl``/``ioreg``.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from freeda_app.cli import agent
from freeda_app.runtime import context
import freeda_core.sysinfo as sysinfo
from freeda_core import policy
from freeda_app.tools.system_tools import SystemDiagnosticsTool


def _text(result) -> str:
    return result.content[0]["text"]


# ---------------------------------------------------------------------------
# Flag gating: the flag-off path is unchanged
# ---------------------------------------------------------------------------
def test_flag_off_offers_no_system_tool(monkeypatch):
    monkeypatch.delenv("FREEDA_SYSTEM_TOOL", raising=False)
    assert sysinfo.enabled() is False
    for mode in ("chat", "plan", "work", "voice"):
        names = {t.name for t in agent.select_tools({}, {}, mode=mode)[0]}
        assert "system_diagnostics" not in names


def test_flag_on_registers_the_system_tool(monkeypatch):
    monkeypatch.setenv("FREEDA_SYSTEM_TOOL", "1")
    assert sysinfo.enabled() is True
    for mode in ("chat", "plan", "work", "voice"):
        names = {t.name for t in agent.select_tools({}, {}, mode=mode)[0]}
        assert "system_diagnostics" in names, mode


def test_mode_allowlists_carry_the_tool():
    # chat and plan are explicit allowlists; work/terminal are "*" (all tools).
    assert "system_diagnostics" in context.combined_tools({"chat"})
    assert "system_diagnostics" in context.combined_tools({"plan"})
    assert context.combined_tools({"work"}) is None


def test_it_is_read_only_so_it_needs_no_approval():
    assert policy.is_side_effect("system_diagnostics") is False


# ---------------------------------------------------------------------------
# The panel and the model read the same collector
# ---------------------------------------------------------------------------
def test_panel_reads_the_shared_collector():
    from freeda_app.surfaces import freeda

    assert freeda._read_disk_usage is sysinfo.read_disk_usage
    assert freeda._read_gpu is sysinfo.read_gpu
    assert freeda._read_pressure is sysinfo.read_pressure
    assert freeda.CHIP == sysinfo.CHIP
    assert freeda.GROUPS == sysinfo.GROUPS


def test_panel_top_processes_keeps_its_four_rows(monkeypatch):
    from freeda_app.surfaces import freeda

    seen = {}

    def fake(n=4):
        seen["n"] = n
        return {"cpu": [], "mem": []}

    monkeypatch.setattr(sysinfo, "read_top_processes", fake)
    freeda._read_top_processes()
    assert seen["n"] == 4


# ---------------------------------------------------------------------------
# Scripted host: deterministic psutil + shell fakes
# ---------------------------------------------------------------------------
class _VM:
    total = 16_000_000_000
    available = 8_000_000_000
    wired = 2_000_000_000


class _Swap:
    used = 1_000_000_000


class _Disk:
    percent = 55.0
    free = 100_000_000_000
    total = 500_000_000_000


class _IO:
    def __init__(self, r, w):
        self.read_bytes = r
        self.write_bytes = w


class _Net:
    def __init__(self, recv, sent):
        self.bytes_recv = recv
        self.bytes_sent = sent


class _Mem:
    def __init__(self, rss):
        self.rss = rss


class _Proc:
    def __init__(self, name, cpu, rss):
        self.info = {"name": name, "cpu_percent": cpu, "memory_info": _Mem(rss)}


def _seq(values):
    it = iter(values)
    return lambda *a, **k: next(it)


@pytest.fixture
def fake_host(monkeypatch):
    monkeypatch.setattr(sysinfo, "SAMPLE_SECONDS", 0.0)
    monkeypatch.setattr(sysinfo, "CHIP", "Mac-test")
    monkeypatch.setattr(sysinfo, "HOST", "test-host")
    monkeypatch.setattr(sysinfo, "LOGICAL", 8)
    monkeypatch.setattr(sysinfo, "GROUPS", [{"label": "E", "n": 4}, {"label": "P", "n": 4}])
    monkeypatch.setattr(sysinfo, "HAS_ISMC", False)
    monkeypatch.setattr(sysinfo.psutil, "boot_time", lambda: time.time() - 90061)
    monkeypatch.setattr(sysinfo.psutil, "getloadavg", lambda: (1.0, 2.0, 3.0))
    monkeypatch.setattr(sysinfo.psutil, "virtual_memory", lambda: _VM())
    monkeypatch.setattr(sysinfo.psutil, "swap_memory", lambda: _Swap())
    monkeypatch.setattr(sysinfo.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(sysinfo.psutil, "disk_usage", lambda path: _Disk())
    monkeypatch.setattr(sysinfo.psutil, "process_iter", lambda attrs: iter([
        _Proc("python", 12.5, 300e6), _Proc("Safari", 3.0, 900e6),
    ]))
    monkeypatch.setattr(sysinfo.psutil, "cpu_percent",
                        _seq([[10.0] * 8, [20.0] * 8]))
    monkeypatch.setattr(sysinfo.psutil, "net_io_counters",
                        _seq([_Net(1000, 500), _Net(4000, 2500)]))
    monkeypatch.setattr(sysinfo.psutil, "disk_io_counters",
                        _seq([_IO(100, 50), _IO(1000, 500)]))
    # No shell tool answers: the readers must degrade, not raise.
    monkeypatch.setattr(sysinfo, "run", lambda cmd, timeout=3.0: "")
    return sysinfo


def test_snapshot_full_shape(fake_host):
    data = fake_host.snapshot(top_processes=2)

    assert data["chip"] == "Mac-test" and data["host"] == "test-host"
    assert data["logical_cpus"] == 8
    assert data["uptime"] == "1d 1h"
    assert data["cpu"]["total_pct"] == 20.0
    assert data["cpu"]["per_core_pct"] == [20.0] * 8
    assert data["cpu"]["load_avg"] == [1.0, 2.0, 3.0]
    assert data["cpu"]["groups"] == [{"label": "E", "n": 4}, {"label": "P", "n": 4}]
    assert data["memory"]["pct"] == 50.0
    assert data["memory"]["total_gb"] == 16.0
    assert data["memory"]["wired_gb"] == 2.0
    assert data["memory"]["compressed_gb"] == 0.0
    assert data["memory"]["app_gb"] == 6.0
    assert data["memory"]["pressure"] == "Unknown"
    assert data["disk"]["pct"] == 55.0
    # rates depend on the measured sample window; assert the ordering, not the
    # exact value, so a slow host cannot make the test flake.
    assert data["disk"]["read_bps"] > data["disk"]["write_bps"] > 0
    assert data["network"]["down_bps"] > data["network"]["up_bps"] > 0
    # Degraded rows are present and honest, never a crash.
    assert data["gpu"] is None
    assert data["thermal"] == {"text": "Unknown", "level": "none"}
    assert data["battery"] is None
    assert data["fan"] is None
    assert [p["name"] for p in data["processes"]["cpu"]] == ["python", "Safari"]
    assert [p["name"] for p in data["processes"]["mem"]] == ["Safari", "python"]


def test_snapshot_sections_narrow_the_result(fake_host):
    data = fake_host.snapshot(sections=["memory", "battery"])
    assert "memory" in data and "battery" in data
    assert "cpu" not in data and "disk" not in data and "processes" not in data
    # identity is always present
    assert data["chip"] == "Mac-test"


def test_snapshot_unknown_section_is_an_error(fake_host):
    with pytest.raises(ValueError, match="unknown sections"):
        fake_host.snapshot(sections=["nope"])


def test_readers_degrade_without_tools(fake_host):
    assert fake_host.read_pressure() == "Unknown"
    assert fake_host.read_compressed_bytes() == 0
    assert fake_host.read_gpu() is None
    assert fake_host.read_thermal() == {"text": "Unknown", "level": "none"}
    assert fake_host.read_battery() is None
    assert fake_host.read_fan() is None


def test_readers_parse_tool_output(monkeypatch):
    out = {
        "vm_stat": "page size of 16384 bytes\nPages occupied by compressor: 100",
        "ioreg": '"Device Utilization %" = 42',
        "pmset": "CPU_Scheduler_Limit  = 80",
        "iSMC": "Fan 1: 1800 RPM",
    }

    def fake_run(cmd, timeout=3.0):
        return out.get(cmd[0], "")

    monkeypatch.setattr(sysinfo, "run", fake_run)
    monkeypatch.setattr(sysinfo, "sysctl", lambda name: "2")
    monkeypatch.setattr(sysinfo, "HAS_ISMC", True)

    assert sysinfo.read_compressed_bytes() == 16384 * 100
    assert sysinfo.read_gpu() == 42.0
    assert sysinfo.read_thermal() == {"text": "Throttled (80%)", "level": "bad"}
    assert sysinfo.read_fan() == 1800
    assert sysinfo.read_pressure() == "Warning"


# ---------------------------------------------------------------------------
# The tool surface
# ---------------------------------------------------------------------------
def test_tool_returns_json_and_honours_sections(fake_host):
    out = asyncio.run(SystemDiagnosticsTool().execute(
        "id", {"sections": ["memory"], "top_processes": 1}))
    payload = json.loads(_text(out))
    assert payload["memory"]["pct"] == 50.0
    assert "cpu" not in payload


def test_tool_rejects_a_non_list_sections(fake_host):
    out = asyncio.run(SystemDiagnosticsTool().execute("id", {"sections": "cpu"}))
    assert out.is_error and "sections must be a list" in _text(out)


def test_tool_rejects_a_bad_section(fake_host):
    out = asyncio.run(SystemDiagnosticsTool().execute("id", {"sections": ["wat"]}))
    assert out.is_error and "unknown sections" in _text(out)


def test_tool_rejects_a_non_numeric_count(fake_host):
    out = asyncio.run(SystemDiagnosticsTool().execute("id", {"top_processes": "many"}))
    assert out.is_error and "whole number" in _text(out)


def test_tool_clamps_the_process_count(fake_host):
    out = asyncio.run(SystemDiagnosticsTool().execute("id", {"top_processes": 999}))
    payload = json.loads(_text(out))
    assert len(payload["processes"]["cpu"]) <= 2  # only two fake processes exist
