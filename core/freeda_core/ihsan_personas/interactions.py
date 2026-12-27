"""The interaction layer — what a card action actually does.

The surfaces render four buttons; this module is where they land. It is a
thin composition of kernel pieces, each of which keeps its own rule:

- **approve** advances the route step for the exact artifact, starts the
  undo window, and — for chair approvals — records the same-day report.
  Nothing sends yet: ``flush_ready`` is the only way anything leaves.
- **edit** moves the item back to drafting. Because the route engine binds
  every approval to the artifact hash, an edit silently invalidates every
  approval that came before — there is nothing extra to revoke, by design.
- **reject** completes the item with the outcome label; nothing is sent.
- **remind-me-later** snoozes the item in the daily loop's store.

Type labels matter: a deadline or an alert cannot be "approved" — approve is
only valid on approval-type items. And the three actions stay distinct: this
layer approves, it never signs or releases money.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .approval_routes import ApprovalRouter, RouteInstance
from .approval_ux import CARD_ACTIONS, ChairReportLog, UndoWindow
from .daily_loop import DailyLoop
from .items import Item


class InteractionError(ValueError):
    pass


@dataclass
class ActionResult:
    item_id: str
    action: str
    detail: str = ""
    report_recorded: bool = False   # a chair approval that must reach the CEO today


class CardActions:
    """One item's card, wired to the kernel."""

    def __init__(self, loop: DailyLoop, router: ApprovalRouter | None = None,
                 undo: UndoWindow | None = None, reports: ChairReportLog | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.loop = loop
        self.router = router
        self.undo = undo or UndoWindow(clock)
        self.reports = reports or ChairReportLog()

    def _item(self, item_id: str) -> Item:
        # include dealt-with items so a second decision raises its own error
        # rather than looking like the item never existed
        for item in self.loop.items(include_done=True):
            if item.item_id == item_id:
                return item
        raise InteractionError(f"no item '{item_id}'")

    def act(self, item_id: str, action: str, *, actor: str = "ceo",
            artifact: Any = None, route_instance: RouteInstance | None = None,
            token_valid: bool = True, snooze_until=None, on: str = "") -> ActionResult:
        if action not in CARD_ACTIONS:
            raise InteractionError(f"'{action}' is not a card action — the four are fixed")
        item = self._item(item_id)
        if item.done:
            raise InteractionError("the item is already dealt with")
        if action == "approve":
            return self._approve(item, actor=actor, artifact=artifact,
                                 route_instance=route_instance, token_valid=token_valid, on=on)
        if action == "edit":
            return self._edit(item)
        if action == "reject":
            return self._reject(item)
        return self._remind(item, snooze_until)

    def _approve(self, item: Item, *, actor, artifact, route_instance, token_valid, on) -> ActionResult:
        if item.type_label != "approval":
            raise InteractionError(f"a {item.type_label} cannot be approved — only approval items can")
        detail = ""
        if route_instance is not None:
            if self.router is None:
                raise InteractionError("routed item without a router")
            step = self.router.approve_step(route_instance, approver=actor,
                                            artifact=artifact, token_valid=token_valid)
            detail = f"route step '{step}' approved"
        send_id = f"send-{item.item_id}"
        self.undo.record_approval(send_id, artifact if artifact is not None else item.item_id,
                                  approver=actor)
        entry = self.reports.record_approval(approver=actor, what=item.title, on=on)
        return ActionResult(item_id=item.item_id, action="approve",
                            detail=detail or "approval recorded; the undo window is open",
                            report_recorded=entry is not None)

    def _edit(self, item: Item) -> ActionResult:
        # editing invalidates every prior approval by hash mismatch — the
        # route engine enforces this, so here the item simply re-enters drafting
        item.status = "drafting"
        self.loop.add_item(item)  # same id, updated everywhere
        return ActionResult(item_id=item.item_id, action="edit",
                            detail="back in drafting; prior approvals no longer match the artifact")

    def _reject(self, item: Item) -> ActionResult:
        item.outcome = "rejected"
        item.done = True
        self.loop.add_item(item)
        return ActionResult(item_id=item.item_id, action="reject", detail="rejected; nothing was sent")

    def _remind(self, item: Item, snooze_until) -> ActionResult:
        if snooze_until is None:
            raise InteractionError("remind-me-later needs a return date")
        self.loop.snooze_item(item.item_id, snooze_until)
        return ActionResult(item_id=item.item_id, action="remind-me-later",
                            detail=f"back on {snooze_until.isoformat()}")

    def flush_ready(self, artifact_lookup) -> list[str]:
        """The only way anything leaves: sends whose undo windows have closed
        and whose artifacts still match. Returns the send ids that fired."""
        fired: list[str] = []
        for send_id, pending in list(self.undo._pending.items()):
            artifact = artifact_lookup(send_id)
            if artifact is not None and self.undo.executable(send_id, artifact):
                fired.append(send_id)
                del self.undo._pending[send_id]
        return fired
