"""Wire the Ihsan demo into the running workspace, behind a flag.

Off by default: with ``FREEDA_IHSAN_DEMO`` unset, ``enabled()`` is False and the
dashboard bridge is a no-op -- the workspace is unchanged. When the flag is on,
``WorkspaceApi.home_html()`` renders the demo's data into the Home "Ihsan Fund"
widgets and the "Ihsan Fund approvals" card (see :mod:`freeda_core.ihsan_demo.home`),
and this module can still write/open the standalone dashboard HTML file.

This adds no authority: it only renders the demo's own tenant under
``$FREEDA_HOME/ihsan-demo`` and opens a local HTML file built from it. It is
engagement demo material, not a Freeda product feature.
"""
from __future__ import annotations

import os
from typing import Any

#: Demo mode flag; must match the name used in ``workspace.py``.
FLAG = "FREEDA_IHSAN_DEMO"


def enabled() -> bool:
    return str(os.environ.get(FLAG, "")).strip().lower() in {"1", "true", "yes", "on"}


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
