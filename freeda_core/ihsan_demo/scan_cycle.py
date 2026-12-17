"""The timed live-inbox scan cycle for the Ihsan demo (plan Slice B).

The bridge runs :func:`maybe_run` on a timer. When ``FREEDA_IHSAN_SCAN_CYCLE``
is on **and** the demo is on (``FREEDA_IHSAN_DEMO``) **and** the live inbox is on
(``FREEDA_IHSAN_DEMO_LIVE``), one tick:

1. reads the recent inbox through :class:`~freeda_core.ihsan_demo.live.LiveInbox`;
2. records it with :func:`freeda_core.ihsan_demo.scans.scan_once` (idempotent);
3. for genuinely new mail in a :data:`~freeda_core.ihsan_demo.scans.FLAGGED` bucket,
   raises one notice (D5) and adds one owner notification with a click target
   (D7/D8).

The first scan after a reset **seeds silently** — it records the inbox and
announces nothing — so enabling the cycle never replays the backlog. A job
proposes; it never opens an approval card. Every failure is logged by the caller
and retried on the next tick; nothing here reads secrets or sends mail.

Reads only. Engagement demo material, not a Freeda product feature.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Optional

from . import live, scans, wiring

#: Master switch for the timed scan (default off).
ENV_FLAG = "FREEDA_IHSAN_SCAN_CYCLE"
#: Seconds between ticks (clamped to at least :data:`MIN_INTERVAL`).
ENV_INTERVAL = "FREEDA_IHSAN_SCAN_INTERVAL"
#: How many recent messages a tick considers (clamped to the live adapter's range).
ENV_LIMIT = "FREEDA_IHSAN_SCAN_LIMIT"

DEFAULT_INTERVAL = 300
MIN_INTERVAL = 120
DEFAULT_LIMIT = 10
_TRUE = {"1", "true", "yes", "on"}


def _flag(name: str) -> bool:
    return str(os.environ.get(name) or "").strip().lower() in _TRUE


def enabled() -> bool:
    """True when the cycle should run: its flag on, and demo + live both on."""
    return _flag(ENV_FLAG) and wiring.enabled() and live.enabled()


def interval() -> int:
    """Seconds between ticks (``FREEDA_IHSAN_SCAN_INTERVAL``), floored at 120 s."""
    try:
        return max(MIN_INTERVAL, int(os.environ.get(ENV_INTERVAL) or DEFAULT_INTERVAL))
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL


def limit() -> int:
    """Messages per tick (``FREEDA_IHSAN_SCAN_LIMIT``), clamped to the adapter's range."""
    try:
        raw = int(os.environ.get(ENV_LIMIT) or DEFAULT_LIMIT)
    except (TypeError, ValueError):
        raw = DEFAULT_LIMIT
    return max(live.DEFAULT_LIMIT, min(raw, live.MAX_LIMIT))


def _subject(record: dict[str, Any]) -> str:
    return " ".join(str(record.get("subject") or "Email").split())[:90]


def _is_fraud(record: dict[str, Any]) -> bool:
    return str(record.get("bucket") or "") == "possible_fraud"


def _notice(record: dict[str, Any]) -> dict[str, Any]:
    """The short banner for one flagged scan (derived fields only, no body)."""
    fraud = _is_fraud(record)
    return {
        "source": "ihsan",
        "label": "Ihsan · possible fraud" if fraud else "Ihsan · needs the CEO",
        "detail": f"{_subject(record)} · {record.get('label') or 'unlabelled'}",
        "tone": "warn",
        "icon": "shield-alert" if fraud else "mail",
    }


def _pool(record: dict[str, Any]) -> dict[str, Any]:
    """Add the owner's Home-bell entry for one flagged scan (D7), clickable (D8)."""
    from freeda_core import access, notifications

    fraud = _is_fraud(record)
    return notifications.add(
        access.OWNER_LOCAL,
        "Ihsan · possible fraud" if fraud else "Ihsan · needs the CEO",
        f"{_subject(record)} · {record.get('label') or 'unlabelled'}",
        level="critical" if fraud else "warning",
        source="ihsan",
        target={"widget": "ihsan-scans", "mail_id": str(record.get("id") or "")},
    )


def run_once(tenant: Any = None, *,
             notify: Optional[Callable[[list[dict[str, Any]]], None]] = None) -> dict[str, Any]:
    """One scan tick: read, record, then notice/pool the new flagged mail.

    ``tenant`` defaults to :func:`freeda_core.ihsan_demo.live.build_tenant` (the
    live inbox when ``FREEDA_IHSAN_DEMO_LIVE`` is on, the fixtures otherwise).
    ``notify`` receives the notice list once; the bridge passes a callback that
    emits them. The first run after a reset records the inbox but announces
    nothing (``seeded``), so enabling the cycle never replays the backlog.

    Returns ``scans.scan_once``'s summary plus ``seeded``, ``notices`` and
    ``pooled`` counts.
    """
    tenant = tenant or live.build_tenant(limit=limit())
    seeded = not bool(scans.meta())
    result = scans.scan_once(tenant, limit=limit())
    records = scans.current()["scans"]
    flagged = [records[mid] for mid in result.get("flagged") or [] if mid in records]

    if seeded or not flagged:
        return {**result, "seeded": seeded, "notices": 0, "pooled": 0}

    notices = [_notice(record) for record in flagged]
    if notify is not None:
        try:
            notify(notices)
        except Exception:  # noqa: BLE001 - a notifier must not fail the scan
            pass

    pooled = 0
    for record in flagged:
        try:
            _pool(record)
            pooled += 1
        except Exception:  # noqa: BLE001 - a pool write must not fail the scan
            pass
    return {**result, "seeded": False, "notices": len(notices), "pooled": pooled}


def maybe_run(tenant: Any = None, *,
              notify: Optional[Callable[[list[dict[str, Any]]], None]] = None) -> Optional[dict[str, Any]]:
    """Run one tick when :func:`enabled`; ``None`` when the cycle is off."""
    if not enabled():
        return None
    return run_once(tenant, notify=notify)


def serve_forever() -> None:
    """Run the cycle in the foreground (the ``--scan-loop`` CLI) until interrupted."""
    while True:
        try:
            result = run_once()
            print(f"scan: +{len(result.get('added') or [])} added, "
                  f"{result.get('notices', 0)} flagged, {result.get('pooled', 0)} pooled")
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop must never die
            print(f"scan failed: {type(exc).__name__}: {exc}")
        time.sleep(interval())