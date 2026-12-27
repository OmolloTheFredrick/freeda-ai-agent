"""Read-only Freeda tool for locally stored M-PESA transactions."""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.integrations import mpesa_balances
from freeda_app.integrations import mpesa_store


class MpesaTransactionsTool(BaseTool):
    @property
    def name(self) -> str:
        return "mpesa_transactions"

    @property
    def description(self) -> str:
        return ("Search, summarize or list balances of locally received M-PESA SMS. "
                "Use action=summary for count and total, action=search with optional "
                "text, type, start and end filters, or action=balances for the latest "
                "known M-PESA, Pochi, KCB M-PESA, M-Shwari and ZIIDI balances. With "
                "FREEDA_MPESA_MESSAGES on, summary/search/balances sync new SMS from "
                "this Mac's Messages database first. Data stays in Freeda's local SQLite database.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["summary", "search", "sync", "balances"]},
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
            from freeda_app.integrations import mpesa_messages
            if not mpesa_messages.enabled():
                return ""
            result = mpesa_messages.sync()
            if not result.get("ok"):
                return f"Messages sync skipped: {result.get('reason')}."
            return (f"Messages sync: {result['accepted']} new, "
                    f"{result['duplicates']} already stored, "
                    f"{result.get('balances', 0)} balances.")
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
            bstats = mpesa_balances.stats()
            text = (f"M-PESA local records: {summary['count']} transactions; "
                    f"sum of parsed transaction amounts KES {summary['sum_amount']}; "
                    f"latest transaction: {summary['latest'] or 'none'}; "
                    f"balances tracked: {bstats['accounts']} accounts.")
            if note:
                text = f"{text} {note}"
            return ToolResult.text(text)
        if action == "balances":
            latest = mpesa_balances.latest()
            lines = [note] if note else []
            if not latest:
                lines.append("No M-PESA / M-Shwari / KCB M-PESA / ZIIDI balances recorded yet.")
                return ToolResult.text("\n".join(lines))
            lines.append("Latest known balances:")
            for b in latest:
                when = (b["as_of"] or "")[:16]
                lines.append(f"{b['account']}: KES {b['balance']} (as of {when or 'unknown'})")
            return ToolResult.text("\n".join(lines))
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
