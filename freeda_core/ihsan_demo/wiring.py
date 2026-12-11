"""Wire the Ihsan demo into the running workspace, behind a flag.

Off by default: with ``FREEDA_IHSAN_DEMO`` unset, ``enabled()`` is False, the Home
page carries no banner and the dashboard bridge is a no-op -- the workspace is
unchanged. When the flag is on, the Home page shows the one-line demo banner with a
button that opens the demo dashboard (see :mod:`freeda_core.ihsan_demo.dashboard`).

This adds no authority: it only renders a banner and opens a local HTML file built
from the demo's own tenant under ``$FREEDA_HOME/ihsan-demo``. It is engagement demo
material, not a Freeda product feature.
"""
from __future__ import annotations

import os
from typing import Any

#: Demo mode flag; must match the name used in ``workspace.py``.
FLAG = "FREEDA_IHSAN_DEMO"
#: The element id of the Home banner (used by tests).
BANNER_ID = "ihsanDemoBanner"


def enabled() -> bool:
    return str(os.environ.get(FLAG, "")).strip().lower() in {"1", "true", "yes", "on"}


def banner_html() -> str:
    """The one-line Home banner with the dashboard button, or "" when off."""
    if not enabled():
        return ""
    from .fixtures import BANNER

    return (
        f'<div id="{BANNER_ID}" style="width:100%;display:flex;align-items:center;'
        "justify-content:space-between;gap:12px;padding:8px 16px;background:#3a2c07;"
        "border-bottom:1px solid #b8860b;color:#ffe9a8;"
        'font:13px/1.4 Inter,system-ui,-apple-system,sans-serif">'
        f"<span><strong>Demo</strong> &middot; {BANNER}</span>"
        '<button type="button" '
        "onclick=\"window.parent.postMessage({freeda:'ihsan_dashboard'},'*')\" "
        "style=\"cursor:pointer;background:#ffd479;color:#1c2430;border:0;"
        'border-radius:6px;padding:5px 12px;font-weight:600">Open demo dashboard</button>'
        "</div>")


def open_dashboard() -> dict[str, Any]:
    """Write and open the demo dashboard; a no-op with a reason when demo mode is off."""
    if not enabled():
        return {"ok": False, "error": f"Ihsan demo mode is off (set {FLAG}=1)"}
    from . import dashboard

    try:
        path = dashboard.write()
        opened = dashboard.open_in_browser(path)
        return {"ok": True, "path": path, "opened": bool(opened)}
    except Exception as exc:  # noqa: BLE001 - never break the workspace
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
