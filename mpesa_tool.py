"""Read-only Freeda tool for locally stored M-PESA transactions."""
from __future__ import annotations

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
                "text, type, start and end filters. Data stays in Freeda's local SQLite database.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["summary", "search"]},
            "text": {"type": "string", "description": "Counterparty, phone or reference substring."},
            "type": {"type": "string", "enum": ["received", "sent_or_paid", "withdrawal", "purchase", "other"]},
            "start": {"type": "string", "description": "Inclusive ISO date/time filter."},
            "end": {"type": "string", "description": "Inclusive ISO date/time filter."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100}
        }, "required": ["action"]}

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        action = str(arguments.get("action") or "summary")
        if action == "summary":
            summary = mpesa_store.stats()
            return ToolResult.text(
                f"M-PESA local records: {summary['count']} transactions; "
                f"sum of parsed transaction amounts KES {summary['sum_amount']}; "
                f"latest transaction: {summary['latest'] or 'none'}."
            )
        rows = mpesa_store.query(
            start=str(arguments.get("start") or ""),
            end=str(arguments.get("end") or ""),
            kind=str(arguments.get("type") or ""),
            query_text=str(arguments.get("text") or ""),
            limit=int(arguments.get("limit") or 50),
        )
        if not rows:
            return ToolResult.text("No matching M-PESA transactions in the local database.")
        lines = ["Local M-PESA transactions:"]
        for row in rows:
            when = row["transaction_time"] or row["received_at"]
            person = row["counterparty"] or row["phone"] or "counterparty not parsed"
            lines.append(f"{when} · {row['type']} · KES {row['amount']} · {person} · ref {row['reference']}")
        return ToolResult.text("\n".join(lines))
