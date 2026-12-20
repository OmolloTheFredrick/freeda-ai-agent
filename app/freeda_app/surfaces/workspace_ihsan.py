"""Ihsan demo substitutions for the workspace Home page.

Extracted during the repository-structure merge. The helpers are read-only:
with ``FREEDA_IHSAN_DEMO`` off every marker is removed and the static design is
left unchanged; with it on the demo package supplies the body, approvals,
scan-record JSON and inbox rows.
"""
from __future__ import annotations

import json
import os


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


#: The Ihsan header line when the demo is off (identical to the static design).
_IHSAN_REFRESH_STATIC = "Executive overview · refreshed 9:49 A.M. EAT"
#: Markers around the Ihsan Fund section body in the Home page.
_IHSAN_BODY_START = "<!--IHSAN_FUND_BODY_START-->"
_IHSAN_BODY_END = "<!--IHSAN_FUND_BODY_END-->"
#: Markers around the "Ihsan Fund approvals" card body in the Approvals page.
_IHSAN_APPROVALS_START = "<!--IHSAN_APPROVALS_START-->"
_IHSAN_APPROVALS_END = "<!--IHSAN_APPROVALS_END-->"
#: Markers around the scan-record JSON slot and the demo inbox rows.
_IHSAN_SCANS_START = "<!--IHSAN_SCANS_START-->"
_IHSAN_SCANS_END = "<!--IHSAN_SCANS_END-->"
_IHSAN_INBOX_START = "<!--IHSAN_INBOX_START-->"
_IHSAN_INBOX_END = "<!--IHSAN_INBOX_END-->"


def _ihsan_demo_on() -> bool:
    """True when the Ihsan demo is switched on (``FREEDA_IHSAN_DEMO``)."""
    return str(os.environ.get("FREEDA_IHSAN_DEMO", "")).strip().lower() in (
        "1", "true", "yes", "on")


def _ihsan_refresh_html() -> str:
    """The Ihsan header line: live time with the demo on, else the static text."""
    if _ihsan_demo_on():
        try:
            from freeda_core.ihsan_demo import home

            return home.refresh_label()
        except Exception:  # noqa: BLE001 - fall back to the static header
            pass
    return _IHSAN_REFRESH_STATIC


def _ihsan_demo_body() -> str:
    """The Ihsan Fund widgets rendered from the demo, or "" if unavailable."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.render()
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_approvals_body() -> str:
    """The "Ihsan Fund approvals" card rendered from the demo, or "" if off."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.approvals()
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_scans_body() -> str:
    """The demo scan records as escaped JSON for the Home slot, or "" when off."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import scans

        return json.dumps(scans.current()).replace("<", "\\u003c")
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_inbox_body() -> str:
    """The demo inbox rows (with ``data-mail-id``) when the demo is on, else ""."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.inbox_rows()
    except Exception:  # noqa: BLE001
        return ""


def _ihsan_region(page: str, start: str, end: str, demo: str) -> str:
    """Swap a marked region for ``demo`` when non-empty, else keep the static body."""
    if start not in page or end not in page:
        return page
    head, _, rest = page.partition(start)
    static, _, tail = rest.partition(end)
    if not demo:
        return head + static + tail
    return head + "\n" + demo + "\n" + tail


def _ihsan_fund_body(page: str) -> str:
    """Swap the Ihsan Fund body for the demo's widgets when the demo is on."""
    return _ihsan_region(page, _IHSAN_BODY_START, _IHSAN_BODY_END, _ihsan_demo_body())


def _ihsan_approvals(page: str) -> str:
    """Swap the "Ihsan Fund approvals" card body for the demo's when on."""
    return _ihsan_region(page, _IHSAN_APPROVALS_START, _IHSAN_APPROVALS_END,
                         _ihsan_approvals_body())


def _ihsan_scans(page: str) -> str:
    """Fill the scan-record JSON slot for the Home integration (empty when off)."""
    return _ihsan_region(page, _IHSAN_SCANS_START, _IHSAN_SCANS_END,
                         _ihsan_scans_body())


def _ihsan_inbox(page: str) -> str:
    """Swap the demo inbox rows (with ids) for the static ones when the demo is on."""
    return _ihsan_region(page, _IHSAN_INBOX_START, _IHSAN_INBOX_END,
                         _ihsan_inbox_body())
