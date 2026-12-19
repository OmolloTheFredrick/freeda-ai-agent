"""Resolution, comparison and rate limiting for the mobile bridge token.

Phase 0, correction C1. ``FREEDA_MOBILE_TOKEN`` stays the source of truth, with
``<home>/state/bridge_token`` as a fallback. The old literal dev token is gone:
if neither is present the bridge refuses to start rather than silently accept a
well-known value. Failed handshakes are rate limited per remote address.

Standard library only.
"""
from __future__ import annotations

import hmac
import os
import time
from collections.abc import Mapping
from pathlib import Path

from . import paths

ENV_VAR = "FREEDA_MOBILE_TOKEN"
TOKEN_FILENAME = "bridge_token"


def token_file_path(home: Path | None = None) -> Path:
    """Where a fallback token lives: ``<home>/state/bridge_token``."""
    base = Path(home) if home is not None else paths.home()
    return base / "state" / TOKEN_FILENAME


def resolve_token(
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> str | None:
    """Return the configured bridge token, or ``None``.

    Order: ``FREEDA_MOBILE_TOKEN`` first, then ``<home>/state/bridge_token``.
    """
    source = os.environ if env is None else env
    token = (source.get(ENV_VAR) or "").strip()
    if token:
        return token
    try:
        token = token_file_path(home).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token or None


def token_matches(supplied: object, expected: object) -> bool:
    """Constant-time comparison; ``False`` when either side is empty/missing."""
    if not supplied or not expected:
        return False
    return hmac.compare_digest(str(supplied), str(expected))


def create_token_command(home: Path | None = None) -> str:
    """A one-line shell command that creates the token file and chmods it 0600."""
    path = token_file_path(home)
    return (
        f"mkdir -p '{path.parent}' && "
        f"python3 -c \"import pathlib,secrets; p=pathlib.Path('{path}'); "
        f"p.write_text(secrets.token_urlsafe(32)); p.chmod(0o600)\""
    )


class RateLimiter:
    """Blocks a key after too many failures inside a window.

    Defaults match the spec: 5 failures within 60s block the key for 5 minutes.
    Keys are typically remote addresses. ``clock`` is injectable for tests.
    """

    def __init__(
        self,
        *,
        max_failures: int = 5,
        window: float = 60.0,
        block: float = 300.0,
        clock=time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self.block = block
        self._clock = clock
        self._failures: dict[str, list[float]] = {}
        self._blocked: dict[str, float] = {}

    def is_blocked(self, key: str) -> bool:
        """True while ``key`` is blocked. Expired blocks clear themselves."""
        until = self._blocked.get(key)
        if until is None:
            return False
        if self._clock() >= until:
            self._blocked.pop(key, None)
            self._failures.pop(key, None)
            return False
        return True

    def record_failure(self, key: str) -> None:
        """Count a failure; block the key once the window holds enough of them."""
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        recent.append(now)
        self._failures[key] = recent
        if len(recent) >= self.max_failures:
            self._blocked[key] = now + self.block

    def record_success(self, key: str) -> None:
        """Clear the failure history and any open block for ``key``."""
        self._failures.pop(key, None)
        self._blocked.pop(key, None)
