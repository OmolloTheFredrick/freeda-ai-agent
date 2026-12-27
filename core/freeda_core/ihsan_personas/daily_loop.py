"""The daily loop — the scan cycle wired to persistent state.

The scan cycle itself is a pure function; this module owns what lives between
ticks: the item store and the chase registry, persisted as JSON under the
state root. Skills create items as they work (a deal deadline, an approval
waiting, a payment stage); the loop ticks once a day per the spec's rhythm and
produces the ScanResult the surfaces render. Nothing here sends or decides —
chase drafts and notifications go to the engine's gates.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Iterable

from .chases import ChaseService
from .items import Item
from .scan_cycle import ScanResult, run_scan


def _item_to_json(item: Item) -> dict:
    row = asdict(item)
    for key in ("due", "snoozed_until"):
        if row[key] is not None:
            row[key] = row[key].isoformat()
    return row


def _item_from_json(row: dict) -> Item:
    row = dict(row)
    for key in ("due", "snoozed_until"):
        if row.get(key) is not None:
            row[key] = date.fromisoformat(row[key])
    return Item(**row)


class DailyLoop:
    """Persistent items plus chases, ticked by date."""

    def __init__(self, state_root: Path, holidays: Iterable[date] = ()) -> None:
        self.root = Path(state_root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.holidays = tuple(holidays)
        self.chases = ChaseService(holidays=holidays)
        self._items: dict[str, Item] = {}
        self._load()

    @property
    def _store_path(self) -> Path:
        return self.root / "daily-loop-items.json"

    def _load(self) -> None:
        if self._store_path.exists():
            rows = json.loads(self._store_path.read_text(encoding="utf-8"))
            self._items = {row["item_id"]: _item_from_json(row) for row in rows}

    def _save(self) -> None:
        rows = [_item_to_json(i) for i in self._items.values()]
        self._store_path.write_text(json.dumps(rows, indent=1), encoding="utf-8")

    # -- item lifecycle: how work enters and leaves the list ------------------

    def add_item(self, item: Item) -> Item:
        """A skill creates or replaces an item. The list is keyed by id: the
        same item updated anywhere is updated everywhere — one list."""
        self._items[item.item_id] = item
        self._save()
        return item

    def complete_item(self, item_id: str) -> None:
        """Dealt with anywhere, it disappears everywhere."""
        if item_id in self._items:
            self._items[item_id].done = True
            self._save()

    def snooze_item(self, item_id: str, until: date) -> None:
        if item_id in self._items:
            self._items[item_id].snoozed_until = until
            self._save()

    def items(self, include_done: bool = False) -> list[Item]:
        return [i for i in self._items.values() if include_done or not i.done]

    # -- the heartbeat ---------------------------------------------------------

    def tick(self, today: date, trigger_events: list[dict] | None = None) -> ScanResult:
        """Run one scan cycle over current state."""
        return run_scan(self.items(), self.chases, today, trigger_events=trigger_events)
