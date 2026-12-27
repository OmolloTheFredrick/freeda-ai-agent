"""Acceptance checks for the Phase 0 bridge auth path.

Drives the real ``mobile_bridge.handle_client`` with a fake socket so the
wrong-token rejection and the rate limit are exercised end to end, not just as
units.
"""
from __future__ import annotations

import asyncio
import json

from freeda_app.bridges import mobile_bridge as mb


class FakeWebSocket:
    def __init__(self, frames, addr=("9.9.9.9", 5000)):
        self._frames = list(frames)
        self.remote_address = addr
        self.sent: list[str] = []
        self.closed = False

    def __aiter__(self):
        self._it = iter(self._frames)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration

    async def send(self, data):
        self.sent.append(data)

    async def close(self):
        self.closed = True


def _connect_frame(token, req_id=1):
    return json.dumps(
        {"type": "req", "id": req_id, "method": "connect", "params": {"token": token}}
    )


def test_wrong_token_is_rejected(monkeypatch):
    monkeypatch.setattr(mb, "TOKEN", "right-token")
    monkeypatch.setattr(mb, "AUTH_LIMITER", mb._bridge_token.RateLimiter())
    ws = FakeWebSocket([_connect_frame("wrong-token")])
    asyncio.run(mb.handle_client(ws))
    assert ws.closed is True
    assert any("Invalid token" in frame for frame in ws.sent)


def test_sixth_attempt_refused_without_comparing(monkeypatch):
    monkeypatch.setattr(mb, "TOKEN", "right-token")
    monkeypatch.setattr(mb, "AUTH_LIMITER", mb._bridge_token.RateLimiter())

    calls: list[object] = []
    real = mb._bridge_token.token_matches

    def spy(supplied, expected):
        calls.append(supplied)
        return real(supplied, expected)

    monkeypatch.setattr(mb._bridge_token, "token_matches", spy)

    for i in range(5):
        ws = FakeWebSocket([_connect_frame("wrong-token", req_id=i)])
        asyncio.run(mb.handle_client(ws))
        assert ws.closed is True
    assert len(calls) == 5

    blocked = FakeWebSocket([_connect_frame("wrong-token", req_id=99)])
    asyncio.run(mb.handle_client(blocked))
    assert blocked.closed is True
    assert len(calls) == 5  # the sixth attempt never reached the comparison
    assert blocked.sent == []  # ...and got no reply, only a close


def test_correct_token_authenticates(monkeypatch):
    monkeypatch.setattr(mb, "TOKEN", "right-token")
    monkeypatch.setattr(mb, "AUTH_LIMITER", mb._bridge_token.RateLimiter())
    ws = FakeWebSocket([_connect_frame("right-token")])
    asyncio.run(mb.handle_client(ws))
    assert ws.closed is False
    assert any('"connected"' in frame for frame in ws.sent)
