"""Phase 5 compaction tool: rotate a session's active segment on demand.

Freeda compacts automatically at a turn boundary once the context crosses
``FREEDA_COMPACT_THRESHOLD``; this tool exposes the same procedure to the model
(or the owner) so a long conversation can be compressed deliberately. It reads
the live transcript, trims old tool output, writes a new segment, records the
segment summary in ``archive.db`` and swaps ``active_segment`` atomically.
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, compaction, session_model


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _current_chat(principal: str) -> tuple[str, str]:
    """``(session_id, transcript_name)`` for the principal's canonical chat."""
    from freeda_app.runtime import freeda_sessions

    canonical = session_model.chat_session(principal)
    rows = freeda_sessions.list_sessions(principal)
    if canonical:
        for row in rows:
            if str(row.get("id")) == canonical:
                return canonical, str(row.get("name") or "")
    if rows:
        return str(rows[0].get("id") or ""), str(rows[0].get("name") or "")
    return "", ""


class CompactNowTool(BaseTool):
    name = "compact_now"
    description = (
        "Compact the current conversation now: trim old tool output, summarise "
        "the older turns into a structured hand-over, write the new segment and "
        "keep pinned decisions and constraints verbatim. Use it when the "
        "context is getting long. Arguments: session (optional id), "
        "decisions (optional list of pinned decisions), constraints (optional "
        "list of pinned constraints)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "session": {"type": "string"},
            "decisions": {"type": "array", "items": {"type": "string"}},
            "constraints": {"type": "array", "items": {"type": "string"}},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        from freeda_app.runtime import freeda_sessions

        principal = _principal().id
        session = str(args.get("session") or "").strip()
        name = ""
        if not session:
            session, name = _current_chat(principal)
        if not session:
            return ToolResult.text("no conversation to compact", is_error=True)

        if not name:
            for row in freeda_sessions.list_sessions(principal):
                if str(row.get("id")) == session:
                    name = str(row.get("name") or "")
                    break
        path = freeda_sessions.session_path(name) if name else None
        turns = freeda_sessions.transcript_turns(path) if path else []
        if not turns:
            return ToolResult.text(f"nothing to compact for {session!r}", is_error=True)

        pinned: dict[str, Any] = {}
        if args.get("decisions"):
            pinned["decisions"] = [str(x) for x in args["decisions"]]
        if args.get("constraints"):
            pinned["constraints"] = [str(x) for x in args["constraints"]]

        result = compaction.compact_now(
            session, turns=turns, principal=principal,
            provider=str(_provider() or ""), pinned=pinned or None,
            background_summary=True)
        return ToolResult.text(
            f"compacted {session}: {result['summarised_turns']} turns into a "
            f"summary, wrote {result['to_segment']} with {result['turns']} "
            f"verbatim turns (hand-over {result['handover_chars']} chars)")


def _provider() -> str:
    try:
        from freeda_app.runtime import freeda_sessions

        rows = freeda_sessions.list_sessions()
        if rows:
            return str(rows[0].get("provider") or "")
    except Exception:  # noqa: BLE001
        pass
    return ""
