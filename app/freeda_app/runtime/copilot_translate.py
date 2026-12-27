"""SDK-to-Freeda translation helpers and the per-turn record.

Extracted from ``copilot_agent`` — the value marshalling helpers, the grant
check, the permission-request describer and the ``_Turn`` state bag. Pure
helpers plus a plain record; no client or loop access.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Optional

from typing import Callable

Emit = Callable[[str, dict], None]

def _clip(value: Any, limit: int = 4000) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str) if value is not None else ""
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} more chars)"


def _val(obj: Any, name: str, default: Any = None) -> Any:
    value = getattr(obj, name, default)
    return default if value is None else value


def _enum(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _append_turn_block(blocks: list[dict[str, Any]], kind: str, text: str) -> None:
    if not text:
        return
    if blocks and blocks[-1].get("type") == kind:
        blocks[-1]["text"] += text
    else:
        blocks.append({"type": kind, "text": text})


def _grant_denies(grant: Any, kind: str) -> tuple[bool, str]:
    """C3: whether the narrowed grant denies a permission ``kind`` (all 12).

    Returns ``(denied, reason)``. A missing grant means the owner (allow), so
    the pre-C3 behaviour is kept for the flag-0 path.
    """
    if grant is None:
        return False, ""
    from freeda_core.coding_agents.base import grant_allows, permission_tool
    tool = permission_tool(kind)
    if grant_allows(grant, tool):
        return False, ""
    detail = getattr(grant, "denial_reason", None)
    reason = detail(tool) if callable(detail) else ""
    return True, (str(reason) or f"the grant does not allow {tool}")


class _Turn:
    """Per-turn state shared by the event and permission handlers."""

    def __init__(self, emit: Emit, model: str) -> None:
        self.emit = emit
        self.model = model
        self.text: list[str] = []
        self.final = ""
        self.reasoning: list[str] = []
        self.blocks: list[dict[str, Any]] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        self.cost = 0.0
        self.context: dict[str, int] = {}
        self.tools: list[str] = []
        self.calls: dict[str, tuple[str, float]] = {}
        self.error = ""
        self.done: Optional[asyncio.Future] = None
        self.sent = False
        self.aborted = False
        self.title = ""
        #: C3: the narrowed grant (native code_task only), the per-task cost
        #: cap, the first grant-denied permission and a spent cap.
        self.grant: Any = None
        self.max_cost: float = 0.0
        self.denied: dict[str, Any] = {}
        self.limit: str = ""
        self.session: Any = None
        #: C4: the exact tools the owner approved for a single re-run.
        self.approved: set[str] = set()


def _describe(req: Any, grant: Any = None) -> tuple[dict[str, Any], str]:
    """Approval-card fields plus an "always allow" key for the request."""
    kind = _enum(_val(req, "kind", ""))
    intention = str(_val(req, "intention", "") or "")
    meta = [{"label": "Agent", "value": "GitHub Copilot", "icon": "bot"}]
    if kind == "shell":
        command = str(_val(req, "full_command_text", "") or "")
        ids = [str(_val(c, "identifier", "")) for c in (_val(req, "commands", []) or [])]
        fields = dict(title="Copilot wants to run a command", message=intention, code=command,
                      question="Run this command in the project folder?", approve_label="Run")
        target = "shell:" + (",".join(sorted(i for i in ids if i)) or command)
    elif kind == "write":
        name = str(_val(req, "file_name", "") or "")
        fields = dict(title="Copilot wants to edit a file", message=intention or name,
                      code=_clip(_val(req, "diff", "") or _val(req, "new_file_contents", "") or "", 6000),
                      question=f"Allow changes to {os.path.basename(name) or 'this file'}?",
                      approve_label="Allow edit")
        meta.append({"label": "File", "value": name, "icon": "file"})
        target = "write:*"
    elif kind == "read":
        path = str(_val(req, "path", "") or "")
        fields = dict(title="Copilot wants to read a file", message=intention, code=path,
                      question="Allow reading this path?", approve_label="Allow")
        target = "read:" + os.path.dirname(path)
    elif kind == "url":
        url = str(_val(req, "url", "") or "")
        fields = dict(title="Copilot wants to fetch a URL", message=intention, code=url,
                      question="Allow this web request?", approve_label="Allow")
        from urllib.parse import urlsplit
        target = "url:" + (urlsplit(url).hostname or url)
    elif kind == "mcp":
        server = str(_val(req, "server_name", "") or "")
        tool = str(_val(req, "tool_title", "") or _val(req, "tool_name", "") or "")
        fields = dict(title=f"Copilot wants to use {tool or 'an MCP tool'}", message=intention,
                      code=_clip(_val(req, "args", "") or "", 3000),
                      question="Allow this tool call?", approve_label="Allow")
        meta.append({"label": "Server", "value": server, "icon": "plug"})
        target = f"mcp:{server}:{_val(req, 'tool_name', '')}"
    else:
        fields = dict(title=f"Copilot permission: {kind or 'action'}", message=intention,
                      code=_clip({k: v for k, v in getattr(req, "__dict__", {}).items()
                                  if not k.startswith("_")}, 3000),
                      question="Allow this action?", approve_label="Allow")
        target = f"{kind}:*"
    meta.append({"label": "Permission", "value": kind or "action", "icon": "shield"})
    if grant is not None:
        lineage = getattr(grant, "lineage", "") or getattr(grant, "tier", "")
        if lineage:
            meta.append({"label": "chain", "value": str(lineage), "icon": "git-branch"})
    fields.update(meta=meta, deny_label="Deny", options=[{"id": "always", "label": "Always allow"}])
    return fields, target


