"""H0 — the hosted core serves a turn over the wire.

The model is scripted (never a live call): a fake client emits one tool call and
asks the real approvals broker for one card. With no UI and no TTY in a test, the
broker must deny it with ``no-ui`` — the hosted server's designed behaviour.

The Mac bridge's own path is not exercised here; its tests remain the
regression proof that flag-off behaviour is unchanged.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from freeda_app.runtime import approvals
from freeda_app.bridges import freeda_server as srv
from freeda_app.bridges import mobile_bridge as mb


# ---------------------------------------------------------------------------
# Flag and config
# ---------------------------------------------------------------------------
def test_the_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FREEDA_HOSTED_CORE", raising=False)
    assert srv.enabled() is False

    for value in ("1", "true", "YES", "on"):
        assert srv.enabled({"FREEDA_HOSTED_CORE": value}) is True
    for value in ("0", "", "no", "off", "2"):
        assert srv.enabled({"FREEDA_HOSTED_CORE": value}) is False


def test_serve_refuses_when_the_flag_is_off(monkeypatch, capsys):
    monkeypatch.delenv("FREEDA_HOSTED_CORE", raising=False)
    assert srv.main(["--serve"]) == 2
    assert "FREEDA_HOSTED_CORE=1" in capsys.readouterr().err


def test_the_flag_off_path_never_imports_the_bridge(monkeypatch):
    """The refusal happens before any bridged module is touched."""
    monkeypatch.delenv("FREEDA_HOSTED_CORE", raising=False)

    def boom():
        raise AssertionError("the bridge must not be imported with the flag off")

    monkeypatch.setattr(srv, "_bridge_module", boom)
    assert srv.main(["--serve"]) == 2


def test_without_serve_it_prints_help(monkeypatch, capsys):
    monkeypatch.delenv("FREEDA_HOSTED_CORE", raising=False)
    assert srv.main([]) == 2
    assert "Hosted Freeda core" in capsys.readouterr().out


def test_config_reads_host_and_port(tmp_path):
    path = tmp_path / "server.json"
    path.write_text('{"host": "127.0.0.1", "port": 18790}', encoding="utf-8")
    assert srv.load_config(path) == {"host": "127.0.0.1", "port": 18790}
    assert srv.load_config(None) == {}


def test_config_rejects_unknown_keys_and_bad_values(tmp_path):
    path = tmp_path / "server.json"
    for text, message in (
        ('{"token": "x"}', "unknown config keys"),
        ("[]", "JSON object"),
        ('{"port": "soon"}', "integer"),
        ('{"port": 70000}', "between"),
        ('{"host": ""}', "non-empty"),
        ("not json", "not valid JSON"),
    ):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(srv.HostedCoreConfigError, match=message):
            srv.load_config(path)


def test_a_remote_bind_needs_the_explicit_flag(monkeypatch):
    monkeypatch.setenv("FREEDA_HOSTED_CORE", "1")
    with pytest.raises(srv.HostedCoreConfigError, match="allow-remote"):
        asyncio.run(srv.start("0.0.0.0", 0))


def test_a_missing_token_refuses_to_start(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_HOSTED_CORE", "1")
    monkeypatch.setenv("FREEDA_HOME", str(tmp_path))
    monkeypatch.delenv("FREEDA_MOBILE_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="no bridge token"):
        asyncio.run(srv.start("127.0.0.1", 0))


# ---------------------------------------------------------------------------
# One turn over the wire
# ---------------------------------------------------------------------------
class FakeModel:
    """A scripted model: one turn, one tool call, one approval request."""

    def __init__(self, decisions: list):
        self.decisions = decisions
        self.messages: list = []

    def chat(self, messages, **kwargs):
        self.messages = messages
        emit = kwargs["on_event"]
        emit("state", {"name": "thinking"})
        emit("tool_start", {"name": "reminders", "args": {"action": "list"}})
        emit("tool_end", {"name": "reminders", "result": "[]", "error": False})
        self.decisions.append(approvals.request_approval(
            title="Run the tool?", message="scripted, no UI", timeout=2))
        emit("text", {"text": "one turn done"})
        return {"choices": [{"message": {"content": "one turn done"}}],
                "route": "fake"}

    def abort(self):
        return False

    def active_session_path(self):
        return ""


async def _frames_until(ws, req_id: int, timeout: float = 15.0):
    """Read frames until the response for ``req_id``; return (frames, response)."""
    frames: list[dict] = []
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout)
        frame = json.loads(raw)
        frames.append(frame)
        if frame.get("type") == "res" and frame.get("id") == req_id:
            return frames, frame


def test_one_turn_over_the_wire_with_a_tool_call_and_a_denied_approval(
        monkeypatch, tmp_path):
    import websockets

    monkeypatch.setenv("FREEDA_HOSTED_CORE", "1")
    monkeypatch.setenv("FREEDA_MOBILE_TOKEN", "h0-test-token")
    monkeypatch.setattr(mb, "MODE_FILE", tmp_path / "mobile_mode.json")
    monkeypatch.setattr(mb, "PID_FILE", tmp_path / "bridge.pid")

    decisions: list = []
    model = FakeModel(decisions)
    monkeypatch.setattr(mb, "client", model)

    def no_keep_awake(*args, **kwargs):
        raise AssertionError("a hosted server must not start caffeinate")

    monkeypatch.setattr(mb._keep_awake, "start", no_keep_awake)
    # Never let another test's sink answer this card.
    approvals.BROKER.clear_sink()
    assert approvals.BROKER.has_sink() is False

    async def drive():
        server, port = await srv.start("127.0.0.1", 0)
        try:
            url = f"ws://127.0.0.1:{port}"
            async with websockets.connect(url) as ws:
                await ws.send(json.dumps({
                    "type": "req", "id": 1, "method": "connect",
                    "params": {"token": "h0-test-token"}}))
                _, connected = await _frames_until(ws, 1)
                assert connected["ok"] is True
                assert connected["result"]["status"] == "connected"

                await ws.send(json.dumps({
                    "type": "req", "id": 2, "method": "chat.send",
                    "params": {"message": "hello hosted core",
                               "mode": "chat", "session": "h0-test"}}))
                frames, response = await _frames_until(ws, 2)
                return frames, response
        finally:
            server.close()
            await server.wait_closed()

    try:
        frames, response = asyncio.run(drive())
    finally:
        approvals.BROKER.clear_sink()

    assert response["ok"] is True, response
    assert "one turn done" in response["result"]["reply"]
    assert response["result"]["route"] == "fake"

    names = [frame.get("name") for frame in frames if frame.get("type") == "event"]
    assert "tool_start" in names and "tool_end" in names
    assert any(frame.get("name") == "status" for frame in frames)

    assert len(decisions) == 1
    assert decisions[0].approved is False
    assert decisions[0].source == "no-ui"
    # The hosted core never claims the Mac bridge's pidfile; its mode file is
    # the normal phone-mode store, redirected here to the test home.
    assert not (tmp_path / "bridge.pid").exists()


def test_start_fails_closed_without_a_model_client(monkeypatch, tmp_path):
    """A hosted server with no client still binds, but turns report the error."""
    import websockets

    monkeypatch.setenv("FREEDA_HOSTED_CORE", "1")
    monkeypatch.setenv("FREEDA_MOBILE_TOKEN", "h0-test-token")
    monkeypatch.setattr(mb, "MODE_FILE", tmp_path / "mobile_mode.json")
    monkeypatch.setattr(mb, "client", None)

    async def drive():
        server, port = await srv.start("127.0.0.1", 0)
        try:
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                await ws.send(json.dumps({
                    "type": "req", "id": 1, "method": "connect",
                    "params": {"token": "h0-test-token"}}))
                await _frames_until(ws, 1)
                await ws.send(json.dumps({
                    "type": "req", "id": 2, "method": "chat.send",
                    "params": {"message": "hello", "mode": "chat"}}))
                _, response = await _frames_until(ws, 2)
                return response
        finally:
            server.close()
            await server.wait_closed()

    response = asyncio.run(drive())
    assert response["ok"] is False
    assert "model client failed to start" in response["error"]