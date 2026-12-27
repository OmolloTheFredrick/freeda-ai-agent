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

from freeda_app.integrations import mobile_media
from freeda_app.runtime import prompts

try:
    from freeda_app.runtime import approvals
    from freeda_app.runtime import assistant
    from freeda_app.runtime import attachments
    from freeda_app.runtime import context as ctx
    from freeda_app.shared import surface
    from freeda_app.runtime.local_qwen_client import LocalLMClient
except ImportError as e:
    print(f"Could not import Freeda modules: {e}")
    print("Make sure you run this from the freeda-ai directory.")
    sys.exit(1)

# Base64 adds a third; leave room for a few full-size attachments per message.
MAX_FRAME_BYTES = 4 * attachments.MAX_STAGE_BYTES


# ---------------------------------------------------------------------------
# Assistant wiring

# ---------------------------------------------------------------------------
# Phones and approval cards
# ---------------------------------------------------------------------------
PHONES: set = set()
PENDING_APPROVALS: dict = {}
BRIDGE_LOOP = None
TURN_LOCK = asyncio.Lock()
# Turns run concurrently across principals: the owner keeps TURN_LOCK and the
# shared _facade().client, while each resolved non-owner principal (a Telegram family or
# partner) gets its own _facade().client and lock, so one person's turn neither waits on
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
        return _facade().client
    existing = _PRINCIPAL_CLIENTS.get(key)
    if existing is not None:
        return existing
    try:
        made = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - report as a missing _facade().client downstream
        log(f"Failed to initialize a client for {key}: {exc}")
        return None
    # A private principal never publishes or follows the owner's shared chat;
    # their transcript is keyed to them inside the _facade().client.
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
    if _facade().client is not None:
        clients.append(_facade().client)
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
    quick = _facade()._identity_reply(principal, text)
    if quick is not None:
        from freeda_app.runtime import live_turn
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
        modes = _facade().modes_for(mode)
        from freeda_app.runtime import live_turn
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
            if kind not in _facade().FORWARDED_EVENTS:
                return
            # Prompt text is persisted in the dedicated prompt store, not the
            # live event journal; forward it to the active phone UI only.
            if kind == "prompt_details":
                try:
                    from freeda_app.runtime import prompt_store
                    if isinstance(payload, dict):
                        prompt_store.append(str(session), f"turn:{turn_id}", payload)
                except Exception as exc:  # noqa: BLE001 - disclosure persistence must not stop a turn
                    log(f"prompt details save failed: {type(exc).__name__}")
                if emit is not None:
                    emit(kind, _facade()._wire_event(kind, payload))
                return
            live_turn.event(turn_id, kind, payload)
            # A stop requested from another surface aborts this turn.
            if live_turn.stop_requested(turn_id):
                abort = getattr(active, "abort", None)
                if callable(abort):
                    threading.Thread(target=abort, daemon=True).start()
            if emit is not None:
                emit(kind, _facade()._wire_event(kind, payload))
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
                               write=apply_mode, emit=_facade().push_event):
                system = _facade()._system_prompt()
                note = _facade()._principal_note(principal)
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
    if _facade().client is None:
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
                                write=_facade().apply_phone_mode, session=session)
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
                                                                **_facade().modes_info(),
                                                                "chat": _facade()._chat_state()})
                # Cards raised while the phone was away (e.g. screen locked).
                for payload in list(PENDING_APPROVALS.values()):
                    await websocket.send(_dumps({"type": "event", "name": "approval",
                                                 "data": payload}))
                continue

            if not authed:
                await _reply(websocket, data.get("id"), False, error="Not authenticated")
                continue
            # Run requests concurrently so an approval answer can arrive mid-turn.
            task = asyncio.create_task(_facade().handle_request(websocket, data))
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
    _facade().claim_port(PORT)
    _facade().claim_port(PORT + 1)
    _facade()._write_pidfile()
    # The phone must be able to reach the bridge while the Mac sits idle; the
    # display is allowed to sleep (no -d). Reused across an os.execv restart.
    awake_pid = _keep_awake.start()
    if awake_pid:
        log(f"☕ Keeping macOS awake (caffeinate pid {awake_pid}; display may sleep)")
    try:
        BRIDGE_LOOP.add_signal_handler(
            signal.SIGHUP, lambda: _facade().request_restart("SIGHUP", 0.2))
    except (NotImplementedError, RuntimeError):
        log("SIGHUP restart is not available on this platform")
    await asyncio.to_thread(_facade().restore_phone_chat)
    mobile_media.song_info.start_warmer()
    try:
        # Bind the movie relay now if a tunnel front is configured, so a link
        # handed out before this restart still opens (see mobile_media).
        warmed = await asyncio.to_thread(mobile_media.warm_movie_relay)
        if warmed:
            log(f"🎬 Movie link relay ready at {warmed}")
    except Exception as exc:  # noqa: BLE001 - a warm-up must not block startup
        log(f"Movie relay warm-up skipped: {type(exc).__name__}: {exc}")
    from freeda_app.integrations.mpesa_gateway import create_app
    from freeda_app.shared import recent_notices
    api = create_app(MPESA_TOKEN,
                     on_ingest=_facade()._on_mpesa_ingest if recent_notices.enabled() else None)
    api_runner = web.AppRunner(api, access_log=None)
    api_started = False
    telegram_task = None
    reflection_task = None
    career_task = None
    pm_task = None
    notices_task = None
    brief_task = None
    ihsan_task = None
    try:
        await api_runner.setup()
        api_site = web.TCPSite(api_runner, "0.0.0.0", PORT + 1)
        await api_site.start()
        api_started = True
        log(f"M-PESA local ingestion API on http://0.0.0.0:{PORT + 1}/api/mpesa/sms "
            f"({'configured' if len(MPESA_TOKEN) >= 24 else 'disabled: set a 24+ character FREEDA_MPESA_TOKEN'})")
        # Telegram long-polls in this same process, so one start brings up the
        # phone socket, the M-PESA API and the bot together.
        from freeda_app.bridges import telegram_bridge
        telegram_task = asyncio.create_task(telegram_bridge.serve())
        # The owner's daily self-reflection, written at its scheduled local hour.
        reflection_task = asyncio.create_task(_facade()._reflection_loop())
        # The owner's daily career briefing (FREEDA_CAREER, off by default).
        career_task = asyncio.create_task(_facade()._career_loop())
        # AK5 project-management digest; disabled unless FREEDA_AK5=1.
        pm_task = asyncio.create_task(_facade()._pm_loop())
        # The owner's daily brief (FREEDA_DAILY_BRIEF, off by default).
        brief_task = asyncio.create_task(_facade()._brief_loop())
        # R2: live banners for new mail, Jira and (event-driven) M-PESA.
        notices_task = asyncio.create_task(_facade()._notices_loop())
        # Ihsan demo: timed live-inbox scan (FREEDA_IHSAN_SCAN_CYCLE, off by default).
        ihsan_task = asyncio.create_task(_facade()._ihsan_scan_loop())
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
        if ihsan_task is not None:
            with contextlib.suppress(Exception):
                ihsan_task.cancel()
                await ihsan_task
        if api_started:
            await api_runner.cleanup()


def _cli() -> None:
    """Control commands that reach here only when the fast path was skipped."""
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("--restart", "--reload", "--pid"):
        _control("--pid" if arg == "--pid" else "--restart")


# Re-exported lazily (PEP 562): the leaves reach module state and each other
# through this facade, so top-level imports here would circularly break a
# direct leaf import.
_LEAF_NAMES = {'client': 'freeda_app.bridges.mobile_bridge_modes', 'PRINCIPAL_NOTES': 'freeda_app.bridges.mobile_bridge_modes', '_FLIGHTS': 'freeda_app.bridges.mobile_bridge_paging', '_asr_python': 'freeda_app.bridges.mobile_bridge_loops', '_cmdline': 'freeda_app.bridges.mobile_bridge_port', '_is_previous_bridge': 'freeda_app.bridges.mobile_bridge_port', '_pids_on_port': 'freeda_app.bridges.mobile_bridge_port', '_wait_port_free': 'freeda_app.bridges.mobile_bridge_port', 'claim_port': 'freeda_app.bridges.mobile_bridge_port', 'FORWARDED_EVENTS': 'freeda_app.bridges.mobile_bridge_modes', 'MODE_FILE': 'freeda_app.bridges.mobile_bridge_modes', 'PROVENANCE_KEYS': 'freeda_app.bridges.mobile_bridge_modes', '_FALLBACK_PHONE_MODES': 'freeda_app.bridges.mobile_bridge_modes', '_IDENTITY_QUESTION': 'freeda_app.bridges.mobile_bridge_modes', '_PHONE_MODE_ORDER': 'freeda_app.bridges.mobile_bridge_modes', '_carry_provenance': 'freeda_app.bridges.mobile_bridge_modes', '_desktop_mode': 'freeda_app.bridges.mobile_bridge_modes', '_file_chip': 'freeda_app.bridges.mobile_bridge_modes', '_identity_reply': 'freeda_app.bridges.mobile_bridge_modes', '_phone_state': 'freeda_app.bridges.mobile_bridge_modes', '_plain': 'freeda_app.bridges.mobile_bridge_modes', '_principal_note': 'freeda_app.bridges.mobile_bridge_modes', '_save_phone_state': 'freeda_app.bridges.mobile_bridge_modes', '_system_prompt': 'freeda_app.bridges.mobile_bridge_modes', '_wire_event': 'freeda_app.bridges.mobile_bridge_modes', 'apply_phone_mode': 'freeda_app.bridges.mobile_bridge_modes', 'code_config': 'freeda_app.bridges.mobile_bridge_modes', 'code_models': 'freeda_app.bridges.mobile_bridge_modes', 'modes_for': 'freeda_app.bridges.mobile_bridge_modes', 'modes_info': 'freeda_app.bridges.mobile_bridge_modes', 'phone_mode': 'freeda_app.bridges.mobile_bridge_modes', 'phone_modes': 'freeda_app.bridges.mobile_bridge_modes', 'push_event': 'freeda_app.bridges.mobile_bridge_modes', 'push_modes': 'freeda_app.bridges.mobile_bridge_modes', 'set_code_backend': 'freeda_app.bridges.mobile_bridge_modes', 'set_code_model': 'freeda_app.bridges.mobile_bridge_modes', 'set_phone_mode': 'freeda_app.bridges.mobile_bridge_modes', '_attach_mobile_turn_metrics': 'freeda_app.bridges.mobile_bridge_history', '_backfill_journal_turns': 'freeda_app.bridges.mobile_bridge_history', '_history_timestamp': 'freeda_app.bridges.mobile_bridge_history', '_history_turn': 'freeda_app.bridges.mobile_bridge_history', '_merge_journal_turn': 'freeda_app.bridges.mobile_bridge_history', '_refresh_turn_recovery': 'freeda_app.bridges.mobile_bridge_history', '_turn_prompt_key': 'freeda_app.bridges.mobile_bridge_history', '_FLIGHTS_LOCK': 'freeda_app.bridges.mobile_bridge_paging', '_history_session': 'freeda_app.bridges.mobile_bridge_paging', '_single_flight': 'freeda_app.bridges.mobile_bridge_paging', '_stage_phone_files': 'freeda_app.bridges.mobile_bridge_paging', 'chat_history': 'freeda_app.bridges.mobile_bridge_paging', 'chat_history_page': 'freeda_app.bridges.mobile_bridge_paging', '_CHAT_FIELDS': 'freeda_app.bridges.mobile_bridge_chats', '_PROJECTS': 'freeda_app.bridges.mobile_bridge_chats', '_SESSION_FIELDS': 'freeda_app.bridges.mobile_bridge_chats', '_chat_result': 'freeda_app.bridges.mobile_bridge_chats', '_chat_state': 'freeda_app.bridges.mobile_bridge_chats', '_live_session': 'freeda_app.bridges.mobile_bridge_chats', '_project_service': 'freeda_app.bridges.mobile_bridge_chats', 'follow_desktop': 'freeda_app.bridges.mobile_bridge_chats', 'list_chats': 'freeda_app.bridges.mobile_bridge_chats', 'list_projects': 'freeda_app.bridges.mobile_bridge_chats', 'new_chat': 'freeda_app.bridges.mobile_bridge_chats', 'open_chat': 'freeda_app.bridges.mobile_bridge_chats', 'open_project_session': 'freeda_app.bridges.mobile_bridge_chats', 'project_sessions': 'freeda_app.bridges.mobile_bridge_chats', 'restore_phone_chat': 'freeda_app.bridges.mobile_bridge_chats', 'ASR_LOCK': 'freeda_app.bridges.mobile_bridge_loops', 'ASR_WORKER': 'freeda_app.bridges.mobile_bridge_loops', 'RESTARTING': 'freeda_app.bridges.mobile_bridge_loops', 'RESTART_CLEANUP_WAIT': 'freeda_app.bridges.mobile_bridge_loops', 'RESTART_MAX_WAIT': 'freeda_app.bridges.mobile_bridge_loops', 'SERVER': 'freeda_app.bridges.mobile_bridge_loops', '_approval_closed': 'freeda_app.bridges.mobile_bridge_loops', '_approval_sink': 'freeda_app.bridges.mobile_bridge_loops', '_brief_loop': 'freeda_app.bridges.mobile_bridge_loops', '_career_loop': 'freeda_app.bridges.mobile_bridge_loops', '_clear_pidfile': 'freeda_app.bridges.mobile_bridge_loops', '_exec_self': 'freeda_app.bridges.mobile_bridge_loops', '_notices_loop': 'freeda_app.bridges.mobile_bridge_loops', '_ihsan_scan_loop': 'freeda_app.bridges.mobile_bridge_loops', '_on_mpesa_ingest': 'freeda_app.bridges.mobile_bridge_loops', '_pm_loop': 'freeda_app.bridges.mobile_bridge_loops', '_poll_banking_notices': 'freeda_app.bridges.mobile_bridge_loops', '_reflection_loop': 'freeda_app.bridges.mobile_bridge_loops', '_restart_soon': 'freeda_app.bridges.mobile_bridge_loops', '_write_pidfile': 'freeda_app.bridges.mobile_bridge_loops', 'bridge_info': 'freeda_app.bridges.mobile_bridge_loops', 'request_restart': 'freeda_app.bridges.mobile_bridge_loops', 'signal_restart': 'freeda_app.bridges.mobile_bridge_loops', '_find_asr_python': 'freeda_app.bridges.mobile_bridge_transcribe', 'transcribe_mobile_audio': 'freeda_app.bridges.mobile_bridge_transcribe', 'handle_request': 'freeda_app.bridges.mobile_bridge_requests', }


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    mod = sys.modules.get(__name__)
    if mod is not None:
        return mod
    g = _facade.__globals__

    class _Shim:
        def __getattr__(self, name):
            if name in g:
                return g[name]
            return g["__getattr__"](name)

    return _Shim()


if __name__ == "__main__":
    _cli()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        from freeda_app.bridges.mobile_bridge_loops import _clear_pidfile
        _clear_pidfile()
