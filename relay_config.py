"""Where the movie relay advertises itself, and on which port.

Both knobs are an environment variable with a file fallback under Freeda's home,
so a supervisor can point a tunnel at the relay without restarting the bridge:
a Cloudflare quick tunnel's URL changes on every run, and the launch environment
cannot.

* ``FREEDA_RELAY_PORT`` / ``<home>/relay_port`` — pin the listening port, so a
  handed-out link (and a tunnel aimed at it) survives a bridge restart.
* ``FREEDA_RELAY_BASE_URL`` / ``<home>/relay_base_url`` — the public base URL to
  hand out instead of the LAN IP (a tunnel or a Tailscale host).
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path


def _home() -> Path:
    """Freeda's state root: ``$FREEDA_HOME`` when set, else ``~/.freeda``."""
    raw = os.environ.get("FREEDA_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".freeda"


def _read(name: str) -> str:
    try:
        return (_home() / name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def pinned_port() -> int:
    """The port the relay should bind, or 0 for an ephemeral one."""
    raw = os.environ.get("FREEDA_RELAY_PORT", "").strip() or _read("relay_port")
    try:
        return int(raw)
    except ValueError:
        return 0


def public_base() -> str:
    """An external base URL to advertise, or '' to fall back to the LAN IP."""
    return (os.environ.get("FREEDA_RELAY_BASE_URL", "").strip()
            or _read("relay_base_url"))


def _write(name: str, text: str) -> None:
    """Atomically write a config file under Freeda's home, mode 0600."""
    home = _home()
    home.mkdir(parents=True, exist_ok=True)
    path = home / name
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def set_public_base(url: str) -> None:
    """Record the base a tunnel currently serves (or '' when it is down)."""
    _write("relay_base_url", (url or "").strip() + "\n")


def set_pinned_port(port: int) -> None:
    """Pin the relay's listening port for the next start."""
    _write("relay_port", f"{int(port)}\n")


def token_secret() -> bytes:
    """The relay's HMAC key, created once and kept across restarts.

    Tokens are only usable while the process that signed them lives, so without
    a stored key a pinned port would still hand out links that die on the next
    restart. The file is created on first use (0600).
    """
    try:
        raw = bytes.fromhex(_read("relay_secret"))
        if len(raw) >= 16:
            return raw
    except ValueError:
        pass
    raw = secrets.token_bytes(32)
    _write("relay_secret", raw.hex())
    return raw
