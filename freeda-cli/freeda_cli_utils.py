"""Shared process, network, and formatting helpers."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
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

def package_file(name: str, sub: str = "surfaces") -> "Path":
    """The file ``freeda_app/<sub>/<name>`` regardless of layout.

    Root scripts migrated into the package; the cli still launches several of
    them as scripts. Resolving through the package means an editable install
    needs no path guessing at all. Always returns a path — possibly one that
    does not exist — so it can sit in a candidate list without a None check.
    """
    import importlib.util
    try:
        spec = importlib.util.find_spec(f"freeda_app.{sub}")
    except Exception:
        spec = None
    if spec and spec.submodule_search_locations:
        return Path(list(spec.submodule_search_locations)[0]) / name
    # Checkout-layout fallback: the cli lives in <root>/freeda-cli/.
    return Path(__file__).resolve().parent.parent / "app" / "freeda_app" / sub / name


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

def request_restart(pid: int) -> bool:
    """Ask a Freeda app to restart in place (SIGHUP), returning True if sent.

    The app arms a SIGHUP handler before ``webview.start`` and re-execs itself
    (see ``inplace_restart``), so the PID, the process group and the recorded
    run state survive — unlike :func:`_terminate`, which would restart it at
    default geometry with a new PID. Signalled by PID (not the group), matching
    ``mobile_bridge``: pywebview's helper processes share the group and have no
    handler.
    """
    sighup = getattr(signal, "SIGHUP", None)
    if sighup is None:            # pragma: no cover - Windows, not a target here
        return False
    try:
        os.kill(pid, sighup)
        return True
    except OSError:
        return False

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

def _ps_field(field: str) -> dict[int, str]:
    """One ``ps`` field per process, keyed by PID, each value left intact."""
    result = subprocess.run(
        ["ps", "-axo", f"pid=,{field}="],
        text=True, capture_output=True, check=False,
    )
    rows: dict[int, str] = {}
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        pid_str, _, value = line.partition(" ")
        try:
            rows[int(pid_str)] = value
        except ValueError:
            continue
    return rows

def player_processes(script_name: str) -> list[tuple[int, str, list[str]]]:
    """Find Python processes running ``script_name``, robust to spaces in paths.

    Returns ``(pid, exe, tail_args)``: ``exe`` is the process executable (from
    ``ps`` ``comm``, so an app-bundle interpreter in a path with spaces stays
    whole) and ``tail_args`` are the arguments *after* the script name (station,
    mode flags, video target, ...). ``ps`` prints argv without quoting, so
    shlex-splitting the raw command line would tear apart a path like
    ``.../Agentic Work/freeda-ai/radio_player.py`` or
    ``.../Application Support/Freeda/Freeda Radio.app/.../Python``.
    """
    comms = _ps_field("comm")
    argv_by_pid = _ps_field("args")
    mine = os.getpid()
    rows: list[tuple[int, str, list[str]]] = []
    for pid, comm in comms.items():
        if pid == mine:
            continue
        argv = argv_by_pid.get(pid, "")
        idx = argv.rfind(script_name)
        if idx < 0:
            continue
        exe = Path(comm).name.lower()
        if exe != script_name and not exe.startswith("python"):
            continue
        # Reject ``python -c "<text that merely mentions the script>"``.
        if re.search(r"(?:^|\s)-c(?:\s|$)", argv[:idx]):
            continue
        tail = argv[idx + len(script_name):]
        try:
            tail_args = shlex.split(tail)
        except ValueError:
            tail_args = tail.split()
        rows.append((pid, comm, tail_args))
    return rows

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
