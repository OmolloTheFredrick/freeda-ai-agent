"""Commands for starting and stopping configured inference backends."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time

from freeda_cli_backends import STARTERS, detect_lmstudio, resolve_backend
from freeda_cli_config import (
    BACKEND_DEFAULT_PORTS, config_error, load_config, load_state, clear_state,
)
from freeda_cli_utils import (
    format_host_port, listener_pids, looks_like_backend_process, pid_alive,
    port_listening, run, server_url,
)

def cmd_power_up(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.backend:
        cfg["backend"] = args.backend
    if args.port is not None:
        cfg["port"] = args.port
    if args.model:
        cfg["model"] = args.model
    if args.host:
        cfg["host"] = args.host

    error = config_error(cfg)
    if error:
        print(f"✗ {error}", file=sys.stderr)
        return 2

    source = cfg.get("_source") or "defaults"
    print(f"⚡ Freeda power up  (config: {source})")
    print("─" * 40)

    backend = resolve_backend(cfg, verbose=args.verbose)
    if not backend:
        print("✗ No inference backend detected.", file=sys.stderr)
        print("  Install one of: mlx-openai-server, llama.cpp, ollama, LM Studio", file=sys.stderr)
        return 1

    port = cfg.get("port") or BACKEND_DEFAULT_PORTS[backend]
    model = cfg.get("model") or "(default)"
    print(f"  backend: {backend}")
    print(f"  port:    {port}")
    print(f"  model:   {model}")

    return STARTERS[backend](cfg)

def cmd_power_down(args: argparse.Namespace) -> int:
    state = load_state()
    if not state:
        # Older CLI versions and manually launched servers have no run.json.
        # Fall back to the active configuration and inspect its listener.
        cfg = load_config()
        backend = resolve_backend(cfg)
        if not backend:
            print("No recorded run state and no configured backend was detected.")
            return 0
        host = cfg.get("host", "127.0.0.1")
        port = int(cfg.get("port") or BACKEND_DEFAULT_PORTS[backend])
        pids = listener_pids(port)
        state = {
            "backend": backend, "host": host, "port": port,
            "model": cfg.get("model"), "pid": pids[0] if len(pids) == 1 else None,
        }
        if not port_listening(port, host):
            print("No server is running for the configured backend.")
            print(f"State: not running (no state file: {STATE_PATH})")
            return 0
        if not state["pid"]:
            print(f"⚠ Port {port} is listening, but its process could not be identified safely.", file=sys.stderr)
            return 1
        if backend != "lmstudio" and not looks_like_backend_process(state["pid"], backend):
            print(
                f"⚠ Port {port} is owned by another process (pid {state['pid']}); leaving it running.",
                file=sys.stderr,
            )
            return 1

    backend = state.get("backend", "?")
    host = state.get("host", "127.0.0.1")
    port = state.get("port")
    pid = state.get("pid")
    if port and (not pid or not pid_alive(int(pid))) and port_listening(int(port), host):
        pids = listener_pids(int(port))
        managed = [candidate for candidate in pids if looks_like_backend_process(candidate, backend)]
        if len(managed) == 1:
            pid = managed[0]
    print(f"⚡ Freeda power down  (backend: {backend})")
    print("─" * 40)

    # LM Studio manages its own server; we only tell `lms` to stop it.
    if backend == "lmstudio":
        binary = detect_lmstudio()
        if binary:
            print("→ Stopping LM Studio server via lms…")
            run([str(binary), "server", "stop"], check=False, capture=True)
        if port and not port_listening(port, host):
            print("✓ Server stopped")
            clear_state()
            return 0
        print("⚠ Server still listening on the recorded port. Stop it from LM Studio.", file=sys.stderr)
        return 1

    # MLX, llama.cpp, and Ollama-managed servers are ours; kill by PID.
    if pid and pid_alive(pid):
        if not looks_like_backend_process(pid, backend):
            print(f"⚠ Recorded pid {pid} does not look like a {backend} server; leaving it running.", file=sys.stderr)
            return 1
        print(f"→ Sending SIGTERM to pid {pid}…")
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            print(f"✗ Failed to signal pid {pid}: {exc}", file=sys.stderr)
            return 1
        for _ in range(20):
            if not pid_alive(pid):
                break
            time.sleep(0.25)
        if pid_alive(pid):
            print(f"→ Process still alive, sending SIGKILL…")
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        print("✓ Server stopped")
    else:
        print(f"⚠ Recorded pid {pid} is not running.")

    # Final sanity: confirm the port is free.
    if port and port_listening(port, host):
        print(f"⚠ Something is still listening at {format_host_port(host, port)}.", file=sys.stderr)
        return 1

    clear_state()
    return 0
