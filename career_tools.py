"""``career_profile`` — the owner's CV and job-search preferences.

The logic lives in :mod:`freeda_core.career.profile`; this is the adapter. Reads
are free; every write (CV, preferences, imported CV, forget) raises an approval
card first and writes nothing when it is denied. Owner only. The whole tool is
registered only when ``FREEDA_CAREER`` is on (`agent.py`).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import approvals
from freeda_core import access
from freeda_core import career
from freeda_core.career import profile as prof

MAX_INLINE = 12_000


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _require_owner() -> Optional[str]:
    """None when the caller is the owner; an error string otherwise."""
    principal = _principal()
    if str(getattr(principal, "role", "") or "owner") != "owner":
        return "only the owner may use the career tools"
    return None


async def _ask(title: str, message: str, code: str, meta: list[dict[str, str]]
               ) -> tuple[bool, str]:
    """One approval card, denied when there is no sink (fail closed)."""
    request = approvals.ApprovalRequest(
        title=title, message=message, code=code, kind="career_profile",
        question="Save this?", meta=meta)
    loop = asyncio.get_running_loop()
    decision = await loop.run_in_executor(
        None, lambda: approvals.BROKER.request(request, timeout=300.0))
    return bool(decision.approved), decision.reason or decision.source


async def _document_text(path: Path) -> str:
    """Read a CV file. Markdown/text directly; PDF/DOCX via the pyclaw readers."""
    suffix = path.suffix.lower()
    if suffix in (".md", ".markdown", ".txt", ""):
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".pdf":
        from pyclaw.agents.tools.office_tools import ReadPdfTool

        return _result_text(await ReadPdfTool().execute("career", {"file_path": str(path)}))
    if suffix == ".docx":
        from pyclaw.agents.tools.office_tools import ReadDocxTool

        return _result_text(await ReadDocxTool().execute("career", {"file_path": str(path)}))
    raise ValueError(f"cannot read a {suffix or 'file'} CV; use .md, .txt, .pdf or .docx")


def _result_text(result: ToolResult) -> str:
    parts = []
    for part in getattr(result, "content", []) or []:
        if isinstance(part, dict) and part.get("type") == "text":
            parts.append(str(part.get("text") or ""))
    text = "\n".join(parts).strip()
    if getattr(result, "is_error", False):
        raise ValueError(text or "could not read the document")
    return text


class CareerProfileTool(BaseTool):
    name = "career_profile"
    description = (
        "The owner's career profile: the master CV and the job-search preferences "
        "used by the career tools. Owner only. Actions: get (CV and preferences), "
        "set_cv (text), set_prefs (json object; merges), import_cv (path to .md, "
        ".txt, .pdf or .docx), forget (delete the whole career folder). Every "
        "write asks for approval first and writes nothing if declined."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string",
                       "enum": ["get", "set_cv", "set_prefs", "import_cv", "forget"]},
            "text": {"type": "string", "description": "set_cv: the full CV text."},
            "prefs": {"type": "object", "description": "set_prefs: keys to merge."},
            "path": {"type": "string", "description": "import_cv: the file to read."},
        },
        "required": ["action"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        try:
            return await self._run(action, args)
        except (ValueError, OSError) as exc:
            return ToolResult.text(str(exc), is_error=True)

    async def _run(self, action: str, args: dict) -> ToolResult:
        refusal = _require_owner()
        if refusal:
            return ToolResult.text(refusal, is_error=True)
        if not career.enabled():
            return ToolResult.text("the career agent is disabled (FREEDA_CAREER=0)",
                                   is_error=True)

        if action in ("get", ""):
            return ToolResult.text(self._get_text())
        if action == "set_cv":
            text = str(args.get("text") or "").strip()
            if not text:
                return ToolResult.text("set_cv needs the CV text", is_error=True)
            summary = prof.cv_summary()
            approved, reason = await _ask(
                "Freeda wants to save your CV",
                "Replace the stored career CV." if summary["present"]
                else "Store your career CV for the first time.",
                text[:600],
                [{"label": "current", "value": f"{summary['chars']} chars" if summary["present"] else "none"},
                 {"label": "new", "value": f"{len(text)} chars"}])
            if not approved:
                return ToolResult.text(f"CV not saved ({reason})")
            saved = prof.write_cv(text)
            return ToolResult.text(f"CV saved ({saved['chars']} chars, {saved['sha']})")
        if action == "set_prefs":
            prefs = args.get("prefs")
            if not isinstance(prefs, dict) or not prefs:
                return ToolResult.text("set_prefs needs a prefs object", is_error=True)
            approved, reason = await _ask(
                "Freeda wants to update your job preferences",
                "Merge these preferences into your career profile.",
                json.dumps(prefs, indent=2)[:800],
                [{"label": "keys", "value": ", ".join(sorted(prefs))}])
            if not approved:
                return ToolResult.text(f"Preferences not saved ({reason})")
            after = prof.write_prefs(prefs)
            changed = after.pop("_changed", [])
            return ToolResult.text("Preferences saved: " + (", ".join(changed) or "no change"))
        if action == "import_cv":
            raw = str(args.get("path") or "").strip()
            if not raw:
                return ToolResult.text("import_cv needs a path", is_error=True)
            path = Path(raw).expanduser()
            if not path.is_file():
                return ToolResult.text(f"no such file: {path}", is_error=True)
            text = (await _document_text(path)).strip()
            if not text:
                return ToolResult.text("the file held no readable text", is_error=True)
            approved, reason = await _ask(
                "Freeda wants to import a CV",
                f"Read {path.name} and store it as your career CV.",
                text[:600],
                [{"label": "file", "value": path.name},
                 {"label": "chars", "value": str(len(text))}])
            if not approved:
                return ToolResult.text(f"CV not imported ({reason})")
            saved = prof.write_cv(text)
            return ToolResult.text(
                f"Imported {path.name} as your CV ({saved['chars']} chars, {saved['sha']})")
        if action == "forget":
            if not career.root().exists():
                return ToolResult.text("There is nothing stored to forget.")
            approved, reason = await _ask(
                "Freeda wants to delete your career folder",
                "This removes the CV, preferences, the job store, drafts and the "
                "browser profile. It cannot be undone.",
                str(career.root()),
                [{"label": "folder", "value": str(career.root())}])
            if not approved:
                return ToolResult.text(f"Nothing was deleted ({reason})")
            career.forget()
            return ToolResult.text("Deleted the career folder.")
        return ToolResult.text(f"Unknown action {action!r}", is_error=True)

    @staticmethod
    def _get_text() -> str:
        summary = prof.cv_summary()
        prefs = prof.read_prefs()
        lines = [
            f"CV: {'present' if summary['present'] else 'not set'}"
            + (f" ({summary['chars']} chars, {summary['sha']})" if summary["present"] else ""),
            "Preferences: " + json.dumps(prefs, sort_keys=True),
        ]
        if summary["present"]:
            cv = prof.read_cv()
            lines += ["", cv[:MAX_INLINE] + ("\n...[truncated]" if len(cv) > MAX_INLINE else "")]
        return "\n".join(lines)
