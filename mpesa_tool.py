"""Read-only Freeda tool for locally stored M-PESA transactions."""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

import mpesa_store


class MpesaTransactionsTool(BaseTool):
    @property
    def name(self) -> str:
        return "mpesa_transactions"

    @property
    def description(self) -> str:
        return ("Search or summarize locally received M-PESA SMS transactions. "
                "Use action=summary for count and total, or action=search with optional "
                "text, type, start and end filters. With FREEDA_MPESA_MESSAGES on, "
                "summary/search sync new M-PESA SMS from this Mac's Messages database "
                "first. Data stays in Freeda's local SQLite database.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["summary", "search", "sync"]},
            "text": {"type": "string", "description": "Counterparty, phone or reference substring."},
            "type": {"type": "string", "enum": ["received", "sent_or_paid", "withdrawal", "purchase", "other"]},
            "start": {"type": "string", "description": "Inclusive ISO date/time filter."},
            "end": {"type": "string", "description": "Inclusive ISO date/time filter."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100}
        }, "required": ["action"]}

    @staticmethod
    def _sync_if_enabled() -> str:
        """Best-effort pull from the Mac Messages database; never raises.

        Returns a short, content-free status string (counts only), or "" when
        the reader is off. Enabled by ``FREEDA_MPESA_MESSAGES`` (default off).
        """
        try:
            import mpesa_messages

            if not mpesa_messages.enabled():
                return ""
            result = mpesa_messages.sync()
            if not result.get("ok"):
                return f"Messages sync skipped: {result.get('reason')}."
            return (f"Messages sync: {result['accepted']} new, "
                    f"{result['duplicates']} already stored.")
        except Exception as exc:  # noqa: BLE001 - a sync must not break the tool
            return f"Messages sync failed: {type(exc).__name__}."

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        action = str(arguments.get("action") or "summary")
        note = await asyncio.to_thread(self._sync_if_enabled)
        if action == "sync":
            return ToolResult.text(note or "Mac Messages reader is off "
                                          "(set FREEDA_MPESA_MESSAGES=1).")
        if action == "summary":
            summary = mpesa_store.stats()
            text = (f"M-PESA local records: {summary['count']} transactions; "
                    f"sum of parsed transaction amounts KES {summary['sum_amount']}; "
                    f"latest transaction: {summary['latest'] or 'none'}.")
            if note:
                text = f"{text} {note}"
            return ToolResult.text(text)
        rows = mpesa_store.query(
            start=str(arguments.get("start") or ""),
            end=str(arguments.get("end") or ""),
            kind=str(arguments.get("type") or ""),
            query_text=str(arguments.get("text") or ""),
            limit=int(arguments.get("limit") or 50),
        )
        lines = []
        if note:
            lines.append(note)
        if not rows:
            lines.append("No matching M-PESA transactions in the local database.")
            return ToolResult.text("\n".join(lines))
        lines.append("Local M-PESA transactions:")
        for row in rows:
            when = row["transaction_time"] or row["received_at"]
            person = row["counterparty"] or row["phone"] or "counterparty not parsed"
            lines.append(f"{when} · {row['type']} · KES {row['amount']} · {person} · ref {row['reference']}")
        return ToolResult.text("\n".join(lines))
