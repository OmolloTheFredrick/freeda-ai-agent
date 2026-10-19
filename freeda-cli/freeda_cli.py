"""Freeda CLI — control panel for the Freeda desktop assistant stack.

Backends (auto-detected in this priority order):
  1. mlx       → mlx-openai-server        (OpenAI API, default :8000)
  2. llamacpp  → llama-server / llama     (OpenAI API, default :8080)
  3. ollama    → ollama serve + ollama run (OpenAI API, default :11434)
  4. lmstudio  → lms server start         (OpenAI API, default :1234)

Config resolution (first found wins):
  ./freeda.config.json
  ~/.freeda/config.json

State file (written by `power up`, read by `power down` and `status`):
  ~/.freeda/run.json

Environment variables override config values:
  FREEDA_BACKEND, FREEDA_PORT, FREEDA_MODEL
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
CONFIG_PATHS = [
    Path.cwd() / "freeda.config.json",
    Path.home() / ".freeda" / "config.json",
]

STATE_PATH = Path.home() / ".freeda" / "run.json"

DEFAULT_CONFIG: dict = {
    "backend": "auto",
    "port": None,
    "model": None,
    "host": "127.0.0.1",
}

BACKEND_DEFAULT_PORTS = {
    "mlx": 8000,
    "llamacpp": 8080,
    "ollama": 11434,
    "lmstudio": 1234,
}

BACKEND_PRIORITY = ["mlx", "llamacpp", "ollama", "lmstudio"]
BACKEND_ALIASES = {
    "mlx-openai-server": "mlx",
    "llama.cpp": "llamacpp",
    "llama_cpp": "llamacpp",
    "lm-studio": "lmstudio",
    "lm_studio": "lmstudio",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    for path in CONFIG_PATHS:
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if not isinstance(data, dict):
                    raise ValueError("config root must be a JSON object")
                cfg.update({k: v for k, v in data.items() if v is not None})
                cfg["_source"] = str(path)
                break
            except Exception as exc:
                print(f"⚠ Failed to read {path}: {exc}", file=sys.stderr)
    for env_key, cfg_key in [
        ("FREEDA_BACKEND", "backend"),
        ("FREEDA_PORT", "port"),
        ("FREEDA_MODEL", "model"),
        ("FREEDA_HOST", "host"),
    ]:
        if os.environ.get(env_key):
            cfg[cfg_key] = os.environ[env_key]
    if isinstance(cfg.get("backend"), str):
        backend = cfg["backend"].strip().lower()
        cfg["backend"] = BACKEND_ALIASES.get(backend, backend)
    return cfg


def config_error(cfg: dict) -> str | None:
    backend = cfg.get("backend")
    if not isinstance(backend, str) or backend not in {"auto", *STARTERS.keys()}:
        return f"Unsupported backend: {backend!r}. Choose one of: auto, {', '.join(STARTERS)}."
    host = cfg.get("host")
    if not isinstance(host, str) or not host.strip():
        return "The configured host must be a non-empty hostname or IP address."
    cfg["host"] = host.strip()
    port = cfg.get("port")
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            return f"Invalid port: {cfg['port']!r}. Use an integer from 1 to 65535."
        if not 1 <= port <= 65535:
            return f"Invalid port: {port}. Use an integer from 1 to 65535."
        cfg["port"] = port
    return None


# ---------------------------------------------------------------------------
# State (run.json)
# ---------------------------------------------------------------------------
def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))


def load_state() -> dict | None:
    if not STATE_PATH.exists():
        return None
    try:
        return json.loads(STATE_PATH.read_text())
    except Exception as exc:
        print(f"⚠ Could not read state file {STATE_PATH}: {exc}", file=sys.stderr)
        return None


def clear_state() -> None:
    try:
        STATE_PATH.unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Backend detection
# ---------------------------------------------------------------------------
def detect_mlx() -> Path | None:
    return find_bin(["mlx-openai-server"])


def detect_llamacpp() -> tuple[Path, str] | None:
    server = find_bin(["llama-server"])
    if server:
        return server, "server"
    serve = find_bin(["llama"])
    if serve:
        return serve, "serve"
    return None


def detect_ollama() -> Path | None:
    return find_bin(["ollama"])


def detect_lmstudio() -> Path | None:
    return find_bin(
        ["lms"],
        extra_paths=[
            Path.home() / ".lmstudio" / "bin" / "lms",
            Path("/usr/local/bin/lms"),
            Path("/opt/homebrew/bin/lms"),
        ],
    )


DETECTORS = {
    "mlx": detect_mlx,
    "llamacpp": detect_llamacpp,
    "ollama": detect_ollama,
    "lmstudio": detect_lmstudio,
}


# ---------------------------------------------------------------------------
# Backend starters
# ---------------------------------------------------------------------------
def start_mlx(cfg: dict) -> int:
    binary = detect_mlx()
    if not binary:
        print("✗ mlx-openai-server not installed. Run: pip install mlx-openai-server", file=sys.stderr)
        return 1
    model = cfg.get("model") or str(
        Path.home() / ".lmstudio" / "models" / "lmstudio-community" / "Qwen3.5-9B-MLX-4bit"
    )
    if not Path(model).expanduser().exists():
        print(f"✗ MLX model not found: {model}", file=sys.stderr)
        print("  Set `model` in freeda.config.json or FREEDA_MODEL env var.", file=sys.stderr)
        return 1
    port = cfg.get("port") or BACKEND_DEFAULT_PORTS["mlx"]
    host = cfg["host"]
    if port_listening(port, host):
        pids = listener_pids(port)
        if len(pids) == 1 and looks_like_backend_process(pids[0], "mlx"):
            save_state({
                "backend": "mlx", "host": host, "port": port,
                "model": str(model), "pid": pids[0], "cmd": [],
            })
        print(f"✓ Service already listening at {server_url(host, port)}")
        return 0

    print(f"→ Starting mlx-openai-server on port {port} (model: {model})…")
    cmd = [str(binary), "launch", "--model-path", str(Path(model).expanduser()),
           "--host", host, "--port", str(port)]
    proc = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    if wait_for_port(port, host, process=proc):
        save_state({
            "backend": "mlx", "host": host, "port": port,
            "model": str(model), "pid": proc.pid, "cmd": cmd,
        })
        print(f"✓ Server up at {server_url(host, port)}  (pid {proc.pid})")
        return 0
    print(f"✗ mlx-openai-server did not come up. Re-run manually:\n  {' '.join(cmd)}", file=sys.stderr)
    return 1


def start_llamacpp(cfg: dict) -> int:
    det = detect_llamacpp()
    if not det:
        print("✗ llama.cpp not installed. Run: brew install llama.cpp", file=sys.stderr)
        return 1
    binary, mode = det
    model = cfg.get("model")
    if not model:
        print(
            "✗ llama.cpp requires a model. Set `model` in freeda.config.json:\n"
            '    { "backend": "llamacpp", "model": "Qwen/Qwen3-8B-GGUF:Q4_K_M" }\n'
            "  Or pass FREEDA_MODEL env var. Accepts a Hugging Face repo:quant or a local .gguf path.",
            file=sys.stderr,
        )
        return 1
    port = cfg.get("port") or BACKEND_DEFAULT_PORTS["llamacpp"]
    host = cfg["host"]
    if port_listening(port, host):
        print(f"✓ Service already listening at {server_url(host, port)}")
        return 0

    model_path = Path(model).expanduser()
    is_path = model_path.exists() or model.endswith(".gguf")
    if is_path and not model_path.is_file():
        print(f"✗ llama.cpp model file not found: {model}", file=sys.stderr)
        return 1
    print(f"→ Starting llama.cpp ({mode}) on port {port} (model: {model})…")
    if mode == "server":
        cmd = [str(binary)]
        cmd += ["-m", str(model_path)] if is_path else ["-hf", model]
        cmd += ["--host", host, "--port", str(port)]
    else:
        cmd = [str(binary), "serve"]
        cmd += ["-m", str(model_path)] if is_path else ["-hf", model]
        cmd += ["--host", host, "--port", str(port)]

    proc = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    if wait_for_port(port, host, process=proc):
        save_state({
            "backend": "llamacpp", "host": host, "port": port,
            "model": model, "pid": proc.pid, "cmd": cmd,
        })
        print(f"✓ Server up at {server_url(host, port)}  (pid {proc.pid})")
        return 0
    print(f"✗ llama.cpp did not come up. Re-run manually:\n  {' '.join(cmd)}", file=sys.stderr)
    return 1


def start_ollama(cfg: dict) -> int:
    binary = detect_ollama()
    if not binary:
        print("✗ Ollama not installed. Install from https://ollama.com", file=sys.stderr)
        return 1
    port = cfg.get("port") or BACKEND_DEFAULT_PORTS["ollama"]
    model = cfg.get("model") or "qwen3:8b"
    host = cfg["host"]
    env = os.environ.copy()
    env["OLLAMA_HOST"] = format_host_port(host, port)

    started_pid: int | None = None
    if not port_listening(port, host):
        print(f"→ Starting ollama serve at {format_host_port(host, port)}…")
        proc = subprocess.Popen(
            [str(binary), "serve"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if not wait_for_port(port, host, process=proc):
            print("✗ ollama serve did not come up.", file=sys.stderr)
            return 1
        started_pid = proc.pid
        print(f"✓ ollama serve up on port {port}  (pid {proc.pid})")
    else:
        print(f"✓ ollama already running on port {port}")

    print(f"→ Ensuring model {model} is available…")
    r = run([str(binary), "list"], check=False, capture=True, env=env)
    installed_models = {
        line.split()[0]
        for line in (r.stdout or "").splitlines()[1:]
        if line.split()
    }
    if model not in installed_models:
        print(f"→ Pulling {model} (first run only)…")
        if run([str(binary), "pull", model], check=False, env=env).returncode != 0:
            print(f"✗ ollama pull {model} failed.", file=sys.stderr)
            return 1

    if started_pid is not None:
        save_state({
            "backend": "ollama", "host": host, "port": port,
            "model": model, "pid": started_pid, "cmd": [str(binary), "serve"],
        })
    print(f"✓ Ollama ready at {server_url(host, port)}  (model: {model})")
    return 0


def start_lmstudio(cfg: dict) -> int:
    binary = detect_lmstudio()
    if not binary:
        print("✗ lms CLI not found. Install LM Studio and run: ~/.lmstudio/bin/lms bootstrap", file=sys.stderr)
        return 1
    port = cfg.get("port") or BACKEND_DEFAULT_PORTS["lmstudio"]
    host = cfg["host"]

    if sys.platform == "darwin":
        app = Path("/Applications/LM Studio.app")
        if app.exists() and run(["pgrep", "-f", "LM Studio"], check=False, capture=True).returncode != 0:
            print("→ Launching LM Studio…")
            run(["open", "-a", "LM Studio"], check=False)
            for _ in range(20):
                time.sleep(0.5)
                if run(["pgrep", "-f", "LM Studio"], check=False, capture=True).returncode == 0:
                    break

    if port_listening(port, host):
        print(f"✓ Service already listening at {server_url(host, port)}")
        return 0

    print(f"→ Starting LM Studio server at {format_host_port(host, port)}…")
    result = run([str(binary), "server", "start", "--port", str(port), "--bind", host],
                 check=False, capture=True)
    if result.returncode != 0 and result.stderr:
        print(result.stderr.strip(), file=sys.stderr)
    if wait_for_port(port, host):
        # lms manages the server; we can't own the PID, so we don't kill it in `power down`.
        save_state({
            "backend": "lmstudio", "host": host, "port": port,
            "model": cfg.get("model"), "pid": None,
            "cmd": [str(binary), "server", "start"],
        })
        print(f"✓ Server up at {server_url(host, port)}")
        return 0
    print("✗ LM Studio server did not come up. Check LM Studio's console.", file=sys.stderr)
    return 1


STARTERS = {
    "mlx": start_mlx,
    "llamacpp": start_llamacpp,
    "ollama": start_ollama,
    "lmstudio": start_lmstudio,
}


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def resolve_backend(cfg: dict, verbose: bool = False) -> str:
    requested = cfg.get("backend", "auto")
    if requested != "auto":
        return requested
    for name in BACKEND_PRIORITY:
        if DETECTORS[name]():
            if verbose:
                print(f"→ Auto-detected: {name}")
            return name
    return ""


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


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="freeda",
        description="Freeda — desktop AI assistant control panel.",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_power = sub.add_parser("power", help="Start or stop the inference backend.")
    p_power_sub = p_power.add_subparsers(dest="power_cmd", required=True)

    p_up = p_power_sub.add_parser("up", help="Start the inference backend.")
    p_up.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                      default=None, help="Override backend selection.")
    p_up.add_argument("--port", type=int, default=None, help="Override port.")
    p_up.add_argument("--model", default=None, help="Override model (path, repo:quant, or tag).")
    p_up.add_argument("--host", default=None, help="Address to bind the backend to (default: 127.0.0.1).")
    p_up.set_defaults(func=cmd_power_up)

    p_down = p_power_sub.add_parser("down", help="Stop the running backend.")
    p_down.set_defaults(func=cmd_power_down)

    p_status = sub.add_parser("status", help="Show backend state and health.")
    p_status.set_defaults(func=cmd_status)

    p_cfg = sub.add_parser("config", help="Show the effective configuration.")
    p_cfg.set_defaults(func=cmd_config)

    p_det = sub.add_parser("detect", help="List installed backends.")
    p_det.set_defaults(func=cmd_detect)


    p_wake = sub.add_parser(
        "wake",
        help="Start the backend if needed and launch Freeda. "
             "Backend stays up until `freeda power down`.",
    )
    p_wake.add_argument("--backend", choices=["auto", "mlx", "llamacpp", "ollama", "lmstudio"],
                        default=None, help="Backend to start if none is running.")
    p_wake.add_argument("--port", type=int, default=None, help="Override port if starting.")
    p_wake.add_argument("--model", default=None, help="Override model if starting.")
    p_wake.add_argument("--app", default=None, help="Path to freeda.py (default: auto-detect).")
    p_wake.add_argument("app_args", nargs=argparse.REMAINDER,
                        help="Extra args forwarded to freeda.py (use `--` before them).")
    p_wake.set_defaults(func=cmd_wake)


    return parser

# ---------------------------------------------------------------------------
# Wake — start backend if needed, launch the orb. Backend stays up until `power down`.
# ---------------------------------------------------------------------------
def _find_freeda_entry() -> Path | None:
    """Locate freeda.py — the orb's entry point."""
    candidates = [
        Path.cwd() / "freeda.py",
        Path(__file__).resolve().parent / "freeda.py",
    ]
    env_path = os.environ.get("FREEDA_APP_PATH")
    if env_path:
        candidates.append(Path(env_path))
    for c in candidates:
        if c.is_file():
            return c
    return None


def _backend_already_running() -> dict | None:
    """Return run.json state if a live backend is confirmed, else None."""
    state = load_state()
    if not state:
        return None
    host = state.get("host", "127.0.0.1")
    port = int(state.get("port") or 0)
    pid = state.get("pid")
    if not port or not port_listening(port, host):
        return None
    if pid and not pid_alive(int(pid)):
        # Port is live but the recorded process is gone — probably a different server.
        return None
    return state


def cmd_wake(args: argparse.Namespace) -> int:
    """Bring Freeda up: start a backend if needed, then launch the orb.

    The backend is always left running after the orb closes. Only
    `freeda power down` stops it.
    """
    print("⚡ Freeda wake")
    print("─" * 40)

    # 1. Ensure a backend is running.
    state = _backend_already_running()
    if state:
        print(f"✓ Backend already running: {state.get('backend')} "
              f"@ {format_host_port(state['host'], int(state['port']))}")
        host = state["host"]
        port = int(state["port"])
        model = state.get("model")
    else:
        print("→ No backend running. Starting one…")
        cfg = load_config()
        if args.backend:
            cfg["backend"] = args.backend
        if args.port is not None:
            cfg["port"] = args.port
        if args.model:
            cfg["model"] = args.model

        err = config_error(cfg)
        if err:
            print(f"✗ {err}", file=sys.stderr)
            return 2

        backend = resolve_backend(cfg)
        if not backend:
            print("✗ No inference backend installed. Install one of: "
                  "mlx-openai-server, llama.cpp, ollama, LM Studio", file=sys.stderr)
            return 1

        rc = STARTERS[backend](cfg)
        if rc != 0:
            return rc

        state = load_state() or {}
        host = state.get("host", cfg.get("host", "127.0.0.1"))
        port = int(state.get("port") or cfg.get("port") or BACKEND_DEFAULT_PORTS[backend])
        model = state.get("model") or cfg.get("model")

    # 2. Prepare env for the orb.
    base_url = server_url(host, port)
    env = os.environ.copy()
    env["FREEDA_LOCAL_BASE_URL"] = base_url
    if model:
        env["FREEDA_LOCAL_MODEL"] = str(model)
    print(f"  endpoint: {base_url}")
    if model:
        print(f"  model:    {model}")

    # 3. Locate and launch freeda.py.
    entry = args.app or _find_freeda_entry()
    if not entry or not Path(entry).is_file():
        print("✗ Could not find freeda.py. Pass --app /path/to/freeda.py.", file=sys.stderr)
        print("  Or set FREEDA_APP_PATH env var.", file=sys.stderr)
        return 1

    print(f"→ Launching {entry}…")
    try:
        proc = subprocess.Popen(
            [sys.executable, str(entry), *args.app_args],
            env=env,
            cwd=Path(entry).resolve().parent,
        )
    except OSError as exc:
        print(f"✗ Failed to launch freeda.py: {exc}", file=sys.stderr)
        return 1

    # 4. Wait for the orb to close.
    try:
        rc = proc.wait()
    except KeyboardInterrupt:
        print("\n→ Interrupted; closing orb…")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rc = 130

    print(f"✓ Freeda exited (code {rc})")
    print(f"→ Backend left running at {base_url}.")
    print("  Stop it with: freeda power down")

    return rc if rc >= 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n✗ Interrupted.", file=sys.stderr)
        return 130
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"✗ Unable to run the requested command: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
