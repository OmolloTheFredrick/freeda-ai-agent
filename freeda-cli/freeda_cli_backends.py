"""Backend discovery and lifecycle operations."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from freeda_cli_config import BACKEND_DEFAULT_PORTS, BACKEND_PRIORITY, save_state
from freeda_cli_utils import (
    find_bin, format_host_port, listener_pids, looks_like_backend_process,
    port_listening, run, server_url, wait_for_port,
)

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
    cmd = [
        str(binary), "launch",
        "--model-path", str(Path(model).expanduser()),
        "--host", host,
        "--port", str(port),
        "--tool-call-parser", "qwen3_coder",      # ADD THIS
    ]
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
