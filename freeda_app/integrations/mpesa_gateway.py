"""Authenticated local HTTP ingestion endpoint for phone-originated M-PESA SMS."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import json
import re
import time

from aiohttp import web


def create_app(token: str, on_ingest=None) -> web.Application:
    app = web.Application(client_max_size=16 * 1024)
    configured = len(token) >= 24

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"service": "freeda-mpesa", "configured": configured})

    async def receive_sms(request: web.Request) -> web.Response:
        if not configured:
            raise web.HTTPServiceUnavailable(text="M-PESA ingestion is not configured")
        timestamp = request.headers.get("X-Freeda-Timestamp", "")
        if not re.fullmatch(r"\d{10}", timestamp):
            raise web.HTTPUnauthorized(text="missing or invalid signature timestamp")
        try:
            signed_at = int(timestamp)
            timestamp_bytes = timestamp.encode("ascii")
        except (ValueError, UnicodeEncodeError):
            raise web.HTTPUnauthorized(text="missing or invalid signature timestamp")
        if abs(int(time.time()) - signed_at) > 300:
            raise web.HTTPUnauthorized(text="signature timestamp expired")
        raw_body = await request.read()
        expected = hmac.new(token.encode("utf-8"), timestamp_bytes + b"." + raw_body,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("X-Freeda-Signature", ""), expected):
            raise web.HTTPUnauthorized(text="invalid signature")
        try:
            data = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="expected JSON")
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text="expected a JSON object")
        sender, body = data.get("sender"), data.get("body")
        received_at_ms = data.get("received_at_ms")
        if (not isinstance(sender, str) or not isinstance(body, str) or len(body) > 4096
                or (received_at_ms is not None and not isinstance(received_at_ms, (int, float)))):
            raise web.HTTPBadRequest(text="sender and body are required; body must be under 4096 characters")
        from freeda_app.integrations import mpesa_store
        result = await asyncio.to_thread(mpesa_store.ingest, sender, body, received_at_ms)
        # A fresh transaction earns a live notice (R2). Duplicates and
        # unparsed messages do not; the phone still gets the JSON result.
        if on_ingest is not None and result.get("accepted") and not result.get("duplicate"):
            row = await asyncio.to_thread(mpesa_store.notice_for_reference,
                                          result.get("reference", ""))
            try:
                outcome = on_ingest(row)
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception:  # noqa: BLE001 - a notice must not fail ingestion
                pass
        return web.json_response(result)

    app.router.add_get("/api/mpesa/health", health)
    app.router.add_post("/api/mpesa/sms", receive_sms)
    return app
