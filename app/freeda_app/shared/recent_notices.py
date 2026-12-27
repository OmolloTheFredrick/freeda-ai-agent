"""Live notices: turn new source items into short, deduped banners.

The detection half of the recent-updates track (R2). It reads the same
:mod:`recent_updates` digest, remembers what it has already seen, and returns a
*notice* for each genuinely new item — never for the backlog. Delivery is
injected (the bridge's ``push_event`` and a desktop banner), so this module
stays testable and free of I/O on import.

A notice is a label plus a short detail, tone and icon. It never carries a raw
email, SMS or news body. Everything is behind ``FREEDA_RECENT_UPDATES``:
:func:`enabled` is False unless that flag is on.

State lives in ``~/.freeda/recent_notices.json`` (override with
``FREEDA_RECENT_NOTICES``). The first poll seeds the state silently, so turning
the feature on does not replay the whole inbox.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

from freeda_app.shared import recent_updates

ENV_STATE = "FREEDA_RECENT_NOTICES"
ENV_SOURCES = "FREEDA_RECENT_NOTICES_SOURCES"
ENV_INTERVAL = "FREEDA_RECENT_NOTICES_SECONDS"
ENV_DESKTOP = "FREEDA_NOTIFY_DESKTOP"

#: Bundles whose interpreter gives a banner Freeda's name and icon, best first.
#: ``Freeda.app`` (main) and ``Freeda Mini.app`` both carry Freeda's portrait
#: under the shared ``ai.freeda.mini`` identity, so they lead; ``Freeda
#: Terminal.app`` and ``Freeda Workspace.app`` deliver too but their banners
#: wear the terminal or workspace glyph. The order is fixed, not first-found,
#: so any Freeda surface's banner shows the face. Without any bundle the
#: banner falls back to ``osascript`` (the pencil).
_NOTIFIER_BUNDLES = ("Freeda.app", "Freeda Mini.app",
                     "Freeda Terminal.app", "Freeda Workspace.app")
from freeda_app.paths import repo_root as _repo_root
_NOTIFY_HELPER = Path(__file__).resolve().parent.parent / "workers" / "notify_helper.py"

#: Sources worth a live banner. News and work are pull-only: they have no
#: stable "new event", so they stay in the digest and out of the banners.
DEFAULT_SOURCES = ("email", "jira")
DEFAULT_INTERVAL = 900
_SEEN_MAX = 800
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "off", "no"}


def enabled() -> bool:
    """Banners ride the same flag as the digest."""
    return recent_updates.enabled()


def _flag(name: str, default: bool = True) -> bool:
    raw = str(os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in _TRUE


def state_path() -> Path:
    raw = os.environ.get(ENV_STATE) or "~/.freeda/recent_notices.json"
    return Path(os.path.expanduser(raw))


def interval() -> int:
    """Seconds between polls, floored at one minute. Default 15 minutes."""
    try:
        return max(60, int(os.environ.get(ENV_INTERVAL) or DEFAULT_INTERVAL))
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL


def configured_sources() -> tuple[str, ...]:
    raw = os.environ.get(ENV_SOURCES)
    if not raw:
        return DEFAULT_SOURCES
    names = tuple(s.strip() for s in raw.split(",") if s.strip())
    return names or DEFAULT_SOURCES


# ---------------------------------------------------------------------------
# State (what we have already announced)
# ---------------------------------------------------------------------------
def _load_seen() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    seen = data.get("seen") if isinstance(data, dict) else None
    return seen if isinstance(seen, dict) else {}


def _save_seen(seen: dict[str, dict[str, Any]]) -> None:
    if len(seen) > _SEEN_MAX:
        ordered = sorted(seen.items(), key=lambda kv: kv[1].get("at", 0))
        seen = dict(ordered[-_SEEN_MAX:])
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"seen": seen}, indent=2) + "\n", encoding="utf-8")


def _key(source: str, item: dict[str, Any]) -> str:
    stable = item.get("key")
    if stable:
        return f"{source}:{stable}"
    return f"{source}:{item.get('title', '')}:{item.get('when', '')}"


def _signature(source: str, item: dict[str, Any]) -> str:
    """What must change for an already-seen item to earn a fresh notice."""
    return str(item.get("detail") or item.get("when") or "")


# ---------------------------------------------------------------------------
# Notice shaping
# ---------------------------------------------------------------------------
def _notice(source: str, item: dict[str, Any], label: str, detail: str,
            tone: str = "info", icon: str = "bell") -> dict[str, Any]:
    return {"source": source, "key": _key(source, item), "label": label,
            "detail": detail, "tone": tone, "icon": icon}


def notice_for_item(source: str, item: dict[str, Any]) -> dict[str, Any]:
    """A short banner for one digest item."""
    title = str(item.get("title") or "").strip()
    detail = str(item.get("detail") or "").strip()
    if source == "banking":
        return _notice(source, item, f"M-PESA · {title}", detail, icon="banknote")
    if source == "email":
        return _notice(source, item, f"New mail: {title}", detail, icon="mail")
    if source == "jira":
        key = str(item.get("key") or "")
        status = str(item.get("status") or "")
        label = f"Jira {key}" + (f": {status}" if status else "")
        return _notice(source, item, label.strip(), title, icon="square-check")
    if source == "news":
        return _notice(source, item, f"News: {title}", detail, icon="newspaper")
    if source == "work":
        return _notice(source, item, f"Worked on: {title}", detail, icon="file")
    return _notice(source, item, title, detail)


def banking_notice(row: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """A banner for one freshly stored transaction row (derived fields only)."""
    if not row:
        return None
    item = {
        "title": f"{row.get('type', 'transaction')} KES {row.get('amount', '?')}".strip(),
        "detail": str(row.get("counterparty") or row.get("phone") or ""),
        "when": str(row.get("transaction_time") or row.get("received_at") or "")[:16],
        "kind": "transaction",
        "key": str(row.get("reference") or ""),
    }
    return notice_for_item("banking", item)


def _row_epoch(row: Optional[dict[str, Any]]) -> Optional[float]:
    """Parse a stored row's ISO timestamp to epoch seconds, if it has one."""
    when = str((row or {}).get("transaction_time")
               or (row or {}).get("received_at") or "")
    if not when:
        return None
    try:
        from datetime import datetime, timezone

        stamp = datetime.fromisoformat(when)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.timestamp()
    except ValueError:
        return None


def transaction_notices(references: list[str],
                        max_age: Optional[float] = None) -> list[dict[str, Any]]:
    """Banners for transaction references a store sync just accepted.

    A row older than ``max_age`` seconds (default: at least an hour, or four
    poll intervals) is recorded as seen but kept quiet, so a first sync or a
    wake-from-sleep does not replay history. Already-seen references are
    skipped outright.
    """
    from freeda_app.integrations import mpesa_store

    if max_age is None:
        max_age = max(3600.0, float(interval()) * 4)
    cutoff = time.time() - float(max_age)
    seen = _load_seen()
    notices: list[dict[str, Any]] = []
    changed = False
    for reference in references or []:
        ref = str(reference or "")
        if not ref:
            continue
        key = f"banking:{ref}"
        if key in seen:
            continue
        row = mpesa_store.notice_for_reference(ref)
        notice = banking_notice(row)
        if not notice:
            continue
        seen[key] = {"at": time.time(), "sig": str(notice.get("detail") or "")}
        changed = True
        stamp = _row_epoch(row)
        if stamp is not None and stamp < cutoff:
            continue                       # backlog: remembered, not announced
        notices.append(notice)
    if changed:
        _save_seen(seen)
    return notices


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------
def poll(spec: Optional[recent_updates.QuerySpec] = None,
         sources: Optional[list[recent_updates.Source]] = None) -> list[dict[str, Any]]:
    """New items since the last poll. The first ever poll seeds silently."""
    spec = spec or recent_updates.spec_from_preferences()
    if sources is None:
        wanted = set(configured_sources())
        sources = [s for s in recent_updates.registered() if s.name in wanted]
    first_run = not state_path().is_file()
    data = recent_updates.digest(spec, sources=sources)
    seen = _load_seen()
    notices: list[dict[str, Any]] = []
    now = time.time()
    for result in data["sources"]:
        if result.error:
            continue
        for item in result.items:
            key = _key(result.source, item)
            if not key:
                continue
            signature = _signature(result.source, item)
            previous = seen.get(key)
            if previous is None:
                seen[key] = {"at": now, "sig": signature}
                if not first_run:
                    notices.append(notice_for_item(result.source, item))
            elif previous.get("sig") != signature:
                seen[key] = {"at": now, "sig": signature}
                notices.append(notice_for_item(result.source, item))
            else:
                previous["at"] = now
    _save_seen(seen)
    return notices


# ---------------------------------------------------------------------------
# Delivery (injected)
# ---------------------------------------------------------------------------
def emit(notices: list[dict[str, Any]],
         push: Optional[Callable[[str, dict], None]] = None,
         notify: Optional[Callable[[dict], None]] = None) -> int:
    """Deliver each notice through the given sinks. Returns how many were sent."""
    sent = 0
    for notice in notices:
        payload = {"label": notice.get("label", ""), "detail": notice.get("detail", ""),
                   "tone": notice.get("tone", "info"), "icon": notice.get("icon", "bell"),
                   "source": notice.get("source", "")}
        if push is not None:
            try:
                push("notice", payload)
            except Exception:  # noqa: BLE001 - one sink must not stop the others
                pass
        if notify is not None:
            try:
                notify(notice)
            except Exception:  # noqa: BLE001
                pass
        sent += 1
    return sent


def _freeda_app_python() -> Optional[Path]:
    """The interpreter inside an installed Freeda app bundle, if there is one."""
    root = Path.home() / "Library" / "Application Support" / "Freeda"
    for name in _NOTIFIER_BUNDLES:
        exe = root / name / "Contents" / "MacOS" / "Python"
        if exe.is_file():
            return exe
    return None


def _helper_env() -> dict[str, str]:
    """Environment for the helper: this interpreter's site-packages first."""
    import sys

    env = dict(os.environ)
    site = [p for p in sys.path if p.endswith("site-packages")]
    if site:
        parts = site + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
    return env


def _post_freeda_banner(title: str, text: str) -> bool:
    """Deliver through a Freeda bundle so the banner carries Freeda's icon.

    Returns False when no bundle or helper is available, so the caller can fall
    back to ``osascript`` (which shows the "Script Editor" pencil).
    """
    python = _freeda_app_python()
    if python is None or not _NOTIFY_HELPER.is_file():
        return False
    try:
        import subprocess

        done = subprocess.run(
            [str(python), str(_NOTIFY_HELPER), title, text],
            timeout=5, check=False, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env=_helper_env())
    except Exception:  # noqa: BLE001 - a banner must never break a poll
        return False
    return getattr(done, "returncode", 1) == 0


def desktop_notify(notice: dict[str, Any]) -> None:
    """A macOS Notification Center banner. Best-effort; never raises.

    Off with ``FREEDA_NOTIFY_DESKTOP=0``. The parent flag already gates this,
    and the flag is off by default, so nothing appears until the owner asks.
    """
    if not _flag(ENV_DESKTOP, default=True):
        return
    label = str(notice.get("label") or "Freeda")
    detail = str(notice.get("detail") or "")
    body = f"{label} — {detail}" if detail else label
    if _post_freeda_banner("Freeda", body):
        return
    try:
        import subprocess

        script = ("display notification " + json.dumps(body) +
                  " with title " + json.dumps("Freeda"))
        subprocess.run(["osascript", "-e", script], timeout=5, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 - a banner must never break a poll
        pass


def poll_and_emit(spec: Optional[recent_updates.QuerySpec] = None,
                  push: Optional[Callable[[str, dict], None]] = None,
                  notify: Optional[Callable[[dict], None]] = None) -> list[dict[str, Any]]:
    """Convenience for a scheduler tick: poll, then emit whatever is new."""
    notices = poll(spec)
    if notices:
        emit(notices, push=push, notify=notify)
    return notices
