"""The ``system_diagnostics`` tool: the machine's own vitals, on demand.

A thin, read-only adapter over :mod:`freeda_core.sysinfo` — the same collector
the desktop System panel renders — so the model can answer "how is the machine
doing?", explain slowness, or check headroom before a heavy job.

Pure reads: it matches no ``freeda_core.policy`` side-effect pattern
(``policy.is_side_effect`` is False), so it needs no approval and passes the
read-only gate in ``research`` / ``review``. Ships behind
``FREEDA_SYSTEM_TOOL`` (default off); with the flag off it is not registered, so
no mode's toolset changes.
"""
from __future__ import annotations

import json
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import sysinfo


class SystemDiagnosticsTool(BaseTool):
    name = "system_diagnostics"
    description = (
        "Read this Mac's live system vitals: CPU load, memory (used, wired, "
        "compressed, pressure), disk space and I/O, network rates, GPU "
        "utilisation, thermal state, battery, fan speed, and the top processes "
        "by CPU and by memory. Use it to answer 'how is the machine doing?', to "
        "explain slowness, or to check headroom before a heavy job. Pass "
        "`sections` to narrow the result to the parts you need; omit it for "
        "everything. Read-only."
    )
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "sections": {
                "type": "array",
                "items": {"type": "string", "enum": list(sysinfo.SECTIONS)},
                "description": (
                    "Metric blocks to include. Omit for all of them. Options: "
                    + ", ".join(sysinfo.SECTIONS) + "."
                ),
            },
            "top_processes": {
                "type": "integer",
                "description": (
                    "How many top processes to return per ranking (default "
                    f"{sysinfo.DEFAULT_TOP_PROCESSES}, capped at 20)."
                ),
            },
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        raw_sections = args.get("sections")
        sections = None
        if raw_sections is not None:
            if not isinstance(raw_sections, list):
                return ToolResult.text(
                    "system_diagnostics: sections must be a list of block names "
                    f"({', '.join(sysinfo.SECTIONS)})", is_error=True)
            sections = [str(s) for s in raw_sections]
        try:
            top = int(args.get("top_processes") or sysinfo.DEFAULT_TOP_PROCESSES)
        except (TypeError, ValueError):
            return ToolResult.text(
                "system_diagnostics: top_processes must be a whole number", is_error=True)
        top = max(1, min(top, 20))
        try:
            data = sysinfo.snapshot(sections=sections, top_processes=top)
        except ValueError as exc:
            return ToolResult.text(f"system_diagnostics: {exc}", is_error=True)
        return ToolResult.text(json.dumps(data, indent=2, default=str))
