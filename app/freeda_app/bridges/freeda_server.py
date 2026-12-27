"""Hosted Freeda core (H0): the bridge's turn loop as a plain server.

This is the headless entry point proposed in ``docs/HOSTED_FREEDA_PLAN.md``
(H0). It reuses ``mobile_bridge.run_turn`` and ``mobile_bridge.handle_client``
unchanged, so a hosted turn has the same routing, sessions, memory, tools,
approvals and live-turn journal as the Mac bridge.

What it deliberately does not start (the Mac-only pieces in H0):

- ``caffeinate`` — a server never idles;
- the M-PESA ingestion API (port ``PORT + 1``);
- the Telegram bot, the reflection loop and the notice/banner loop;
- the bridge pidfile and SIGHUP re-exec; a hosted process restarts by supervisor.

The desktop and bridge paths are untouched: nothing here is imported by them,
and every phase is behind ``FREEDA_HOSTED_CORE`` (default off).

    FREEDA_HOSTED_CORE=1 python freeda_server.py --serve --host 127.0.0.1 --port 18790

Config file (optional JSON, CLI flags win)::

    {"host": "127.0.0.1", "port": 18790}

Only loopback is bound unless ``--allow-remote`` is passed. That is not a
security model: H1 (accounts/device tokens) and H2/H4 (TLS termination) are not
built, so a non-loopback bind must sit behind a TLS/Tailscale front.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18790
CONFIG_KEYS = ("host", "port")


class HostedCoreDisabled(RuntimeError):
    """Raised when ``FREEDA_HOSTED_CORE`` is off (the default)."""


class HostedCoreConfigError(ValueError):
    """Raised for an unreadable or invalid server config."""


def enabled(env: dict[str, str] | None = None) -> bool:
    """Whether the hosted core may run. Default off, as every phase must be."""
    raw = (env if env is not None else os.environ).get("FREEDA_HOSTED_CORE", "")
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def load_config(path: str | os.PathLike | None) -> dict[str, Any]:
    """Read the small server config (``host`` and ``port`` only)."""
    if path in (None, ""):
        return {}
    config_path = Path(path).expanduser()
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise HostedCoreConfigError(f"cannot read config {config_path}: {exc}") from exc
    except ValueError as exc:
        raise HostedCoreConfigError(f"config {config_path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise HostedCoreConfigError("config must be a JSON object")
    unknown = sorted(set(raw) - set(CONFIG_KEYS))
    if unknown:
        raise HostedCoreConfigError(
            f"unknown config keys: {', '.join(unknown)} (allowed: {', '.join(CONFIG_KEYS)})")
    config: dict[str, Any] = {}
    if "host" in raw:
        if not isinstance(raw["host"], str) or not raw["host"].strip():
            raise HostedCoreConfigError("host must be a non-empty string")
        config["host"] = raw["host"].strip()
    if "port" in raw:
        try:
            port = int(raw["port"])
        except (TypeError, ValueError) as exc:
            raise HostedCoreConfigError("port must be an integer") from exc
        if not 1 <= port <= 65535:
            raise HostedCoreConfigError("port must be between 1 and 65535")
        config["port"] = port
    return config


def _bridge_module():
    """Import the bridge lazily so a flag-off run imports nothing it needs."""
    from freeda_app.bridges import mobile_bridge  # noqa: PLC0415 - deliberate: the flag is checked first

    return mobile_bridge


def _is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "::1", "localhost")


async def start(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *,
                allow_remote: bool = False):
    """Bind the hosted core and return ``(server, bound_port)``.

    Raises :class:`HostedCoreDisabled` before importing the bridge when the flag
    is off, and ``RuntimeError`` when no bridge token is configured (fail closed,
    the same rule as the Mac bridge).
    """
    if not enabled():
        raise HostedCoreDisabled(
            "hosted core is off; set FREEDA_HOSTED_CORE=1 to serve")

    if not _is_loopback(host) and not allow_remote:
        raise HostedCoreConfigError(
            f"refusing to bind {host}: pass --allow-remote and put a TLS "
            "or Tailscale front in place (H1/H2 are not built)")

    bridge = _bridge_module()
    token = bridge._bridge_token.resolve_token()
    if not token:
        raise RuntimeError(
            "Refusing to start: no bridge token is configured. Set "
            "FREEDA_MOBILE_TOKEN, or create one with: "
            + bridge._bridge_token.create_token_command())

    bridge.TOKEN = token
    bridge.BRIDGE_LOOP = asyncio.get_running_loop()
    if bridge.client is None:
        bridge.log("Hosted core: the model client failed to initialize; "
                   "turns will be refused until it does.")

    server = await _serve_websocket(bridge, host, port)
    bound = port
    sockets = getattr(server, "sockets", None) or []
    if sockets:
        bound = sockets[0].getsockname()[1]
    return server, bound


async def _serve_websocket(bridge, host: str, port: int):
    """The one transport H0 needs: the phone's existing WebSocket protocol."""
    import websockets  # noqa: PLC0415 - only needed when serving

    return await websockets.serve(
        bridge.handle_client, host, port, max_size=bridge.MAX_FRAME_BYTES)


async def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *,
                allow_remote: bool = False) -> None:
    """Run the hosted core until the process is asked to stop."""
    server, bound = await start(host, port, allow_remote=allow_remote)
    bridge = _bridge_module()
    bridge.SERVER = server
    bridge.log(f"⚡ Freeda hosted core on ws://{host}:{bound}"
               f" ({'loopback only' if _is_loopback(host) else 'remote bind'})")
    bridge.log("🔑 Token: configured (value not logged)")
    bridge.log(f"🆔 PID {os.getpid()} · restart: restart this process")
    try:
        await asyncio.Future()
    finally:
        server.close()
        await server.wait_closed()


def _resolve_options(args) -> tuple[str, int]:
    config = load_config(args.config)
    host = args.host or config.get("host") or DEFAULT_HOST
    port = args.port if args.port is not None else config.get("port", DEFAULT_PORT)
    return host, int(port)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="freeda_server",
        description="Hosted Freeda core (H0): the bridge turn loop, headless.")
    parser.add_argument("--serve", action="store_true",
                        help="run the server (required)")
    parser.add_argument("--host", default=None,
                        help=f"bind address (default {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=None,
                        help=f"bind port (default {DEFAULT_PORT})")
    parser.add_argument("--config", default=None,
                        help="JSON file with host/port (CLI flags win)")
    parser.add_argument("--allow-remote", action="store_true",
                        help="allow a non-loopback bind (needs a TLS/Tailscale front)")
    args = parser.parse_args(argv)

    if not args.serve:
        parser.print_help()
        return 2
    if not enabled():
        print("Hosted core is off. Set FREEDA_HOSTED_CORE=1 to serve.", file=sys.stderr)
        return 2
    try:
        host, port = _resolve_options(args)
        asyncio.run(serve(host, port, allow_remote=args.allow_remote))
    except HostedCoreConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())