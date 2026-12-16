"""Mobile WebSocket Bridge: exposes Freeda's assistant to the phone app."""
import asyncio
import base64
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from aiohttp import web
import websockets
from dotenv import load_dotenv

from freeda_core import access as _access
from freeda_core import bridge_token as _bridge_token
from freeda_core import inject as _inject
from freeda_core import keep_awake as _keep_awake

load_dotenv(Path(__file__).with_name(".env"), override=True)
PORT = int(os.environ.get("FREEDA_MOBILE_PORT") or 18789)
# Resolved from FREEDA_MOBILE_TOKEN, else <home>/state/bridge_token (C1). The
# old literal dev token is gone; main() refuses to start when this is None.
TOKEN = _bridge_token.resolve_token()
AUTH_LIMITER = _bridge_token.RateLimiter()
MPESA_TOKEN = os.environ.get("FREEDA_MPESA_TOKEN", "")
MAX_PHONE_FILES = 10
PID_FILE = Path.home() / ".freeda" / f"mobile_bridge.{PORT}.pid"
STARTED_AT = time.time()
_RECOVERY_LOCK = threading.Lock()
_RECOVERED_TURN_IDS: set[str] = set()


def _ts():
    return time.strftime("%H:%M:%S")


def log(*args):
    print(f"[{_ts()}]", *args, flush=True)


def _running_bridge_pid() -> int:
    """PID from the pidfile, verified to still be a live bridge. 0 otherwise."""
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0
    if pid <= 0:
        return 0
    try:
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return pid if "mobile_bridge.py" in cmd else 0


def _control(arg: str) -> None:
    """`--restart` / `--pid`, answered before the slow imports load."""
    pid = _running_bridge_pid()
    if arg == "--pid":
        print(pid or "")
        sys.exit(0 if pid else 1)
    if pid:
        os.kill(pid, signal.SIGHUP)
        print(f"Asked bridge PID {pid} to restart in place.")
        sys.exit(0)
    print("No running bridge found (stale or missing pidfile).")
    sys.exit(1)


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] in (
        "--restart", "--reload", "--pid"):
    _control("--pid" if sys.argv[1] == "--pid" else "--restart")

import mobile_media
import prompts

try:
    import approvals
    import assistant
    import attachments
    import context as ctx
    import surface
    from local_qwen_client import LocalLMClient
except ImportError as e:
    print(f"Could not import Freeda modules: {e}")
    print("Make sure you run this from the freeda-ai directory.")
    sys.exit(1)

# Base64 adds a third; leave room for a few full-size attachments per message.
MAX_FRAME_BYTES = 4 * attachments.MAX_STAGE_BYTES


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
    pids = [p for p in pids if p != os.getpid()]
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
# The phone keeps its own mode (independent of the desktop's toggles) but uses
# the same configs: brains, code backend, project folder and conversation. Its
# chat transcript is the desktop's, so the two devices share one conversation.
try:
    client = LocalLMClient()
    client.share_role = "follow"
    assistant.configure(client=client, orb_window=lambda: None)
    log("Assistant configured successfully.")
except Exception as e:
    log(f"Failed to initialize LocalLMClient: {e}")
    client = None

MODE_FILE = Path(os.environ.get("FREEDA_MOBILE_MODE_FILE")
                 or (Path.home() / ".freeda" / "mobile_mode.json"))
# Modes the phone's selector offers: every visible mode except ``terminal``
# (its own surface) and ``ambient`` (hidden). Read from the one shared config
# (``context.VISIBLE_MODES``) rather than a second hand-kept list.
_FALLBACK_PHONE_MODES = ("chat", "plan", "work", "research", "review", "voice", "guest", "code")
# Presentation order for the selector; membership still comes from the config.
_PHONE_MODE_ORDER = ("chat", "plan", "work", "research", "review", "voice", "guest", "code")


def phone_modes() -> tuple[str, ...]:
    """The modes the phone offers, from the shared config (terminal excluded)."""
    try:
        visible = {m for m in ctx.VISIBLE_MODES if m != "terminal"}
    except Exception:  # noqa: BLE001 - a broken config must not empty the selector
        return _FALLBACK_PHONE_MODES
    if not visible:
        return _FALLBACK_PHONE_MODES
    ordered = [m for m in _PHONE_MODE_ORDER if m in visible]
    ordered += [m for m in ctx.VISIBLE_MODES if m in visible and m not in _PHONE_MODE_ORDER]
    return tuple(ordered)
FORWARDED_EVENTS = {"text", "reasoning", "tool_start", "tool_end", "route", "notice",
                    "brain_switch", "error", "state", "prompt_details",
                    "delegation_start", "delegation_end", "delegation_wait"}


#: C5b: a native code_task's sub-agent events name their parent, agent and child
#: session. They are present only in native code mode, so a flag-0 frame is
#: unchanged; the phone can nest the steps under the parent card when it reads
#: them, and every surface receives the same provenance.
PROVENANCE_KEYS = ("parent_call_id", "agent", "child_session")


def _carry_provenance(frame: dict, info: dict) -> dict:
    """Copy a sub-agent event's provenance onto the surface frame when present."""
    for key in PROVENANCE_KEYS:
        value = info.get(key)
        if value:
            frame[key] = value
    return frame


def _wire_event(kind: str, payload) -> dict:
    """The event as the phone receives it: tool detail kept, but capped.

    The phone used to receive only a tool's name, so its fold could not show
    what a command actually was or what it returned. Args and results stay
    bounded so a large file read cannot flood the socket.
    """
    info = payload if isinstance(payload, dict) else {}
    if kind == "tool_start":
        args = info.get("args")
        try:
            text = json.dumps(args, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(args)
        if len(text) > 2000:
            args = text[:2000] + "…"
        return _carry_provenance(
            {"name": str(info.get("name") or "a tool"), "args": args}, info)
    if kind == "tool_end":
        result = info.get("result")
        if isinstance(result, str) and len(result) > 2000:
            result = result[:2000] + "…"
        return _carry_provenance(
            {"name": str(info.get("name") or "a tool"),
             "result": result, "error": info.get("error") is True}, info)
    return info


def _desktop_mode() -> str:
    """The desktop's dominant mode, used until the phone picks its own."""
    try:
        toggles = json.loads(assistant.P.read_text())
    except (OSError, ValueError, AttributeError):
        return "chat"
    modes = ctx.active_modes_from_toggles(toggles.get("brain"), toggles.get("work"),
                                          toggles.get("code"))
    for mode in ("code", "work", "plan"):
        if mode in modes:
            return mode
    return "chat"


def _phone_state() -> dict:
    """The phone's own choices: mode, and its chat when not following the desktop."""
    try:
        data = json.loads(MODE_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save_phone_state(**changes) -> None:
    data = {**_phone_state(), **changes}
    MODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODE_FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(MODE_FILE)


def phone_mode() -> str:
    mode = _phone_state().get("mode")
    return mode if mode in phone_modes() else _desktop_mode()


def set_phone_mode(mode: str) -> str:
    if mode not in phone_modes():
        raise ValueError(f"unknown mode: {mode!r}")
    _save_phone_state(mode=mode)
    return mode


def modes_for(mode: str) -> set:
    return {"chat"} if mode == "chat" else {"chat", mode}


def modes_info() -> dict:
    mode = phone_mode()
    try:
        ctx.reload_tool_config()
    except Exception:  # noqa: BLE001 - the payload must render regardless
        pass
    info = {"mode": mode, "label": ctx.label_for_mode(mode),
            "modes": [{"id": m, "label": ctx.label_for_mode(m), "tier": ctx.MODE_TIERS.get(m, "")}
                      for m in phone_modes()],
            "models": [str(m) for m in getattr(ctx, "MODELS", [])]}
    try:
        import code_backend
        info["codeBackend"] = code_backend.backend()
        info["folder"] = code_backend.workdir()
    except Exception:
        pass
    return info


def push_modes() -> None:
    """Mirror the phone's mode on the mode selector of every connected phone."""
    if BRIDGE_LOOP is None or not PHONES:
        return
    info = modes_info()
    asyncio.run_coroutine_threadsafe(
        _broadcast({"type": "event", "name": "modes", "data": info}), BRIDGE_LOOP)


def push_event(name: str, data: dict) -> None:
    """Send a named event to every connected phone, from any thread."""
    if BRIDGE_LOOP is None or not PHONES:
        return
    asyncio.run_coroutine_threadsafe(
        _broadcast({"type": "event", "name": name, "data": data}), BRIDGE_LOOP)


def apply_phone_mode(mode: str) -> str:
    """Freeda's own ``switch_mode``, landing on the phone instead of the desktop."""
    mode = set_phone_mode(mode)
    log(f"mode -> {mode} (switched by Freeda)")
    push_modes()
    return mode


def code_config() -> dict:
    """Backend, folder and model choices for the phone's mode settings sheet."""
    import code_backend
    import codex_agent
    import copilot_agent

    s = code_backend.settings()
    return {
        "backend": s["backend"],
        "backends": list(code_backend.BACKENDS),
        "folder": code_backend.folder(),
        "workdir": code_backend.workdir(),
        "copilotModel": s.get("copilot_model") or "",
        "codexModel": s.get("codex_model") or "",
        "available": {"opencode": True,
                      "copilot": copilot_agent.available(),
                      "codex": codex_agent.available()},
        "busy": code_backend.holder(code_backend.workdir()),
    }


def set_code_backend(name: str) -> dict:
    import code_backend
    import codex_agent
    import copilot_agent

    chosen = code_backend.set_backend(name)
    # Starting the agent here keeps the first turn from paying for the boot.
    if chosen == "copilot" and copilot_agent.available():
        copilot_agent.agent().start()
    elif chosen == "codex" and codex_agent.available():
        codex_agent.agent().start()
    log(f"code backend -> {chosen}")
    return code_config()


def set_code_model(backend_name: str, model: str) -> dict:
    import code_backend

    name = str(backend_name or "").strip().lower()
    if name not in ("copilot", "codex"):
        raise ValueError(f"{name or 'opencode'} has no model setting")
    code_backend.update(**{f"{name}_model": str(model or "")})
    log(f"{name} model -> {model or 'default'}")
    return code_config()


def code_models(backend_name: str) -> dict:
    """The models the chosen backend offers, as the desktop composer lists them."""
    name = str(backend_name or "").strip().lower()
    if name == "copilot":
        import copilot_agent
        if not copilot_agent.available():
            return {"models": [], "error": "github-copilot-sdk is not installed"}
        cp = copilot_agent.agent()
        models = cp.models(wait=25.0)
        return {"models": models,
                "error": "" if models else (cp.status().get("error") or "Copilot did not list models")}
    if name == "codex":
        import codex_agent
        if not codex_agent.available():
            return {"models": [], "error": "Codex CLI not found (npm i -g @openai/codex)"}
        cx = codex_agent.agent()
        models = cx.models(wait=25.0)
        return {"models": models,
                "error": "" if models else (cx.status().get("error") or "Codex did not list models")}
    return {"models": [], "error": "OpenCode uses the model from your brain chain"}


def _system_prompt() -> str:
    inst = getattr(assistant, "Z", None)
    return getattr(inst, "sp", None) or assistant.S


# Identity notes appended to the system prompt for a resolved principal. Moved
# verbatim out of the if-chain so the wording lives in ``freeda.prompts.json``.
PRINCIPAL_NOTES: dict[str, str] = prompts.values("identity.notes")


def _principal_note(principal) -> str:
    """One line naming who is on this surface, so Freeda knows who she answers.

    Data, not instructions: it is appended to the system prompt only for a turn
    that carries a resolved principal (today, Telegram). The owner's own turns
    are unchanged.
    """
    if principal is None:
        return ""
    name = str(getattr(principal, "name", "") or getattr(principal, "id", "") or "someone")
    role = str(getattr(principal, "role", "") or "guest")
    surface_name = str(getattr(principal, "surface", "") or "this device")
    template = PRINCIPAL_NOTES.get(role, PRINCIPAL_NOTES["other"])
    return template.format_map({"name": name, "role": role, "surface_name": surface_name})


# A direct "who am I / who's texting?" question. Matched against the whole
# message so a longer request that merely mentions identity still reaches the
# model; only a bare identity question is answered deterministically.
_IDENTITY_QUESTION = re.compile(
    r"^\s*(?:"
    r"who\s+am\s+i(?:\s+(?:talking|speaking|chatting)\s+to)?"
    r"|who'?s?\s+(?:this|texting|messaging|talking)"
    r"|who\s+is\s+this"
    r"|do\s+you\s+know\s+(?:who\s+i\s+am|me|who\s+you'?re\s+talking\s+to)"
    r")\s*[?.!]*\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _identity_reply(principal, text: str) -> str | None:
    """Answer a bare identity question from the principal, never from memory.

    The model is always told who it is serving, but a small/free model can still
    answer "I don't have your name" from its memory tools. This short-circuits
    the one question that must never be wrong, so who-is-texting is exact.
    """
    if principal is None or not _IDENTITY_QUESTION.match((text or "").strip()):
        return None
    name = str(getattr(principal, "name", "") or getattr(principal, "id", "") or "someone")
    role = str(getattr(principal, "role", "") or "guest")
    surface_name = str(getattr(principal, "surface", "") or "this device").capitalize()
    if role == "owner":
        return f"You're {name} — the owner, here on {surface_name}."
    if role == "family":
        return f"You're {name} — Fred's brother (family), here on {surface_name}."
    if role == "partner":
        return f"You're {name} — Fred's partner, here on {surface_name}."
    return f"You're {name} ({role}), here on {surface_name}."


def _plain(content) -> str:
    if isinstance(content, list):
        return "\n".join(str(p.get("text", "")) for p in content
                         if isinstance(p, dict) and p.get("type") in {"text", "input_text"})
    return content if isinstance(content, str) else ""


def _file_chip(meta: dict) -> dict:
    """A history attachment: name, type and, for images, a small preview."""
    chip = {"name": meta.get("name") or Path(meta.get("path") or "").name,
            "mime": meta.get("mime") or ""}
    path = str(meta.get("path") or "")
    if path and attachments.guess_mime(chip["name"]).startswith("image/"):
        try:
            chip["uri"] = attachments.thumbnail(path, 160)["url"]
        except Exception:  # noqa: BLE001 - the chip still shows without a preview
            pass
    return chip


def _history_timestamp(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _history_turn(row: dict, mode: str) -> dict:
    """The fold/meta a finished code turn keeps, rebuilt from its log row.

    ``code_backend.append_turn`` already stores the tool calls, the streamed
    blocks, the model and the timestamp, so history can show the same
    ``Done · N events · Freeda {device}`` fold and the metadata row a live
    turn showed. Older rows simply carry fewer fields; the fold still renders.
    """
    events = []
    blocks: list = []
    for block in row.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("type") or "")
        text = str(block.get("text") or "").strip()
        if kind == "reasoning" and text:
            blocks.append({"kind": "reasoning", "text": text})
        elif kind == "narration" and text:
            blocks.append({"kind": "narration", "text": text})
        elif kind == "text" and text:
            blocks.append({"kind": "text", "text": text})
        elif kind == "tool":
            name = str(block.get("name") or "tool")
            result = block.get("result")
            result = result if isinstance(result, str) else ""
            events.append({"type": "tool_start", "data": {"name": name}})
            events.append({"type": "tool_end",
                           "data": {"name": name, "result": result[:240]}})
            blocks.append({"kind": "tool", "name": name, "args": block.get("args"),
                           "result": result[:240], "error": bool(block.get("error"))})
        elif kind in {"event", "notice", "route", "brain_switch"}:
            blocks.append({"kind": kind, "name": str(block.get("label") or kind),
                           "text": str(block.get("detail") or ""),
                           "data": block.get("payload") if isinstance(block.get("payload"), dict) else {},
                           "error": str(block.get("tone") or "") == "error"})
    # The final answer already appears in the reply bubble/area. Only drop a
    # trailing text block when it actually IS that answer; a trailing narration
    # part must stay in the fold (narration-retention plan, decision 0136).
    answer = str(row.get("content") or "").strip()
    for i in range(len(blocks) - 1, -1, -1):
        if blocks[i].get("kind") == "text":
            text = str(blocks[i].get("text") or "").strip()
            if not answer or text == answer:
                del blocks[i]
            break
    turn: dict = {"mode": str(mode)}
    if events:
        turn["events"] = events
    if blocks:
        turn["blocks"] = blocks
    if str(row.get("reasoning") or "").strip():
        turn["reasoning"] = str(row["reasoning"]).strip()
    if row.get("tools"):
        turn["tools"] = [str(t) for t in row["tools"]]
    if row.get("model"):
        turn["model"] = str(row["model"])
    if row.get("backend"):
        turn["backend"] = str(row["backend"])
    if _history_timestamp(row.get("ts")):
        turn["ts"] = _history_timestamp(row["ts"])
    meta = row.get("_mobile_turn_meta")
    if isinstance(meta, dict):
        turn["response_at"] = float(meta.get("response_at") or row.get("ts") or 0)
        turn["tps"] = float(meta.get("tps") or 0)
        turn["tps_estimated"] = bool(meta.get("tps_estimated"))
    if row.get("status"):
        turn["status"] = str(row.get("status"))
    if row.get("error"):
        turn["error"] = str(row.get("error"))
        turn.setdefault("status", "error")
    return turn


def _turn_prompt_key(text: str) -> str:
    """Normalize a journal prompt and transcript prompt for exact turn pairing."""
    try:
        from freeda_core import inject
        authored = inject.request(str(text or ""))
    except Exception:  # noqa: BLE001 - transcript should still load without optional parsing
        authored = str(text or "")
    try:
        authored, _files = attachments.split(authored)
    except Exception:  # noqa: BLE001 - malformed legacy attachment markup
        pass
    return " ".join(str(authored or "").split()).casefold()


def _merge_journal_turn(turn: dict, snapshot: dict) -> dict:
    """Backfill the ordered live journal timeline into a transcript turn."""
    if not isinstance(snapshot, dict):
        return turn
    # Keep the journal's durable identity and recovery state on history turns.
    # Mobile recovery actions must address this id; a UI-generated history id
    # cannot be matched against the saved live-turn record.
    if snapshot.get("id"):
        turn["id"] = str(snapshot["id"])
    if snapshot.get("session"):
        turn["session"] = str(snapshot["session"])
    recovery = snapshot.get("recovery")
    if not isinstance(recovery, dict) and str(snapshot.get("status") or "") == "error":
        try:
            import turn_recovery
            if turn_recovery.enabled():
                recovery = turn_recovery.classify_failure(
                    snapshot.get("error"), str(snapshot.get("mode") or turn.get("mode") or "chat"))
        except Exception:  # noqa: BLE001 - recovery guidance must not hide history
            recovery = None
    if isinstance(recovery, dict):
        turn["recovery"] = dict(recovery)
    blocks = []
    for block in snapshot.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("kind") or "")
        if kind not in {"reasoning", "text", "narration", "tool", "notice", "route", "brain_switch", "event"}:
            continue
        blocks.append({key: block[key] for key in
                       ("kind", "text", "name", "args", "result", "error", "data")
                       if key in block})
    # A completed final answer already appears as formatted page text after the
    # fold; keep earlier narration here without duplicating that response. Only
    # drop the trailing text block when it actually equals the answer -- a
    # trailing narration part must stay in the fold (decision 0136).
    if str(snapshot.get("status") or "complete") == "complete":
        answer = str(snapshot.get("reply") or "").strip()
        for index in range(len(blocks) - 1, -1, -1):
            if blocks[index].get("kind") == "text":
                text = str(blocks[index].get("text") or "").strip()
                if not answer or text == answer:
                    del blocks[index]
                break
    else:
        # Text emitted before a failed/stopped turn ended is narration, not a
        # completed answer. Keep it in the activity fold after a restart.
        blocks = [dict(block, kind="narration") if block.get("kind") == "text" else block
                  for block in blocks]
    if blocks:
        turn["blocks"] = blocks
    events = snapshot.get("events")
    if isinstance(events, list) and events:
        turn["events"] = events
    turn["status"] = str(snapshot.get("status") or "complete")
    turn["started_at"] = snapshot.get("started_at")
    turn["finished_at"] = snapshot.get("finished_at")
    turn["reasoning"] = snapshot.get("reasoning") or turn.get("reasoning") or ""
    if snapshot.get("error"):
        turn["error"] = str(snapshot["error"])
    return turn


def _refresh_turn_recovery(snapshot: dict, session: str | None = None) -> dict:
    """Return a current turn snapshot with recovery actions reconciled to work state.

    The result of ``check_status`` is a point-in-time observation. Live and
    history refreshes must repeat that observation instead of reverting to the
    failure-time ``cleanup=unknown`` metadata saved in the journal.
    """
    if not isinstance(snapshot, dict) or not snapshot.get("id"):
        return snapshot if isinstance(snapshot, dict) else {}
    try:
        import turn_recovery
        if not turn_recovery.enabled():
            return snapshot
        if str(snapshot.get("status") or "") not in {"error", "stopped"}:
            return snapshot
        import live_turn
        stopped, current = live_turn.work_stopped(None, session or snapshot.get("session"))
        same_saved_turn = str(current.get("id") or "") == str(snapshot.get("id") or "")
        if same_saved_turn:
            snapshot = current
        else:
            # A newer saved turn superseded this one. Keep the old failure
            # readable, but do not carry forward a stale stopped confirmation.
            stopped = False
        if str(snapshot.get("status") or "") != "error":
            return snapshot
        recovery = snapshot.get("recovery")
        if not isinstance(recovery, dict):
            recovery = turn_recovery.classify_failure(
                snapshot.get("error"), str(snapshot.get("mode") or "chat"))
        # A confirmed stop is terminal for this saved turn. Keep it stable
        # across refreshes, even if a transient work-state read is incomplete.
        # A different current turn still clears the old confirmation above.
        previously_confirmed = (same_saved_turn and
                                recovery.get("cleanup") == "confirmed_stopped")
        snapshot["recovery"] = turn_recovery.after_status(
            recovery,
            stopped=bool(stopped) or previously_confirmed,
            # `stopped` describes this saved turn. A separate session becoming
            # active must not erase that confirmation during the next poll;
            # recovery starters still enforce the global busy gate below.
            active=str(snapshot.get("status") or "") == "active",
        )
    except Exception:  # noqa: BLE001 - recovery metadata must not break history/live reads
        pass
    return snapshot


def _backfill_journal_turns(rows: list[dict], mode: str, session: str) -> None:
    """Join saved timelines to replies and restore failed turns missing a reply row."""
    if not session:
        return
    try:
        import live_turn
        snapshots = live_turn.session_history(None, session)
    except Exception:  # noqa: BLE001 - a missing journal must not hide chat history
        return
    by_prompt: dict[str, list[dict]] = {}
    for snapshot in snapshots:
        key = _turn_prompt_key(str(snapshot.get("prompt") or ""))
        if key:
            by_prompt.setdefault(key, []).append(snapshot)
    source = list(rows)
    rebuilt: list[dict] = []
    for index, row in enumerate(source):
        rebuilt.append(row)
        if row.get("role") != "user":
            continue
        key = _turn_prompt_key(str(row.get("text") or ""))
        matches = by_prompt.get(key) or []
        if not matches:
            continue
        snapshot = matches.pop(0)
        if _history_timestamp(row.get("_ts") or row.get("ts")) <= 0:
            row["_ts"] = _history_timestamp(snapshot.get("started_at"))
        next_user = next((pos for pos in range(index + 1, len(source))
                          if source[pos].get("role") == "user"), len(source))
        assistant_row = next((source[pos] for pos in range(index + 1, next_user)
                              if source[pos].get("role") == "assistant"), None)
        if assistant_row is not None:
            if _history_timestamp(assistant_row.get("_ts") or assistant_row.get("ts")) <= 0:
                assistant_row["_ts"] = _history_timestamp(snapshot.get("finished_at"))
            assistant_row["turn"] = _merge_journal_turn(
                assistant_row.get("turn") or _history_turn({}, mode), snapshot)
        elif str(snapshot.get("status") or "active") in {"error", "stopped"}:
            # The user prompt is already in the transcript; synthesize only its
            # missing Freeda turn from the durable journal, never resend it.
            restored = _merge_journal_turn(_history_turn({}, mode), snapshot)
            rebuilt.append({"role": "assistant", "text": "", "turn": restored,
                            "_recovered_from_journal": True})
    # Some clients rewind a prompt after a failed provider call. The live-turn
    # journal still has the exact request, and prompt_store may have its
    # system/injection disclosure, so restore that pair instead of losing the
    # entire turn after the app restarts.
    try:
        import prompt_store
        captured = prompt_store.load(session)
    except Exception:
        captured = {}
    existing = [_turn_prompt_key(str(row.get("text") or ""))
                for row in rebuilt if row.get("role") == "user"]
    for matches in by_prompt.values():
        for snapshot in matches:
            status = str(snapshot.get("status") or "")
            if status not in {"error", "stopped"}:
                continue
            prompt = str(snapshot.get("prompt") or "").strip()
            key = _turn_prompt_key(prompt)
            if not key or key in existing:
                continue
            turn_id = str(snapshot.get("id") or "")
            detail = captured.get(f"turn:{turn_id}")
            if not detail:
                try:
                    import prompt_store
                    detail = prompt_store.backfill_legacy(session, f"turn:{turn_id}", prompt)
                except Exception:
                    detail = None
            user = {"role": "user", "text": _inject.request(prompt),
                    "_ts": snapshot.get("started_at") or 0}
            if isinstance(detail, dict):
                user["prompt_details"] = detail
            rebuilt.append(user)
            rebuilt.append({"role": "assistant", "text": "",
                            "turn": _merge_journal_turn(_history_turn({}, mode), snapshot),
                            "_recovered_from_journal": True})
            existing.append(key)
    # A failed turn may be missing from the canonical transcript entirely. Its
    # prompt and recovery fold above are reconstructed from the journal, so put
    # them back at their recorded time instead of making old failures look like
    # new turns at the end of mobile history. The improved workspace applies
    # this same chronological insertion when it restores missing prompts.
    def history_order(item: dict) -> float:
        stamp = item.get("_ts") or item.get("ts")
        turn = item.get("turn") if isinstance(item.get("turn"), dict) else {}
        if not stamp:
            stamp = (turn.get("finished_at") or turn.get("response_at")
                     or turn.get("ts") or turn.get("started_at"))
        value = _history_timestamp(stamp)
        return value if value > 0 else float("inf")

    rows[:] = [row for _stamp, _index, row in sorted(
        ((history_order(row), index, row) for index, row in enumerate(rebuilt)),
        key=lambda item: (item[0], item[1]))]


def _attach_mobile_turn_metrics(rows: list[dict], mode: str, session: str = "") -> None:
    """Attach saved throughput and response times to matching mobile history turns."""
    try:
        import live_turn
        import usage_metrics

        sid = str(session or "")
        if sid.startswith(("conv:", "chat:")):
            sid = sid.split(":", 1)[1]
        sid = sid or live_turn.session_for(mode, client)
        metrics = [item for item in usage_metrics.turns()
                   if str(item.get("sid") or "") == str(sid or "")]
    except Exception:  # noqa: BLE001 - a missing metrics ledger must not hide history
        metrics = []
    used: set[int] = set()
    previous_user_at = 0.0
    for row in rows:
        if row.get("role") == "user":
            previous_user_at = _history_timestamp(row.get("_ts") or row.get("ts"))
            continue
        if row.get("role") != "assistant":
            continue
        response_at = _history_timestamp(row.get("_ts") or row.get("ts"))
        if not response_at:
            continue
        matches = sorted((abs(float(item.get("ts") or 0) - response_at), i, item)
                         for i, item in enumerate(metrics) if i not in used)
        metric = {}
        if matches and matches[0][0] < 3600:
            _, index, metric = matches[0]
            used.add(index)
        tps = float(metric.get("tps") or 0)
        estimated = False
        if tps <= 0 and previous_user_at > 0 and response_at > previous_user_at:
            try:
                import context_utils

                output_tokens = context_utils.estimate_tokens(row.get("text") or "")
                tps = context_utils.tokens_per_second(output_tokens, response_at - previous_user_at)
                estimated = tps > 0
            except Exception:  # noqa: BLE001 - throughput is optional presentation metadata
                pass
        row["_mobile_turn_meta"] = {
            "response_at": response_at,
            "tps": tps,
            "tps_estimated": bool(metric.get("est")) or estimated,
            "model": "/".join(str(metric.get(key) or "") for key in ("prov", "model")
                               if metric.get(key)),
        }


def chat_history(mode: str, limit: int = 30, session: str = "") -> list:
    """Recent user/assistant messages of the shared conversation, oldest first."""
    rows: list = []
    journal_session = ""
    if client is None:
        return rows
    if mode == "code":
        import code_backend
        conv = client._code_conversation()
        requested = str(session or "")
        if requested.startswith("conv:"):
            requested = requested[5:]
        if requested:
            conv = requested
        journal_session = str(conv)
        sent = {}
        for slot in ((code_backend._load_sessions().get(conv) or {}).get("backends") or {}).values():
            if isinstance(slot, dict):
                sent.update(slot.get("prompts") or {})
        rows_turns = code_backend.read_turns(conv)
        try:
            import live_turn
            # A turn stopped, errored or cut by a restart wrote no assistant row;
            # refold it from the journal so the phone history keeps it too.
            rows_turns = live_turn.recover_turns(None, conv, rows_turns)
        except Exception:  # noqa: BLE001 - history must still render
            rows_turns = code_backend.read_turns(conv)
        try:
            import live_turn
            import prompt_store
            captured = prompt_store.load(str(conv))
            user_texts = [_inject.request(str(row.get("content") or "")).casefold().strip()
                          for row in rows_turns if row.get("role") == "user"]
            added_missing = False
            for snapshot in live_turn.session_history(None, str(conv)):
                if str(snapshot.get("status") or "") not in {"error", "stopped"}:
                    continue
                prompt = str(snapshot.get("prompt") or "").strip()
                key = _inject.request(prompt).casefold().strip()
                if not key or any(key == old or (len(key) >= 48 and key in old)
                                  or (len(old) >= 48 and old in key) for old in user_texts):
                    continue
                detail = captured.get(f"turn:{snapshot.get('id')}")
                if not detail:
                    detail = prompt_store.backfill_legacy(
                        str(conv), f"turn:{snapshot.get('id')}", prompt)
                rows_turns.append({"backend": "opencode", "role": "user",
                                   "content": prompt, "ts": snapshot.get("started_at") or 0,
                                   "prompt_details": detail, "recovered": True})
                user_texts.append(key)
                added_missing = True
            if added_missing:
                rows_turns.sort(key=lambda row: float(row.get("ts") or 0))
                rows_turns = live_turn.recover_turns(None, conv, rows_turns)
        except Exception as exc:  # noqa: BLE001 - recovery details are optional
            log(f"missing code prompt recovery unavailable: {type(exc).__name__}")
        try:
            import prompt_store
            captured = prompt_store.load(str(conv))
            snapshots = live_turn.session_history(None, str(conv))
            for snapshot in snapshots:
                detail = captured.get(f"turn:{snapshot.get('id')}")
                prompt = _inject.request(str(snapshot.get("prompt") or "")).casefold().strip()
                if not detail or not prompt:
                    continue
                for row in rows_turns:
                    if row.get("role") != "user" or row.get("prompt_details"):
                        continue
                    key = _inject.request(str(row.get("content") or "")).casefold().strip()
                    if key and (key == prompt or (len(key) >= 48 and key in prompt)
                                or (len(prompt) >= 48 and prompt in key)):
                        row["prompt_details"] = detail
                        try:
                            code_backend.set_prompt_details(
                                conv, str(row.get("backend") or "opencode"),
                                str(row.get("content") or ""), detail)
                        except Exception:
                            pass
                        break
        except Exception as exc:  # noqa: BLE001 - prompt metadata is optional
            log(f"prompt history backfill unavailable: {type(exc).__name__}")
        # A native OpenCode transcript can preserve the complete prompt even
        # when an older canonical conversation row has no prompt_details yet.
        native_details: list[tuple[str, dict[str, Any]]] = []
        try:
            entry = code_backend._load_sessions().get(conv) or {}
            slot = (entry.get("backends") or {}).get("opencode") or {}
            native_id = str(slot.get("session") or "")
            if native_id:
                service = _project_service()
                page = service.session_transcript(native_id)
                native_items = list(page.get("items") or [])
                cursor = int(page.get("cursor") or 0)
                has_more = bool(page.get("has_more"))
                seen_cursors: set[int] = set()
                older_items: list[dict[str, Any]] = []
                while has_more and cursor not in seen_cursors:
                    seen_cursors.add(cursor)
                    older = service.transcript_page(native_id, cursor)
                    older_items.extend(older.get("items") or [])
                    next_cursor = int(older.get("cursor") or 0)
                    has_more = bool(older.get("has_more"))
                    if next_cursor == cursor:
                        break
                    cursor = next_cursor
                native_items = older_items + native_items
                native_details = [(str(item.get("text") or ""), item["prompt_details"])
                                  for item in native_items
                                  if item.get("kind") == "user"
                                  and isinstance(item.get("prompt_details"), dict)]
        except Exception as exc:  # noqa: BLE001 - native history is optional
            log(f"prompt history backfill unavailable: {type(exc).__name__}")

        claimed_native: set[int] = set()

        def native_prompt_detail(content: str):
            key = _inject.request(str(content or "").strip())
            for index, (native_text, detail) in enumerate(native_details):
                if index in claimed_native:
                    continue
                other = _inject.request(native_text)
                if key and (key == other or (len(key) >= 48 and key in other)
                            or (len(other) >= 48 and other in key)):
                    claimed_native.add(index)
                    return detail
            return None

        try:
            code_backend.backfill_prompt_details(conv, native_checked=True)
            persisted_rows = code_backend.read_turns(conv)
            persisted_by_text: dict[str, list[dict[str, Any]]] = {}
            for persisted in persisted_rows:
                if persisted.get("role") == "user" and persisted.get("prompt_details"):
                    key = _inject.request(str(persisted.get("content") or "")).casefold().strip()
                    persisted_by_text.setdefault(key, []).append(persisted["prompt_details"])
            for row in rows_turns:
                if row.get("role") != "user" or row.get("prompt_details"):
                    continue
                key = _inject.request(str(row.get("content") or "")).casefold().strip()
                if key and persisted_by_text.get(key):
                    row["prompt_details"] = persisted_by_text[key][0]
        except Exception as exc:  # noqa: BLE001 - history remains readable
            log(f"prompt metadata migration unavailable: {type(exc).__name__}")

        for row in rows_turns:
            text = str(row.get("content") or "")
            files: list = []
            if row.get("role") == "user":
                existing_detail = row.get("prompt_details")
                legacy_placeholder = (isinstance(existing_detail, dict)
                                      and not str(existing_detail.get("system_prompt") or "").strip()
                                      and "not saved" in str(existing_detail.get("system_note") or "").lower())
                if not isinstance(existing_detail, dict) or legacy_placeholder:
                    detail = native_prompt_detail(text)
                    if detail:
                        row["prompt_details"] = detail
                        try:
                            code_backend.set_prompt_details(
                                conv, str(row.get("backend") or "opencode"), text, detail)
                        except Exception:
                            pass
                text = code_backend.user_request(text, sent)
                # The prompt the model saw carries a trailing <attachments>
                # block; the owner's words and their thumbnails are what a
                # phone bubble shows.
                text, files = attachments.split(text)
            # A failed turn has no answer text, but its fold (blocks) still holds
            # the narration and the failure, so keep it rather than dropping it.
            has_fold = row.get("role") == "assistant" and bool(row.get("blocks"))
            if (text or files or has_fold) and row.get("role") in ("user", "assistant"):
                out = {"role": row["role"], "text": text,
                       "_ts": _history_timestamp(row.get("ts") or row.get("_ts"))}
                if row.get("role") == "user" and isinstance(row.get("prompt_details"), dict):
                    out["prompt_details"] = row["prompt_details"]
                if files:
                    out["files"] = [_file_chip(f) for f in files]
                if row.get("role") == "assistant":
                    turn = _history_turn(row, mode)
                    if turn:
                        out["turn"] = turn
                rows.append(out)
    else:
        if session:
            import freeda_sessions
            name = str(session)
            if name.startswith("chat:"):
                name = name[5:]
            path = freeda_sessions.session_path(name)
        else:
            client.sync_shared_chat()
            path = client.active_session_path()
        try:
            import live_turn
            journal_session = (Path(path).stem if session
                               else live_turn.session_for(mode, client))
        except Exception:  # noqa: BLE001 - journal enrichment is optional
            journal_session = ""
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except (OSError, TypeError):
            lines = []
        try:
            import prompt_store
            prompt_details_by_anchor = prompt_store.load(Path(path).stem) if path else {}
        except Exception:  # noqa: BLE001 - prompt details are optional history metadata
            prompt_details_by_anchor = {}
        for line in lines:
            try:
                entry = json.loads(line) or {}
                msg = entry.get("message") or {}
            except (ValueError, AttributeError):
                continue
            text = _plain(msg.get("content")).strip()
            if text and msg.get("role") in ("user", "assistant"):
                if msg.get("role") == "user":
                    anchor = str(entry.get("id") or "")
                    detail = prompt_details_by_anchor.get(anchor)
                    if not isinstance(detail, dict):
                        try:
                            import prompt_store
                            detail = prompt_store.backfill_legacy(Path(path).stem, anchor, text)
                            prompt_details_by_anchor[anchor] = detail
                        except Exception:
                            detail = None
                    text = _inject.request(text)
                if text:
                    out = {"role": msg["role"], "text": text,
                           "_ts": _history_timestamp(entry.get("ts") or entry.get("timestamp"))}
                    if msg.get("role") == "user":
                        if isinstance(detail, dict):
                            out["prompt_details"] = detail
                    if msg.get("model") or entry.get("model"):
                        out["_model"] = msg.get("model") or entry.get("model")
                    # Every finished turn keeps its fold, chat modes included, so
                    # the portrait and mode read at the start of each turn.
                    if msg.get("role") == "assistant":
                        out["turn"] = _history_turn(msg, mode)
                    rows.append(out)
    # Prompt metadata may have been captured before a failed turn reached the
    # transcript. Match its dedicated-store record back to the user turn here;
    # the prompt itself is deliberately never written into the event journal.
    if journal_session:
        try:
            import live_turn
            import prompt_store
            saved = prompt_store.load(str(journal_session))
            for snapshot in live_turn.session_history(None, str(journal_session)):
                detail = saved.get(f"turn:{snapshot.get('id')}")
                prompt = _inject.request(str(snapshot.get("prompt") or "")).casefold().strip()
                if not detail or not prompt:
                    continue
                for row in rows:
                    if row.get("role") != "user" or row.get("prompt_details") or row.get("promptDetails"):
                        continue
                    candidate = _inject.request(str(row.get("text") or "")).casefold().strip()
                    if candidate and (candidate == prompt or
                                      (len(candidate) >= 48 and candidate in prompt) or
                                      (len(prompt) >= 48 and prompt in candidate)):
                        row["prompt_details"] = detail
                        row["promptDetails"] = detail
                        break
        except Exception as exc:  # noqa: BLE001 - history should remain available
            log(f"prompt journal merge unavailable: {type(exc).__name__}")
    _backfill_journal_turns(rows, mode, journal_session)
    if limit > 0:
        rows = rows[-limit:]
    import hashlib
    for row in rows:
        identity = "\0".join((str(session or journal_session), str(row.get("role") or ""),
                              str(row.get("_ts") or ""), str(row.get("text") or "")))
        row["history_id"] = hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:20]
    _attach_mobile_turn_metrics(rows, mode, journal_session or session)
    for row in rows:
        if row["role"] == "assistant":
            row["html"] = assistant._to_html(row["text"])
            turn = row.get("turn")
            if isinstance(turn, dict):
                meta = row.get("_mobile_turn_meta") or {}
                if (row.get("_model") or meta.get("model")) and not turn.get("model"):
                    turn["model"] = str(row.get("_model") or meta.get("model"))
                turn["response_at"] = meta.get("response_at") or row.get("_ts") or turn.get("ts")
                turn["tps"] = meta.get("tps", 0)
                turn["tps_estimated"] = bool(meta.get("tps_estimated"))
        else:
            row["text"], files = attachments.split(row["text"])
            if files:
                row["files"] = [_file_chip(f) for f in files]
        row.pop("_ts", None)
        row.pop("_model", None)
        row.pop("_mobile_turn_meta", None)
    return rows


def _history_session(mode: str) -> str:
    """Stable bridge history key for the currently selected chat or code session."""
    if client is None:
        return ""
    if mode == "code":
        try:
            return "conv:" + str(client._code_conversation())
        except Exception:
            return ""
    try:
        return "chat:" + Path(client.active_session_path() or "").name
    except Exception:
        return ""


_FLIGHTS: dict = {}
_FLIGHTS_LOCK = threading.Lock()


def _single_flight(key, fn, *args):
    """Run ``fn`` once for concurrent callers with the same ``key``.

    Phones re-ask for history/chats after a timeout or reconnect while the first
    (CPU-heavy) read is still running; each extra read held the GIL and starved
    the event loop until heartbeats failed. Joiners share the in-flight result;
    nothing is cached after it finishes, so a later call always reads fresh.
    """
    with _FLIGHTS_LOCK:
        flight = _FLIGHTS.get(key)
        leader = flight is None
        if leader:
            flight = _FLIGHTS[key] = {"done": threading.Event()}
    if not leader:
        flight["done"].wait()
        if "error" in flight:
            raise flight["error"]
        return flight["result"]
    try:
        flight["result"] = fn(*args)
        return flight["result"]
    except BaseException as exc:
        flight["error"] = exc
        raise
    finally:
        with _FLIGHTS_LOCK:
            _FLIGHTS.pop(key, None)
        flight["done"].set()


def chat_history_page(mode: str, cursor: int = 0, session: str = "",
                      turns_per_page: int = 8) -> dict:
    """Read a page of whole turns from the bridge's authoritative transcript."""
    target = str(session or _history_session(mode) or "")
    rows = _single_flight(("history", mode, target), chat_history, mode, 0, target)
    total = len(rows)
    try:
        shown = max(0, min(total, int(cursor)))
    except (TypeError, ValueError):
        shown = 0
    end = total - shown if shown else total
    starts = [i for i, row in enumerate(rows[:end]) if row.get("role") == "user"]
    try:
        page_turns = max(1, min(32, int(turns_per_page)))
    except (TypeError, ValueError):
        page_turns = 8
    start = starts[max(0, len(starts) - page_turns)] if starts else 0
    page = rows[start:end]
    return {"ok": True, "messages": page, "session": target,
            "cursor": total - start, "has_more": start > 0,
            "loaded_messages": len(page), "total_messages": total}


def _stage_phone_files(raw) -> list:
    """Save files sent from the phone where every brain can read them."""
    files = []
    for item in (raw if isinstance(raw, list) else [])[:MAX_PHONE_FILES]:
        if isinstance(item, dict) and item.get("data"):
            files.append(attachments.stage(str(item.get("name") or ""), str(item["data"]),
                                           str(item.get("mime") or "")))
    return files


# ---------------------------------------------------------------------------
# Chats and projects
# ---------------------------------------------------------------------------
# The phone follows the desktop's open chat until it opens or starts one of its
# own; "Follow desktop" goes back. Projects are the code folders: opening a
# project session makes it the current code conversation for both devices,
# because the code folder and conversation are shared settings.
_PROJECTS = None
_CHAT_FIELDS = ("name", "title", "age", "subtitle", "preview", "turns", "updated", "provider")
_SESSION_FIELDS = ("id", "title", "subtitle", "age", "updated", "kind", "directory")


def _project_service():
    global _PROJECTS
    if _PROJECTS is None:
        import workspace
        _PROJECTS = workspace._OpenCodeProjectService()
    return _PROJECTS


def _chat_state() -> dict:
    active = Path(client.active_session_path() or "").name if client else ""
    return {"following": bool(getattr(client, "follow_lead", True)), "active": active}


def _live_session(params: dict | None = None) -> str | None:
    """The journal session the phone is showing.

    An explicit ``session`` wins; otherwise resolve the conversation this
    bridge's own turns are journaled under for the current mode, so a turn
    running in another chat is never read as this one's. The desktop resolves
    the same key in ``WorkspaceApi._live_view_session`` (decision 0041).
    """
    try:
        import live_turn

        explicit = str((params or {}).get("session") or "").strip()
        if explicit:
            if explicit.startswith(("conv:", "chat:")):
                explicit = explicit.split(":", 1)[1]
            return explicit
        return live_turn.session_for(phone_mode(), client) or None
    except Exception:  # noqa: BLE001 - a bad lookup must not break the socket
        return None


def list_chats(limit: int = 60) -> dict:
    import freeda_sessions
    if client is not None:
        client.sync_shared_chat()
    state = _chat_state()
    rows = []
    for row in freeda_sessions.list_sessions()[:limit]:
        item = {k: row.get(k) for k in _CHAT_FIELDS}
        item["active"] = row.get("name") == state["active"]
        rows.append(item)
    return {"chats": rows, **state}


def _chat_result() -> dict:
    mode = phone_mode()
    page = chat_history_page(mode)
    return {**page, "modes": modes_info(), **_chat_state()}


def open_chat(name: str) -> dict:
    import freeda_sessions
    name = str(name or "")
    if not name or Path(name).name != name:
        raise ValueError("invalid chat name")
    path = freeda_sessions.session_path(name)
    if not path.is_file():
        raise ValueError("That chat no longer exists.")
    client.follow_lead = False
    client.resume_session(path)
    _save_phone_state(chat=str(path), follow=False)
    if phone_mode() == "code":
        set_phone_mode("chat")
    return _chat_result()


def new_chat() -> dict:
    """A fresh transcript for the phone alone (the desktop's chat is untouched)."""
    from local_qwen_client import _agent
    folder = Path(_agent().SESSION_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"freeda-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    while path.exists():
        time.sleep(1)
        path = folder / f"freeda-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    path.touch()
    client.follow_lead = False
    client.resume_session(path)
    _save_phone_state(chat=str(path), follow=False)
    return _chat_result()


def follow_desktop() -> dict:
    client.unpin_resumed()
    client.follow_lead = True
    _save_phone_state(chat=None, follow=True)
    client.sync_shared_chat()
    return _chat_result()


def restore_phone_chat() -> None:
    """After a bridge restart, return to the chat the phone had open."""
    if client is None:
        return
    state = _phone_state()
    if state.get("follow", True):
        return
    client.follow_lead = False
    chat = state.get("chat")
    if chat and Path(chat).is_file():
        try:
            client.resume_session(Path(chat))
        except Exception as exc:
            log(f"could not reopen the phone's chat: {exc}")


def list_projects() -> dict:
    import code_backend
    current = os.path.realpath(code_backend.workdir())
    try:
        rows = _project_service().list_projects().get("projects") or []
        error = ""
    except Exception as exc:
        rows, error = [], str(exc)
    # One folder can map to more than one OpenCode project (a git project and a
    # directory project share a canonical path). Fold those into a single row
    # keyed by the real path and keep every id, so the drawer never renders two
    # rows with the same key and no session is lost.
    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        real = os.path.realpath(r.get("path") or "")
        if real in seen:
            continue
        seen.add(real)
        ids = [i for i in (r.get("ids") or []) if i]
        pid = r.get("id") or ""
        if pid and pid not in ids:
            ids.insert(0, pid)
        out.append({"id": pid, "ids": ids, "name": r.get("name") or "",
                    "path": r.get("path") or "", "current": real == current})
    # Folders Freeda has run code turns in, even without an OpenCode project.
    for path in [current, *(code_backend.settings().get("conversations") or {})]:
        real = os.path.realpath(path)
        if real not in seen and os.path.isdir(real):
            seen.add(real)
            out.append({"id": "", "ids": [], "name": os.path.basename(real) or real,
                        "path": real, "current": real == current})
    out.sort(key=lambda r: (not r["current"], r["name"].lower()))
    return {"projects": out, "error": error}


def project_sessions(project_id: str, path: str, limit: int = 40, ids: str = "") -> dict:
    import code_backend
    import workspace
    wanted = str(ids or "").strip() or str(project_id or "").strip()
    data = {"sessions": []}
    if wanted:
        try:
            data = _project_service().list_sessions(wanted)
        except Exception as exc:
            log(f"project sessions: {exc}")
    workspace.weave_code_conversations(data, path)
    conv = code_backend.conversation()
    entry = code_backend._load_sessions().get(conv) or {}
    oc = str(((entry.get("backends") or {}).get("opencode") or {}).get("session") or "")
    rows = []
    for row in (data.get("sessions") or [])[:limit]:
        item = {k: row.get(k) for k in _SESSION_FIELDS}
        item["active"] = row.get("id") in (oc, workspace.CONV_PREFIX + conv) and bool(row.get("id"))
        rows.append(item)
    return {"sessions": rows}


def open_project_session(session_id: str, path: str) -> dict:
    """Continue a project session in code mode (shared with the desktop)."""
    import code_backend
    import workspace
    session_id = str(session_id or "")
    if session_id.startswith(workspace.CONV_PREFIX):
        code_backend.adopt_conversation(session_id[len(workspace.CONV_PREFIX):], path)
    elif session_id:
        svc = _project_service()
        page = svc.session_transcript(session_id)
        if isinstance(page, dict) and str(page.get("parentID") or ""):
            # A subagent child session is read-only; opening it would link the
            # child and move the conversation's session pointer (incident 001).
            raise ValueError("that is a subagent session; open its parent session instead")
        conv, _ = code_backend.adopt("opencode", session_id, path)
        code_backend.sync_native(conv, "opencode", svc.native_rows(svc.cached_messages(session_id)))
    elif path:
        code_backend.set_folder(path)
    else:
        raise ValueError("a session or folder is required")
    # Code turns would otherwise go to the pinned chat's conversation.
    client.unpin_resumed()
    client.follow_lead = False
    _save_phone_state(chat=None, follow=False, mode="code")
    return _chat_result()


# ---------------------------------------------------------------------------
# Phones and approval cards
# ---------------------------------------------------------------------------
PHONES: set = set()
PENDING_APPROVALS: dict = {}
BRIDGE_LOOP = None
TURN_LOCK = asyncio.Lock()
# Turns run concurrently across principals: the owner keeps TURN_LOCK and the
# shared client, while each resolved non-owner principal (a Telegram family or
# partner) gets its own client and lock, so one person's turn neither waits on
# nor shares per-turn state with another's.
_PRINCIPAL_LOCKS: dict = {}
_PRINCIPAL_CLIENTS: dict = {}


def _turn_lock(principal) -> asyncio.Lock:
    """The lock that serialises this principal's own turns (owner -> TURN_LOCK)."""
    key = _access.principal_key(principal)
    if key == "owner":
        return TURN_LOCK
    lock = _PRINCIPAL_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _PRINCIPAL_LOCKS[key] = lock
    return lock


def _client_for(principal):
    """The model client for this turn: the shared one for the owner, a private
    one per non-owner principal (its own per-turn state, transcript and abort)."""
    key = _access.principal_key(principal)
    if key == "owner":
        return client
    existing = _PRINCIPAL_CLIENTS.get(key)
    if existing is not None:
        return existing
    try:
        made = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - report as a missing client downstream
        log(f"Failed to initialize a client for {key}: {exc}")
        return None
    # A private principal never publishes or follows the owner's shared chat;
    # their transcript is keyed to them inside the client.
    made.share_role = "none"
    made.follow_lead = False
    _PRINCIPAL_CLIENTS[key] = made
    return made


def any_turn_active() -> bool:
    """True while any turn is running, owner or principal."""
    if TURN_LOCK.locked():
        return True
    return any(lock.locked() for lock in _PRINCIPAL_LOCKS.values())


def _abort_active_turns() -> None:
    """Ask every in-flight turn to stop so its backend tears down its work.

    Closing the live journal is not the same as stopping the work, so before a
    restart re-execs it cancels the active client; a code turn then stops its
    OpenCode process tree (incident 009, docs/INCIDENTS.md). Best-effort.
    """
    clients = []
    if client is not None:
        clients.append(client)
    clients.extend(_PRINCIPAL_CLIENTS.values())
    for active in clients:
        abort = getattr(active, "abort", None)
        if callable(abort):
            try:
                abort()
            except Exception:  # noqa: BLE001 - a stop must not break the restart
                pass


def _dumps(obj) -> str:
    return json.dumps(obj, default=str)


async def _broadcast(frame: dict) -> None:
    text = _dumps(frame)
    for ws in list(PHONES):
        try:
            await ws.send(text)
        except Exception:
            PHONES.discard(ws)


# ---------------------------------------------------------------------------
# PID handover: the bridge restarts itself, in place
# ---------------------------------------------------------------------------
# The bridge is the parent of every agent it runs, so an agent can never kill
# it to pick up new code without killing itself. Instead the bridge publishes
# its PID and re-executes itself on request: os.execv keeps the PID and the
# children, so the in-flight turn can finish and answer first.
SERVER = None
RESTARTING = False

# A requested in-place restart waits for in-flight turns so a long answer is
# never cut mid-stream. This cap is a safety valve for a genuinely stuck turn;
# set it to 0 to wait indefinitely, or to another number of seconds to restart
# anyway after that long. (The old 120s cap cut any turn that ran longer.)
RESTART_MAX_WAIT = float(os.environ.get("FREEDA_BRIDGE_RESTART_MAX_WAIT") or 1800)
# If the wait cap elapses with a turn still running, the bridge stops the active
# turn and gives its backend this long to tear down the process tree before it
# re-execs (incident 009, docs/INCIDENTS.md).
RESTART_CLEANUP_WAIT = float(
    os.environ.get("FREEDA_BRIDGE_RESTART_CLEANUP_WAIT") or 10)


def _write_pidfile() -> None:
    try:
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")
    except OSError as exc:
        log(f"Could not write {PID_FILE}: {exc}")


def _clear_pidfile() -> None:
    try:
        if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink()
    except (OSError, ValueError):
        pass


def bridge_info() -> dict:
    return {
        "pid": os.getpid(),
        "python": sys.executable,
        "script": str(Path(__file__).resolve()),
        "args": sys.argv[1:],
        "startedAt": STARTED_AT,
        "uptime": round(time.time() - STARTED_AT, 1),
        "pidFile": str(PID_FILE),
        "port": PORT,
        "phones": len(PHONES),
        "busy": any_turn_active(),
        "restarting": RESTARTING,
    }


def _exec_self() -> None:
    """Replace this process with a fresh bridge, keeping the PID.

    The PID file is intentionally left in place: os.execv keeps the PID, so the
    file still identifies the live bridge across the restart. Clearing it here
    would leave a running-but-unreachable process with no way to find it.
    """
    log("Re-executing the bridge now")
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])


async def _restart_soon(reason: str, delay: float) -> None:
    global RESTARTING
    log(f"Restart requested ({reason}); waiting for the current turn")
    await _broadcast({"type": "event", "name": "bridge_restarting",
                      "data": {"reason": reason, "pid": os.getpid()}})
    # Let the reply that asked for this reach the phone, then wait out the turn.
    # A long turn must finish first (it would otherwise be cut mid-stream); the
    # cap only fires for a turn that is genuinely stuck.
    await asyncio.sleep(max(0.2, delay))
    deadline = None if RESTART_MAX_WAIT <= 0 else time.monotonic() + RESTART_MAX_WAIT
    waited = 0.0
    while any_turn_active() and (deadline is None or time.monotonic() < deadline):
        await asyncio.sleep(0.5)
        waited += 0.5
        if waited % 30 == 0:
            log(f"Restart waiting: a turn has been active for {waited:.0f}s")
    if any_turn_active():
        # The cap elapsed with work still running: stop the active turn so its
        # backend tears down its process tree, then give cleanup a bounded
        # interval before re-exec (incident 009, docs/INCIDENTS.md).
        log(f"Restart wait of {RESTART_MAX_WAIT:.0f}s elapsed with a turn still "
            "active; stopping it before restart")
        _abort_active_turns()
        cleanup_deadline = time.monotonic() + RESTART_CLEANUP_WAIT
        while any_turn_active() and time.monotonic() < cleanup_deadline:
            await asyncio.sleep(0.5)
        if any_turn_active():
            log("Restart proceeding with a turn still active; restarting anyway")
    else:
        log("Restart proceeding: no turn in flight")
    # Close this bridge's own in-flight turn(s) with a neutral note before the
    # re-exec. Without it the turn is left ``active`` and the fresh image's
    # same-PID reconcile marks it ``stopped`` with "interrupted (the process
    # running it exited)", which every window shows as a *Turn error*. An
    # in-place restart must never read as a failure (incident 005). The desktop
    # already does this in ``WorkspaceApi.finish_live_turns_for_restart``; a
    # phone or orb turn cut by a *bridge* restart can only be closed here.
    try:
        import live_turn

        live_turn.finish_all_local("stopped", note="the bridge restarted")
    except Exception:  # noqa: BLE001 - a close must not stop the restart
        pass
    if SERVER is not None:
        SERVER.close()
        try:
            await asyncio.wait_for(SERVER.wait_closed(), timeout=5)
        except asyncio.TimeoutError:
            pass
    _exec_self()


async def _reflection_loop() -> None:
    """Write the owner's daily reflection once its scheduled hour passes.

    The summary is built from state Freeda already keeps, so this needs no model
    call and no session. Polling is cheap and idempotent: ``maybe_run`` does
    nothing until the local hour is reached and does nothing once the day is
    saved. A failure is logged and retried on the next tick, never fatal.
    """
    from freeda_core import reflection

    # Let startup settle (API, telegram, the phone socket) before the first ask.
    await asyncio.sleep(20)
    while True:
        try:
            if reflection.enabled():
                written = await asyncio.to_thread(reflection.maybe_run)
                if written:
                    log(f"🧠 Daily reflection saved for {written.get('date')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            log(f"Reflection skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(900)


async def _career_loop() -> None:
    """Run the owner's daily career briefing once its scheduled hour passes.

    The run itself is ``freeda_core.career.daily`` (search, score, one briefing);
    it is idempotent per local day and never opens an approval card. A failure is
    logged and retried on the next tick, never fatal to the bridge.
    """
    from freeda_core import career as career_agent

    # Let startup settle (API, telegram, the phone socket) before the first ask.
    await asyncio.sleep(25)
    while True:
        try:
            if career_agent.enabled():
                from freeda_core.career import daily

                def _notify(notice: dict) -> None:
                    import recent_notices

                    recent_notices.emit([notice], push=push_event)

                written = await asyncio.to_thread(daily.maybe_run, notify=_notify)
                if written:
                    log(f"💼 Career briefing saved for {written.get('day')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            log(f"Career run skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(900)


async def _pm_loop() -> None:
    """Write the optional daily AK5 board briefing and send one notice."""
    from freeda_core import ak5

    await asyncio.sleep(30)
    while True:
        try:
            if ak5.enabled():
                def _notify(notice: dict) -> None:
                    import recent_notices

                    recent_notices.emit([notice], push=push_event)

                written = await asyncio.to_thread(
                    ak5.maybe_write_pm_briefing, notify=_notify)
                if written:
                    log("📋 Project-management briefing saved")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - optional scheduler must not die
            log(f"Project-management briefing skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(900)


async def _brief_loop() -> None:
    """Write the optional daily brief at its hour and send one notice.

    Before composing, it runs the career agent if it is due, so "Career
    Discovery" reflects today. The brief is built from state Freeda already keeps,
    so it needs no model call and no session; a failure is logged and retried on
    the next tick, never fatal.
    """
    from freeda_core import brief

    await asyncio.sleep(20)
    while True:
        try:
            if brief.enabled():
                try:
                    from freeda_core import career as career_agent

                    if career_agent.enabled():
                        from freeda_core.career import daily

                        await asyncio.to_thread(daily.maybe_run)
                except Exception as exc:  # noqa: BLE001 - the brief must still be written
                    log(f"Daily-brief career trigger skipped: {type(exc).__name__}: {exc}")

                def _notify(notice: dict) -> None:
                    import recent_notices

                    recent_notices.emit([notice], push=push_event)

                written = await asyncio.to_thread(brief.maybe_run, notify=_notify)
                if written:
                    log(f"🌅 Daily brief saved for {written.get('day')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            log(f"Daily brief skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(900)


async def _on_mpesa_ingest(row) -> None:
    """A live banner for a freshly stored M-PESA transaction (R2).

    Runs from the M-PESA gateway after ingestion. The notice carries derived
    fields only (type, amount, counterparty), never the SMS body.
    """
    import recent_notices

    notice = recent_notices.banking_notice(row)
    if notice:
        recent_notices.emit([notice], push=push_event,
                            notify=recent_notices.desktop_notify)


def _poll_banking_notices() -> int:
    """Sync forwarded M-PESA SMS, then banner genuinely new transactions.

    Runs in a worker thread from the notices loop: read-only on the Messages
    database, idempotent on the store. Returns how many banners were emitted.
    """
    import mpesa_messages
    import recent_notices

    if not mpesa_messages.enabled():
        return 0
    result = mpesa_messages.sync()
    references = result.get("new_references") or []
    if not references:
        return 0
    notices = recent_notices.transaction_notices(references)
    if notices:
        recent_notices.emit(notices, push=push_event,
                            notify=recent_notices.desktop_notify)
    return len(notices)


async def _notices_loop() -> None:
    """Poll the recent-updates sources and banner whatever is new (R2).

    Off unless ``FREEDA_RECENT_UPDATES`` is on. Banking arrives event-driven
    from the phone gateway; the Messages reader is synced here (read-only) so
    forwarded M-PESA SMS earn a banner too, and this loop covers mail and Jira.
    The first poll seeds the state silently, so enabling the feature never
    replays the backlog.
    """
    import recent_notices

    # Let startup settle (API, telegram, the phone socket) before the first ask.
    await asyncio.sleep(45)
    while True:
        try:
            if recent_notices.enabled():
                await asyncio.to_thread(_poll_banking_notices)
                await asyncio.to_thread(
                    recent_notices.poll_and_emit, None, push_event,
                    recent_notices.desktop_notify)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop must never die
            log(f"Notices skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(recent_notices.interval())


# ---------------------------------------------------------------------------
# Owner reminders (EV2): fire each due reminder once, through the notice sinks.
# ---------------------------------------------------------------------------
_REMINDERS_INTERVAL = 30.0


def _announce_reminder(item: dict) -> None:
    """Publish ``reminder.due`` to the owner's hooks (the bus is off by default)."""
    from freeda_core import events

    events.emit("reminder.due", reminder=item)


def _deliver_reminder(item: dict) -> None:
    """Banner + phone push for one due reminder."""
    import recent_notices

    notice = {
        "label": "Reminder",
        "detail": str(item.get("text") or "")[:120],
        "tone": "warning",
        "icon": "bell",
        "source": "Reminder",
    }
    recent_notices.emit([notice], push=push_event,
                        notify=recent_notices.desktop_notify)


async def _reminders_loop() -> None:
    """Fire each due reminder once: an event + a banner + a phone push (EV2).

    Off unless ``FREEDA_REMINDERS_LOOP`` is on. The reminders file is shared, so a
    reminder added on any surface fires here, in the bridge, whichever process
    created it.
    """
    from freeda_core import reminders

    await asyncio.sleep(45)  # let startup settle, like _notices_loop
    while True:
        try:
            if reminders.loop_enabled():
                await asyncio.to_thread(
                    reminders.fire_due,
                    announce=_announce_reminder, deliver=_deliver_reminder)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop must never die
            log(f"Reminders skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(_REMINDERS_INTERVAL)


def request_restart(reason: str = "requested", delay: float = 1.0) -> bool:
    """Schedule an in-place restart. False if one is already on its way."""
    global RESTARTING
    if RESTARTING or BRIDGE_LOOP is None:
        return False
    RESTARTING = True
    asyncio.run_coroutine_threadsafe(_restart_soon(reason, delay), BRIDGE_LOOP)
    return True


def signal_restart() -> int:
    """From another process: ask the running bridge to restart. Returns its PID."""
    pid = _running_bridge_pid()
    if not pid:
        return 0
    os.kill(pid, signal.SIGHUP)
    return pid


def _approval_sink(payload: dict) -> bool:
    """Show a code-mode permission prompt on the device that owns the turn."""
    # A desktop turn the phone chose to work from must show its cards here.
    try:
        import approval_relay
        owner = approval_relay.owner(_access.effective())
        if owner == approval_relay.SURFACE_TELEGRAM:
            # Telegram runs in this process, so its card goes straight out
            # rather than through the relay files.
            import telegram_bridge
            if telegram_bridge.show_card(payload, _access.effective()):
                log(f"Approval sent to Telegram: {payload.get('title')!r} "
                    f"({payload['id']})")
                return True
        elif owner and owner != approval_relay.SURFACE_PHONE:
            if approval_relay.delegate(payload, owner, approvals.DEFAULT_TIMEOUT):
                log(f"Approval handed to {owner}: {payload.get('title')!r} "
                    f"({payload['id']})")
                return True
    except Exception as exc:  # noqa: BLE001 - fall back to the local card
        log(f"Approval relay unavailable: {type(exc).__name__}: {exc}")
    if BRIDGE_LOOP is None or not PHONES:
        return False
    PENDING_APPROVALS[payload["id"]] = payload
    asyncio.run_coroutine_threadsafe(
        _broadcast({"type": "event", "name": "approval", "data": payload}), BRIDGE_LOOP)
    log(f"Approval sent to phone: {payload.get('title')!r} ({payload['id']})")
    return True


def _approval_closed(request_id: str, reason: str) -> None:
    PENDING_APPROVALS.pop(request_id, None)
    try:
        import approval_relay
        approval_relay.withdraw(request_id)
    except Exception:  # noqa: BLE001 - a missing relay file is fine
        pass
    if BRIDGE_LOOP is not None:
        asyncio.run_coroutine_threadsafe(
            _broadcast({"type": "event", "name": "approval_closed",
                        "data": {"id": request_id, "reason": reason}}), BRIDGE_LOOP)


try:
    approvals.BROKER.set_sink(_approval_sink)
    approvals.BROKER.on_close(_approval_closed)
except Exception as e:
    log(f"WARNING: approval cards unavailable: {e}")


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


async def _reply(websocket, req_id, ok=True, result=None, error=None) -> bool:
    """Answer one phone request. A dead socket is logged, never raised."""
    frame = {"type": "res", "id": req_id, "ok": ok}
    if result is not None:
        frame["result"] = result
    if error is not None:
        frame["error"] = error
    try:
        await websocket.send(_dumps(frame))
        return True
    except Exception as exc:
        # The phone slept or changed network mid-turn. The answer is already in
        # the session file, so the phone picks it up when it reloads history.
        log(f"reply for req={req_id} did not reach the phone: "
            f"{type(exc).__name__}: {exc}")
        return False


async def run_turn(text: str, mode: str, source: str = "phone", emit=None,
                   write=None, principal=None, session=None) -> dict:
    """One turn on the client for ``principal``, shared by every surface.

    ``emit(name, payload)`` streams events to a surface UI (the phone passes a
    websocket sender); ``write`` persists a mid-turn mode switch for that
    surface. ``principal`` is who is asking: Telegram resolves it per sender so
    memory, sessions, live turn and tool policy are per person; the phone leaves
    it None and keeps the owner's own path. Turns for different principals run
    concurrently -- the owner keeps the shared client and lock, each non-owner
    principal gets its own. Returns the reply and the routing the model
    reported. Raises RuntimeError when the client is missing or the reply is
    empty, so each caller can phrase its own error.
    """
    quick = _identity_reply(principal, text)
    if quick is not None:
        import live_turn
        turn_id = live_turn.begin(text, source, mode, principal=principal,
                                  session=session)
        live_turn.finish(turn_id, "complete", reply=quick)
        log(f"=== TURN START source={source} mode={mode} (identity) ===")
        return {"reply": quick, "mode": mode, "route": "identity",
                "provider": None, "model": None}
    active = _client_for(principal)
    if active is None:
        raise RuntimeError("The model client failed to start.")
    async with _turn_lock(principal):
        modes = modes_for(mode)
        import live_turn
        if not session:
            session = live_turn.session_for(mode, active)
        turn_id = live_turn.begin(text, source, mode, principal=principal,
                                  session=session)
        log(f"=== TURN START source={source} mode={mode} ===")
        # Freeda's switch_mode lands here, so a switch moves the surface's own
        # mode and its selector, never the desktop's toggles.
        landed = {"mode": mode}

        def apply_mode(new_mode: str) -> None:
            landed["mode"] = (write or _keep_mode)(new_mode)

        last_phase = {"value": ""}

        def forward(kind, payload):
            if kind not in FORWARDED_EVENTS:
                return
            # Prompt text is persisted in the dedicated prompt store, not the
            # live event journal; forward it to the active phone UI only.
            if kind == "prompt_details":
                try:
                    import prompt_store
                    if isinstance(payload, dict):
                        prompt_store.append(str(session), f"turn:{turn_id}", payload)
                except Exception as exc:  # noqa: BLE001 - disclosure persistence must not stop a turn
                    log(f"prompt details save failed: {type(exc).__name__}")
                if emit is not None:
                    emit(kind, _wire_event(kind, payload))
                return
            live_turn.event(turn_id, kind, payload)
            # A stop requested from another surface aborts this turn.
            if live_turn.stop_requested(turn_id):
                abort = getattr(active, "abort", None)
                if callable(abort):
                    threading.Thread(target=abort, daemon=True).start()
            if emit is not None:
                emit(kind, _wire_event(kind, payload))
                # One explicit status per phase change, so the phone does not
                # have to infer "tool vs reasoning vs responding" from the last
                # chunk it happened to receive.
                status = live_turn.phase_for(kind, payload)
                if status and status["phase"] != last_phase["value"]:
                    last_phase["value"] = status["phase"]
                    # Label only: the bar names the process, not its arguments.
                    emit("status", {key: value for key, value in status.items()
                                    if key != "detail"})

        try:
            forward("state", {"name": "thinking"})
            forward("route", {"label": ctx.label_for_mode(mode)})
            with surface.claim(source, read=lambda: landed["mode"],
                               write=apply_mode, emit=push_event):
                system = _system_prompt()
                note = _principal_note(principal)
                if note:
                    system = f"{system}\n\n{note}"
                chat_kwargs = {"modes": modes, "on_event": forward}
                if principal is not None:
                    chat_kwargs["principal"] = principal
                res = await asyncio.to_thread(
                    active.chat,
                    [{"role": "system", "content": system},
                     {"role": "user", "content": assistant.clip_prompt(text)}],
                    **chat_kwargs)
            reply = (res["choices"][0]["message"].get("content") or "").strip()
            if not reply:
                raise RuntimeError("The model returned an empty reply")
        except Exception as exc:
            live_turn.finish(turn_id, "error", error=f"{type(exc).__name__}: {exc}")
            if emit is not None:
                emit("status", {"phase": "error", "label": "Failed"})
            raise
        log(f"=== TURN END source={source} reply_len={len(reply)} ===")
        live_turn.finish(turn_id, "complete", reply=reply)
        if emit is not None:
            emit("status", {"phase": "complete", "label": "Completed"})
        return {"reply": reply, "mode": landed["mode"], "route": res.get("route"),
                "provider": res.get("provider"), "model": res.get("model")}


def _keep_mode(mode: str) -> str:
    """Default mode writer: a surface with no store of its own keeps the value."""
    return str(mode or "")


async def run_chat(websocket, req_id, text: str, mode: str, session=None) -> None:
    """One phone turn on the bridge's own client, streaming events to the phone."""
    if client is None:
        await _reply(websocket, req_id, False, error="The model client failed to start.")
        return
    if TURN_LOCK.locked():
        await _reply(websocket, req_id, False, error="Freeda is still working on your last message.")
        return
    log(f"=== CHAT START req={req_id} mode={mode} ===")
    loop = asyncio.get_running_loop()

    def emit(kind, payload):
        frame = {"type": "event", "id": req_id, "name": kind, "data": payload}
        loop.call_soon_threadsafe(asyncio.ensure_future, _send_safe(websocket, frame))

    try:
        result = await run_turn(text, mode, source="phone", emit=emit,
                                write=apply_phone_mode, session=session)
    except Exception as exc:
        log(f"chat failed: {type(exc).__name__}: {exc}")
        await _reply(websocket, req_id, False, error=f"{type(exc).__name__}: {exc}")
        return
    log(f"=== CHAT END req={req_id} reply_len={len(result['reply'])} ===")
    await _reply(websocket, req_id, True, result={
        # Freeda may have switched modes mid-turn; report where she landed.
        "reply": assistant._to_html(result["reply"]), "isHtml": True,
        "mode": result["mode"], "route": result.get("route"),
        "provider": result.get("provider"), "model": result.get("model")})


async def _send_safe(websocket, frame) -> None:
    try:
        await websocket.send(_dumps(frame))
    except Exception:
        pass


async def handle_request(websocket, data: dict) -> None:
    req_id = data.get("id")
    method = data.get("method")
    params = data.get("params") or {}
    try:
        if method == "audio.transcribe":
            audio = params.get("audio", "")
            log(f"audio.transcribe: req={req_id}, base64_chars={len(audio)}")
            text = await asyncio.to_thread(transcribe_mobile_audio, audio,
                                           params.get("format", "m4a"))
            log(f"Transcribed: {text!r}")
            await _reply(websocket, req_id, result={"text": text})
        elif method == "chat.send":
            text = str(params.get("message") or "").strip()
            mode = params.get("mode") or phone_mode()
            if mode not in phone_modes():
                await _reply(websocket, req_id, False, error=f"unknown mode: {mode!r}")
                return
            if mode != phone_mode():
                # The selector on the phone is the truth for this device: remember
                # it so modes.get, chat.history and switch_mode all agree with it.
                set_phone_mode(mode)
                log(f"mode -> {mode} (selected on the phone)")
                push_modes()
            try:
                files = await asyncio.to_thread(_stage_phone_files, params.get("attachments"))
            except Exception as exc:
                await _reply(websocket, req_id, False, error=f"Could not attach: {exc}")
                return
            if files:
                # Same block as the desktop composer: code brains open the files
                # themselves, the others also get readable text inlined.
                text = (text or "See the attached files.") + attachments.format_block(
                    files, inline_text=(mode != "code"))
                log(f"attached {len(files)} file(s) from the phone")
            if not text:
                await _reply(websocket, req_id, False, error="empty message")
                return
            await run_chat(websocket, req_id, text, mode,
                           session=str(params.get("session") or "") or None)
        elif method == "chat.stop":
            stopped = bool(client is not None and client.abort())
            if not stopped:
                # The turn is owned by another process (the desktop). Drop a
                # stop marker the owner notices at its next stream event.
                import live_turn
                snap = await asyncio.to_thread(live_turn.snapshot, None,
                                               _live_session(params))
                turn_id = str(snap.get("id") or "")
                if turn_id and str(snap.get("status")) == "active":
                    stopped = await asyncio.to_thread(live_turn.request_stop, turn_id)
            await _reply(websocket, req_id, result={"stopped": stopped})
        elif method == "chat.live":
            import live_turn
            session = _live_session(params)
            # This session's turn, plus the newest turn in *another* session (if
            # any), so the phone can badge "live in another chat" instead of
            # adopting a foreign turn.
            turn = await asyncio.to_thread(live_turn.snapshot, None, session)
            if str(turn.get("status") or "") in {"error", "stopped"}:
                turn = await asyncio.to_thread(_refresh_turn_recovery, turn, session)
            turn["elsewhere"] = await asyncio.to_thread(
                live_turn.elsewhere, None, session)
            await _reply(websocket, req_id, result=turn)
        elif method == "chat.live.since":
            import live_turn
            session = _live_session(params)
            records = await asyncio.to_thread(
                live_turn.since, None, session, params.get("seq") or 0)
            await _reply(websocket, req_id, result={"records": records})
        elif method == "turn.recovery.action":
            import live_turn
            import turn_recovery

            action = str(params.get("action") or "").strip()
            turn_id = str(params.get("id") or "").strip()
            session = _live_session(params)
            if not turn_recovery.enabled():
                await _reply(websocket, req_id, result={"ok": False, "message": "Turn recovery is currently off."})
                return
            if not turn_id or (action != "check_status" and action not in turn_recovery.STARTERS) or action == "fresh_session":
                await _reply(websocket, req_id, result={"ok": False, "message": "That recovery action is not available."})
                return
            stopped, snapshot = await asyncio.to_thread(live_turn.work_stopped, None, session)
            if str(snapshot.get("id") or "") != turn_id:
                await _reply(websocket, req_id, result={"ok": False, "message": "This is no longer the current saved turn."})
                return
            recovery = snapshot.get("recovery")
            if not isinstance(recovery, dict):
                recovery = turn_recovery.classify_failure(snapshot.get("error"), str(snapshot.get("mode") or "chat"))
            if action == "check_status":
                recovery = turn_recovery.after_status(recovery, stopped=stopped,
                    active=str(snapshot.get("status") or "") == "active")
                snapshot["recovery"] = recovery
                saved = await asyncio.to_thread(
                    live_turn.record_recovery_status, turn_id, recovery, None, session)
                if not saved:
                    await _reply(websocket, req_id, result={"ok": False,
                        "message": "The saved turn changed while status was being checked."})
                    return
                await _reply(websocket, req_id, result={"ok": True, "turn": snapshot,
                    "message": "Turn status updated."})
                return
            if not stopped or str(snapshot.get("status") or "") != "error" or any_turn_active():
                await _reply(websocket, req_id, result={"ok": False,
                    "message": "Previous work is not confirmed stopped, so nothing was started.", "turn": snapshot})
                return
            category = str(recovery.get("category") or "unknown")
            available = {item.get("id") for item in turn_recovery.planned_actions(category)}
            if action not in available:
                await _reply(websocket, req_id, result={"ok": False, "message": "That action is not recommended for this error."})
                return
            if action == "retry":
                prompt = str(snapshot.get("prompt") or "").strip()
                if not prompt:
                    await _reply(websocket, req_id, result={"ok": False, "message": "The original request was not saved, so it cannot be retried."})
                    return
            else:
                original = str(snapshot.get("prompt") or "").strip()
                partial = str(snapshot.get("stream") or snapshot.get("text") or "").strip()
                activity = []
                for event in snapshot.get("events") or []:
                    if not isinstance(event, dict):
                        return
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    label = data.get("name") or data.get("label") or event.get("type")
                    if label and str(label) not in activity:
                        activity.append(str(label))
                prompt = ("Continue the interrupted request. First inspect the current state and recorded activity. "
                    "Avoid repeating actions with side effects unless you verify they are still needed.\n\n"
                    f"Original request:\n{original or '(not recorded)'}\n\n"
                    f"Visible partial response:\n{partial or '(none)'}\n\n"
                    f"Recorded activity:\n{', '.join(activity) if activity else '(none recorded)'}")
            with _RECOVERY_LOCK:
                if turn_id in _RECOVERED_TURN_IDS:
                    await _reply(websocket, req_id, result={"ok": False, "message": "This turn already has a recovery attempt."})
                    return
                _RECOVERED_TURN_IDS.add(turn_id)
            await _reply(websocket, req_id, result={"ok": True, "started": True,
                "prompt": prompt, "mode": snapshot.get("mode") or phone_mode(),
                "message": "Recovery prompt prepared. Starting it now."})
        elif method == "live_turn_claim":
            import live_turn
            turn_id = str(params.get("id") or "")
            session = _live_session(params)
            claimed = await asyncio.to_thread(live_turn.claim, turn_id, "phone",
                                             None, session)
            await _reply(websocket, req_id, result={
                "claimed": bool(claimed),
                "turn": claimed or await asyncio.to_thread(
                    live_turn.snapshot, None, session),
            })
        elif method == "approvals.pending":
            import approval_relay
            cards = await asyncio.to_thread(approval_relay.pending_for, "phone")
            await _reply(websocket, req_id, result={"items": cards})
        elif method == "chat.history":
            mode = params.get("mode") or phone_mode()
            rows = await asyncio.to_thread(chat_history, mode, int(params.get("limit") or 30),
                                           str(params.get("session") or ""))
            await _reply(websocket, req_id, result={"messages": rows, "mode": mode})
        elif method == "chat.history.page":
            mode = params.get("mode") or phone_mode()
            page = await asyncio.to_thread(
                chat_history_page, mode, params.get("cursor") or 0,
                str(params.get("session") or ""), params.get("turns_per_page") or 8)
            await _reply(websocket, req_id, result={**page, "mode": mode})
        elif method == "response.feedback.save":
            import response_feedback
            result = await asyncio.to_thread(
                response_feedback.save,
                str(params.get("feedback_id") or ""),
                str(params.get("rating") or ""),
                session=str(params.get("session") or ""),
                mode=str(params.get("mode") or ""),
                model=str(params.get("model") or ""),
            )
            await _reply(websocket, req_id, result=result)
        elif method == "response.feedback.get":
            import response_feedback
            ids = params.get("feedback_ids")
            if not isinstance(ids, list):
                ids = []
            ratings = await asyncio.to_thread(response_feedback.get_many, ids[:1000])
            await _reply(websocket, req_id, result={"ratings": ratings})
        elif method == "modes.get":
            await _reply(websocket, req_id, result=modes_info())
        elif method == "modes.set":
            set_phone_mode(str(params.get("mode") or ""))
            push_modes()
            await _reply(websocket, req_id, result=modes_info())
        elif method == "chats.list":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                _single_flight, ("chats",), list_chats))
        elif method in ("chats.open", "chats.new", "chats.follow",
                        "projects.list", "projects.sessions", "projects.open"):
            if client is None:
                raise RuntimeError("The model client failed to start.")
            if TURN_LOCK.locked() and method not in ("projects.list", "projects.sessions"):
                raise RuntimeError("Freeda is still working; try again when the turn finishes.")
            calls = {
                "chats.open": lambda: open_chat(params.get("name")),
                "chats.new": new_chat,
                "chats.follow": follow_desktop,
                "projects.list": list_projects,
                "projects.sessions": lambda: project_sessions(str(params.get("id") or ""),
                                                              str(params.get("path") or ""),
                                                              ids=str(params.get("ids") or "")),
                "projects.open": lambda: open_project_session(str(params.get("id") or ""),
                                                              str(params.get("path") or "")),
            }
            await _reply(websocket, req_id, result=await asyncio.to_thread(calls[method]))
        elif method == "media.radio":
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.radio_stations))
        elif method == "media.search":
            result = await asyncio.to_thread(mobile_media.search, str(params.get("kind") or ""),
                                             str(params.get("query") or ""))
            await _reply(websocket, req_id, result=result)
        elif method == "media.link":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.link, str(params.get("kind") or "music"),
                str(params.get("query") or ""), int(params.get("limit") or 1)))
        elif method == "media.queue":
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.queue))
        elif method == "media.queue.set":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.queue_set, params.get("items") or [], params.get("index") or 0))
        elif method == "media.queue.add":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.queue_add, params.get("items") or []))
        elif method == "media.queue.remove":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.queue_remove, str(params.get("target") or "")))
        elif method == "media.queue.clear":
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.queue_clear))
        elif method == "media.like":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.toggle_like, params.get("item") or {}))
        elif method == "media.video.queue":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_queue, params.get("kind") or "video"))
        elif method == "media.video.queue.set":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_queue_set, params.get("items") or [], params.get("index") or 0,
                params.get("kind") or "video"))
        elif method == "media.video.queue.add":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_queue_add, params.get("items") or [], params.get("kind") or "video"))
        elif method == "media.video.queue.remove":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_queue_remove, str(params.get("target") or ""), params.get("kind") or "video"))
        elif method == "media.video.queue.clear":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_queue_clear, params.get("kind") or "video"))
        elif method == "media.video.like":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_toggle_like, params.get("item") or {}, params.get("kind") or "video"))
        elif method == "media.video.library":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_library, params.get("kind") or "video"))
        elif method == "media.video.playlist":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_playlist, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.video.playlist.add":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_playlist_add, str(params.get("name") or ""), params.get("item") or {},
                params.get("kind") or "video"))
        elif method == "media.video.playlist.remove":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_playlist_remove, str(params.get("name") or ""), str(params.get("target") or ""),
                params.get("kind") or "video"))
        elif method == "media.video.playlist.create":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_playlist_create, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.video.playlist.delete":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.video_playlist_delete, str(params.get("name") or ""), params.get("kind") or "video"))
        elif method == "media.info":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.info, params.get("item") or {}, bool(params.get("refresh"))))
        elif method == "media.info.cached":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.info_cached, params.get("items") or []))
        elif method == "media.tags":
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.tags))
        elif method == "media.genre":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.genre, str(params.get("tag") or ""), str(params.get("exclude") or ""),
                str(params.get("kind") or "genre")))
        elif method == "media.ask":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.ask, str(params.get("question") or ""), str(params.get("kind") or "music"),
                params.get("item"), str(params.get("station") or "")))
        elif method == "media.now":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.now_playing, params.get("item"), bool(params.get("playing", True)),
                str(params.get("device") or "phone")))
        elif method == "media.progress":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.report_progress, params.get("item"), params.get("sec") or 0,
                params.get("duration") or 0, str(params.get("kind") or ""),
                bool(params.get("playing", True)), bool(params.get("completed", False)),
                str(params.get("device") or "phone")))
        elif method == "media.resume":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.resume, str(params.get("target") or "")))
        elif method == "media.library":
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.library))
        elif method == "media.playlist":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.playlist, str(params.get("name") or "")))
        elif method == "media.playlist.add":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.playlist_add, str(params.get("name") or ""), params.get("item") or {}))
        elif method == "media.playlist.remove":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.playlist_remove, str(params.get("name") or ""), str(params.get("target") or "")))
        elif method == "media.playlist.create":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.playlist_create, str(params.get("name") or "")))
        elif method == "media.playlist.delete":
            await _reply(websocket, req_id, result=await asyncio.to_thread(
                mobile_media.playlist_delete, str(params.get("name") or "")))
        elif method == "media.play":
            kind, target = str(params.get("kind") or ""), str(params.get("target") or "")
            log(f"media.play: {kind} {target[:80]!r}")
            await _reply(websocket, req_id, result=await asyncio.to_thread(mobile_media.play, kind, target))
        elif method == "code.config":
            await _reply(websocket, req_id, result=await asyncio.to_thread(code_config))
        elif method == "code.setBackend":
            await _reply(websocket, req_id,
                         result=await asyncio.to_thread(set_code_backend,
                                                        str(params.get("backend") or "")))
        elif method == "code.setModel":
            await _reply(websocket, req_id,
                         result=await asyncio.to_thread(set_code_model,
                                                        str(params.get("backend") or ""),
                                                        str(params.get("model") or "")))
        elif method == "code.models":
            await _reply(websocket, req_id,
                         result=await asyncio.to_thread(code_models,
                                                        str(params.get("backend") or "")))
        elif method == "bridge.info":
            await _reply(websocket, req_id, result=bridge_info())
        elif method == "client.log":
            # Diagnostics from the phone (it has no console we can read).
            line = f"{time.strftime('%H:%M:%S')} {str(params.get('msg') or '')[:2000]}\n"
            with open(os.path.expanduser("~/.pyclaw/phone.log"), "a", encoding="utf-8") as fh:
                fh.write(line)
            await _reply(websocket, req_id, result={"ok": True})
        elif method == "bridge.restart":
            info = bridge_info()
            scheduled = request_restart(str(params.get("reason") or "phone"),
                                        float(params.get("delay") or 1.0))
            await _reply(websocket, req_id, result={**info, "scheduled": scheduled})
        elif method == "approval.resolve":
            request_id = str(params.get("id") or "")
            approved = bool(params.get("approved"))
            reason = str(params.get("reason") or "")
            option = str(params.get("option") or "")
            answers = params.get("answers") if isinstance(params.get("answers"), dict) else {}
            ok = approvals.BROKER.resolve(request_id, approved, reason, option, answers)
            if not ok:
                # A card handed over by the desktop: answer it in the relay.
                import approval_relay
                ok = await asyncio.to_thread(
                    approval_relay.answer, request_id, approved, option, reason, "phone", answers)
            PENDING_APPROVALS.pop(request_id, None)
            if ok:
                await _broadcast({"type": "event", "name": "approval_closed",
                                  "data": {"id": request_id, "reason": "answered"}})
            await _reply(websocket, req_id, ok, error=None if ok else "approval is no longer pending")
        else:
            await _reply(websocket, req_id, False, error=f"unknown method: {method}")
    except Exception as exc:
        log(f"{method} failed: {type(exc).__name__}: {exc}")
        await _reply(websocket, req_id, False, error=str(exc))


async def handle_client(websocket):
    peer = websocket.remote_address
    remote = peer[0] if isinstance(peer, (tuple, list)) and peer else str(peer)
    if AUTH_LIMITER.is_blocked(remote):
        log(f"Auth refused (too many failed attempts) from {remote}")
        with contextlib.suppress(Exception):
            await websocket.close()
        return
    log(f"Client connected from {peer}")
    authed = False
    tasks: set = set()
    try:
        async for message in websocket:
            log(f"RAW RECV ({len(message)} bytes): {message[:300]!r}")
            try:
                data = json.loads(message)
            except json.JSONDecodeError as e:
                log(f"JSON decode error: {e}")
                continue
            if data.get("type") != "req":
                continue

            if data.get("method") == "connect":
                token = (data.get("params") or {}).get("token")
                if not _bridge_token.token_matches(token, TOKEN):
                    AUTH_LIMITER.record_failure(remote)
                    log("Auth failed: wrong token")
                    await _reply(websocket, data.get("id"), False, error="Invalid token")
                    await websocket.close()
                    return
                AUTH_LIMITER.record_success(remote)
                authed = True
                PHONES.add(websocket)
                log("Authenticated successfully")
                await _reply(websocket, data.get("id"), result={"status": "connected",
                                                                **modes_info(),
                                                                "chat": _chat_state()})
                # Cards raised while the phone was away (e.g. screen locked).
                for payload in list(PENDING_APPROVALS.values()):
                    await websocket.send(_dumps({"type": "event", "name": "approval",
                                                 "data": payload}))
                continue

            if not authed:
                await _reply(websocket, data.get("id"), False, error="Not authenticated")
                continue
            # Run requests concurrently so an approval answer can arrive mid-turn.
            task = asyncio.create_task(handle_request(websocket, data))
            tasks.add(task)
            task.add_done_callback(tasks.discard)

    except websockets.exceptions.ConnectionClosed:
        log("Client disconnected")
    except Exception as e:
        log(f"Handler error: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
    finally:
        PHONES.discard(websocket)


async def main():
    global BRIDGE_LOOP, SERVER, TOKEN
    BRIDGE_LOOP = asyncio.get_running_loop()
    # Fail closed rather than accept a well-known token. Do not silently
    # generate one: the phone cannot receive it yet (C1).
    token = _bridge_token.resolve_token()
    if not token:
        log("Refusing to start: no bridge token is configured.")
        log("Set FREEDA_MOBILE_TOKEN in .env, or create one with:")
        log("  " + _bridge_token.create_token_command())
        return
    TOKEN = token
    # Claim both listeners: a half-dead bridge can release the WebSocket port
    # while still holding the M-PESA API port, which used to make startup die
    # with EADDRINUSE after the takeover guard had already passed.
    claim_port(PORT)
    claim_port(PORT + 1)
    _write_pidfile()
    # The phone must be able to reach the bridge while the Mac sits idle; the
    # display is allowed to sleep (no -d). Reused across an os.execv restart.
    awake_pid = _keep_awake.start()
    if awake_pid:
        log(f"☕ Keeping macOS awake (caffeinate pid {awake_pid}; display may sleep)")
    try:
        BRIDGE_LOOP.add_signal_handler(
            signal.SIGHUP, lambda: request_restart("SIGHUP", 0.2))
    except (NotImplementedError, RuntimeError):
        log("SIGHUP restart is not available on this platform")
    await asyncio.to_thread(restore_phone_chat)
    mobile_media.song_info.start_warmer()
    try:
        # Bind the movie relay now if a tunnel front is configured, so a link
        # handed out before this restart still opens (see mobile_media).
        warmed = await asyncio.to_thread(mobile_media.warm_movie_relay)
        if warmed:
            log(f"🎬 Movie link relay ready at {warmed}")
    except Exception as exc:  # noqa: BLE001 - a warm-up must not block startup
        log(f"Movie relay warm-up skipped: {type(exc).__name__}: {exc}")
    from mpesa_gateway import create_app
    import recent_notices
    api = create_app(MPESA_TOKEN,
                     on_ingest=_on_mpesa_ingest if recent_notices.enabled() else None)
    api_runner = web.AppRunner(api, access_log=None)
    api_started = False
    telegram_task = None
    reflection_task = None
    career_task = None
    pm_task = None
    notices_task = None
    brief_task = None
    reminders_task = None
    try:
        await api_runner.setup()
        api_site = web.TCPSite(api_runner, "0.0.0.0", PORT + 1)
        await api_site.start()
        api_started = True
        log(f"M-PESA local ingestion API on http://0.0.0.0:{PORT + 1}/api/mpesa/sms "
            f"({'configured' if len(MPESA_TOKEN) >= 24 else 'disabled: set a 24+ character FREEDA_MPESA_TOKEN'})")
        # Telegram long-polls in this same process, so one start brings up the
        # phone socket, the M-PESA API and the bot together.
        import telegram_bridge
        telegram_task = asyncio.create_task(telegram_bridge.serve())
        # The owner's daily self-reflection, written at its scheduled local hour.
        reflection_task = asyncio.create_task(_reflection_loop())
        # The owner's daily career briefing (FREEDA_CAREER, off by default).
        career_task = asyncio.create_task(_career_loop())
        # AK5 project-management digest; disabled unless FREEDA_AK5=1.
        pm_task = asyncio.create_task(_pm_loop())
        # The owner's daily brief (FREEDA_DAILY_BRIEF, off by default).
        brief_task = asyncio.create_task(_brief_loop())
        # R2: live banners for new mail, Jira and (event-driven) M-PESA.
        notices_task = asyncio.create_task(_notices_loop())
        # Owner event hooks (FREEDA_EVENTS, off by default).
        try:
            from freeda_core import events as _events

            _events.load_hooks()
        except Exception:  # noqa: BLE001 - a bad hook must not stop startup
            pass
        # EV2: fire each due reminder once (FREEDA_REMINDERS_LOOP, off by default).
        reminders_task = asyncio.create_task(_reminders_loop())
        # Photos and documents arrive as base64 inside chat.send.
        async with websockets.serve(handle_client, "0.0.0.0", PORT,
                                    max_size=MAX_FRAME_BYTES) as server:
            SERVER = server
            log(f"⚡ Freeda Mobile Bridge running on ws://0.0.0.0:{PORT}")
            log("🔑 Token: configured (value not logged)")
            log(f"🆔 PID {os.getpid()} · restart with: "
                f"{Path(sys.executable).name} mobile_bridge.py --restart")
            await asyncio.Future()
    finally:
        # A failed start must not leave the M-PESA listener bound: that would
        # block the next startup while nothing is reachable on the WS port.
        if telegram_task is not None:
            with contextlib.suppress(Exception):
                telegram_task.cancel()
                await telegram_task
        if career_task is not None:
            with contextlib.suppress(Exception):
                career_task.cancel()
                await career_task
        if pm_task is not None:
            with contextlib.suppress(Exception):
                pm_task.cancel()
                await pm_task
        if brief_task is not None:
            with contextlib.suppress(Exception):
                brief_task.cancel()
                await brief_task
        if reflection_task is not None:
            with contextlib.suppress(Exception):
                reflection_task.cancel()
                await reflection_task
        if notices_task is not None:
            with contextlib.suppress(Exception):
                notices_task.cancel()
                await notices_task
        if reminders_task is not None:
            with contextlib.suppress(Exception):
                reminders_task.cancel()
                await reminders_task
        if api_started:
            await api_runner.cleanup()


def _cli() -> None:
    """Control commands that reach here only when the fast path was skipped."""
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("--restart", "--reload", "--pid"):
        _control("--pid" if arg == "--pid" else "--restart")


if __name__ == "__main__":
    _cli()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        _clear_pidfile()
