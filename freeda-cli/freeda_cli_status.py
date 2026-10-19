"""Status, configuration, and backend-detection commands."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from freeda_cli_backends import DETECTORS, resolve_backend
from freeda_cli_config import BACKEND_DEFAULT_PORTS, BACKEND_PRIORITY, load_config, load_state
from freeda_cli_utils import listener_pids, pid_alive, port_listening, server_url

def cmd_status(args: argparse.Namespace) -> int:
    """Report whether the backend is up and healthy."""
    state = load_state()
    cfg = load_config()

    print("⚡ Freeda status")
    print("─" * 40)

    backend = (state or {}).get("backend") or resolve_backend(cfg) or "?"
    host = (state or {}).get("host") or cfg.get("host", "127.0.0.1")
    port = int((state or {}).get("port") or cfg.get("port") or BACKEND_DEFAULT_PORTS.get(backend, 0))
    model = (state or {}).get("model") or cfg.get("model") or "(unknown)"
    url = server_url(host, port) if port else "?"
    pids = listener_pids(port) if port else []
    pid = (state or {}).get("pid")
    if not pid and len(pids) == 1:
        pid = pids[0]

    if not state and not (port and port_listening(port, host)):
        print("State:    not running (no state file)")
        print(f"Config:   {cfg.get('_source') or 'defaults'}")
        if backend != "?":
            print(f"Detected: {backend} (installed, not started)")
        else:
            print("Detected: no backend installed")
        return 0

    print(f"State:    {'running' if port and port_listening(port, host) else 'not running'}")
    print(f"Backend:  {backend}")
    print(f"Endpoint: {url}")
    print(f"Model:    {model}")

    listening = bool(port) and port_listening(port, host)
    print(f"Port:     {'listening' if listening else 'not listening'}")

    if pid:
        print(f"PID:      {pid} ({'alive' if pid_alive(pid) else 'not alive'})")
    else:
        print("PID:      (managed externally)")

    # Health probe: /v1/models should return JSON.
    if listening:
        ok, info = _probe_models(url, timeout=3.0)
        if ok:
            print(f"Health:   ✓ responding (HTTP OK)")
            if info:
                display_names = [Path(name).name for name in info]
                print(f"Models:   {', '.join(display_names[:5])}{' …' if len(display_names) > 5 else ''}")
            return 0
        print(f"Health:   ✗ port open but /v1/models failed: {info}", file=sys.stderr)
        return 1

    print("Health:   ✗ not reachable")
    return 1

def _probe_models(url: str, timeout: float = 3.0) -> tuple[bool, str | list[str]]:
    """GET {url}/models; return (ok, model_ids_or_error_string)."""
    if not url.endswith("/v1"):
        url = url.rstrip("/") + "/v1"
    try:
        req = urllib.request.Request(f"{url}/models", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items = data.get("data") or []
        if not isinstance(items, list):
            return True, []
        ids = [str(item.get("id", "?")) for item in items if isinstance(item, dict)]
        return True, ids
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return False, f"{type(exc).__name__}: {exc}"

def cmd_config(args: argparse.Namespace) -> int:
    cfg = load_config()
    print(f"Config source: {cfg.get('_source') or '(defaults only)'}")
    print(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}, indent=2))
    return 0

def cmd_detect(args: argparse.Namespace) -> int:
    print("Backend availability:")
    for name in BACKEND_PRIORITY:
        det = DETECTORS[name]()
        if name == "llamacpp" and det:
            print(f"  ✓ {name:10s} ({det[0]}, mode={det[1]})")
        elif det:
            print(f"  ✓ {name:10s} ({det})")
        else:
            print(f"  ✗ {name:10s} not installed")
    return 0
