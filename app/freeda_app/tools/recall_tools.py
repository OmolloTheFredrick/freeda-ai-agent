"""Phase 4 recall tool adapters (archive-backed).

These wrap :mod:`freeda_core.recall`, which reads the per-principal archive.
They take over the ``session_search`` / ``session_recall`` / ``session_read`` /
``session_list`` names from the older summary-file tools in ``session_tools``
(the plan assigns those names to the archive in Phase 4). Every call resolves
the principal through ``access`` and fails closed.

The retrieved text is data, not instructions; tainted turns are flagged.
"""
from __future__ import annotations

from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, recall, session_model


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _project() -> str:
    """The current code folder, when one is set (for scope='project')."""
    try:
        from freeda_app.runtime import code_backend

        return str(code_backend.folder() or "")
    except Exception:  # noqa: BLE001 - no project context is fine
        return ""


def _pointer(row: dict[str, Any]) -> str:
    stem = row.get("segment_stem") or row.get("segment") or ""
    return f"{row.get('session', '')}#{stem}#{row.get('seq_from')}-{row.get('seq_to')}"


def _render_search(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "no matching turns"
    lines = []
    for row in rows:
        kind = "project" if str(row.get("session", "")).startswith("c-") else "turn"
        flag = " [hidden]" if row.get("hidden") else ""
        text = " ".join(str(row.get("text") or "").split())
        lines.append(f"- ({_pointer(row)}, {kind}){flag} {text}")
    return "\n".join(lines)


class SessionSearchTool(BaseTool):
    name = "session_search"
    description = (
        "Search everything Freeda has archived from past conversations "
        "(full-text, not just summaries). Scope may be 'session', 'project' "
        "or 'all'. Arguments: query (string), scope (optional), k (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "scope": {"type": "string", "default": "all"},
            "k": {"type": "integer", "default": 8},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        rows = recall.session_search(
            _principal().id, query,
            scope=str(args.get("scope") or "all"),
            k=int(args.get("k") or 8), project=_project())
        return ToolResult.text(_render_search(rows))


class SessionRecallTool(BaseTool):
    name = "session_recall"
    description = (
        "Best-effort recall: searches segment summaries first, then drills into "
        "the raw turns for the matching range. Use it to answer 'what did we "
        "decide about X'. Arguments: query (string), k (optional), "
        "scope ('auto'|'session'|'project'|'all'), depth ('summary'|'turns')."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "k": {"type": "integer", "default": 5},
            "scope": {"type": "string", "default": "auto"},
            "depth": {"type": "string", "default": "summary"},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        outcome = recall.session_recall(
            _principal().id, query,
            k=int(args.get("k") or 5),
            scope=str(args.get("scope") or "auto"),
            depth=str(args.get("depth") or "summary"),
            project=_project())
        rows = outcome.get("results") or []
        if not rows:
            return ToolResult.text(f"nothing recalled for {query!r}")
        header = f"recall for {query!r} (scope={outcome.get('scope')}"
        if outcome.get("widened"):
            header += ", widened"
        header += ")"
        return ToolResult.text(header + "\n" + _render_search(rows))


class SessionReadTool(BaseTool):
    name = "session_read"
    description = (
        "Read the raw archived turns for a session between two sequence "
        "numbers, the next level down from a recall pointer. Arguments: "
        "session (string), segment (optional), seq_from (optional), "
        "seq_to (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "session": {"type": "string"},
            "segment": {"type": "string"},
            "seq_from": {"type": "integer"},
            "seq_to": {"type": "integer"},
        },
        "required": ["session"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        session = str(args.get("session") or args.get("id") or "").strip()
        if not session:
            return ToolResult.text("session is required", is_error=True)
        rows = recall.session_read(
            _principal().id, session,
            segment=str(args.get("segment") or ""),
            seq_from=args.get("seq_from"), seq_to=args.get("seq_to"))
        if not rows:
            return ToolResult.text(f"no turns archived for {session!r}")
        lines = []
        for row in rows:
            flag = " [tainted]" if row.get("tainted") else ""
            lines.append(f"[{row['seq']}] {row['role']}{flag}: {row['content']}")
        return ToolResult.text("\n".join(lines))


class SessionListTool(BaseTool):
    name = "session_list"
    description = (
        "List the conversations Freeda can recall, including hidden ones "
        "(sub-agent and automation runs), newest first. Arguments: kind "
        "(optional: chat|project|internal)."
    )
    parameters = {
        "type": "object",
        "properties": {"kind": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        rows = recall.session_list(_principal().id,
                                   kind=str(args.get("kind") or "").strip())
        if not rows:
            return ToolResult.text("(no archived sessions)")
        lines = []
        for row in rows:
            flag = " [hidden]" if row.get("hidden") else ""
            title = str(row.get("title") or "").strip() or "(untitled)"
            lines.append(f"- {row['session']}{flag} ({row['kind']}) — {title}")
        return ToolResult.text("\n".join(lines))
