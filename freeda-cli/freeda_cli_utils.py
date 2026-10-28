"""Shared process, network, and formatting helpers."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

def run(
    cmd: list[str], *, check: bool = True, capture: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, check=check, text=True, capture_output=capture, env=env)
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        print(f"✗ Command failed: {' '.join(cmd)}", file=sys.stderr)
        if stderr:
            print(stderr, file=sys.stderr)
        raise

def port_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def wait_for_port(
    port: int, host: str = "127.0.0.1", *, timeout: float = 30.0,
    process: subprocess.Popen | None = None,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_listening(port, host):
            return True
        if process is not None and process.poll() is not None:
            return False
        time.sleep(0.5)
    return False

def format_host_port(host: str, port: int) -> str:
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"

def server_url(host: str, port: int) -> str:
    return f"http://{format_host_port(host, port)}/v1"

def find_bin(names: list[str], extra_paths: list[Path] | None = None) -> Path | None:
    for name in names:
        p = shutil.which(name)
        if p:
            return Path(p)
    for candidate in extra_paths or []:
        if candidate.exists():
            return candidate
    return None

def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def listener_pids(port: int) -> list[int]:
    """Return process IDs listening on a TCP port, when lsof is available."""
    if not shutil.which("lsof"):
        return []
    result = subprocess.run(
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
        text=True, capture_output=True, check=False,
    )
    pids: set[int] = set()
    for line in result.stdout.splitlines():
        try:
            pids.add(int(line.strip()))
        except ValueError:
            continue
    return sorted(pids)

def process_command(pid: int) -> str:
    """Return a process command line, or an empty string if it cannot be read."""
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="],
        text=True, capture_output=True, check=False,
    )
    return result.stdout.strip()

def looks_like_backend_process(pid: int, backend: str) -> bool:
    """Avoid stopping an unrelated service that happens to use the configured port."""
    command = process_command(pid).lower()
    markers = {
        "mlx": ("mlx-openai-server", "app.cli", "mlx_server"),
        "llamacpp": ("llama-server", "llama serve"),
        "ollama": ("ollama serve",),
        "lmstudio": ("lm studio", "lm-studio", "lms server"),
    }
    return any(marker in command for marker in markers.get(backend, ()))

def looks_like_opencode_process(pid: int) -> bool:
    """True only for `opencode serve`, never OpenCode's own background service.

    The desktop app runs `opencode-cli serve --service`; that server belongs to
    the app and must outlive Freeda, so it is explicitly excluded.
    """
    command = process_command(pid).lower()
    if "opencode" not in command or "--service" in command:
        return False
    return " serve" in command or "serve " in command or command.endswith("serve")
