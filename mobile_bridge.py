"""Mobile WebSocket Bridge: exposes Freeda's assistant to the phone app."""
import asyncio
import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
import websockets

try:
    import assistant
    from local_qwen_client import LocalLMClient, ROUTES
except ImportError as e:
    print(f"Could not import Freeda modules: {e}")
    print("Make sure you run this from the freeda-ai directory.")
    sys.exit(1)

PORT = 18789
TOKEN = os.environ.get("FREEDA_MOBILE_TOKEN", "freeda-dev-token-12345")


def _ts():
    return time.strftime("%H:%M:%S")


def log(*args):
    print(f"[{_ts()}]", *args, flush=True)


# ---------------------------------------------------------------------------
# Port management: clean up a previous bridge before binding
# ---------------------------------------------------------------------------
def _pids_on_port(port: int):
    """Return the PIDs listening on `port`. Empty list if the port is free."""
    pids = set()

    # 1. lsof: available on macOS and most Linux distros
    try:
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.add(int(line))
    except (OSError, subprocess.SubprocessError):
        pass

    # 2. ss: Linux fallback
    if not pids:
        try:
            out = subprocess.run(
                ["ss", "-ltnp", f"sport = :{port}"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            import re
            for m in re.finditer(r"pid=(\d+)", out):
                pids.add(int(m.group(1)))
        except (OSError, subprocess.SubprocessError):
            pass

    # 3. lsof fallback without -t (older versions)
    if not pids:
        try:
            out = subprocess.run(
                ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            for line in out.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    pids.add(int(parts[1]))
        except (OSError, subprocess.SubprocessError):
            pass

    return sorted(pids)


def _cmdline(pid: int) -> str:
    """Best-effort command line of a process, for identifying it."""
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
        return out
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_previous_bridge(pid: int) -> bool:
    """True if `pid` looks like a previous run of this bridge, not some other service."""
    cmd = _cmdline(pid)
    if not cmd:
        return False
    name = "mobile_bridge.py"
    return name in cmd or ("bridge" in cmd.lower() and "freeda" in cmd.lower())


def _wait_port_free(port: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pids_on_port(port):
            return True
        time.sleep(0.1)
    return False


def claim_port(port: int) -> None:
    """If a previous bridge is holding `port`, terminate it and wait for the socket to clear.

    - If the port is free, returns immediately.
    - If the holder is a previous mobile_bridge.py, sends SIGTERM, then SIGKILL after 2s,
      then waits until the socket is released.
    - If the holder is something else, refuses to kill it and exits with a clear message.
    """
    pids = _pids_on_port(port)
    if not pids:
        return

    log(f"Port {port} is held by PID(s): {pids}")

    bridge_pids, foreign_pids = [], []
    for pid in pids:
        cmd = _cmdline(pid)
        if _is_previous_bridge(pid):
            bridge_pids.append(pid)
            log(f"  PID {pid}: previous bridge — {cmd[:120]}")
        else:
            foreign_pids.append(pid)
            log(f"  PID {pid}: NOT a bridge — {cmd[:120] or '(no command line)'}")

    if foreign_pids:
        log(f"ERROR: port {port} is held by a non-bridge process ({foreign_pids}).")
        log("Refusing to kill it. Stop it manually and restart the bridge.")
        sys.exit(1)

    # Politely ask the previous bridge to shut down
    for pid in bridge_pids:
        try:
            os.kill(pid, signal.SIGTERM)
            log(f"Sent SIGTERM to PID {pid}")
        except ProcessLookupError:
            pass
        except PermissionError:
            log(f"No permission to signal PID {pid}; will try SIGKILL")

    if _wait_port_free(port, timeout=2.0):
        log(f"Port {port} released cleanly.")
        return

    # Escalate
    for pid in bridge_pids:
        try:
            os.kill(pid, signal.SIGKILL)
            log(f"Sent SIGKILL to PID {pid}")
        except ProcessLookupError:
            pass
        except PermissionError:
            log(f"No permission to SIGKILL PID {pid}")

    if _wait_port_free(port, timeout=3.0):
        log(f"Port {port} released after SIGKILL.")
        return

    log(f"ERROR: port {port} is still in use after killing the previous bridge.")
    log("Check with:  lsof -nP -iTCP:%d -sTCP:LISTEN" % port)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Assistant wiring
# ---------------------------------------------------------------------------
try:
    client = LocalLMClient()
    assistant.configure(client=client, orb_window=lambda: None)
    log("Assistant configured successfully.")
except Exception as e:
    log(f"Failed to initialize LocalLMClient: {e}")
    client = None

_assistant_instance = getattr(assistant, "Z", None) or getattr(assistant, "ASSISTANT", None)
if _assistant_instance:
    log(f"Hooked into assistant instance: {type(_assistant_instance).__name__}")
    log(f"  has 'ev' method: {hasattr(_assistant_instance, 'ev')}")
else:
    log("WARNING: Could not find assistant instance (Z or ASSISTANT) to hook events.")


ASR_WORKER = Path(__file__).with_name("transcribe_mobile.py")
ASR_LOCK = threading.Lock()
_asr_python = None


def _find_asr_python() -> str:
    global _asr_python
    if _asr_python:
        return _asr_python

    candidates = [
        os.environ.get("FREEDA_ASR_PYTHON"),
        sys.executable,
        shutil.which("python3"),
        "/usr/bin/python3",
    ]
    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        try:
            probe = subprocess.run(
                [candidate, "-c", "import faster_whisper"],
                capture_output=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            _asr_python = candidate
            log(f"ASR interpreter: {candidate}")
            return candidate

    _asr_python = sys.executable
    log("WARNING: no interpreter with faster-whisper found; voice input will fail.")
    return _asr_python


def transcribe_mobile_audio(audio_base64: str, audio_format: str = "m4a") -> str:
    log(f"transcribe_mobile_audio: base64 len={len(audio_base64)}, format={audio_format}")
    if not audio_base64:
        raise ValueError("empty audio payload")
    try:
        raw = base64.b64decode(audio_base64, validate=True)
    except Exception as exc:
        raise ValueError("invalid base64 audio payload") from exc
    log(f"transcribe_mobile_audio: decoded {len(raw)} bytes")
    if not raw:
        raise ValueError("empty audio payload")
    if len(raw) > 15 * 1024 * 1024:
        raise ValueError("audio payload too large")

    suffix = "." + "".join(c for c in audio_format.lower() if c.isalnum())[:8] or ".m4a"
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        with ASR_LOCK:
            log(f"transcribe_mobile_audio: calling ASR worker on {path}")
            proc = subprocess.run(
                [_find_asr_python(), str(ASR_WORKER), path],
                capture_output=True,
                text=True,
                timeout=180,
            )
        log(f"transcribe_mobile_audio: ASR exit={proc.returncode}, stdout={proc.stdout[:100]!r}, stderr={proc.stderr[:200]!r}")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "transcription failed").strip()
            raise RuntimeError(detail[-500:])
        return proc.stdout.strip()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def handle_client(websocket):
    log(f"Client connected from {websocket.remote_address}")
    try:
        async for message in websocket:
            log(f"RAW RECV ({len(message)} bytes): {message[:300]!r}")
            try:
                data = json.loads(message)
            except json.JSONDecodeError as e:
                log(f"JSON decode error: {e}")
                continue

            # 1. Handshake
            if data.get("type") == "req" and data.get("method") == "connect":
                params = data.get("params", {})
                token = params.get("token")
                log(f"Handshake attempt: token={token!r}")
                if token != TOKEN:
                    log(f"Auth failed. Expected '{TOKEN}', got '{token}'")
                    await websocket.send(json.dumps({
                        "type": "res", "id": data.get("id"), "ok": False, "error": "Invalid token"
                    }))
                    await websocket.close()
                    return
                log("Authenticated successfully")
                await websocket.send(json.dumps({
                    "type": "res", "id": data.get("id"), "ok": True, "result": {"status": "connected"}
                }))
                continue

            # 2. Speech to text
            if data.get("type") == "req" and data.get("method") == "audio.transcribe":
                req_id = data.get("id")
                params = data.get("params", {})
                audio = params.get("audio", "")
                audio_format = params.get("format", "m4a")
                log(f"audio.transcribe: req={req_id}, base64_chars={len(audio)}")
                try:
                    text = await asyncio.to_thread(
                        transcribe_mobile_audio, audio, audio_format
                    )
                    log(f"Transcribed: {text!r}")
                    await websocket.send(json.dumps({
                        "type": "res", "id": req_id, "ok": True,
                        "result": {"text": text},
                    }))
                except Exception as exc:
                    log(f"Transcription failed: {exc}")
                    await websocket.send(json.dumps({
                        "type": "res", "id": req_id, "ok": False,
                        "error": str(exc),
                    }))
                continue

            # 3. Chat
            if data.get("type") == "req" and data.get("method") == "chat.send":
                req_id = data.get("id")
                text = data.get("params", {}).get("message", "")
                if not text:
                    log("chat.send: empty message, skipping")
                    continue

                log(f"=== CHAT START req={req_id} ===")
                log(f"Prompt: {text!r}")

                await websocket.send(json.dumps({
                    "type": "event", "id": req_id, "name": "state", "data": {"name": "thinking"}
                }))

                loop = asyncio.get_running_loop()
                queue = asyncio.Queue()
                event_count = {"n": 0}

                def run_ask():
                    original_ev = None
                    try:
                        if _assistant_instance and hasattr(_assistant_instance, "ev"):
                            original_ev = _assistant_instance.ev
                            def patched_ev(kind, payload, turn):
                                event_count["n"] += 1
                                log(f"ASSISTANT EVENT #{event_count['n']}: {kind} {str(payload)[:150]}")
                                try:
                                    original_ev(kind, payload, turn)
                                except Exception as e:
                                    log(f"  (original_ev raised: {e})")
                                loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))
                            _assistant_instance.ev = patched_ev
                            log("Hooked assistant.ev")

                        log("Calling assistant.ask ...")
                        res = assistant.ask(text, source="mobile")
                        log(f"assistant.ask returned: reply_len={len(res.get('reply',''))}, error={res.get('error')}, events_seen={event_count['n']}")
                        loop.call_soon_threadsafe(queue.put_nowait, ("done", res))
                    except Exception as e:
                        log(f"assistant.ask raised: {type(e).__name__}: {e}")
                        loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
                    finally:
                        if original_ev is not None:
                            _assistant_instance.ev = original_ev
                            log("Restored assistant.ev")

                asyncio.create_task(asyncio.to_thread(run_ask))

                while True:
                    kind, payload = await queue.get()
                    log(f"QUEUE DRAIN: kind={kind}, payload={str(payload)[:100]}")

                    if kind == "done":
                        reply = payload.get("reply", "")
                        error = payload.get("error")
                        is_html = False
                        if reply and error is None:
                            reply = assistant._to_html(reply)
                            is_html = True
                        log(f"SENDING done: reply_len={len(reply)}, error={error}, is_html={is_html}")
                        await websocket.send(json.dumps({
                            "type": "res",
                            "id": req_id,
                            "ok": error is None,
                            "result": {"reply": reply, "isHtml": is_html},
                            "error": error,
                        }))
                        break
                    elif kind == "error":
                        log(f"SENDING error: {payload}")
                        await websocket.send(json.dumps({
                            "type": "res", "id": req_id, "ok": False, "error": payload,
                        }))
                        break
                    else:
                        log(f"SENDING event {kind} to phone")
                        await websocket.send(json.dumps({
                            "type": "event", "id": req_id, "name": kind, "data": payload,
                        }))

                log(f"=== CHAT END req={req_id}, events_streamed={event_count['n']} ===")

    except websockets.exceptions.ConnectionClosed:
        log("Client disconnected")
    except Exception as e:
        log(f"Handler error: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()


async def main():
    claim_port(PORT)
    async with websockets.serve(handle_client, "0.0.0.0", PORT):
        log(f"⚡ Freeda Mobile Bridge running on ws://0.0.0.0:{PORT}")
        log(f"🔑 Token: {TOKEN}")
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass