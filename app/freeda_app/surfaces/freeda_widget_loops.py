"""Freeda's widget polling loops and the close/workspace window control family.

Extracted from ``freeda``. State stays in the facade; every access goes
through ``_facade()`` — reads and writes alike — so monkeypatching keeps working."""
from __future__ import annotations

import json
from collections import deque
import subprocess
import threading
import time
import traceback
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.freeda") or sys.modules.get("freeda")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.freeda", fromlist=["x"])


def _close_all() -> None:
    _facade().workspace_destroying = True
    _facade().stop_event.set()
    _facade().weather_refresh_event.set()
    _facade().jira_refresh_event.set()
    _facade().news_refresh_event.set()
    for w in (_facade().mini_window, _facade().mini_surface_window, _facade().mini_panel_window, _facade().orb_window, _facade().recent_window,
              _facade().news_window, _facade().jira_window, _facade().sys_window, _facade().bar_window, _facade().workspace_window):
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass


def _close_all_soon() -> None:
    """Close every window just after the current ``js_api`` call returns.

    A pywebview ``js_api`` call runs on a worker thread and returns its result
    with ``evaluate_js``, which queues the JS callback on the main loop and then
    blocks on a semaphore until the main thread runs it (``webview.util
    .js_bridge_call`` -> ``cocoa.evaluate_js``). If the handler destroys the
    window first, ``windowWillClose_`` stops the run loop, the completion never
    runs and the (non-daemon) worker blocks forever -- the process hangs with
    the window already gone. That is the large orb's close button. Destroying
    synchronously or from an immediate thread both lose that race (verified with
    an off-screen pywebview probe); a short timer lets the ``js_api`` return and
    the completion fire first. ``Window.destroy`` already marshals the native
    close to the main thread, so tearing down from the timer thread is safe.
    """
    _facade().threading.Timer(0.3, _facade()._close_all).start()


def _toggle_workspace() -> None:
    """Raise or lower the Freeda Workspace overlay (bar grid button / hotkey)."""
    win = _facade().workspace_window
    if win is None:
        return
    try:
        if _facade().workspace_open:
            win.hide()
            _facade().workspace_open = False
        else:
            win.show()
            _facade().mini_orb.raise_window(win)
            _facade().workspace_open = True
    except Exception:  # noqa: BLE001
        pass


def _present_workspace() -> None:
    """Show and raise the workspace so an approval card is actually visible.

    Approval requests can originate from the orb or a background tool, so the
    window must come forward before the card is rendered -- a prompt nobody can
    see would just time out and deny the action.
    """
    win = _facade().workspace_window
    if win is None:
        return
    try:
        win.show()
        _facade().mini_orb.raise_window(win)
        _facade().workspace_open = True
    except Exception:  # noqa: BLE001
        pass


def _workspace_closing() -> bool:
    """Title-bar close hides the overlay instead of destroying it.

    Returning False cancels the native close; ``_close_all`` flips
    ``workspace_destroying`` first so quitting still tears the window down.
    """
    if _facade().workspace_destroying:
        return True
    _facade().workspace_open = False
    try:
        if _facade().workspace_window is not None:
            _facade().workspace_window.hide()
    except Exception:  # noqa: BLE001
        pass
    return False


def weather_loop() -> None:
    while not _facade().stop_event.is_set():
        _facade().weather_refresh_event.clear()
        payload = _facade().fetch_weather()
        if payload.get("ok"):
            print(f"[weather] {payload['temp']}° code {payload['code']} at {payload['updated']}", flush=True)
        if _facade().bar_window is not None:
            try:
                _facade().bar_window.evaluate_js(f"setWeather({json.dumps(payload)})")
            except Exception:
                break
        wait = _facade().WEATHER_REFRESH_SECONDS if payload.get("ok") else 60
        _facade().weather_refresh_event.wait(wait)


def sys_poll_loop() -> None:
    _facade().psutil.cpu_percent(percpu=True, interval=None)
    cpu_hist: Deque[float] = deque(maxlen=_facade().SYS_HISTORY)
    down_hist: Deque[float] = deque(maxlen=_facade().SYS_HISTORY)
    up_hist: Deque[float] = deque(maxlen=_facade().SYS_HISTORY)
    read_hist: Deque[float] = deque(maxlen=_facade().SYS_HISTORY)
    write_hist: Deque[float] = deque(maxlen=_facade().SYS_HISTORY)
    last_net = _facade().psutil.net_io_counters()
    last_io = _facade().psutil.disk_io_counters()
    last_t = time.monotonic()
    cache: Dict[str, Any] = {
        "pressure": "Unknown", "compressed": 0, "gpu": None,
        "procs": {"cpu": [], "mem": []}, "battery": None,
        "thermal": {"text": "Unknown", "level": "none"},
        "fan": None, "disk": _facade()._read_disk_usage(),
    }
    tick = 0
    while not _facade().stop_event.is_set():
        started = time.monotonic()
        try:
            if tick % 2 == 0: cache["gpu"] = _facade()._read_gpu()
            if tick % 3 == 0: cache["procs"] = _facade()._read_top_processes()
            if tick % 5 == 0:
                cache["pressure"] = _facade()._read_pressure()
                cache["compressed"] = _facade()._read_compressed_bytes()
            if tick % 15 == 0:
                cache["battery"] = _facade()._read_battery()
                cache["thermal"] = _facade()._read_thermal()
                cache["fan"] = _facade()._read_fan()
                cache["disk"] = _facade()._read_disk_usage()

            now = time.monotonic(); dt = max(0.001, now - last_t); last_t = now
            cores = _facade().psutil.cpu_percent(percpu=True, interval=None)
            total_cpu = sum(cores) / len(cores) if cores else 0.0
            cpu_hist.append(total_cpu)
            try: load = list(_facade().psutil.getloadavg())
            except (AttributeError, OSError): load = [0.0, 0.0, 0.0]

            vm = _facade().psutil.virtual_memory(); sw = _facade().psutil.swap_memory()
            total = float(vm.total); used = total - float(vm.available)
            wired = float(getattr(vm, "wired", 0))
            comp = float(cache["compressed"])
            app = max(0.0, used - wired - comp)

            net = _facade().psutil.net_io_counters()
            down = (net.bytes_recv - last_net.bytes_recv) / dt
            up = (net.bytes_sent - last_net.bytes_sent) / dt
            last_net = net; down_hist.append(down); up_hist.append(up)

            io = _facade().psutil.disk_io_counters()
            if io is not None and last_io is not None:
                rd = (io.read_bytes - last_io.read_bytes) / dt
                wr = (io.write_bytes - last_io.write_bytes) / dt
                last_io = io
            else:
                rd = wr = 0.0
            read_hist.append(rd); write_hist.append(wr)

            disk = dict(cache["disk"])
            disk.update({"read": rd, "write": wr,
                         "read_hist": list(read_hist), "write_hist": list(write_hist)})

            data = {
                "chip": _facade().CHIP, "host": _facade().HOST,
                "uptime": _facade()._fmt_uptime(time.time() - _facade().psutil.boot_time()),
                "time": time.strftime("%H:%M:%S"),
                "cpu": {"total": total_cpu, "cores": cores, "groups": _facade().GROUPS,
                        "load": load, "hist": list(cpu_hist)},
                "mem": {"pct": 100.0 * used / total,
                        "used_gb": used / 1e9, "total_gb": total / 1e9,
                        "wired_gb": wired / 1e9, "compressed_gb": comp / 1e9,
                        "app_gb": app / 1e9, "swap_used_gb": sw.used / 1e9,
                        "pressure": cache["pressure"]},
                "gpu": cache["gpu"], "disk": disk,
                "net": {"down": down, "up": up,
                        "down_hist": list(down_hist), "up_hist": list(up_hist)},
                "procs": cache["procs"], "battery": cache["battery"],
                "thermal": cache["thermal"], "fan": cache["fan"],
            }
            if _facade().sys_window is not None:
                _facade().sys_window.evaluate_js(f"update({json.dumps(data)})")
        except Exception as exc:  # noqa: BLE001
            print(f"[metrics] {type(exc).__name__}: {exc}", flush=True)
            if _facade().sys_window is None:
                break
        tick += 1
        elapsed = time.monotonic() - started
        _facade().stop_event.wait(max(0.05, _facade().SYS_TICK - elapsed))


def jira_poll_loop() -> None:
    print(f"[jira] JQL: {_facade().JIRA_JQL}", flush=True)
    while not _facade().stop_event.is_set():
        _facade().jira_refresh_event.clear()
        started = time.monotonic()
        if _facade().jira_window is not None:
            try:
                _facade().jira_window.evaluate_js("setRefreshing(true)")
            except Exception:
                break
        payload: Dict[str, Any] = {
            "board": f"Board {_facade().JIRA_BOARD_ID} · active sprint",
            "time": time.strftime("%H:%M:%S"),
            "status": "Fetching…",
            "issues": [],
            "error": None,
        }
        try:
            raw = _facade().jira_client.get_board_issues(
                board_id=_facade().JIRA_BOARD_ID, jql=_facade().JIRA_JQL, max_results=_facade().JIRA_MAX_ISSUES
            )
            issues = _facade()._jira_sort_priority(_facade()._jira_filter_primary(raw))
            hidden = len(raw) - len(issues)
            payload["issues"] = issues
            extra = ""
            if hidden > 0:
                extra = f" · {hidden} sub-task{'s' if hidden != 1 else ''} hidden"
            payload["status"] = (
                f"Updated {time.strftime('%H:%M')} · {len(issues)} issue(s){extra}"
                f" · next {time.strftime('%H:%M', time.localtime(time.time() + _facade().JIRA_POLL_SECONDS))}"
            )
        except PermissionError as exc:
            payload["status"] = "Authentication error"
            payload["error"] = (
                f"Authentication failed: {exc}\n\n"
                "Check JIRA_EMAIL and JIRA_TOKEN in your .env file."
            )
        except Exception as exc:
            payload["status"] = "Fetch error"
            payload["error"] = f"{type(exc).__name__}: {exc}"
        if _facade().jira_window is not None:
            try:
                _facade().jira_window.evaluate_js(f"render({json.dumps(payload)})")
            except Exception:
                break
        elapsed = time.monotonic() - started
        _facade().jira_refresh_event.wait(max(1.0, _facade().JIRA_POLL_SECONDS - elapsed))


def _news_render(items: List[Dict[str, str]], status: str) -> None:
    _facade().news_items_cache = items
    _facade().news_status_cache = status
    _facade().news_items_by_link = {i["link"]: i for i in items}
    if _facade().news_window is None:
        return
    try:
        _facade().news_window.load_html(_facade().render_news_page(
            items, status, _facade().active_tab, _facade().active_sub, busy_now=_facade().news_busy
        ))
    except Exception:
        traceback.print_exc()


def _news_fetch_worker() -> None:
    try:
        tab, sub = _facade().active_tab, _facade().active_sub
        items = _facade()._news_fetch_and_summarize(tab, sub)
        status = f"Updated {time.strftime('%H:%M')} · {len(items)} stories"
        with _facade().news_busy_lock:
            _facade().news_busy = False
        _facade()._news_render(items, status)
    except BaseException as exc:
        traceback.print_exc()
        with _facade().news_busy_lock:
            _facade().news_busy = False
        _facade()._news_render(_facade().news_items_cache, f"Refresh failed: {type(exc).__name__}: {exc}")


def _news_start_refresh() -> None:
    with _facade().news_busy_lock:
        if _facade().news_busy:
            return
        _facade().news_busy = True
    _facade()._news_render(_facade().news_items_cache, "Fetching feeds and summarizing…")
    _facade().threading.Thread(target=_news_fetch_worker, daemon=True).start()


def news_periodic_loop() -> None:
    while not _facade().stop_event.is_set():
        _facade().news_refresh_event.wait(_facade().NEWS_REFRESH_SECONDS)
        if _facade().stop_event.is_set():
            break
        if _facade().news_refresh_event.is_set():
            _facade().news_refresh_event.clear()
            continue
        _facade()._news_start_refresh()

