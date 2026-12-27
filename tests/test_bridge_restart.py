"""The in-place bridge restart waits for in-flight turns, so a long answer is
never cut mid-stream.

The old behaviour used a fixed 120s cap: any turn that ran longer was
interrupted when the bridge re-executed. The cap is now a generous, tunable
safety valve for a genuinely stuck turn (``FREEDA_BRIDGE_RESTART_MAX_WAIT``,
``0`` = no cap), and the normal path waits for the turn to finish.
"""
from __future__ import annotations

import asyncio


def _run_restart(monkeypatch, mb, *, active, max_wait, delay=0.2):
    """Drive ``_restart_soon`` with a scripted ``any_turn_active``.

    ``active`` is a callable returning the busy flag; the test records whether
    ``_exec_self`` ran and which log lines were emitted.
    """
    execed: list[int] = []
    logs: list[str] = []
    monkeypatch.setattr(mb, "any_turn_active", active)
    monkeypatch.setattr(mb, "_exec_self", lambda: execed.append(1))
    monkeypatch.setattr(mb, "_broadcast", _async_noop)
    monkeypatch.setattr(mb, "log", logs.append)
    monkeypatch.setattr(mb, "RESTART_MAX_WAIT", max_wait)
    monkeypatch.setattr(mb, "RESTART_CLEANUP_WAIT", 0.05)
    monkeypatch.setattr(mb, "SERVER", None)
    asyncio.run(mb._restart_soon("test", delay))
    return execed, logs


async def _async_noop(*_args, **_kwargs) -> None:
    return None


def test_restart_waits_for_the_turn_to_finish(freeda_home, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    # Busy on the first check, idle afterwards.
    calls: list[int] = []

    def active() -> bool:
        calls.append(1)
        return len(calls) <= 1

    execed, logs = _run_restart(monkeypatch, mb, active=active, max_wait=3600)
    assert execed == [1]                    # it did restart
    assert calls.count(1) >= 2              # ...only after the turn went idle
    assert not any("restarting anyway" in line for line in logs)
    assert any("no turn in flight" in line for line in logs)


def test_restart_forces_after_the_cap_for_a_stuck_turn(freeda_home, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    execed, logs = _run_restart(
        monkeypatch, mb, active=lambda: True, max_wait=0.3)
    assert execed == [1]
    assert any("restarting anyway" in line for line in logs)


def test_restart_stops_the_active_turn_at_the_cap(freeda_home, monkeypatch):
    """Closing the journal is not stopping the work: the turn is aborted too."""
    from freeda_app.bridges import mobile_bridge as mb

    aborted: list[str] = []

    class FakeClient:
        def abort(self):
            aborted.append("owner")
            return True

    monkeypatch.setattr(mb, "client", FakeClient())
    monkeypatch.setattr(mb, "_PRINCIPAL_CLIENTS", {})
    execed, logs = _run_restart(
        monkeypatch, mb, active=lambda: True, max_wait=0.2)
    assert execed == [1]
    assert aborted == ["owner"]
    assert any("stopping it before restart" in line for line in logs)


def test_restart_waits_indefinitely_when_the_cap_is_zero(freeda_home, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    calls: list[int] = []

    def active() -> bool:
        calls.append(1)
        return len(calls) <= 2              # busy for ~1s, then idle

    execed, logs = _run_restart(monkeypatch, mb, active=active, max_wait=0)
    assert execed == [1]
    assert not any("restarting anyway" in line for line in logs)


def test_restart_closes_in_flight_turns_with_a_neutral_note(freeda_home, monkeypatch):
    """An in-place restart must never read as a failure.

    The bridge re-execs with the same PID, so the fresh image's same-PID
    reconcile would otherwise close the cut turn as ``stopped`` with
    "interrupted (the process running it exited)" -- a *Turn error* in every
    window. The bridge closes its own turn first, with a neutral note, exactly
    as the desktop does (incident 005).
    """
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.runtime import live_turn

    calls: list[tuple[str, str, str]] = []
    real = live_turn.finish_all_local

    def spy(status="stopped", error="", note=""):
        calls.append((status, error, note))
        return real(status=status, error=error, note=note)

    monkeypatch.setattr(live_turn, "finish_all_local", spy)

    turn = live_turn.begin("hello from the phone", "phone", "chat")
    assert turn

    execed, _logs = _run_restart(
        monkeypatch, mb, active=lambda: False, max_wait=3600)

    assert execed == [1]
    assert calls == [("stopped", "", "the bridge restarted")]
    snap = live_turn.snapshot()
    assert snap.get("status") == "stopped"
    assert snap.get("note") == "the bridge restarted"
    assert not snap.get("error")            # neutral: no *Turn error* row


def test_restart_closes_the_turn_even_after_the_cap_aborts_it(freeda_home, monkeypatch):
    """A turn cut at the safety cap is still closed neutrally, not as an error."""
    from freeda_app.bridges import mobile_bridge as mb
    from freeda_app.runtime import live_turn

    monkeypatch.setattr(mb, "client", None)
    monkeypatch.setattr(mb, "_PRINCIPAL_CLIENTS", {})
    turn = live_turn.begin("a long one", "phone", "code")
    assert turn

    execed, logs = _run_restart(
        monkeypatch, mb, active=lambda: True, max_wait=0.2)

    assert execed == [1]
    assert any("stopping it before restart" in line for line in logs)
    snap = live_turn.snapshot()
    assert snap.get("status") == "stopped"
    assert snap.get("note") == "the bridge restarted"
    assert not snap.get("error")


def test_request_restart_needs_a_running_loop(freeda_home, monkeypatch):
    from freeda_app.bridges import mobile_bridge as mb

    monkeypatch.setattr(mb, "BRIDGE_LOOP", None)
    monkeypatch.setattr(mb, "RESTARTING", False)
    assert mb.request_restart("test") is False

    monkeypatch.setattr(mb, "RESTARTING", True)
    monkeypatch.setattr(mb, "BRIDGE_LOOP", object())
    assert mb.request_restart("test") is False   # one is already on its way
