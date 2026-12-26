"""PID handover and background loops for the mobile bridge.

Extracted from ``mobile_bridge`` — the in-place restart machinery and the
periodic reflection/career/pm/brief/notices loops."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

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
        _mb().PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        _mb().PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")
    except OSError as exc:
        _mb().log(f"Could not write {_mb().PID_FILE}: {exc}")


def _clear_pidfile() -> None:
    try:
        if _mb().PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            _mb().PID_FILE.unlink()
    except (OSError, ValueError):
        pass


def bridge_info() -> dict:
    return {
        "pid": os.getpid(),
        "python": sys.executable,
        "script": str(Path(__file__).resolve()),
        "args": sys.argv[1:],
        "startedAt": _mb().STARTED_AT,
        "uptime": round(time.time() - _mb().STARTED_AT, 1),
        "pidFile": str(_mb().PID_FILE),
        "port": _mb().PORT,
        "phones": len(_mb().PHONES),
        "busy": _mb().any_turn_active(),
        "restarting": _mb().RESTARTING,
    }


def _exec_self() -> None:
    """Replace this process with a fresh bridge, keeping the PID.

    The PID file is intentionally left in place: os.execv keeps the PID, so the
    file still identifies the live bridge across the restart. Clearing it here
    would leave a running-but-unreachable process with no way to find it.
    """
    _mb().log("Re-executing the bridge now")
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])


async def _restart_soon(reason: str, delay: float) -> None:
    global RESTARTING
    _mb().log(f"Restart requested ({reason}); waiting for the current turn")
    await _mb()._broadcast({"type": "event", "name": "bridge_restarting",
                      "data": {"reason": reason, "pid": os.getpid()}})
    # Let the reply that asked for this reach the phone, then wait out the turn.
    # A long turn must finish first (it would otherwise be cut mid-stream); the
    # cap only fires for a turn that is genuinely stuck.
    await asyncio.sleep(max(0.2, delay))
    deadline = None if _mb().RESTART_MAX_WAIT <= 0 else time.monotonic() + _mb().RESTART_MAX_WAIT
    waited = 0.0
    while _mb().any_turn_active() and (deadline is None or time.monotonic() < deadline):
        await asyncio.sleep(0.5)
        waited += 0.5
        if waited % 30 == 0:
            _mb().log(f"Restart waiting: a turn has been active for {waited:.0f}s")
    if _mb().any_turn_active():
        # The cap elapsed with work still running: stop the active turn so its
        # backend tears down its process tree, then give cleanup a bounded
        # interval before re-exec (incident 009, docs/INCIDENTS.md).
        _mb().log(f"Restart wait of {_mb().RESTART_MAX_WAIT:.0f}s elapsed with a turn still "
            "active; stopping it before restart")
        _mb()._abort_active_turns()
        cleanup_deadline = time.monotonic() + _mb().RESTART_CLEANUP_WAIT
        while _mb().any_turn_active() and time.monotonic() < cleanup_deadline:
            await asyncio.sleep(0.5)
        if _mb().any_turn_active():
            _mb().log("Restart proceeding with a turn still active; restarting anyway")
    else:
        _mb().log("Restart proceeding: no turn in flight")
    # Close this bridge's own in-flight turn(s) with a neutral note before the
    # re-exec. Without it the turn is left ``active`` and the fresh image's
    # same-PID reconcile marks it ``stopped`` with "interrupted (the process
    # running it exited)", which every window shows as a *Turn error*. An
    # in-place restart must never read as a failure (incident 005). The desktop
    # already does this in ``WorkspaceApi.finish_live_turns_for_restart``; a
    # phone or orb turn cut by a *bridge* restart can only be closed here.
    try:
        from freeda_app.runtime import live_turn

        live_turn.finish_all_local("stopped", note="the bridge restarted")
    except Exception:  # noqa: BLE001 - a close must not stop the restart
        pass
    if _mb().SERVER is not None:
        _mb().SERVER.close()
        try:
            await asyncio.wait_for(_mb().SERVER.wait_closed(), timeout=5)
        except asyncio.TimeoutError:
            pass
    _mb()._exec_self()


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
                    _mb().log(f"🧠 Daily reflection saved for {written.get('date')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            _mb().log(f"Reflection skipped: {type(exc).__name__}: {exc}")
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
                    from freeda_app.shared import recent_notices

                    recent_notices.emit([notice], push=_mb().push_event)

                written = await asyncio.to_thread(daily.maybe_run, notify=_notify)
                if written:
                    _mb().log(f"💼 Career briefing saved for {written.get('day')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            _mb().log(f"Career run skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(900)


async def _pm_loop() -> None:
    """Write the optional daily AK5 board briefing and send one notice."""
    from freeda_core import ak5

    await asyncio.sleep(30)
    while True:
        try:
            if ak5.enabled():
                def _notify(notice: dict) -> None:
                    from freeda_app.shared import recent_notices

                    recent_notices.emit([notice], push=_mb().push_event)

                written = await asyncio.to_thread(
                    ak5.maybe_write_pm_briefing, notify=_notify)
                if written:
                    _mb().log("📋 Project-management briefing saved")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - optional scheduler must not die
            _mb().log(f"Project-management briefing skipped: {type(exc).__name__}: {exc}")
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
                    _mb().log(f"Daily-brief career trigger skipped: {type(exc).__name__}: {exc}")

                def _notify(notice: dict) -> None:
                    from freeda_app.shared import recent_notices

                    recent_notices.emit([notice], push=_mb().push_event)

                written = await asyncio.to_thread(brief.maybe_run, notify=_notify)
                if written:
                    _mb().log(f"🌅 Daily brief saved for {written.get('day')}")
                if brief.refresh_enabled():
                    updated = await asyncio.to_thread(brief.refresh)
                    if updated:
                        _mb().log(f"🌅 Daily brief refreshed for {updated.get('day')}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            _mb().log(f"Daily brief skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(brief.loop_interval())


async def _ihsan_scan_loop() -> None:
    """Scan the live inbox for the Ihsan demo on a timer (FREEDA_IHSAN_SCAN_CYCLE)."""
    from freeda_core.ihsan_demo import scan_cycle

    await asyncio.sleep(30)
    while True:
        try:
            def _notify(notices: list) -> None:
                from freeda_app.shared import recent_notices

                recent_notices.emit(notices, push=_mb().push_event,
                                    notify=recent_notices.desktop_notify)

            result = await asyncio.to_thread(scan_cycle.maybe_run, notify=_notify)
            if result and result.get("added"):
                _mb().log(f"🛡️ Ihsan scan: +{len(result['added'])} email(s), "
                          f"{result.get('notices', 0)} flagged")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the scheduler must never die
            _mb().log(f"Ihsan scan skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(scan_cycle.interval())


async def _on_mpesa_ingest(row) -> None:
    """A live banner for a freshly stored M-PESA transaction (R2).

    Runs from the M-PESA gateway after ingestion. The notice carries derived
    fields only (type, amount, counterparty), never the SMS body.
    """
    from freeda_app.shared import recent_notices

    notice = recent_notices.banking_notice(row)
    if notice:
        recent_notices.emit([notice], push=_mb().push_event,
                            notify=recent_notices.desktop_notify)


def _poll_banking_notices() -> int:
    """Sync forwarded M-PESA SMS, then banner genuinely new transactions.

    Runs in a worker thread from the notices loop: read-only on the Messages
    database, idempotent on the store. Returns how many banners were emitted.
    """
    from freeda_app.integrations import mpesa_messages
    from freeda_app.shared import recent_notices

    if not mpesa_messages.enabled():
        return 0
    result = mpesa_messages.sync()
    references = result.get("new_references") or []
    if not references:
        return 0
    notices = recent_notices.transaction_notices(references)
    if notices:
        recent_notices.emit(notices, push=_mb().push_event,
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
    from freeda_app.shared import recent_notices

    # Let startup settle (API, telegram, the phone socket) before the first ask.
    await asyncio.sleep(45)
    while True:
        try:
            if recent_notices.enabled():
                await asyncio.to_thread(_poll_banking_notices)
                await asyncio.to_thread(
                    recent_notices.poll_and_emit, None, _mb().push_event,
                    recent_notices.desktop_notify)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop must never die
            _mb().log(f"Notices skipped: {type(exc).__name__}: {exc}")
        await asyncio.sleep(recent_notices.interval())


def request_restart(reason: str = "requested", delay: float = 1.0) -> bool:
    """Schedule an in-place restart. False if one is already on its way."""
    global RESTARTING
    if _mb().RESTARTING or _mb().BRIDGE_LOOP is None:
        return False
    RESTARTING = True
    asyncio.run_coroutine_threadsafe(_restart_soon(reason, delay), _mb().BRIDGE_LOOP)
    return True


def signal_restart() -> int:
    """From another process: ask the running bridge to restart. Returns its PID."""
    pid = _mb()._running_bridge_pid()
    if not pid:
        return 0
    os.kill(pid, signal.SIGHUP)
    return pid


def _approval_sink(payload: dict) -> bool:
    """Show a code-mode permission prompt on the device that owns the turn."""
    # A desktop turn the phone chose to work from must show its cards here.
    try:
        from freeda_app.runtime import approval_relay
        owner = approval_relay.owner(_mb()._access.effective())
        if owner == approval_relay.SURFACE_TELEGRAM:
            # Telegram runs in this process, so its card goes straight out
            # rather than through the relay files.
            from freeda_app.bridges import telegram_bridge
            if telegram_bridge.show_card(payload, _mb()._access.effective()):
                _mb().log(f"Approval sent to Telegram: {payload.get('title')!r} "
                    f"({payload['id']})")
                return True
        elif owner and owner != approval_relay.SURFACE_PHONE:
            if approval_relay.delegate(payload, owner, _mb().approvals.DEFAULT_TIMEOUT):
                _mb().log(f"Approval handed to {owner}: {payload.get('title')!r} "
                    f"({payload['id']})")
                return True
    except Exception as exc:  # noqa: BLE001 - fall back to the local card
        _mb().log(f"Approval relay unavailable: {type(exc).__name__}: {exc}")
    if _mb().BRIDGE_LOOP is None or not _mb().PHONES:
        return False
    _mb().PENDING_APPROVALS[payload["id"]] = payload
    asyncio.run_coroutine_threadsafe(
        _mb()._broadcast({"type": "event", "name": "approval", "data": payload}), _mb().BRIDGE_LOOP)
    _mb().log(f"Approval sent to phone: {payload.get('title')!r} ({payload['id']})")
    return True


def _approval_closed(request_id: str, reason: str) -> None:
    _mb().PENDING_APPROVALS.pop(request_id, None)
    try:
        from freeda_app.runtime import approval_relay
        approval_relay.withdraw(request_id)
    except Exception:  # noqa: BLE001 - a missing relay file is fine
        pass
    if _mb().BRIDGE_LOOP is not None:
        asyncio.run_coroutine_threadsafe(
            _mb()._broadcast({"type": "event", "name": "approval_closed",
                        "data": {"id": request_id, "reason": reason}}), _mb().BRIDGE_LOOP)


try:
    _mb().approvals.BROKER.set_sink(_approval_sink)
    _mb().approvals.BROKER.on_close(_approval_closed)
except Exception as e:
    _mb().log(f"WARNING: approval cards unavailable: {e}")


ASR_WORKER = Path(__file__).resolve().parent.parent / "workers" / "transcribe_mobile.py"
ASR_LOCK = threading.Lock()
_asr_python = None



